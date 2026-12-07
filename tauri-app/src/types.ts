// WebSocket 二进制帧协议： [4B uint32 LE 头长][UTF-8 JSON 头][JPEG 字节]

export interface Detection {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  cls: number;
  name: string;
  conf: number;
}

export interface FrameHeader {
  w: number;
  h: number;
  dets: Detection[];
  fps: number;
  infer_ms: number;
  lat_ms: number;
  n: number;
}

export interface Health {
  status: string;
  frames: number;
  fps: number;
  infer_ms: number;
  lat_ms: number;
  n: number;
  targets: number;
}

export function parseFrame(buf: ArrayBuffer): { header: FrameHeader; jpeg: Uint8Array } | null {
  if (buf.byteLength < 4) return null;
  const dv = new DataView(buf);
  const headerLen = dv.getUint32(0, true); // little-endian
  if (headerLen <= 0 || 4 + headerLen >= buf.byteLength) return null;
  try {
    const json = new TextDecoder().decode(new Uint8Array(buf, 4, headerLen));
    const header = JSON.parse(json) as FrameHeader;
    const jpeg = new Uint8Array(buf, 4 + headerLen);
    return { header, jpeg };
  } catch {
    return null;
  }
}
