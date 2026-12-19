package de.monaco85.golf.vision

import kotlin.math.abs

data class Blob(
    val center: Vec2, // Subpixel-Schwerpunkt in Bildkoordinaten
    val area: Int,
    val width: Int,
    val height: Int,
) {
    /** Anteil der Bounding-Box, der gefüllt ist (Kreis ≈ 0,785). */
    val fill: Double get() = area.toDouble() / (width * height)
    val aspect: Double get() = if (width > height) width.toDouble() / height else height.toDouble() / width
}

/** Findet zusammenhängende helle oder dunkle Flecken per Schwellwert (8er-Nachbarschaft). */
class BlobDetector(private val width: Int, private val height: Int) {
    private val visited = BooleanArray(width * height)
    private var stack = IntArray(4096)

    /**
     * @param bright true: Pixel >= [threshold] zählen, false: Pixel <= [threshold]
     */
    fun find(
        plane: ByteArray,
        roi: Roi,
        threshold: Int,
        bright: Boolean,
        minArea: Int,
        maxArea: Int,
    ): List<Blob> {
        val r = roi.clampedTo(width, height)
        val blobs = ArrayList<Blob>()
        for (y in r.y0 until r.y1) {
            for (x in r.x0 until r.x1) {
                val idx = y * width + x
                if (visited[idx] || !passes(plane[idx], threshold, bright)) continue
                val blob = flood(plane, r, x, y, threshold, bright)
                if (blob.area in minArea..maxArea) blobs += blob
            }
        }
        // Besuchte Pixel zurücksetzen (nur das ROI)
        for (y in r.y0 until r.y1) java.util.Arrays.fill(visited, y * width + r.x0, y * width + r.x1, false)
        return blobs
    }

    private fun passes(v: Byte, threshold: Int, bright: Boolean): Boolean {
        val p = v.toInt() and 0xFF
        return if (bright) p >= threshold else p <= threshold
    }

    private fun flood(plane: ByteArray, r: Roi, sx: Int, sy: Int, threshold: Int, bright: Boolean): Blob {
        var sp = 0
        stack[sp++] = sy * width + sx
        visited[sy * width + sx] = true
        var area = 0
        var sumW = 0.0; var sumX = 0.0; var sumY = 0.0
        var minX = sx; var maxX = sx; var minY = sy; var maxY = sy
        while (sp > 0) {
            val idx = stack[--sp]
            val x = idx % width
            val y = idx / width
            val p = plane[idx].toInt() and 0xFF
            val w = abs(p - threshold) + 1.0 // Gewicht: Abstand zur Schwelle
            area++
            sumW += w; sumX += w * x; sumY += w * y
            if (x < minX) minX = x; if (x > maxX) maxX = x
            if (y < minY) minY = y; if (y > maxY) maxY = y
            for (dy in -1..1) {
                val ny = y + dy
                if (ny < r.y0 || ny >= r.y1) continue
                for (dx in -1..1) {
                    val nx = x + dx
                    if (nx < r.x0 || nx >= r.x1) continue
                    val ni = ny * width + nx
                    if (visited[ni] || !passes(plane[ni], threshold, bright)) continue
                    visited[ni] = true
                    if (sp == stack.size) stack = stack.copyOf(stack.size * 2)
                    stack[sp++] = ni
                }
            }
        }
        // Bildkoordinaten: Pixelmitte = ganzzahlige Koordinate
        return Blob(Vec2(sumX / sumW, sumY / sumW), area, maxX - minX + 1, maxY - minY + 1)
    }

    companion object {
        /**
         * Schwelle zwischen Hintergrund (Median) und hellstem/dunkelstem Punkt (99,98 %-Perzentil, damit
         * auch kleine Marker von nur ~0,04 % der Bildfläche den Extremwert bestimmen).
         * Null, wenn das Bild zu kontrastarm ist (keine Marker im Bild).
         */
        fun adaptiveThreshold(plane: ByteArray, width: Int, roi: Roi, bright: Boolean, minContrast: Int): Int? {
            val hist = IntArray(256)
            var count = 0
            var y = roi.y0
            while (y < roi.y1) {
                var x = roi.x0
                while (x < roi.x1) {
                    hist[plane[y * width + x].toInt() and 0xFF]++
                    count++
                    x += 2
                }
                y += 2
            }
            if (count == 0) return null
            val median = percentile(hist, count, 0.5)
            val extreme = if (bright) percentile(hist, count, 0.9998) else percentile(hist, count, 0.0002)
            if (abs(extreme - median) < minContrast) return null
            return (median + extreme) / 2
        }

        private fun percentile(hist: IntArray, count: Int, q: Double): Int {
            val target = (count * q).toInt()
            var acc = 0
            for (v in 0..255) {
                acc += hist[v]
                if (acc > target) return v
            }
            return 255
        }
    }
}
