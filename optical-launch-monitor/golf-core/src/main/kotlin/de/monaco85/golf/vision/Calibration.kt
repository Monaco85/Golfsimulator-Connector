package de.monaco85.golf.vision

import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin

/**
 * Abbildung Bildpixel -> Weltkoordinaten in Millimetern auf der Abschlagmatte.
 * Weltsystem: x = Richtung Ziel, z = rechts vom Ziel (von hinten auf das Ziel gesehen).
 *
 * Intern eine Homographie (3x3), damit auch eine leicht schräg stehende Kamera funktioniert.
 * Gültig für Punkte in der Mattenebene; Marker liegen etwas höher, bei Draufsicht ist der Fehler klein.
 */
class Calibration private constructor(private val h: DoubleArray) {

    fun toWorld(px: Double, py: Double): Vec2 {
        val w = h[6] * px + h[7] * py + h[8]
        return Vec2((h[0] * px + h[1] * py + h[2]) / w, (h[3] * px + h[4] * py + h[5]) / w)
    }

    fun toWorld(p: Vec2) = toWorld(p.x, p.y)

    /** Mittlerer Maßstab um einen Bildpunkt in mm pro Pixel. */
    fun mmPerPixel(at: Vec2): Double {
        val a = toWorld(at)
        val dx = (toWorld(at + Vec2(1.0, 0.0)) - a).length
        val dy = (toWorld(at + Vec2(0.0, 1.0)) - a).length
        return (dx + dy) / 2.0
    }

    companion object {
        /**
         * Senkrechte Draufsicht (Overhead).
         * @param mmPerPixel Maßstab, z. B. aus einem Objekt bekannter Länge im Bild
         * @param targetAngleRad Richtung zum Ziel im Bild als Winkel von der Bild-x-Achse, y zeigt nach unten
         *   (Ziel nach oben im Bild = -PI/2, Ziel nach rechts = 0)
         */
        fun overhead(mmPerPixel: Double, targetAngleRad: Double): Calibration {
            val ux = cos(targetAngleRad)
            val uy = sin(targetAngleRad)
            // "rechts vom Ziel" = Zielrichtung um 90° im Uhrzeigersinn (Bild-y nach unten)
            val rx = -uy
            val ry = ux
            val s = mmPerPixel
            return Calibration(doubleArrayOf(s * ux, s * uy, 0.0, s * rx, s * ry, 0.0, 0.0, 0.0, 1.0))
        }

        /**
         * Vier Punktpaare (Bildpixel -> Weltkoordinaten in mm im Zielsystem, z. B. Mattenecken).
         */
        fun fromQuad(image: List<Vec2>, world: List<Vec2>): Calibration {
            require(image.size == 4 && world.size == 4) { "Es werden genau 4 Punktpaare benötigt" }
            // 8 Unbekannte h0..h7 (h8 = 1):  X = (h0 x + h1 y + h2)/(h6 x + h7 y + 1), Z analog
            val a = Array(8) { DoubleArray(9) }
            for (i in 0 until 4) {
                val (x, y) = image[i]
                val (xw, zw) = world[i]
                a[2 * i] = doubleArrayOf(x, y, 1.0, 0.0, 0.0, 0.0, -x * xw, -y * xw, xw)
                a[2 * i + 1] = doubleArrayOf(0.0, 0.0, 0.0, x, y, 1.0, -x * zw, -y * zw, zw)
            }
            val sol = solve(a)
            return Calibration(doubleArrayOf(sol[0], sol[1], sol[2], sol[3], sol[4], sol[5], sol[6], sol[7], 1.0))
        }

        private fun solve(m: Array<DoubleArray>): DoubleArray {
            val n = m.size
            for (col in 0 until n) {
                var pivot = col
                for (r in col + 1 until n) if (abs(m[r][col]) > abs(m[pivot][col])) pivot = r
                require(abs(m[pivot][col]) > 1e-12) { "Kalibrierpunkte sind entartet (z. B. drei auf einer Linie)" }
                val tmp = m[col]; m[col] = m[pivot]; m[pivot] = tmp
                for (r in 0 until n) {
                    if (r == col) continue
                    val f = m[r][col] / m[col][col]
                    for (c in col until n + 1) m[r][c] -= f * m[col][c]
                }
            }
            return DoubleArray(n) { m[it][n] / m[it][it] }
        }
    }
}
