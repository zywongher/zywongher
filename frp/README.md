# frp 公网穿透：手机外网看画面

局域网只能在同一个 WiFi 下看。想在外面用 4G/5G 看家里的树莓派画面，用 frp 把端口转发出去。

## 原理

```
手机(4G) --http://云主机IP:18000--> 云主机(frps) --隧道--> 树莓派(frpc) --127.0.0.1:8000--> 网页服务
```

云主机只跑 frps **转发一个端口**，不存项目代码、不存任何画面帧。画面数据穿过隧道直达手机。

## 前置条件

1. 一台有**公网 IP** 的云主机（腾讯云/阿里云轻量服务器即可，最便宜的够用）。
2. 云主机安全组放行 **7000**（frp 控制端口）和 **18000**（画面端口）。
3. 树莓派和云主机都能上网。

## 部署步骤

### 1. 云主机装 frps

```bash
# 下载 frp（把版本号换成最新），解压得到 frps 和 frps.toml
wget https://github.com/fatedier/frp/releases/download/v0.61.0/frp_0.61.0_linux_amd64.tar.gz
tar xzf frp_0.61.0_linux_amd64.tar.gz
cd frp_0.61.0_linux_amd64

# 编辑 frps.toml：把 auth.token 改成你自己的强密码
# 后台启动
nohup ./frps -c frps.toml > frps.log 2>&1 &
```

### 2. 树莓派装 frpc

```bash
# aarch64 版本
wget https://github.com/fatedier/frp/releases/download/v0.61.0/frp_0.61.0_linux_arm64.tar.gz
tar xzf frp_0.61.0_linux_arm64.tar.gz
cd frp_0.61.0_linux_arm64

# 编辑 frpc.toml：
#   serverAddr = 云主机公网IP
#   auth.token = 与 frps.toml 一致
nohup ./frpc -c frpc.toml > frpc.log 2>&1 &

# 看日志确认连接成功
tail -f frpc.log    # 出现 "login to server success" 即成功
```

### 3. 配置访问令牌（重要）

公网暴露后必须有 token，否则任何人都能看。在树莓派的 `detect.yaml` 里加：

```yaml
vision_detect:
  ros__parameters:
    # ... 其他参数 ...
    token: "你的访问令牌"    # 例如 MyHomeCam2026
```

重启推理节点生效。然后：
- 浏览器打开 `http://云主机IP:18000/?token=你的访问令牌`
- 首次通过会种 7 天 Cookie，之后直接开 `http://云主机IP:18000` 即可

### 4. 手机 APP

在 APP 里填：
- 地址：`http://云主机IP:18000`
- 令牌：`你的访问令牌`

APP 会自动拼接 token，无需手动记。

## 安全建议

1. **token 必须设**，且不要用默认值 `CHANGE_ME_frp_token`。
2. frp 的 `auth.token` 和网页的 `token` 是两回事，都要改。
3. 不想公网访问时，停掉 frpc 即可，局域网不受影响。
4. 公网带宽建议降码率：`detect.yaml` 里 quality 降到 70，或摄像头降到 640×480@15fps。

## 常见问题

- **APP 连不上但浏览器能开**：地址要带 `http://` 和端口，先点 APP 的"测试连接"。
- **frpc 日志报 auth failed**：服务端和客户端的 `auth.token` 不一致。
- **能看到页面但一直"等待第一帧"**：网页 token 通过了但 WebSocket 没带 token——确认 APP/浏览器用的是带 token 的地址（Cookie 已种则自动带）。
- **公网 SSH 不上树莓派**：正常，frp 只转发了 18000 端口。要 SSH 需另加一条 proxies 映射 22 端口。
