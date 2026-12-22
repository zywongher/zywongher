#!/usr/bin/env python3
"""主机端检测节点：订阅压缩图 + IMU -> HTTP/WebSocket 推流。

三线程解耦（关键：图像流畅度不再被推理拖慢，角度实时性不再被图像拖慢）：
  1. spin 线程   ：spin_once 只做回调（图像解码 + IMU 写共享槽），绝不推理
  2. preview 线程：取最新帧直接 JPEG 编码推流（~20fps，不等推理），帧头带检测框缓存
  3. infer 线程  ：独立对最新帧推理（~7fps），结果写回检测框缓存
  IMU 另开 /ws/imu 通道以 50Hz 直接推送角度——与图像/推理帧率完全无关。

WebSocket 通道：
  /ws      -> 图像帧 [4B 头长][JSON][JPEG]，JSON 含 dets + imu 快照（兼容旧客户端）
  /ws/imu  -> 纯 JSON 姿态角，50Hz 高频，前端陀螺仪/数值走这条

运行：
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
    """订阅压缩图像 + IMU，只维护最新共享状态；不在这里跑推理。"""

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
        self.imu_topic = self.declare_parameter('imu_topic', '/imu/angles').value
        self.imu = None
        self.imu_sub = self.create_subscription(
            Float32MultiArray, self.imu_topic, self._on_imu, qos)

        # 推理可选降级：模型加载失败不让整个服务挂掉，画面照常推。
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
            self.get_logger().warn(
                f'⚠ 模型加载失败，降级为纯预览（画面正常，无检测框）：{e}')
            self.get_logger().warn(
                '  若要恢复检测，检查 detect.yaml 的 model 路径是否正确。')

        self.get_logger().info(
            f'订阅 {self.topic} | 图像 /ws + 角度 /ws/imu :{self.port}')
        self.bad_frames = 0

        # 共享状态（多线程读写，简单赋值在 CPython GIL 下原子）
        self.frame = None
        self.recv_t = time.monotonic()  # 本地接收时刻（单调时钟，不受系统时钟跳变影响）
        self.frame_ver = 0          # 图像帧版本号：推理/preview 线程据此判断是否处理新帧
        self.dets = []              # 检测框缓存（推理线程写，preview 线程读）
        self.infer_ms = 0.0
        self._infer_ver = -1
        self._preview_ver = -1      # preview 已推送的帧版本号：避免重复推旧帧
        self._last_hb = 0.0         # 上次心跳帧时间（信号中断时低频推送告知前端）
        self.n_recv = 0
        self.n_stream = 0
        # 注意：stream_fps 由 _declare_params 设为配置值，这里不要覆盖，
        # 否则 preview_loop 的 interval 会算成 1/1=1 秒导致推流只有 1fps
        self._t_stream = time.monotonic()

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
        self.stream_fps = int(gp('stream_fps', 30).value)  # 推流节流上限
        self.token = gp('token', '').value or ''
        classes = gp('classes', Parameter.Type.INTEGER_ARRAY).value
        self.classes = [int(c) for c in classes] if classes else None
        if not os.path.isfile(self.model_path):
            self.get_logger().warn(f'模型文件不存在：{self.model_path}（将尝试纯预览）')

    def _on_imu(self, msg):
        """IMU 角度回调（50Hz）：写共享槽，并立即推给 /ws/imu 客户端。"""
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
        imu_hub.put(self.imu)   # 独立通道，立即更新，不等图像

    def _on_img(self, msg):
        """图像回调：只解码并覆盖最新帧，绝不在这里跑推理。"""
        raw = bytes(msg.data)
        # 坏帧检测：SOI=FFD8 开头，EOI=FFD9 结尾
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
        # 用本地单调时钟记录接收时刻，不用 ROS 消息头时间戳：
        # 采集节点与推理节点的系统时钟可能不同步，相减会得到几万毫秒的假延迟
        self.recv_t = time.monotonic()
        self.frame_ver += 1
        self.n_recv += 1

    def process_preview(self):
        """取最新帧直接编码推流（不推理）——图像帧率 = 采集帧率，与推理无关。"""
        # 只推新帧：帧号没变说明没有新图。
        # 但若超过 0.5s 没新帧，推一个带 fresh=false 的心跳帧告知前端"信号中断"，
        # 而不是反复推旧帧（那会让延迟显示无限累加）。
        age = time.monotonic() - self.recv_t
        if self.frame_ver == self._preview_ver:
            if age < 0.5:
                return None
            # 心跳帧：1 秒一次，复用最后一帧 JPEG 但标记 fresh=false
            if time.monotonic() - self._last_hb < 1.0:
                return None
            self._last_hb = time.monotonic()
            if self.frame is None:
                return None
        img = self.frame
        if img is None:
            return None
        self._preview_ver = self.frame_ver
        ok, buf = cv2.imencode(
            '.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), self.quality])
        if not ok:
            return None

        self.n_stream += 1
        now = time.monotonic()
        dt = now - self._t_stream
        if dt >= 1.0:
            self.stream_fps = self.n_stream / dt
            self.n_stream = 0
            self._t_stream = now

        header = {
            'w': int(img.shape[1]),
            'h': int(img.shape[0]),
            'dets': self.dets,               # 推理线程的最新缓存（框滞后但画面流畅）
            'detect': self.detect_enabled,
            'fps': round(self.stream_fps, 1),
            'infer_ms': round(self.infer_ms, 1),
            # 本地单调时钟：采集回调接收 → 编码推流的真实链路耗时，有上界不会爆炸
            'lat_ms': round((time.monotonic() - self.recv_t) * 1000.0, 1),
            'n': self.n_recv,
            'bad': self.bad_frames,
            'fresh': (time.monotonic() - self.recv_t) < 0.5,  # 帧是否新鲜（>0.5s 没新帧=信号中断）
            'imu': self.imu,                 # 兼容旧客户端；新客户端走 /ws/imu
            'fver': self.frame_ver,
        }
        return buf.tobytes(), header

    def process_infer(self):
        """独立推理线程：只对新帧推理，结果写入 dets 缓存。"""
        if not (self.detect_enabled and self.model is not None):
            return
        if self.frame_ver == self._infer_ver:
            return  # 这一帧已推理过
        img = self.frame
        if img is None:
            return
        self._infer_ver = self.frame_ver
        try:
            t0 = time.perf_counter()
            res = self.model.predict(
                img, imgsz=self.imgsz, conf=self.conf, iou=self.iou,
                classes=self.classes, verbose=False)
            self.infer_ms = (time.perf_counter() - t0) * 1000.0
            r = res[0]
            dets = []
            for b in r.boxes:
                x1, y1, x2, y2 = (float(v) for v in b.xyxy[0].tolist())
                cid = int(b.cls[0])
                dets.append({
                    'x1': round(x1, 1), 'y1': round(y1, 1),
                    'x2': round(x2, 1), 'y2': round(y2, 1),
                    'cls': cid, 'name': r.names[cid],
                    'conf': round(float(b.conf[0]), 3),
                })
            self.dets = dets
        except Exception as e:
            self.detect_enabled = False
            self.get_logger().warn(f'推理出错，降级为纯预览：{e}')


class Hub:
    """图像帧共享槽。preview 线程写，WebSocket 客户端读。"""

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


class ImuHub:
    """IMU 角度共享槽。rclpy 回调写，/ws/imu 客户端读，50Hz 独立推送。"""

    def __init__(self):
        self.payload = b''
        self.ver = 0

    def put(self, imu):
        if not imu:
            return
        self.payload = json.dumps(imu, ensure_ascii=False).encode('utf-8')
        self.ver += 1


hub = Hub()
imu_hub = ImuHub()
node = None
app = FastAPI()


def token_ok(token_from_request: str) -> bool:
    """token 校验：未配置 token 时一律放行；配置后必须匹配。"""
    if not node or not node.token:
        return True
    return token_from_request == node.token


@app.get('/')
async def index(request: Request):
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
    imu = None
    try:
        imu = json.loads(imu_hub.payload) if imu_hub.payload else None
    except Exception:
        pass
    return {
        'status': 'ok',
        'frames': hub.ver,
        'fps': h.get('fps', 0),
        'stream_fps': h.get('fps', 0),
        'infer_ms': h.get('infer_ms', 0),
        'lat_ms': h.get('lat_ms', 0),
        'n': h.get('n', 0),
        'targets': len(h.get('dets', [])),
        'detect': h.get('detect', False),
        'bad': h.get('bad', 0),
        'fresh': h.get('fresh', False),      # 帧是否新鲜（False=视频信号中断）
        'imu': imu,
    }


@app.websocket('/ws')
async def ws_endpoint(ws: WebSocket):
    """图像通道：帧头仍带 imu 快照，兼容旧客户端。"""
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
            await asyncio.sleep(0.004)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass


@app.websocket('/ws/imu')
async def ws_imu_endpoint(ws: WebSocket):
    """姿态角通道：50Hz 纯 JSON，与图像/推理完全解耦。"""
    supplied = ws.query_params.get('token', '') or ws.cookies.get('vt', '')
    if not token_ok(supplied):
        await ws.close(code=4403, reason='bad token')
        return
    await ws.accept()
    last_ver = -1
    try:
        while True:
            if imu_hub.ver != last_ver and imu_hub.payload:
                await ws.send_bytes(imu_hub.payload)
                last_ver = imu_hub.ver
            await asyncio.sleep(0.005)   # 最多 200Hz，实际跟 IMU 50Hz
    except WebSocketDisconnect:
        pass
    except Exception:
        pass


def spin_loop():
    """只跑 rclpy 回调：图像解码 + IMU 写入，绝不推理。"""
    while rclpy.ok():
        rclpy.spin_once(node, timeout_sec=0.005)


def preview_loop():
    """按推流帧率上限取最新帧编码推送，不等推理。"""
    interval = 1.0 / max(node.stream_fps, 1)
    while rclpy.ok():
        out = node.process_preview()
        if out:
            hub.put(*out)
        time.sleep(interval)


def infer_loop():
    """独立推理：慢就慢，不阻塞图像推流。"""
    while rclpy.ok():
        node.process_infer()
        time.sleep(0.003)


def main(args=None):
    global node
    rclpy.init(args=args)
    node = FrameSource()
    for target in (spin_loop, preview_loop, infer_loop):
        threading.Thread(target=target, daemon=True).start()
    try:
        uvicorn.run(app, host=node.bind, port=node.port, log_level='warning')
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
