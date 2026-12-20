#!/usr/bin/env python3
"""主机端检测节点：订阅压缩图 -> YOLOv8 推理 -> HTTP/WebSocket 推流。

架构：Pi --ROS2/DDS--> [本进程] --WebSocket--> 浏览器 / Tauri / 手机
进程内三条线：
1. rclpy 节点：订阅 /image_raw/compressed（BEST_EFFORT + depth 1）
2. worker 线程：spin_once 取最新帧 -> 推理 -> 更新共享槽
3. uvicorn 主线程：每个 WebSocket 客户端轮询版本号，有新版就推

推理只做一次：单 worker 更新共享槽 + 所有客户端读同一份 + 版本号变更才推送。
N 个客户端只增加网络发送开销，不是 N 倍 CPU。

消息格式（二进制，一帧一条）：
  [4 字节 uint32 小端 = 头长 N][N 字节 UTF-8 JSON][JPEG 字节]
  header: {"w","h","dets":[{"x1","y1","x2","y2","cls","name","conf"}],
           "fps","infer_ms","lat_ms","n"}
发原图 + 矢量框坐标，前端 canvas 画框，框和画面物理上不可能错位。

运行：必须用带 torch 的 venv python（scripts/host/start_detect.sh 已封装）：
  ~/venv/bin/python3 install/vision_detect/lib/vision_detect/detect_node \
      --ros-args --params-file .../detect.yaml
浏览器打开 http://<主机IP>:8000
"""

import asyncio
import json
import os
import struct
import threading
import time

import cv2
import numpy as np
import rclpy
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import FileResponse, HTMLResponse
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import Float32MultiArray


def find_web_dir():
    """定位 web/index.html：先看源码目录，再看 install/share 目录。"""
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, '..', 'web'),
        os.path.join(here, '..', '..', 'web'),
        os.path.join(here, '..', '..', 'share', 'vision_detect', 'web'),
    ]
    for c in candidates:
        c = os.path.abspath(c)
        if os.path.isfile(os.path.join(c, 'index.html')):
            return c
    return os.path.abspath(candidates[-1])


class FrameSource(Node):
    """订阅压缩图像，只保留最新一帧；推理放在 worker 线程里做。"""

    def __init__(self):
        super().__init__('vision_detect')
        self._declare_params()

        # BEST_EFFORT + depth 1：和发布端一致，慢了就丢帧，绝不排队。
        qos = QoSProfile(
            depth=1,
            history=HistoryPolicy.KEEP_LAST,
            reliability=ReliabilityPolicy.BEST_EFFORT,
        )
        self.sub = self.create_subscription(
            CompressedImage, self.topic, self._on_img, qos)

        # MPU6050 IMU：订阅姿态角（同样 BEST_EFFORT + depth 1）。
        # IMU 节点不在线时 imu 保持 None，前端显示"陀螺仪未连接"，不影响视频。
        self.imu_topic = self.declare_parameter('imu_topic', '/imu/angles').value
        self.imu = None
        self.imu_sub = self.create_subscription(
            Float32MultiArray, self.imu_topic, self._on_imu, qos)

        # 推理可选降级：模型加载失败不让整个服务挂掉，画面照常推。
        # 先把 TORCH 线程设好（必须在加载模型前），再尝试加载权重。
        self.model = None
        self.detect_enabled = False
        try:
            import torch
            torch.set_num_threads(self.threads)
            from ultralytics import YOLO
            self.model = YOLO(self.model_path)
            self.detect_enabled = True
            self.get_logger().info(
                f'✓ 模型已加载 {self.model_path} | imgsz {self.imgsz} | '
                f'conf {self.conf} | classes {self.classes or "全部"}')
        except Exception as e:
            # 降级为纯预览：没模型也能看画面，只是没有框。
            self.get_logger().warn(
                f'⚠ 模型加载失败，降级为纯预览（画面正常，无检测框）：{e}')
            self.get_logger().warn(
                '  若要恢复检测，检查 detect.yaml 的 model 路径是否正确。')

        self.get_logger().info(f'订阅 {self.topic} -> WebSocket :{self.port}')
        self.bad_frames = 0     # 坏帧计数（JPEG 头尾校验失败）

        self.frame = None
        self.stamp = 0.0
        self.n_recv = 0
        self.n_proc = 0
        self.fps = 0.0
        self._t_last = time.monotonic()

    def _declare_params(self):
        gp = self.declare_parameter
        self.topic = gp('topic', '/image_raw/compressed').value
        self.model_path = os.path.expanduser(gp('model', '~/yolov8n.pt').value)
        self.imgsz = int(gp('imgsz', 640).value)
        self.conf = float(gp('conf', 0.4).value)
        self.iou = float(gp('iou', 0.7).value)
        self.quality = int(gp('quality', 80).value)
        self.threads = int(gp('threads', 4).value)
        self.port = int(gp('port', 8000).value)
        self.bind = gp('bind', '0.0.0.0').value
        # 访问令牌：公网暴露时防止陌生人观看。空字符串=不校验（仅局域网用）。
        self.token = gp('token', '').value or ''
        # 空数组表示不限类别
        classes = gp('classes', Parameter.Type.INTEGER_ARRAY).value
        self.classes = [int(c) for c in classes] if classes else None
        # 模型不存在不再直接退出：交给 __init__ 的加载逻辑降级为纯预览。
        if not os.path.isfile(self.model_path):
            self.get_logger().warn(f'模型文件不存在：{self.model_path}（将尝试纯预览）')

    def _on_imu(self, msg):
        """IMU 角度回调：数组下标与 vision_imu/imu_node.py 的 ANGLE_IDX 对齐。"""
        if len(msg.data) < 15:
            return
        d = msg.data
        self.imu = {
            'roll': round(d[0], 2), 'pitch': round(d[1], 2), 'yaw': round(d[2], 2),
            'gx': round(d[3], 2), 'gy': round(d[4], 2), 'gz': round(d[5], 2),
            'temp': round(d[9], 1),
            'bias_x': round(d[10], 3), 'bias_y': round(d[11], 3),
            'still': bool(d[12] > 0.5),
            'valid': bool(d[14] > 0.5),
        }

    def _on_img(self, msg):
        # 回调里只解码并覆盖 —— 绝不在这里跑推理，否则 executor 被占住就积压。
        raw = bytes(msg.data)
        # 坏帧检测（接收端第二道防线）：SOI=FFD8 开头，EOI=FFD9 结尾。
        # 传输层若拿到半截帧，头尾校验挡掉，避免解码出撕裂画面。
        if (len(raw) < 2 or raw[0] != 0xFF or raw[1] != 0xD8
                or raw[-2] != 0xFF or raw[-1] != 0xD9):
            self.bad_frames += 1
            if self.bad_frames % 50 == 1:
                self.get_logger().warn(
                    f'坏帧丢弃（累计 {self.bad_frames}，JPEG 头/尾不完整）')
            return
        buf = np.frombuffer(raw, dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if img is None:
            self.bad_frames += 1
            return
        self.frame = img
        self.stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        self.n_recv += 1

    def process(self):
        """取最新帧推理一次。返回 (jpeg_bytes, header_dict) 或 None。"""
        img = self.frame
        if img is None:
            return None
        stamp = self.stamp
        self.frame = None  # 取走即清空，处理期间来的新帧直接覆盖

        # 推理可选：无模型时 dets 为空，画面照常推，前端提示"未启用检测"。
        dets = []
        infer_ms = 0.0
        if self.detect_enabled and self.model is not None:
            try:
                t0 = time.perf_counter()
                res = self.model.predict(
                    img, imgsz=self.imgsz, conf=self.conf, iou=self.iou,
                    classes=self.classes, verbose=False)
                infer_ms = (time.perf_counter() - t0) * 1000.0

                r = res[0]
                for b in r.boxes:
                    x1, y1, x2, y2 = (float(v) for v in b.xyxy[0].tolist())
                    cid = int(b.cls[0])
                    dets.append({
                        'x1': round(x1, 1), 'y1': round(y1, 1),
                        'x2': round(x2, 1), 'y2': round(y2, 1),
                        'cls': cid, 'name': r.names[cid],
                        'conf': round(float(b.conf[0]), 3),
                    })
            except Exception as e:
                # 运行中模型出错也不能让整条链路挂掉，降级为纯预览。
                self.detect_enabled = False
                self.get_logger().warn(f'推理出错，降级为纯预览：{e}')

        # 发原图，框交给前端画：矢量清晰、可交互、不必服务端改像素。
        ok, buf = cv2.imencode(
            '.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), self.quality])
        if not ok:
            return None

        self.n_proc += 1
        now = time.monotonic()
        dt = now - self._t_last
        if dt >= 1.0:
            self.fps = self.n_proc / dt
            self.n_proc = 0
            self._t_last = now

        header = {
            'w': int(img.shape[1]),
            'h': int(img.shape[0]),
            'dets': dets,
            'detect': self.detect_enabled,   # 前端据此提示是否启用检测
            'fps': round(self.fps, 1),
            'infer_ms': round(infer_ms, 1),
            'lat_ms': round((time.time() - stamp) * 1000.0, 1),
            'n': self.n_recv,
            'bad': self.bad_frames,          # 坏帧累计，便于排查链路带宽
            'imu': self.imu,                 # MPU6050 姿态角（None=未连接）
        }
        return buf.tobytes(), header


class Hub:
    """推理结果的共享槽。worker 写，WebSocket 客户端读。"""

    def __init__(self):
        self.jpeg = b''
        self.header = b''
        self.ver = 0

    def put(self, jpeg, header):
        self.header = json.dumps(header, ensure_ascii=False).encode('utf-8')
        self.jpeg = jpeg
        self.ver += 1

    def pack(self):
        """[4B uint32 LE 头长][JSON 头][JPEG 字节]"""
        return struct.pack('<I', len(self.header)) + self.header + self.jpeg


hub = Hub()
node = None
app = FastAPI()


def token_ok(token_from_request: str) -> bool:
    """token 校验：未配置 token 时一律放行；配置后必须匹配。"""
    if not node or not node.token:
        return True
    return token_from_request == node.token


@app.get('/')
async def index(request: Request):
    # 公网暴露时靠 token 防陌生人：URL 带 ?token=xxx，通过后种 7 天 Cookie。
    supplied = request.query_params.get('token', '') or request.cookies.get('vt', '')
    if not token_ok(supplied):
        return HTMLResponse('访问令牌错误', status_code=403)
    resp = FileResponse(os.path.join(find_web_dir(), 'index.html'))
    if node and node.token and request.query_params.get('token'):
        resp.set_cookie('vt', node.token, max_age=7 * 24 * 3600, httponly=True)
    return resp


@app.get('/health')
async def health():
    h = {}
    try:
        h = json.loads(hub.header.decode('utf-8')) if hub.header else {}
    except Exception:
        pass
    return {
        'status': 'ok',
        'frames': hub.ver,
        'fps': h.get('fps', 0),
        'infer_ms': h.get('infer_ms', 0),
        'lat_ms': h.get('lat_ms', 0),
        'n': h.get('n', 0),
        'targets': len(h.get('dets', [])),
        'detect': h.get('detect', False),   # 是否启用推理
        'bad': h.get('bad', 0),             # 坏帧累计
        'imu': h.get('imu'),                # MPU6050 姿态角（None=未连接）
    }


@app.websocket('/ws')
async def ws_endpoint(ws: WebSocket):
    # WebSocket 握手时校验 token（query 参数优先，其次 Cookie）。
    supplied = ws.query_params.get('token', '') or ws.cookies.get('vt', '')
    if not token_ok(supplied):
        await ws.close(code=4403, reason='bad token')
        return
    await ws.accept()
    last_ver = -1
    try:
        while True:
            if hub.ver != last_ver and hub.jpeg:
                await ws.send_bytes(hub.pack())
                last_ver = hub.ver
            await asyncio.sleep(0.008)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass


def worker_loop():
    """ROS 执行 + 推理：只处理最新帧，绝不积压。"""
    while rclpy.ok():
        rclpy.spin_once(node, timeout_sec=0.01)
        out = node.process()
        if out:
            hub.put(*out)


def main(args=None):
    global node
    rclpy.init(args=args)
    node = FrameSource()
    t = threading.Thread(target=worker_loop, daemon=True)
    t.start()
    try:
        uvicorn.run(app, host=node.bind, port=node.port, log_level='warning')
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
