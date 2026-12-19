package de.monaco85.golf

import de.monaco85.golf.connector.ConnectionState
import de.monaco85.golf.connector.ConnectorListener
import de.monaco85.golf.connector.GsProConnector
import de.monaco85.golf.connector.GsProProtocol
import de.monaco85.golf.connector.JsonObjectFramer
import de.monaco85.golf.connector.ShotMessage
import de.monaco85.golf.model.ClubData
import de.monaco85.golf.model.ShotEvent
import de.monaco85.golf.model.SimulatedBallData
import de.monaco85.golf.model.TrajectoryPoint
import de.monaco85.golf.session.Player
import de.monaco85.golf.session.SessionListener
import de.monaco85.golf.session.SessionSnapshot
import de.monaco85.golf.session.SessionState
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.double
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.net.ServerSocket
import java.util.concurrent.CountDownLatch
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

private val clubData = ClubData(82.4, 2.1, -0.5, -4.0)
private val ballData = SimulatedBallData(108.5, 18.2, 0.02, 6800.0, -420.0, 152.3, 161.0)

private fun sampleEvent(player: String = "Spieler 1") = ShotEvent(
    timestamp = "2026-12-19T15:30:00Z", player = player, club = "7-Iron",
    clubData = clubData, simulatedBallData = ballData,
    trajectoryPoints = listOf(TrajectoryPoint(0.0, 0.0, 0.0), TrajectoryPoint(15.2, 4.8, -0.1)),
)

class SessionStateTest {
    @Test
    fun `erster Spieler wird aktiv, Schlaeger wird je Spieler gemerkt`() {
        val s = SessionState(initialClubId = "I7")
        assertNull(s.activePlayer)
        val anna = s.addPlayer("Anna")
        val ben = s.addPlayer("Ben", rightHanded = false)
        assertEquals(anna, s.activePlayer)
        s.selectClub("DR")
        s.selectPlayer(ben.id)
        assertEquals("I7", s.club.id, "Ben hat noch den Standard-Schläger")
        s.selectClub("PW")
        s.selectPlayer(anna.id)
        assertEquals("DR", s.club.id)
        assertEquals(ben, s.nextPlayer()) // rotiert zu Ben ...
        assertEquals(ben, s.activePlayer)
        assertEquals(anna, s.nextPlayer()) // ... und zurück
    }

    @Test
    fun `Schlaghistorie nummeriert fortlaufend und benachrichtigt Listener`() {
        val s = SessionState()
        s.addPlayer("Anna")
        val seen = ArrayList<Int>()
        s.addListener(object : SessionListener {
            override fun onShotRecorded(record: de.monaco85.golf.session.ShotRecord, snapshot: SessionSnapshot) { seen += record.shotNumber }
        })
        s.recordShot(sampleEvent())
        s.recordShot(sampleEvent())
        assertEquals(listOf(1, 2), seen)
        assertEquals(2, s.snapshot().history.size)
        s.clearHistory()
        assertEquals(1, s.recordShot(sampleEvent()).shotNumber)
    }

    @Test
    fun `Spieler entfernen setzt aktiven Spieler weiter, unbekannte Eingaben schlagen laut fehl`() {
        val s = SessionState()
        val a = s.addPlayer("A"); val b = s.addPlayer("B")
        val changes = ArrayList<Player?>()
        s.addListener(object : SessionListener {
            override fun onActivePlayerChanged(player: Player?, snapshot: SessionSnapshot) { changes += player }
        })
        s.removePlayer(a.id)
        assertEquals(b, s.activePlayer)
        assertEquals(listOf<Player?>(b), changes)
        assertFailsWith<IllegalArgumentException> { s.selectClub("XX") }
        assertFailsWith<IllegalArgumentException> { s.selectPlayer("gibts-nicht") }
        assertFailsWith<IllegalArgumentException> { s.addPlayer("  ") }
    }
}

class ShotEventJsonTest {
    @Test
    fun `JSON hat genau die Feldnamen der Ziel-Payload und laesst sich zuruecklesen`() {
        val json = sampleEvent().toJson()
        val obj = Json.parseToJsonElement(json).jsonObject
        assertEquals("shot_detected", obj["event"]!!.jsonPrimitive.content)
        assertEquals(
            setOf("event", "timestamp", "player", "club", "club_data", "simulated_ball_data", "trajectory_points"),
            obj.keys,
        )
        assertEquals(setOf("speed_mph", "path_deg", "face_angle_deg", "impact_offset_mm"), obj["club_data"]!!.jsonObject.keys)
        assertEquals(
            setOf("ball_speed_mph", "launch_angle_deg", "launch_direction_deg", "backspin_rpm", "sidespin_rpm", "carry_yards", "total_yards"),
            obj["simulated_ball_data"]!!.jsonObject.keys,
        )
        assertEquals(sampleEvent(), ShotEvent.fromJson(json))
    }
}

class GsProProtocolTest {
    private val message = ShotMessage(7, ballData, clubData)

    @Test
    fun `Schlag wird im Open-Connect-Format kodiert`() {
        val obj = Json.parseToJsonElement(GsProProtocol.encodeShot("DIY-LM", message)).jsonObject
        assertEquals("DIY-LM", obj["DeviceID"]!!.jsonPrimitive.content)
        assertEquals("Yards", obj["Units"]!!.jsonPrimitive.content)
        assertEquals(7, obj["ShotNumber"]!!.jsonPrimitive.int)
        assertEquals("1", obj["APIversion"]!!.jsonPrimitive.content)
        val ball = obj["BallData"]!!.jsonObject
        assertEquals(108.5, ball["Speed"]!!.jsonPrimitive.double)
        assertEquals(6800.0, ball["BackSpin"]!!.jsonPrimitive.double)
        assertEquals(-420.0, ball["SideSpin"]!!.jsonPrimitive.double)
        assertEquals(18.2, ball["VLA"]!!.jsonPrimitive.double)
        assertEquals(0.0, ball["HLA"]!!.jsonPrimitive.double) // 0.02 -> 0.0 gerundet
        assertEquals(6813.0, ball["TotalSpin"]!!.jsonPrimitive.double, 1.0)
        assertTrue(ball["SpinAxis"]!!.jsonPrimitive.double in -3.6..-3.4, "Achse links = negativ")
        val club = obj["ClubData"]!!.jsonObject
        assertEquals(82.4, club["Speed"]!!.jsonPrimitive.double)
        assertEquals(2.1, club["Path"]!!.jsonPrimitive.double)
        assertEquals(-0.5, club["FaceToTarget"]!!.jsonPrimitive.double)
        val opts = obj["ShotDataOptions"]!!.jsonObject
        assertEquals("true", opts["ContainsBallData"]!!.jsonPrimitive.content)
        assertEquals("false", opts["IsHeartBeat"]!!.jsonPrimitive.content)
    }

    @Test
    fun `Bereitschaftsmeldung ist ein Heartbeat ohne Ballwerte`() {
        val obj = Json.parseToJsonElement(GsProProtocol.encodeReadiness("x", ready = true, ballDetected = false)).jsonObject
        assertNull(obj["BallData"])
        val o = obj["ShotDataOptions"]!!.jsonObject
        assertEquals("true", o["IsHeartBeat"]!!.jsonPrimitive.content)
        assertEquals("true", o["LaunchMonitorIsReady"]!!.jsonPrimitive.content)
        assertEquals("false", o["LaunchMonitorBallDetected"]!!.jsonPrimitive.content)
    }

    @Test
    fun `Antwort mit Spielerdaten wird gelesen`() {
        val r = GsProProtocol.parseResponse("""{"Code":200,"Message":"Ball Data received","Player":{"Handed":"LH","Club":"I7","DistanceToTarget":151.2}}""")
        assertNotNull(r)
        assertEquals(200, r.code)
        assertEquals("I7", r.clubCode)
        assertEquals(false, r.rightHanded)
        assertEquals(151.2, r.distanceToTarget)
        assertNull(GsProProtocol.parseResponse("kein json"))
        assertNull(GsProProtocol.parseResponse("""{"foo":1}"""))
    }

    @Test
    fun `Framer trennt zusammengeklebte und zerstueckelte Objekte, auch mit Klammern in Strings`() {
        val f = JsonObjectFramer()
        val a = """{"Code":200,"Message":"a } b \" {"}"""
        val b = """{"Code":201,"Player":{"Club":"DR"}}"""
        val all = a + "\n" + b
        val out = ArrayList<String>()
        for (chunk in all.chunked(7)) out += f.feed(chunk)
        assertEquals(listOf(a, b), out)
    }
}

class GsProConnectorTest {
    @Test
    fun `Connector sendet Schlag ueber TCP und reagiert auf Schlaegerwechsel des Simulators`() {
        ServerSocket(0).use { server ->
            val received = LinkedBlockingQueue<String>()
            val serverThread = Thread {
                server.accept().use { sock ->
                    val framer = JsonObjectFramer()
                    val buf = ByteArray(8192)
                    val input = sock.getInputStream()
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        for (json in framer.feed(String(buf, 0, n))) {
                            received += json
                            if (!json.contains("\"IsHeartBeat\":true")) {
                                sock.getOutputStream().apply {
                                    write("""{"Code":200,"Message":"Ball Data received","Player":{"Handed":"RH","Club":"PW","DistanceToTarget":98.0}}""".toByteArray())
                                    flush()
                                }
                            }
                        }
                    }
                }
            }.apply { isDaemon = true; start() }

            val clubRequested = LinkedBlockingQueue<String>()
            val acked = CountDownLatch(1)
            val c = GsProConnector("127.0.0.1", server.localPort, deviceId = "test")
            c.listener = object : ConnectorListener {
                override fun onClubRequested(clubCode: String) { clubRequested += clubCode }
                override fun onShotAcknowledged(code: Int, message: String) { if (code == 200) acked.countDown() }
            }
            c.connect()
            assertEquals(ConnectionState.CONNECTED, c.state)
            c.sendReadiness(ready = true, ballDetected = true)
            c.sendShot(ShotMessage(1, ballData, clubData))

            val hb = received.poll(3, TimeUnit.SECONDS)
            val shot = received.poll(3, TimeUnit.SECONDS)
            assertNotNull(hb); assertNotNull(shot)
            assertTrue(hb.contains("\"IsHeartBeat\":true"))
            assertEquals(1, Json.parseToJsonElement(shot).jsonObject["ShotNumber"]!!.jsonPrimitive.int)
            assertTrue(acked.await(3, TimeUnit.SECONDS))
            assertEquals("PW", clubRequested.poll(3, TimeUnit.SECONDS))
            c.close()
            assertEquals(ConnectionState.DISCONNECTED, c.state)
            serverThread.join(2000)
        }
    }

    @Test
    fun `Verbindungsfehler wird gemeldet`() {
        val port = ServerSocket(0).use { it.localPort } // Port ist danach frei -> Verbindung wird abgelehnt
        val c = GsProConnector("127.0.0.1", port, connectTimeoutMs = 500)
        assertFailsWith<java.io.IOException> { c.connect() }
        assertEquals(ConnectionState.FAILED, c.state)
        assertFailsWith<java.io.IOException> { c.sendReadiness(true, true) }
    }
}
