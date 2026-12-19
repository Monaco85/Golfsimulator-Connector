package de.monaco85.golf

import de.monaco85.golf.vision.Calibration
import de.monaco85.golf.vision.Frame
import de.monaco85.golf.vision.MarkerObservation
import de.monaco85.golf.vision.Vec2
import java.util.Random
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/**
 * Rendert Frames einer Draufsicht-Kamera: Matte, roter Ball, zwei helle Marker auf dem Schlägerkopf.
 * Die Wahrheit (Geschwindigkeit, Pfad, Face, Treffpunkt) wird vorgegeben, die Marker daraus rückwärts erzeugt.
 */
class SyntheticScene(
    val width: Int = 640,
    val height: Int = 400,
    val mmPerPx: Double = 1.0,
    targetAngleRad: Double = 0.0, // Ziel zeigt im Bild nach rechts
    val toeSign: Int = 1,
    val markerSpacingMm: Double = 40.0,
    val markerToFaceMm: Double = 20.0,
    val ballRadiusMm: Double = 21.0,
    val markerRadiusPx: Double = 4.0,
    val noiseSigma: Double = 0.0,
    seed: Long = 1,
) {
    val calibration: Calibration = Calibration.overhead(mmPerPx, targetAngleRad)
    private val ux = cos(targetAngleRad)
    private val uy = sin(targetAngleRad)
    private val rx = -uy
    private val ry = ux
    private val random = Random(seed)

    fun worldToPixel(w: Vec2) = Vec2((w.x * ux + w.y * rx) / mmPerPx, (w.x * uy + w.y * ry) / mmPerPx)

    /** Schlag, der exakt zum Zeitpunkt [impactTimeS] die Schlagfläche an die Ballvorderseite bringt. */
    class Swing(
        val speedMps: Double,
        val pathDeg: Double,
        val faceDeg: Double,
        val offsetMm: Double,
        val impactTimeS: Double,
    )

    private fun markerWorldPositions(swing: Swing, ballWorld: Vec2, tS: Double): Pair<Vec2, Vec2> {
        val phi = Math.toRadians(swing.faceDeg)
        val n = MarkerObservation.faceNormal(phi)
        val toeDir = MarkerObservation.toeDirection(phi, toeSign)
        val faceCenterAtImpact = ballWorld - n * ballRadiusMm - toeDir * swing.offsetMm
        val centerAtImpact = faceCenterAtImpact - n * markerToFaceMm
        val path = Math.toRadians(swing.pathDeg)
        val vel = Vec2(cos(path), sin(path)) * (swing.speedMps * 1000.0)
        val center = centerAtImpact + vel * (tS - swing.impactTimeS)
        return (center - toeDir * (markerSpacingMm / 2)) to (center + toeDir * (markerSpacingMm / 2)) // heel, toe
    }

    fun render(tS: Double, ballPx: Vec2?, swing: Swing?, ballWorld: Vec2): Frame {
        val luma = ByteArray(width * height) { 60 }
        val red = ByteArray(width * height) { 20 }
        if (ballPx != null) {
            disc(luma, ballPx, ballRadiusMm / mmPerPx, 60, 150)
            disc(red, ballPx, ballRadiusMm / mmPerPx, 20, 230)
        }
        if (swing != null) {
            val (heel, toe) = markerWorldPositions(swing, ballWorld, tS)
            for (m in listOf(heel, toe)) {
                val p = worldToPixel(m)
                if (p.x in 8.0..(width - 8.0) && p.y in 8.0..(height - 8.0)) disc(luma, p, markerRadiusPx, 60, 250)
            }
        }
        if (noiseSigma > 0) for (i in luma.indices) {
            luma[i] = (((luma[i].toInt() and 0xFF) + random.nextGaussian() * noiseSigma).toInt().coerceIn(0, 255)).toByte()
        }
        return Frame(width, height, luma, (tS * 1e9).toLong(), red)
    }

    /** Antialiased Scheibe (4x4-Übertastung), schreibt den Mittelwert aus Hintergrund und Vordergrund. */
    private fun disc(plane: ByteArray, c: Vec2, r: Double, bg: Int, fg: Int) {
        val x0 = max(0, (c.x - r - 1).toInt()); val x1 = min(width - 1, (c.x + r + 1).toInt())
        val y0 = max(0, (c.y - r - 1).toInt()); val y1 = min(height - 1, (c.y + r + 1).toInt())
        val ss = 4
        for (y in y0..y1) for (x in x0..x1) {
            var hit = 0
            for (sy in 0 until ss) for (sx in 0 until ss) {
                val px = x - 0.5 + (sx + 0.5) / ss
                val py = y - 0.5 + (sy + 0.5) / ss
                val dx = px - c.x; val dy = py - c.y
                if (dx * dx + dy * dy <= r * r) hit++
            }
            if (hit > 0) {
                val v = bg + (fg - bg) * hit.toDouble() / (ss * ss)
                plane[y * width + x] = v.toInt().coerceIn(0, 255).toByte()
            }
        }
    }
}
