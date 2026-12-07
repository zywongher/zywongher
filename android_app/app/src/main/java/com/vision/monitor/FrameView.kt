package com.vision.monitor

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.util.AttributeSet
import android.view.View

/**
 * 画面 + 检测框一体化渲染 View。
 * 把图像和框放在同一个 onDraw 里，用同一套缩放变换，彻底避免
 * ImageView 与叠加 View 尺寸不一致导致框错位的问题。
 */
class FrameView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null
) : View(context, attrs) {

    private var bitmap: Bitmap? = null
    private var boxes = listOf<Box>()

    private val boxPaint = Paint().apply {
        color = Color.parseColor("#00E676")
        style = Paint.Style.STROKE
        strokeWidth = 4f
        isAntiAlias = true
    }
    private val labelBg = Paint().apply {
        color = Color.parseColor("#00E676")
        style = Paint.Style.FILL
    }
    private val labelText = Paint().apply {
        color = Color.BLACK
        textSize = 28f
        style = Paint.Style.FILL
        isAntiAlias = true
    }

    fun update(bitmap: Bitmap, boxes: List<Box>) {
        this.bitmap = bitmap
        this.boxes = boxes
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val bmp = bitmap ?: return

        // 保持宽高比居中缩放，计算实际绘制区域
        val scale = min(width.toFloat() / bmp.width, height.toFloat() / bmp.height)
        val dw = bmp.width * scale
        val dh = bmp.height * scale
        val left = (width - dw) / 2f
        val top = (height - dh) / 2f
        val dst = RectF(left, top, left + dw, top + dh)

        // 1) 画图像（与框用同一个 dst 矩形）
        canvas.drawBitmap(bmp, null, dst, null)

        // 2) 画框：服务端坐标是原图像素，乘 scale 再加偏移
        for (b in boxes) {
            val l = left + b.x1 * scale
            val t = top + b.y1 * scale
            val r = left + b.x2 * scale
            val bo = top + b.y2 * scale
            canvas.drawRect(l, t, r, bo, boxPaint)

            val label = String.format("%s %.2f", b.name, b.conf)
            val tw = labelText.measureText(label)
            val labelTop = (t - 36f).coerceAtLeast(top)
            canvas.drawRect(l, labelTop, l + tw + 12f, labelTop + 34f, labelBg)
            canvas.drawText(label, l + 6f, labelTop + 25f, labelText)
        }
    }
}
