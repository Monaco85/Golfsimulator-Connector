package de.monaco85.golf.vision

import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

data class MarkerConfig(
    /** Abstand der beiden Marker auf dem Schlägerkopf in mm. */
    val spacingMm: Double = 40.0,
    /** Zulässige relative Abweichung des gemessenen Abstands. */
    val spacingTolerance: Double = 0.25,
    val minAreaPx: Int = 6,
    val maxAreaPx: Int = 600,
    /** true: helle Marker auf dunklem Kopf, false: dunkle Marker auf hellem Kopf. */
    val bright: Boolean = true,
    /** Mindestkontrast zwischen Marker und Hintergrund (0..255). */
    val minContrast: Int = 40,
    /** Feste Schwelle statt automatischer Schwelle (0..255), null = adaptiv. */
    val fixedThreshold: Int? = null,
    /** Rechtshänder: Toe liegt auf der +z-Seite (rechts vom Ziel); Linkshänder: -1. */
    val toeSign: Int = 1,
    /** Abstand der Markerlinie zur Schlagfläche in Richtung Ziel in mm (Markerlinie -> Schlagfläche). */
    val markerToFaceMm: Double = 20.0,
)

/** Beide Marker eines Frames in Weltkoordinaten (mm). [heel] liegt zur Heel-Seite, [toe] zur Toe-Seite. */
data class MarkerObservation(
    val timeS: Double,
    val heel: Vec2,
    val toe: Vec2,
    val toeSign: Int,
    val markerToFaceMm: Double,
) {
    val center: Vec2 get() = Vec2((heel.x + toe.x) / 2, (heel.y + toe.y) / 2)

    /** Schlagflächenwinkel in Radiant relativ zur Ziellinie, positiv = offen (rechts). Aus der Verbindungslinie der Marker. */
    val faceAngleRad: Double
        get() {
            val m = toe - heel
            return atan2(-m.x * toeSign, m.y * toeSign)
        }

    val normal: Vec2 get() = faceNormal(faceAngleRad)
    val faceCenter: Vec2 get() = center + normal * markerToFaceMm

    companion object {
        /** Einheitsvektor, in den die Schlagfläche zeigt (x = Ziel, y = z-Achse rechts). */
        fun faceNormal(angleRad: Double) = Vec2(cos(angleRad), sin(angleRad))

        /** Einheitsvektor entlang der Schlagfläche von Heel nach Toe. */
        fun toeDirection(angleRad: Double, toeSign: Int) = Vec2(-sin(angleRad) * toeSign, cos(angleRad) * toeSign)
    }
}

/** Findet pro Frame die zwei Schlägermarker. */
class MarkerTracker(
    private val width: Int,
    private val height: Int,
    private val calibration: Calibration,
    private val config: MarkerConfig = MarkerConfig(),
) {
    private val detector = BlobDetector(width, height)

    fun observe(frame: Frame, roi: Roi = Roi.full(width, height)): MarkerObservation? {
        val threshold = config.fixedThreshold
            ?: BlobDetector.adaptiveThreshold(frame.luma, width, roi, config.bright, config.minContrast)
            ?: return null
        val blobs = detector.find(frame.luma, roi, threshold, config.bright, config.minAreaPx, config.maxAreaPx)
            .filter { it.fill > 0.4 && it.aspect < 2.0 }
        if (blobs.size < 2) return null

        var best: Pair<Blob, Blob>? = null
        var bestScore = Double.MAX_VALUE
        for (i in blobs.indices) for (j in i + 1 until blobs.size) {
            val a = blobs[i]; val b = blobs[j]
            val d = (calibration.toWorld(a.center) - calibration.toWorld(b.center)).length
            val spacingError = abs(d - config.spacingMm) / config.spacingMm
            if (spacingError > config.spacingTolerance) continue
            val areaRatio = max(a.area, b.area).toDouble() / min(a.area, b.area)
            if (areaRatio > 2.5) continue
            val score = spacingError + (areaRatio - 1.0) * 0.1
            if (score < bestScore) { bestScore = score; best = a to b }
        }
        val (a, b) = best ?: return null
        val wa = calibration.toWorld(a.center)
        val wb = calibration.toWorld(b.center)
        // Heel/Toe so zuordnen, dass Heel -> Toe auf der Toe-Seite (±z) zeigt
        val (heel, toe) = if ((wb.y - wa.y) * config.toeSign > 0) wa to wb else wb to wa
        return MarkerObservation(frame.timestampNs / 1e9, heel, toe, config.toeSign, config.markerToFaceMm)
    }
}
