package de.monaco85.golf.vision

import kotlin.math.sqrt

data class Vec2(val x: Double, val y: Double) {
    operator fun plus(o: Vec2) = Vec2(x + o.x, y + o.y)
    operator fun minus(o: Vec2) = Vec2(x - o.x, y - o.y)
    operator fun times(k: Double) = Vec2(x * k, y * k)
    infix fun dot(o: Vec2) = x * o.x + y * o.y
    val length: Double get() = sqrt(x * x + y * y)
}

/**
 * Ein Kamerabild. [luma] ist die Y-Ebene (0..255, zeilenweise, ohne Zeilenversatz).
 * [redness] ist optional eine gleich große Ebene, in der rote/orange Objekte hell sind
 * (z. B. aus der V-Ebene von YUV abgeleitet); damit findet der Tracker den Ball selbst.
 */
class Frame(
    val width: Int,
    val height: Int,
    val luma: ByteArray,
    val timestampNs: Long,
    val redness: ByteArray? = null,
) {
    init {
        require(luma.size == width * height) { "luma passt nicht zu ${width}x$height" }
        require(redness == null || redness.size == width * height) { "redness passt nicht zu ${width}x$height" }
    }

    fun lumaAt(x: Int, y: Int): Int = luma[y * width + x].toInt() and 0xFF
}

data class Roi(val x0: Int, val y0: Int, val x1: Int, val y1: Int) { // x1/y1 exklusiv
    fun clampedTo(w: Int, h: Int) = Roi(x0.coerceIn(0, w), y0.coerceIn(0, h), x1.coerceIn(0, w), y1.coerceIn(0, h))
    companion object {
        fun full(w: Int, h: Int) = Roi(0, 0, w, h)
    }
}
