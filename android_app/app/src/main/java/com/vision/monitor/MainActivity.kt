package com.vision.monitor

import android.graphics.BitmapFactory
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import okhttp3.Call
import okhttp3.Callback
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.io.IOException
import java.net.URLEncoder
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.TimeUnit

/**
 * 视觉监控 APP
 * 输入服务器地址（局域网 IP 或 frp 公网地址）+ 访问令牌，连接 WebSocket，
 * 接收画面和检测框并实时显示。支持服务端"纯预览"降级状态提示。
 *
 * 数据流：服务器 --WebSocket--> APP（客户端主动连接，手机不能当服务端监听端口）
 * 帧格式：[4字节uint32小端=JSON头长度N][N字节UTF-8 JSON][JPEG字节]
 * 与服务端 detect_node.py 的 Hub.pack() 完全对齐。
 */
class MainActivity : AppCompatActivity() {

    private lateinit var edtAddress: EditText
    private lateinit var edtToken: EditText
    private lateinit var btnConnect: Button
    private lateinit var btnTest: Button
    private lateinit var frameView: FrameView
    private lateinit var txtStatus: TextView
    private lateinit var txtStats: TextView

    private var webSocket: WebSocket? = null
    private val client = OkHttpClient.Builder()
        .pingInterval(20, TimeUnit.SECONDS)   // 心跳保活，公网穿透必需
        .connectTimeout(10, TimeUnit.SECONDS)
        .build()
    private val mainHandler = Handler(Looper.getMainLooper())

    private var frameCount = 0
    private var lastFpsTime = System.currentTimeMillis()
    private var smoothFps = 0.0
    private var detectEnabled = false
    private var badFrames = 0L

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        edtAddress = findViewById(R.id.edtAddress)
        edtToken = findViewById(R.id.edtToken)
        btnConnect = findViewById(R.id.btnConnect)
        btnTest = findViewById(R.id.btnTest)
        frameView = findViewById(R.id.frameView)
        txtStatus = findViewById(R.id.txtStatus)
        txtStats = findViewById(R.id.txtStats)

        btnConnect.setOnClickListener {
            if (webSocket != null) disconnect() else connect()
        }
        btnTest.setOnClickListener { testConnection() }
    }

    private fun token(): String = edtToken.text.toString().trim()

    /** 把用户输入规范成 ws://地址/ws，并拼上 token */
    private fun wsUrl(): String {
        var s = edtAddress.text.toString().trim()
        if (s.startsWith("http://")) s = s.removePrefix("http://")
        if (s.startsWith("https://")) s = s.removePrefix("https://")
        if (s.startsWith("ws://")) s = s.removePrefix("ws://")
        s = s.trimEnd('/')
        var url = if (s.endsWith("/ws")) "ws://$s" else "ws://$s/ws"
        if (token().isNotEmpty()) {
            url += "?token=" + URLEncoder.encode(token(), "UTF-8")
        }
        return url
    }

    /** http://地址/health?token=... 用于测试连接 */
    private fun healthUrl(): String {
        var s = edtAddress.text.toString().trim()
        if (s.startsWith("ws://")) s = s.removePrefix("ws://")
        if (s.startsWith("http://")) s = s.removePrefix("http://")
        if (s.startsWith("https://")) s = s.removePrefix("https://")
        s = s.trimEnd('/').removeSuffix("/ws")
        var url = "http://$s/health"
        if (token().isNotEmpty()) {
            url += "?token=" + URLEncoder.encode(token(), "UTF-8")
        }
        return url
    }

    /** 测试连接：请求 /health，显示服务端状态和是否启用推理 */
    private fun testConnection() {
        val url = healthUrl()
        updateStatus("测试中：$url")
        btnTest.isEnabled = false
        client.newCall(Request.Builder().url(url).build())
            .enqueue(object : Callback {
                override fun onFailure(call: Call, e: IOException) {
                    mainHandler.post {
                        updateStatus("测试失败：${e.message}")
                        btnTest.isEnabled = true
                    }
                }

                override fun onResponse(call: Call, response: Response) {
                    val body = response.body?.string().orEmpty()
                    mainHandler.post {
                        btnTest.isEnabled = true
                        if (response.isSuccessful) {
                            try {
                                val j = JSONObject(body)
                                val detect = j.optBoolean("detect", false)
                                val fps = j.optDouble("fps", 0.0)
                                updateStatus("测试成功 ✓ | ${if (detect) "推理启用" else "纯预览模式"} | ${fps}fps")
                            } catch (e: Exception) {
                                updateStatus("测试成功 ✓ | $body")
                            }
                        } else {
                            updateStatus("测试失败：HTTP ${response.code} $body")
                        }
                    }
                }
            })
    }

    private fun connect() {
        if (edtAddress.text.toString().trim().isEmpty()) {
            Toast.makeText(this, "请输入服务器地址", Toast.LENGTH_SHORT).show()
            return
        }
        val url = wsUrl()
        updateStatus("正在连接 $url ...")
        val request = Request.Builder().url(url).build()
        webSocket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(ws: WebSocket, response: Response) {
                mainHandler.post {
                    updateStatus("已连接 ✓")
                    btnConnect.text = "断开"
                    edtAddress.isEnabled = false
                    edtToken.isEnabled = false
                }
            }

            override fun onMessage(ws: WebSocket, bytes: okio.ByteString) {
                parseFrame(bytes.toByteArray())
            }

            override fun onFailure(ws: WebSocket, t: Throwable, response: Response?) {
                val code = response?.code ?: 0
                val hint = if (code == 403 || t.message?.contains("4403") == true)
                    "令牌错误，请检查" else (t.message ?: "未知错误")
                mainHandler.post {
                    updateStatus("连接失败：$hint")
                    resetUi()
                }
            }

            override fun onClosed(ws: WebSocket, code: Int, reason: String) {
                mainHandler.post {
                    updateStatus(if (code == 4403) "令牌错误" else "已断开")
                    resetUi()
                }
            }
        })
    }

    /**
     * 解析二进制帧：[4B头长LE][JSON头][JPEG]
     * 读 detect 字段，服务端纯预览时提示用户。
     */
    private fun parseFrame(data: ByteArray) {
        if (data.size < 4) return
        val headerLen = ByteBuffer.wrap(data, 0, 4).order(ByteOrder.LITTLE_ENDIAN).int
        if (headerLen <= 0 || 4 + headerLen >= data.size) return

        try {
            val header = JSONObject(String(data, 4, headerLen, Charsets.UTF_8))
            val jpegBytes = data.copyOfRange(4 + headerLen, data.size)
            val bitmap = BitmapFactory.decodeByteArray(jpegBytes, 0, jpegBytes.size) ?: return

            detectEnabled = header.optBoolean("detect", detectEnabled)
            badFrames = header.optLong("bad", badFrames)

            val dets = mutableListOf<Box>()
            val arr = header.optJSONArray("dets")
            if (arr != null) {
                for (i in 0 until arr.length()) {
                    val d = arr.getJSONObject(i)
                    dets.add(Box(
                        x1 = d.getDouble("x1").toFloat(),
                        y1 = d.getDouble("y1").toFloat(),
                        x2 = d.getDouble("x2").toFloat(),
                        y2 = d.getDouble("y2").toFloat(),
                        name = d.optString("name", ""),
                        conf = d.optDouble("conf", 0.0).toFloat()
                    ))
                }
            }

            val fps = header.optDouble("fps", 0.0)
            val inferMs = header.optDouble("infer_ms", 0.0)
            val latMs = header.optDouble("lat_ms", 0.0)

            frameCount++
            val now = System.currentTimeMillis()
            if (now - lastFpsTime >= 1000) {
                smoothFps = frameCount * 1000.0 / (now - lastFpsTime)
                frameCount = 0
                lastFpsTime = now
            }

            mainHandler.post {
                frameView.update(bitmap, dets)
                val mode = if (detectEnabled) "推理" else "纯预览"
                txtStats.text = String.format(
                    "%s | 接收 %.1f fps | 推理 %.0f ms | 延迟 %.0f ms | 目标 %d | 坏帧 %d",
                    mode, if (smoothFps > 0) smoothFps else fps,
                    inferMs, latMs, dets.size, badFrames
                )
            }
        } catch (e: Exception) {
            // 单帧解析失败忽略，不影响后续帧
        }
    }

    private fun disconnect() {
        webSocket?.close(1000, "用户断开")
        webSocket = null
        resetUi()
        updateStatus("已断开")
    }

    private fun resetUi() {
        btnConnect.text = "连接"
        edtAddress.isEnabled = true
        edtToken.isEnabled = true
        btnTest.isEnabled = true
        webSocket = null
    }

    private fun updateStatus(s: String) {
        txtStatus.text = s
    }

    override fun onDestroy() {
        super.onDestroy()
        webSocket?.close(1000, null)
        client.dispatcher.executorService.shutdown()
    }
}

/** 检测框数据类 */
data class Box(
    val x1: Float, val y1: Float, val x2: Float, val y2: Float,
    val name: String, val conf: Float
)
