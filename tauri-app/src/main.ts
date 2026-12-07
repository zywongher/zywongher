import './style.css';
import { parseFrame, type Detection, type FrameHeader } from './types';
import { invoke } from '@tauri-apps/api/core';

const COLORS = ['#f85','#5af','#5f8','#fa5','#a5f','#ff5','#5ff','#f5a'];

const app = document.querySelector<HTMLDivElement>('#app')!;
app.innerHTML = `
  <div class="wrap">
    <div class="bar">
      <h1>视觉识别上位机 <span class="stat">yolov8n · ROS2/DDS</span></h1>
      <span class="stat">渲染 <b id="fps">—</b> fps</span>
      <span class="stat">推理 <b id="infer">—</b> ms</span>
      <span class="stat">延迟 <b id="lat">—</b> ms</span>
      <span class="stat">目标 <b id="targets">—</b></span>
      <span id="state">连接中</span>
    </div>
    <div class="stage">
      <canvas id="cv" width="640" height="480"></canvas>
      <div class="hint" id="hint">等待视频流…</div>
    </div>
    <div class="ctl">
      <input id="url" type="text" placeholder="ws://<VM_IP>:8000/ws">
      <button id="conn">连接</button>
      <button id="probe" class="gray">链路测速</button>
    </div>
    <div class="info" id="info">
      提示：同一局域网的电脑/手机浏览器打开 http://<VM_IP>:8000 也能看到画面。
    </div>
  </div>
`;

const cv = document.querySelector<HTMLCanvasElement>('#cv')!;
const ctx = cv.getContext('2d')!;
const elFps = document.querySelector<HTMLElement>('#fps')!;
const elInfer = document.querySelector<HTMLElement>('#infer')!;
const elLat = document.querySelector<HTMLElement>('#lat')!;
const elTargets = document.querySelector<HTMLElement>('#targets')!;
const elState = document.querySelector<HTMLElement>('#state')!;
const elHint = document.querySelector<HTMLElement>('#hint')!;
const elUrl = document.querySelector<HTMLInputElement>('#url')!;
const elInfo = document.querySelector<HTMLElement>('#info')!;

const DEFAULT_URL = 'ws://<VM_IP>:8000/ws';
elUrl.value = DEFAULT_URL;

let ws: WebSocket | null = null;
let frames = 0;
let lastFpsT = performance.now();

function setState(txt: string, on: boolean) {
  elState.textContent = txt;
  elState.className = on ? 'on' : 'off';
}

function drawDetections(header: FrameHeader) {
  header.dets.forEach((d: Detection) => {
    const color = COLORS[d.cls % COLORS.length];
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.strokeRect(d.x1, d.y1, d.x2 - d.x1, d.y2 - d.y1);
    ctx.fillStyle = color;
    ctx.font = '13px sans-serif';
    const label = `${d.name} ${d.conf.toFixed(2)}`;
    const tw = ctx.measureText(label).width;
    const ty = d.y1 > 16 ? d.y1 - 4 : d.y1 + 14;
    ctx.fillRect(d.x1, ty - 13, tw + 6, 15);
    ctx.fillStyle = '#000';
    ctx.fillText(label, d.x1 + 3, ty - 2);
  });
}

function onFrame(buf: ArrayBuffer) {
  const parsed = parseFrame(buf);
  if (!parsed) return;
  const { header, jpeg } = parsed;
  const blob = new Blob([jpeg], { type: 'image/jpeg' });
  const url = URL.createObjectURL(blob);
  const img = new Image();
  img.onload = () => {
    if (cv.width !== img.width || cv.height !== img.height) {
      cv.width = img.width;
      cv.height = img.height;
    }
    ctx.drawImage(img, 0, 0);
    URL.revokeObjectURL(url);
    drawDetections(header);
    elFps.textContent = String(header.fps);
    elInfer.textContent = String(header.infer_ms);
    elLat.textContent = String(header.lat_ms);
    elTargets.textContent = String(header.dets.length);
    elHint.style.display = 'none';
    frames++;
    const now = performance.now();
    if (now - lastFpsT >= 1000) {
      frames = 0;
      lastFpsT = now;
    }
  };
  img.src = url;
}

function connect() {
  if (ws) { ws.close(); ws = null; }
  const url = elUrl.value.trim() || DEFAULT_URL;
  setState('连接中', false);
  try {
    ws = new WebSocket(url);
    ws.binaryType = 'arraybuffer';
    ws.onopen = () => setState('已连接', true);
    ws.onmessage = (e) => onFrame(e.data as ArrayBuffer);
    ws.onclose = () => { setState('已断开', false); setTimeout(connect, 2000); };
    ws.onerror = () => setState('连接失败', false);
  } catch {
    setState('地址错误', false);
  }
}

document.querySelector<HTMLButtonElement>('#conn')!.onclick = connect;
document.querySelector<HTMLButtonElement>('#probe')!.onclick = async () => {
  elInfo.textContent = '链路测速：请在虚拟机上运行 ros2 run vision_probe probe_node --ros-args -p seconds:=15.0';
  try {
    const v = await invoke<string>('probe_link');
    elInfo.textContent = v;
  } catch { /* 保留提示 */ }
};

connect();
