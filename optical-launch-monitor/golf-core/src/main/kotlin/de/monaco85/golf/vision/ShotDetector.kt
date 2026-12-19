package de.monaco85.golf.vision

import kotlin.math.abs
import kotlin.math.hypot

enum class DetectorState { IDLE, ARMED, IMPACT }

enum class RejectReason {
    /** Weniger als 2 Frames mit sichtbaren Markern vor dem Treffer. */
    NOT_ENOUGH_FRAMES,
    /** Schläger hat den Ball passiert, der Ball liegt aber noch (Luftschlag/Fehltreffer). */
    WHIFF,
    /** Gemessene Geschwindigkeit außerhalb des plausiblen Bereichs. */
    IMPLAUSIBLE_SPEED,
    /** Schläger bewegt sich nicht Richtung Ziel. */
    WRONG_DIRECTION,
}

/** Reine Schlägerdaten des Treffmoments (SI-Einheiten bzw. Grad). */
data class ClubMeasurement(
    val impactTimeS: Double,
    val speedMps: Double,
    val pathDeg: Double,
    val faceAngleDeg: Double,
    val impactOffsetMm: Double,
    val framesUsed: Int,
)

interface ShotDetectorListener {
    fun onStateChanged(old: DetectorState, new: DetectorState) {}
    fun onShot(measurement: ClubMeasurement) {}
    fun onRejected(reason: RejectReason) {}
}

data class DetectorConfig(
    val markers: MarkerConfig = MarkerConfig(),
    val ball: BallConfig = BallConfig(),
    /** Anzahl der Frames direkt vor dem Treffer für die Geschwindigkeitsschätzung (2–3). */
    val fitFrames: Int = 3,
    /** Frames ohne Marker, nach denen die gesammelte Anflugbahn verworfen wird. */
    val maxMissedFrames: Int = 3,
    /** Frames ohne Ball (ohne Schlägeranflug), nach denen auf IDLE zurückgefallen wird. */
    val ballLostFrames: Int = 30,
    /** Nach dem Schlag so viele Frames nichts tun (verhindert Doppelauslösung). */
    val impactHoldFrames: Int = 48,
    /** Nach Berührungslinie so viele Frames warten, ob der Ball tatsächlich verschwindet. */
    val whiffFrames: Int = 2,
    /** Verschwindet der Ball, zählt das nur, wenn die Schlagfläche noch so nah war. */
    val maxApproachDistanceMm: Double = 450.0,
    val minSpeedMps: Double = 2.0,
    val maxSpeedMps: Double = 70.0,
)

/**
 * camera_tracker-Zustandsautomat: IDLE -> ARMED -> IMPACT.
 *
 *  - IDLE: Ball suchen und sperren
 *  - ARMED: Marker verfolgen; sobald die Schlagfläche die Ballebene erreicht und der Ball verschwindet,
 *    werden Geschwindigkeit, Pfad, Face und Treffpunkt aus den letzten 2–3 Frames davor berechnet
 *  - IMPACT: kurze Sperre nach dem Schlag, dann zurück nach IDLE
 */
class ShotDetector(
    private val width: Int,
    private val height: Int,
    private val calibration: Calibration,
    private val config: DetectorConfig = DetectorConfig(),
    var listener: ShotDetectorListener? = null,
) {
    var state: DetectorState = DetectorState.IDLE
        private set

    private var markerConfig = config.markers
    private var markers = MarkerTracker(width, height, calibration, markerConfig)
    private val ballLocator = BallLocator(width, height, calibration, config.ball)
    private var ball: LockedBall? = null
    private var ballWorld: Vec2 = Vec2(0.0, 0.0)
    private var ballRadiusMm = config.ball.radiusMm

    /** Anflug-Beobachtungen (Schlagfläche noch vor dem Ball), jüngste zuletzt. */
    private val approach = ArrayList<Observed>()
    private var missedFrames = 0
    private var ballMissingFrames = 0
    private var holdFrames = 0

    private var crossing: Crossing? = null

    private class Observed(val obs: MarkerObservation, val gap: Double) // gap = Abstand Schlagfläche -> Ball in mm
    private class Crossing(val post: Observed, var framesLeft: Int)

    /** Gemessene Bildperiode (geglättet), Startwert 240 fps. Begrenzt Extrapolation und Zeitfenster. */
    private var framePeriodS = 1.0 / 240.0
    private var lastTimestampNs = -1L

    private fun trackFramePeriod(tsNs: Long) {
        if (lastTimestampNs >= 0) {
            val dt = (tsNs - lastTimestampNs) / 1e9
            // Ausreißer (verlorene Frames, Pausen) nicht einrechnen
            if (dt > 0.5 * framePeriodS && dt < 1.5 * framePeriodS) framePeriodS += 0.1 * (dt - framePeriodS)
        }
        lastTimestampNs = tsNs
    }

    /** Ball per Antippen festlegen (statt Farberkennung). null = wieder automatisch suchen. */
    fun setManualBallPosition(px: Vec2?) = ballLocator.setManualPosition(px)

    /**
     * Händigkeit des aktiven Spielers: bestimmt, auf welcher Seite der Toe liegt (Rechtshänder: rechts vom Ziel).
     * Setzt den Tracker zurück, wenn sich etwas ändert.
     */
    fun setRightHanded(rightHanded: Boolean) {
        val sign = if (rightHanded) 1 else -1
        if (markerConfig.toeSign == sign) return
        markerConfig = markerConfig.copy(toeSign = sign)
        markers = MarkerTracker(width, height, calibration, markerConfig)
        reset()
    }

    /** Zurück nach IDLE (z. B. bei Spielerwechsel oder neuer Kalibrierung). */
    fun reset() {
        ball = null
        ballLocator.reset()
        clearAttempt()
        setState(DetectorState.IDLE)
    }

    fun process(frame: Frame) {
        trackFramePeriod(frame.timestampNs)
        when (state) {
            DetectorState.IDLE -> idle(frame)
            DetectorState.ARMED -> armed(frame)
            DetectorState.IMPACT -> if (--holdFrames <= 0) reset()
        }
    }

    private fun idle(frame: Frame) {
        val locked = ballLocator.update(frame) ?: return
        ball = locked
        ballWorld = calibration.toWorld(locked.centerPx)
        ballRadiusMm = locked.radiusPx * calibration.mmPerPixel(locked.centerPx)
        clearAttempt()
        setState(DetectorState.ARMED)
    }

    private fun armed(frame: Frame) {
        val locked = ball ?: return reset()
        val present = locked.isPresent(frame, width)
        val t = frame.timestampNs / 1e9
        val obs = markers.observe(frame)

        if (obs != null) {
            missedFrames = 0
            val observed = Observed(obs, gapMm(obs))
            if (crossing == null) {
                if (observed.gap > 0) {
                    approach += observed
                    if (approach.size > config.fitFrames + 1) approach.removeAt(0)
                } else if (approach.isNotEmpty()) {
                    crossing = Crossing(observed, config.whiffFrames)
                }
            }
        } else if (++missedFrames > config.maxMissedFrames && crossing == null) {
            approach.clear()
        }

        val cross = crossing
        if (!present) {
            ballMissingFrames++
            val last = approach.lastOrNull()
            val closeEnough = last != null && last.gap <= config.maxApproachDistanceMm &&
                t - last.obs.timeS <= (config.maxMissedFrames + 1) * framePeriodS
            if (cross != null || closeEnough) {
                finish(cross?.post, t)
                return
            }
            if (ballMissingFrames > config.ballLostFrames) reset()
        } else {
            ballMissingFrames = 0
            if (cross != null && --cross.framesLeft < 0) {
                clearAttempt()
                listener?.onRejected(RejectReason.WHIFF)
            }
        }
    }

    /** Abstand zwischen Schlagfläche und Ballvorderkante in Schlagflächenrichtung (mm), > 0 = noch davor. */
    private fun gapMm(obs: MarkerObservation): Double =
        (ballWorld - obs.faceCenter).dot(obs.normal) - ballRadiusMm

    private fun finish(post: Observed?, nowS: Double) {
        val pre = approach.takeLast(config.fitFrames)
        clearAttempt()
        if (pre.size < 2) return reject(RejectReason.NOT_ENOUGH_FRAMES)

        val tLast = pre.last().obs.timeS
        val times = DoubleArray(pre.size) { pre[it].obs.timeS - tLast }
        val cx = fitLine(times, DoubleArray(pre.size) { pre[it].obs.center.x })
        val cy = fitLine(times, DoubleArray(pre.size) { pre[it].obs.center.y })
        val fa = fitLine(times, unwrap(DoubleArray(pre.size) { pre[it].obs.faceAngleRad }))

        val vx = cx.slope; val vy = cy.slope // mm/s
        val speedMps = hypot(vx, vy) / 1000.0
        if (vx <= 0.0) return reject(RejectReason.WRONG_DIRECTION)
        if (speedMps < config.minSpeedMps || speedMps > config.maxSpeedMps) return reject(RejectReason.IMPLAUSIBLE_SPEED)

        // Berührzeitpunkt: Interpolation, wenn ein Frame hinter dem Ball vorliegt, sonst Extrapolation
        val gapLast = pre.last().gap
        val tImpact: Double = if (post != null) {
            val span = post.obs.timeS - tLast
            val frac = gapLast / (gapLast - post.gap)
            (frac.coerceIn(0.0, 1.0) * span)
        } else {
            val approachSpeed = (vx * Math.cos(fa.at(0.0)) + vy * Math.sin(fa.at(0.0)))
            if (approachSpeed > 1e-6) (gapLast / approachSpeed).coerceAtMost(2.0 * framePeriodS) else 0.0
        }

        val center = Vec2(cx.at(tImpact), cy.at(tImpact))
        val faceAngle = fa.at(tImpact)
        val faceCenter = center + MarkerObservation.faceNormal(faceAngle) * markerConfig.markerToFaceMm
        val toeDir = MarkerObservation.toeDirection(faceAngle, markerConfig.toeSign)
        val offsetMm = (ballWorld - faceCenter).dot(toeDir)

        val m = ClubMeasurement(
            impactTimeS = tLast + tImpact,
            speedMps = speedMps,
            pathDeg = Math.toDegrees(Math.atan2(vy, vx)),
            faceAngleDeg = Math.toDegrees(faceAngle),
            impactOffsetMm = offsetMm,
            framesUsed = pre.size,
        )
        holdFrames = config.impactHoldFrames
        setState(DetectorState.IMPACT)
        listener?.onShot(m)
    }

    private fun reject(reason: RejectReason) {
        listener?.onRejected(reason)
        // Ball ist weg (oder der Versuch ungültig): neu starten
        reset()
    }

    private fun clearAttempt() {
        approach.clear(); crossing = null; missedFrames = 0; ballMissingFrames = 0
    }

    private fun setState(new: DetectorState) {
        if (new == state) return
        val old = state
        state = new
        listener?.onStateChanged(old, new)
    }

    private fun unwrap(a: DoubleArray): DoubleArray {
        val out = a.copyOf()
        for (i in 1 until out.size) {
            while (out[i] - out[i - 1] > Math.PI) out[i] -= 2 * Math.PI
            while (out[i] - out[i - 1] < -Math.PI) out[i] += 2 * Math.PI
        }
        return out
    }

    /** y(t) = intercept + slope * t, Ausgleichsgerade. */
    private class Line(val intercept: Double, val slope: Double) {
        fun at(t: Double) = intercept + slope * t
    }

    private fun fitLine(t: DoubleArray, y: DoubleArray): Line {
        val n = t.size
        val mt = t.average(); val my = y.average()
        var num = 0.0; var den = 0.0
        for (i in 0 until n) { num += (t[i] - mt) * (y[i] - my); den += (t[i] - mt) * (t[i] - mt) }
        val slope = if (abs(den) < 1e-18) 0.0 else num / den
        return Line(my - slope * mt, slope)
    }
}
