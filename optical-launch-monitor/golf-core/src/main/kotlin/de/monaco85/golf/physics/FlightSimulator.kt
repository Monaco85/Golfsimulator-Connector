package de.monaco85.golf.physics

import de.monaco85.golf.model.ClubData
import de.monaco85.golf.model.ClubPreset
import de.monaco85.golf.model.SimulatedBallData
import de.monaco85.golf.model.TrajectoryPoint
import de.monaco85.golf.model.Units
import kotlin.math.abs
import kotlin.math.atan
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sign
import kotlin.math.sin
import kotlin.math.tan

/** Umgebung des simulierten Fluges. Wind in m/s im Koordinatensystem des Flugs (x Ziel, z rechts). */
data class Environment(
    val airDensity: Double = 1.19,
    val wind: Vec3 = Vec3.ZERO,
)

/**
 * Bodenmodell für Aufprall und Ausrollen.
 * @property restitution Anteil der vertikalen Aufprallgeschwindigkeit, der erhalten bleibt
 * @property friction Gleitreibungszahl zwischen Ball und Boden
 * @property horizontalRetention Anteil der Horizontalgeschwindigkeit, der pro Aufprall nicht im Rasen versickert
 * @property rollDecel Verzögerung beim Rollen in m/s²
 */
data class Ground(
    val restitution: Double,
    val friction: Double,
    val horizontalRetention: Double,
    val rollDecel: Double,
) {
    companion object {
        val FAIRWAY = Ground(0.30, 0.50, 0.50, 2.5)
        val FIRM = Ground(0.40, 0.45, 0.65, 1.5)
        val SOFT = Ground(0.20, 0.60, 0.35, 4.0)
    }
}

/** Abschlussbedingungen des Balls direkt nach dem Treffmoment. */
data class LaunchConditions(
    val ballSpeedMps: Double,
    val launchAngleDeg: Double,
    val launchDirectionDeg: Double,
    val backspinRpm: Double,
    val sidespinRpm: Double,
)

data class Flight(
    val trajectory: List<Vec3>,
    val carryM: Double,
    val totalM: Double,
    val apexM: Double,
    val flightTimeS: Double,
    val lateralCarryM: Double,
    val lateralTotalM: Double,
)

data class SimulatedShot(
    val launch: LaunchConditions,
    val flight: Flight,
    val ballData: SimulatedBallData,
    val trajectory: List<TrajectoryPoint>,
)

/**
 * flight_simulator: Schlägerdaten + Preset -> Abschlussbedingungen (D-Plane) -> Trajektorie.
 *
 * Konventionen: Winkel in Grad, positiv = rechts vom Ziel; Seitendrall > 0 = Kurve nach rechts.
 */
class FlightSimulator(
    private val environment: Environment = Environment(),
    private val ground: Ground = Ground.FAIRWAY,
    private val sampleIntervalS: Double = 0.1,
    private val timeStepS: Double = 0.005,
) {
    /**
     * D-Plane-Modell:
     *  - Start-Richtung: 0,8 · Face + 0,2 · Pfad
     *  - Seitendrall-Achse: aus Face-to-Path und Spin-Loft, atan(sin(F2P) / tan(SpinLoft))
     *  - Gear-Effekt: Toe-Treffer erzeugt Draw-Drall (Rechtshänder), Heel-Treffer Fade-Drall
     */
    fun computeLaunch(club: ClubPreset, data: ClubData, rightHanded: Boolean = true): LaunchConditions {
        val missFraction = min(abs(data.impactOffsetMm) / STRIKE_TOLERANCE_MM, 1.5)
        val strikePenalty = max(MIN_STRIKE_EFFICIENCY, 1.0 - MAX_STRIKE_LOSS * missFraction * missFraction)

        val clubSpeedMps = Units.mphToMps(data.speedMph)
        val ballSpeedMps = clubSpeedMps * club.smashFactor * strikePenalty

        val hla = HLA_FACE_WEIGHT * data.faceAngleDeg + (1.0 - HLA_FACE_WEIGHT) * data.pathDeg
        val vla = VLA_LOFT_WEIGHT * club.dynamicLoftDeg + (1.0 - VLA_LOFT_WEIGHT) * club.attackAngleDeg

        val speedRatio = (data.speedMph / club.referenceClubSpeedMph).coerceIn(0.6, 1.5)
        val backspin = club.backspinRpm * speedRatio * (1.0 - 0.10 * missFraction * missFraction)

        val faceToPath = Units.toRadians(data.faceAngleDeg - data.pathDeg)
        val spinLoft = Units.toRadians(club.spinLoftDeg.coerceAtLeast(MIN_SPIN_LOFT_DEG))
        val axisTilt = atan(sin(faceToPath) / tan(spinLoft))
        val curveSpin = backspin * tan(axisTilt)

        // Toe-Treffer (offset > 0): Rechtshänder Draw (negativ), Linkshänder Fade (positiv)
        val gearSign = if (rightHanded) -1.0 else 1.0
        val gearSpin = gearSign * data.impactOffsetMm * club.gearRpmPerMm

        return LaunchConditions(
            ballSpeedMps = ballSpeedMps,
            launchAngleDeg = vla,
            launchDirectionDeg = hla,
            backspinRpm = backspin,
            sidespinRpm = curveSpin + gearSpin,
        )
    }

    /** Integriert den Flug (RK4) mit Schwerkraft, Luftwiderstand und Magnus-Auftrieb, danach Aufprall und Ausrollen. */
    fun simulate(launch: LaunchConditions): Flight {
        val vla = Units.toRadians(launch.launchAngleDeg)
        val hla = Units.toRadians(launch.launchDirectionDeg)
        var pos = Vec3.ZERO
        var vel = Vec3(cos(vla) * cos(hla), sin(vla), cos(vla) * sin(hla)) * launch.ballSpeedMps

        val spin0 = Units.rpmToRadPerSec(hypot(launch.backspinRpm, launch.sidespinRpm))
        val tilt = atan2(launch.sidespinRpm, launch.backspinRpm)
        // Achse so, dass reiner Backspin nach oben, positiver Seitendrall nach rechts hebt (siehe Test).
        val axis = Vec3(0.0, -sin(tilt), cos(tilt))

        val points = ArrayList<Vec3>()
        points += pos
        var t = 0.0
        var nextSample = sampleIntervalS
        var apex = 0.0
        val dt = timeStepS

        var landing: Vec3? = null
        var landingVel = Vec3.ZERO
        var landingSpin = 0.0

        while (t < MAX_FLIGHT_TIME_S) {
            val (p1, v1) = rk4(pos, vel, t, spin0, axis, dt)
            t += dt
            apex = max(apex, p1.y)
            if (p1.y <= 0.0 && t > dt) {
                val f = pos.y / (pos.y - p1.y)
                landing = pos + (p1 - pos) * f
                landing = Vec3(landing.x, 0.0, landing.z)
                landingVel = vel + (v1 - vel) * f
                landingSpin = spin0 * exp(-SPIN_DECAY_PER_S * t)
                points += landing
                break
            }
            pos = p1
            vel = v1
            if (t >= nextSample) {
                points += pos
                nextSample += sampleIntervalS
            }
        }

        val land = landing ?: pos.copy(y = 0.0).also { points += it }
        val flightTime = t
        val total = rollOut(land, landingVel, landingSpin * cos(tilt), points)

        return Flight(
            trajectory = points,
            carryM = land.x,
            totalM = total.x,
            apexM = apex,
            flightTimeS = flightTime,
            lateralCarryM = land.z,
            lateralTotalM = total.z,
        )
    }

    fun shot(club: ClubPreset, data: ClubData, rightHanded: Boolean = true): SimulatedShot {
        val launch = computeLaunch(club, data, rightHanded)
        val flight = simulate(launch)
        val ball = SimulatedBallData(
            ballSpeedMph = Units.mpsToMph(launch.ballSpeedMps),
            launchAngleDeg = launch.launchAngleDeg,
            launchDirectionDeg = launch.launchDirectionDeg,
            backspinRpm = launch.backspinRpm,
            sidespinRpm = launch.sidespinRpm,
            carryYards = Units.metersToYards(flight.carryM),
            totalYards = Units.metersToYards(flight.totalM),
        )
        return SimulatedShot(
            launch = launch,
            flight = flight,
            ballData = ball,
            trajectory = flight.trajectory.map { TrajectoryPoint(it.x, it.y, it.z) },
        )
    }

    // --- Aerodynamik -------------------------------------------------------------------------

    private fun acceleration(vel: Vec3, t: Double, spin0: Double, axis: Vec3): Vec3 {
        val vrel = vel - environment.wind
        val speed = vrel.length
        if (speed < 1e-6) return Vec3(0.0, -G, 0.0)
        val omega = spin0 * exp(-SPIN_DECAY_PER_S * t)
        val s = BALL_RADIUS_M * omega / speed // Spin-Parameter
        val cd = CD_BASE + CD_SPIN * s
        val cl = if (s < 1e-9) 0.0 else min(CL_MAX, CL_SCALE / (2.0 + 1.0 / s))
        val q = 0.5 * environment.airDensity * BALL_AREA_M2 * speed
        val drag = vrel * (-q * cd / BALL_MASS_KG)
        val liftDir = (axis cross vrel).normalized()
        val lift = liftDir * (q * speed * cl / BALL_MASS_KG)
        return drag + lift + Vec3(0.0, -G, 0.0)
    }

    private fun rk4(pos: Vec3, vel: Vec3, t: Double, spin0: Double, axis: Vec3, dt: Double): Pair<Vec3, Vec3> {
        val a1 = acceleration(vel, t, spin0, axis)
        val v2 = vel + a1 * (dt / 2)
        val a2 = acceleration(v2, t + dt / 2, spin0, axis)
        val v3 = vel + a2 * (dt / 2)
        val a3 = acceleration(v3, t + dt / 2, spin0, axis)
        val v4 = vel + a3 * dt
        val a4 = acceleration(v4, t + dt, spin0, axis)
        val newVel = vel + (a1 + a2 * 2.0 + a3 * 2.0 + a4) * (dt / 6)
        val newPos = pos + (vel + v2 * 2.0 + v3 * 2.0 + v4) * (dt / 6)
        return newPos to newVel
    }

    // --- Aufprall & Ausrollen ----------------------------------------------------------------

    /**
     * Starrer Kugel-Aufprall mit Gleiten/Haften, danach Rollen mit konstanter Verzögerung.
     * Backspin bremst den Ball beim Aufprall und kann ihn zurückspringen lassen.
     * Gibt den Endpunkt zurück und ergänzt [points] um Sprung- und Rollpunkte.
     */
    private fun rollOut(landing: Vec3, vel: Vec3, backspinRadPerS: Double, points: MutableList<Vec3>): Vec3 {
        val horizontal = Vec3(vel.x, 0.0, vel.z)
        val dir = horizontal.normalized().let { if (it == Vec3.ZERO) Vec3(1.0, 0.0, 0.0) else it }
        var vh = horizontal.length
        var vy = abs(vel.y)
        var w = backspinRadPerS * BALL_RADIUS_M // Oberflächengeschwindigkeit; > 0 = Backspin
        var pos = landing
        val e = ground.restitution

        for (i in 0 until MAX_BOUNCES) {
            val vyOut = e * vy
            val slideDelta = ground.friction * (1.0 + e) * vy
            val stickDelta = (vh + w) / 3.5
            if (slideDelta < stickDelta) {
                vh -= slideDelta
                w -= 2.5 * slideDelta
            } else {
                vh -= stickDelta
                w = -vh
            }
            vh *= ground.horizontalRetention
            if (vyOut < MIN_BOUNCE_SPEED) break
            val airTime = 2.0 * vyOut / G
            val mid = pos + dir * (vh * airTime / 2.0)
            points += Vec3(mid.x, vyOut * vyOut / (2.0 * G), mid.z)
            pos += dir * (vh * airTime)
            points += pos
            vy = vyOut
        }

        val rollDistance = sign(vh) * vh * vh / (2.0 * ground.rollDecel)
        pos += dir * rollDistance
        points += pos
        return pos
    }

    companion object {
        const val G = 9.80665
        const val BALL_MASS_KG = 0.04593
        const val BALL_RADIUS_M = 0.02135
        val BALL_AREA_M2 = Math.PI * BALL_RADIUS_M * BALL_RADIUS_M

        // Aerodynamik, abgestimmt auf Trackman-Durchschnittswerte (Driver/5-Holz/7-Eisen/PW, ±3 % Carry)
        private const val CD_BASE = 0.24
        private const val CD_SPIN = 0.20
        private const val CL_SCALE = 2.4
        private const val CL_MAX = 0.28
        private const val SPIN_DECAY_PER_S = 0.04

        private const val MAX_FLIGHT_TIME_S = 15.0
        private const val MAX_BOUNCES = 6
        private const val MIN_BOUNCE_SPEED = 0.8

        // Treffer-Heuristik
        private const val STRIKE_TOLERANCE_MM = 40.0
        private const val MAX_STRIKE_LOSS = 0.25
        private const val MIN_STRIKE_EFFICIENCY = 0.60

        private const val HLA_FACE_WEIGHT = 0.80
        private const val VLA_LOFT_WEIGHT = 0.85
        private const val MIN_SPIN_LOFT_DEG = 5.0
    }
}
