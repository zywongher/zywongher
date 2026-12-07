#!/usr/bin/env python3
"""WebSocket 协议自检：握手 + 收 3 帧，校验 [4B 头长][JSON][JPEG] 完整性。
用法：python3 ws_check.py 127.0.0.1 8000 3
"""
import hashlib
import json
import socket
import struct
import sys
import base64
import os

host = sys.argv[1] if len(sys.argv) > 1 else '127.0.0.1'
port = int(sys.argv[2]) if len(sys.argv) > 2 else 8000
count = int(sys.argv[3]) if len(sys.argv) > 3 else 3

key = base64.b64encode(os.urandom(16)).decode()
s = socket.create_connection((host, port), timeout=10)
req = (f"GET /ws HTTP/1.1\r\nHost: {host}:{port}\r\n"
       f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
       f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
s.sendall(req.encode())
resp = b''
while b'\r\n\r\n' not in resp:
    resp += s.recv(4096)
head = resp.split(b'\r\n\r\n')[0].decode(errors='replace')
assert '101' in head.split('\r\n')[0], head
want = base64.b64encode(hashlib.sha1(
    (key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
got = ''
for line in head.split('\r\n'):
    if line.lower().startswith('sec-websocket-accept:'):
        got = line.split(':', 1)[1].strip()
assert got == want, '握手 Sec-WebSocket-Accept 不匹配'
print('WebSocket 握手: OK')


def recv_exact(n):
    out = b''
    while len(out) < n:
        chunk = s.recv(n - len(out))
        if not chunk:
            raise EOFError
        out += chunk
    return out


ok = 0
for i in range(count):
    b1, b2 = recv_exact(2)
    fin = b1 & 0x80
    opcode = b1 & 0x0F
    length = b2 & 0x7F
    if length == 126:
        length = struct.unpack('>H', recv_exact(2))[0]
    elif length == 127:
        length = struct.unpack('>Q', recv_exact(8))[0]
    payload = recv_exact(length)
    assert fin and opcode == 2, f'不是完整二进制帧: fin={fin} opcode={opcode}'
    hlen = struct.unpack('<I', payload[:4])[0]
    header = json.loads(payload[4:4 + hlen].decode('utf-8'))
    jpeg = payload[4 + hlen:]
    assert jpeg[:2] == b'\xff\xd8' and jpeg[-2:] == b'\xff\xd9', 'JPEG SOI/EOI 不完整'
    print(f'第{i+1}帧: {header["w"]}x{header["h"]}, '
          f'目标{len(header["dets"])}, 推理{header["infer_ms"]}ms, '
          f'JPEG {len(jpeg)}B, 完整性 OK')
    ok += 1
s.close()
print(f'自检通过: {ok}/{count} 帧')
