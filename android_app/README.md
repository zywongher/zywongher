# 视觉监控安卓 APP

输入服务器地址和端口，即可远程实时查看树莓派摄像头画面和 YOLO 检测框。

## 工作原理（架构澄清）

手机**不能**作为"监听端口"的服务端（手机在 NAT 后无公网 IP，外部无法主动连接）。
正确模型是：APP 作为**客户端**，主动连接树莓派服务器的 WebSocket 端口：

```
树莓派(<PI_IP>:8000) --WebSocket推送--> 安卓APP(客户端)
```

服务端无需任何改动——它本来就在 8000 端口推送画面，APP 只是又一个客户端。

## 通信协议（与服务端完全对齐）

连接地址：`ws://服务器IP:8000/ws`

服务端每帧发来的二进制格式：
```
[4字节 uint32 小端 = JSON头长度N][N字节 UTF-8 JSON头][JPEG图像字节]
```
JSON 头包含：`w/h`（图像尺寸）、`dets`（检测框数组：x1,y1,x2,y2,name,conf）、
`fps/infer_ms/lat_ms`（性能指标）。APP 解析后：ImageView 显示 JPEG，自定义 View 叠加检测框。

## 编译步骤

### 方法一：Android Studio（推荐）

1. 安装 Android Studio（2024.2 或更新）。
2. 打开 Android Studio → File → Open → 选择本目录 `android_app`。
3. 首次打开会提示"Gradle wrapper 文件不完整，是否重新生成？"→ 点 **Yes**，
   Android Studio 会自动补齐 `gradle-wrapper.jar` 和 `gradlew` 脚本（本仓库只提供了
   `gradle-wrapper.properties`，jar 由 IDE 自动生成，无需手动下载）。
4. 首次打开会提示下载 Gradle 和 SDK，等待完成（需联网）。
4. 手机开启「开发者选项 → USB 调试」，用 USB 连到电脑。
5. 点工具栏 ▶ 运行按钮，选择你的手机，APP 自动安装。

### 方法二：命令行（已配好 Android SDK 的环境）

```bash
cd android_app
./gradlew assembleDebug
# 产物：app/build/outputs/apk/debug/app-debug.apk
adb install app/build/outputs/apk/debug/app-debug.apk
```

### 关键点

- `usesCleartextTraffic="true"`：允许局域网明文 WS（http 而非 https）。
- 最低 Android 7.0（API 24），兼容绝大多数手机。
- 依赖 OkHttp 4.12（WebSocket 客户端），Gradle 会自动下载。

## 使用方法

### 局域网

1. 手机和树莓派连**同一个 WiFi**（或手机开热点让树莓派连）。
2. 地址栏填 `<PI_IP>:8000`（按实际 IP 改），令牌留空。
   - 支持 `<PI_IP>:8000`、`http://<PI_IP>:8000`、`ws://<PI_IP>:8000/ws`
3. 先点「测试」验证服务端可达，再点「连接」。

### 公网（frp 穿透）

1. 按 `../frp/README.md` 配好 frp，手机用 4G/5G。
2. 地址栏填 `http://云主机IP:18000`，令牌栏填服务端 `detect.yaml` 里的 token。
3. 点「测试」→ 显示"测试成功 ✓ | 推理启用/纯预览模式 | fps"，再点「连接」。

### 状态说明

- 底部显示：模式（推理/纯预览）、接收帧率、推理耗时、延迟、目标数、坏帧数。
- **纯预览模式**：服务端模型加载失败时自动降级，画面照常显示但无检测框——这不是 APP 故障。
- 令牌错误会提示"令牌错误，请检查"，重新填令牌即可。

## 常见问题

- **连不上**：① 确认手机和树莓派同网段；② 确认树莓派服务在跑（`curl http://树莓派IP:8000/health`）；③ 关掉手机 VPN。
- **画面卡**：局域网带宽足够（8Mbps），卡顿通常是推理慢（3fps 通用模型），换轻量模型或降 imgsz。
- **编译失败**：检查 Android SDK 版本（需 API 35），Gradle JDK 需 17。

## 文件结构

```
android_app/
├── settings.gradle.kts          # 项目配置
├── build.gradle.kts             # 顶层 Gradle
├── gradle/wrapper/              # Gradle 包装器
├── app/
│   ├── build.gradle.kts         # APP 依赖（OkHttp 等）
│   └── src/main/
│       ├── AndroidManifest.xml  # 网络权限、明文流量
│       ├── java/.../MainActivity.kt   # 核心：连接、解析、渲染
│       └── res/
│           ├── layout/activity_main.xml  # UI 布局
│           └── values/           # 主题、字符串
└── README.md
```
