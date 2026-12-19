package de.monaco85.golf.connector

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlin.math.atan2
import kotlin.math.hypot

/**
 * GSPro "Open Connect" API v1 (TCP, Standardport 921) – dasselbe Protokoll, über das z. B. die
 * Garmin-R10-Brücken mit GSPro sprechen. Pro Nachricht ein JSON-Objekt.
 *
 * Hinweis: Das Format ist aus der öffentlich bekannten Open-Connect-Beschreibung nachgebaut und
 * hier nicht gegen einen laufenden GSPro-Client geprüft.
 */
object GsProProtocol {
    const val DEFAULT_PORT = 921
    const val API_VERSION = "1"

    /** Ballgeschwindigkeit/Schlägergeschwindigkeit in mph, Distanzen in Yards. */
    fun encodeShot(deviceId: String, message: ShotMessage): String {
        val ball = message.ball
        val club = message.club
        val totalSpin = hypot(ball.backspinRpm, ball.sidespinRpm)
        // GSPro: SpinAxis > 0 = Kurve nach rechts (Fade/Slice)
        val spinAxis = Math.toDegrees(atan2(ball.sidespinRpm, ball.backspinRpm))
        return buildJsonObject {
            put("DeviceID", deviceId)
            put("Units", "Yards")
            put("ShotNumber", message.shotNumber)
            put("APIversion", API_VERSION)
            put("BallData", buildJsonObject {
                put("Speed", round1(ball.ballSpeedMph))
                put("SpinAxis", round1(spinAxis))
                put("TotalSpin", round1(totalSpin))
                put("BackSpin", round1(ball.backspinRpm))
                put("SideSpin", round1(ball.sidespinRpm))
                put("HLA", round1(ball.launchDirectionDeg))
                put("VLA", round1(ball.launchAngleDeg))
            })
            put("ClubData", buildJsonObject {
                put("Speed", round1(club.speedMph))
                put("AngleOfAttack", 0.0) // von oben nicht messbar
                put("FaceToTarget", round1(club.faceAngleDeg))
                put("Lie", 0.0)
                put("Loft", 0.0)
                put("Path", round1(club.pathDeg))
                put("SpeedAtImpact", round1(club.speedMph))
                put("VerticalFaceImpact", 0.0)
                put("HorizontalFaceImpact", 0.0)
                put("ClosureRate", 0.0)
            })
            put("ShotDataOptions", options(containsBall = true, containsClub = true, ready = true, ballDetected = true, heartbeat = false))
        }.toString()
    }

    fun encodeReadiness(deviceId: String, ready: Boolean, ballDetected: Boolean): String = buildJsonObject {
        put("DeviceID", deviceId)
        put("Units", "Yards")
        put("ShotNumber", 0)
        put("APIversion", API_VERSION)
        put("ShotDataOptions", options(containsBall = false, containsClub = false, ready = ready, ballDetected = ballDetected, heartbeat = true))
    }.toString()

    private fun options(containsBall: Boolean, containsClub: Boolean, ready: Boolean, ballDetected: Boolean, heartbeat: Boolean) =
        buildJsonObject {
            put("ContainsBallData", containsBall)
            put("ContainsClubData", containsClub)
            put("LaunchMonitorIsReady", ready)
            put("LaunchMonitorBallDetected", ballDetected)
            put("IsHeartBeat", heartbeat)
        }

    private fun round1(v: Double) = Math.round(v * 10.0) / 10.0

    data class Response(
        val code: Int,
        val message: String,
        val clubCode: String?,
        val rightHanded: Boolean?,
        val distanceToTarget: Double?,
    )

    fun parseResponse(text: String): Response? {
        val obj = try {
            Json.parseToJsonElement(text).jsonObject
        } catch (e: Exception) {
            return null
        }
        val code = obj["Code"]?.jsonPrimitive?.intOrNull ?: return null
        val player = (obj["Player"] as? JsonObject)
        return Response(
            code = code,
            message = obj["Message"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            clubCode = player?.get("Club")?.jsonPrimitive?.contentOrNull,
            rightHanded = player?.get("Handed")?.jsonPrimitive?.contentOrNull?.let { it.equals("RH", true) },
            distanceToTarget = player?.get("DistanceToTarget")?.jsonPrimitive?.doubleOrNull,
        )
    }
}

/**
 * Zerlegt einen TCP-Bytestrom in einzelne JSON-Objekte (GSPro trennt Nachrichten nicht per Zeilenumbruch).
 * Zählt geschweifte Klammern und beachtet Strings samt Escapes.
 */
class JsonObjectFramer {
    private val buffer = StringBuilder()
    private var depth = 0
    private var inString = false
    private var escaped = false

    fun feed(chunk: String): List<String> {
        val out = ArrayList<String>()
        for (c in chunk) {
            if (depth == 0 && c != '{') continue // Leerraum/Müll zwischen Objekten ignorieren
            buffer.append(c)
            if (inString) {
                when {
                    escaped -> escaped = false
                    c == '\\' -> escaped = true
                    c == '"' -> inString = false
                }
                continue
            }
            when (c) {
                '"' -> inString = true
                '{' -> depth++
                '}' -> {
                    depth--
                    if (depth == 0) {
                        out += buffer.toString()
                        buffer.setLength(0)
                    }
                }
            }
        }
        return out
    }
}
