package de.monaco85.golf.vision

import kotlin.math.abs
import kotlin.math.hypot

/**
 * Der gesperrte (ruhende) Ball: Position und Aussehen vor dem Schlag.
 * Wird später benutzt, um zu erkennen, ob der Ball noch da ist.
 */
class LockedBall(
    val centerPx: Vec2,
    val radiusPx: Double,
    private val usesRedness: Boolean,
    private val contrast: Double, // Mittelwert innen - Mittelwert Ring beim Sperren (mit Vorzeichen)
) {
    fun isPresent(frame: Frame, width: Int): Boolean {
        val plane = (if (usesRedness) frame.redness else null) ?: frame.luma
        val diff = meanInside(plane, width, frame.height, centerPx, radiusPx * 0.7) -
            meanRing(plane, width, frame.height, centerPx, radiusPx * 1.4, radiusPx * 2.0)
        return diff * Math.signum(contrast) > 0.5 * abs(contrast)
    }

    companion object {
        const val MIN_CONTRAST = 20.0

        fun lock(frame: Frame, width: Int, centerPx: Vec2, radiusPx: Double, preferRedness: Boolean): LockedBall? {
            val useRed = preferRedness && frame.redness != null
            val plane = (if (useRed) frame.redness else null) ?: frame.luma
            val contrast = meanInside(plane, width, frame.height, centerPx, radiusPx * 0.7) -
                meanRing(plane, width, frame.height, centerPx, radiusPx * 1.4, radiusPx * 2.0)
            if (abs(contrast) < MIN_CONTRAST) return null
            return LockedBall(centerPx, radiusPx, useRed, contrast)
        }

        private fun meanInside(plane: ByteArray, w: Int, h: Int, c: Vec2, r: Double): Double =
            meanWhere(plane, w, h, c, r + 1) { d -> d <= r }

        private fun meanRing(plane: ByteArray, w: Int, h: Int, c: Vec2, r0: Double, r1: Double): Double =
            meanWhere(plane, w, h, c, r1 + 1) { d -> d in r0..r1 }

        private inline fun meanWhere(plane: ByteArray, w: Int, h: Int, c: Vec2, reach: Double, inside: (Double) -> Boolean): Double {
            val x0 = (c.x - reach).toInt().coerceAtLeast(0)
            val x1 = (c.x + reach).toInt().coerceAtMost(w - 1)
            val y0 = (c.y - reach).toInt().coerceAtLeast(0)
            val y1 = (c.y + reach).toInt().coerceAtMost(h - 1)
            var sum = 0L; var n = 0
            for (y in y0..y1) for (x in x0..x1) {
                if (inside(hypot(x - c.x, y - c.y))) { sum += plane[y * w + x].toInt() and 0xFF; n++ }
            }
            return if (n == 0) 0.0 else sum.toDouble() / n
        }
    }
}

data class BallConfig(
    val radiusMm: Double = 21.0, // Schaumstoff-Übungsball ~42 mm
    val redThresholdMinContrast: Int = 40,
    /** Frames, über die der Ball ruhig liegen muss, bevor er gesperrt wird. */
    val stableFrames: Int = 8,
    val stableTolerancePx: Double = 1.5,
)

/**
 * Sucht den Ball vor dem Schlag: automatisch über die rot/orange-Ebene des Bildes
 * oder per manueller Position (z. B. Antippen im Vorschaubild).
 */
class BallLocator(
    private val width: Int,
    private val height: Int,
    private val calibration: Calibration,
    private val config: BallConfig = BallConfig(),
) {
    private val detector = BlobDetector(width, height)
    private var manual: Vec2? = null
    private var candidate: Vec2? = null
    private var stableCount = 0

    fun setManualPosition(px: Vec2?) {
        manual = px
        reset()
    }

    fun reset() { candidate = null; stableCount = 0 }

    fun radiusPxAt(p: Vec2) = config.radiusMm / calibration.mmPerPixel(p)

    /** Gibt den gesperrten Ball zurück, sobald er [BallConfig.stableFrames] Frames ruhig lag. */
    fun update(frame: Frame): LockedBall? {
        val pos = manual ?: findByRedness(frame)
        if (pos == null) { reset(); return null }
        val c = candidate
        if (c != null && hypot(pos.x - c.x, pos.y - c.y) <= config.stableTolerancePx) stableCount++ else stableCount = 1
        candidate = pos
        if (stableCount < config.stableFrames) return null
        return LockedBall.lock(frame, width, pos, radiusPxAt(pos), preferRedness = manual == null)
    }

    private fun findByRedness(frame: Frame): Vec2? {
        val red = frame.redness ?: return null
        val roi = Roi.full(width, height)
        val thr = BlobDetector.adaptiveThreshold(red, width, roi, bright = true, minContrast = config.redThresholdMinContrast)
            ?: return null
        val expectedR = config.radiusMm / calibration.mmPerPixel(Vec2(width / 2.0, height / 2.0))
        val expectedArea = Math.PI * expectedR * expectedR
        return detector.find(red, roi, thr, true, (expectedArea * 0.4).toInt().coerceAtLeast(4), (expectedArea * 2.0).toInt())
            .filter { it.fill > 0.55 && it.aspect < 1.5 }
            .minByOrNull { abs(it.area - expectedArea) }
            ?.center
    }
}
