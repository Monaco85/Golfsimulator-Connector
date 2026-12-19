package de.monaco85.golf.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

/**
 * Gemessene Schlägerdaten (Ausgabe des camera_tracker).
 * Winkel in Grad, positiv = rechts vom Ziel. Für Rechtshänder: Pfad > 0 = in-to-out, Face > 0 = offen.
 */
@Serializable
data class ClubData(
    @SerialName("speed_mph") val speedMph: Double,
    @SerialName("path_deg") val pathDeg: Double,
    @SerialName("face_angle_deg") val faceAngleDeg: Double,
    /** Treffpunkt auf der Schlagfläche: > 0 = Richtung Toe, < 0 = Richtung Heel. */
    @SerialName("impact_offset_mm") val impactOffsetMm: Double,
)

/** Berechnete Ballflugdaten (Ausgabe des flight_simulator). Sidespin > 0 = Kurve nach rechts. */
@Serializable
data class SimulatedBallData(
    @SerialName("ball_speed_mph") val ballSpeedMph: Double,
    @SerialName("launch_angle_deg") val launchAngleDeg: Double,
    @SerialName("launch_direction_deg") val launchDirectionDeg: Double,
    @SerialName("backspin_rpm") val backspinRpm: Double,
    @SerialName("sidespin_rpm") val sidespinRpm: Double,
    @SerialName("carry_yards") val carryYards: Double,
    @SerialName("total_yards") val totalYards: Double,
)

/** Punkt der Flugbahn in Metern: x = Richtung Ziel, y = Höhe, z = seitlich (rechts positiv). */
@Serializable
data class TrajectoryPoint(val x: Double, val y: Double, val z: Double)

/** Ziel-Payload eines Schlags, siehe Projektbeschreibung (Abschnitt 5). */
@Serializable
data class ShotEvent(
    val event: String = "shot_detected",
    val timestamp: String,
    val player: String,
    val club: String,
    @SerialName("club_data") val clubData: ClubData,
    @SerialName("simulated_ball_data") val simulatedBallData: SimulatedBallData,
    @SerialName("trajectory_points") val trajectoryPoints: List<TrajectoryPoint>,
) {
    fun toJson(pretty: Boolean = false): String = (if (pretty) prettyJson else compactJson).encodeToString(this)

    companion object {
        private val compactJson = Json { encodeDefaults = true }
        private val prettyJson = Json { encodeDefaults = true; prettyPrint = true }
        private val lenientJson = Json { ignoreUnknownKeys = true }
        fun fromJson(text: String): ShotEvent = lenientJson.decodeFromString(text)
    }
}
