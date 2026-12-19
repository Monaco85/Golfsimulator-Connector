package de.monaco85.golf

import de.monaco85.golf.connector.ConnectionState
import de.monaco85.golf.connector.ConnectorListener
import de.monaco85.golf.connector.ShotMessage
import de.monaco85.golf.connector.SimulatorConnector
import de.monaco85.golf.model.ShotEvent
import de.monaco85.golf.session.SessionState
import de.monaco85.golf.vision.DetectorConfig
import de.monaco85.golf.vision.ShotDetector
import de.monaco85.golf.vision.Vec2
import java.time.Instant
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/** Kamera-Frames -> ShotDetector -> LaunchMonitor -> FlightSimulator -> SessionState + Connector. */
class EndToEndTest {

    private class FakeConnector : SimulatorConnector {
        override var listener: ConnectorListener? = null
        override var state = ConnectionState.CONNECTED
        val shots = ArrayList<ShotMessage>()
        val readiness = ArrayList<Pair<Boolean, Boolean>>()
        override fun connect() {}
        override fun sendShot(message: ShotMessage) { shots += message }
        override fun sendReadiness(ready: Boolean, ballDetected: Boolean) { readiness += ready to ballDetected }
        override fun close() {}
    }

    private fun playSwing(detector: ShotDetector, scene: SyntheticScene, swing: (Double) -> SyntheticScene.Swing, ballPx: Vec2) {
        val ballWorld = scene.calibration.toWorld(ballPx)
        val dt = 1.0 / 240.0
        val impactT = 24.5 * dt
        val s = swing(impactT)
        for (k in 0 until 100) {
            val t = k * dt
            detector.process(scene.render(t, if (t < impactT) ballPx else null, if (k >= 12) s else null, ballWorld))
        }
    }

    @Test
    fun `vom Kamerabild bis zum Simulator`() {
        val session = SessionState("I7")
        val anna = session.addPlayer("Anna")
        val connector = FakeConnector()
        val monitor = LaunchMonitor(session, connector = connector, clock = { Instant.parse("2026-12-19T15:30:00Z") })
        val events = ArrayList<ShotEvent>()
        monitor.addShotListener { events += it }

        val scene = SyntheticScene()
        val detector = ShotDetector(scene.width, scene.height, scene.calibration, DetectorConfig())
        monitor.attach(detector)
        detector.setManualBallPosition(Vec2(480.0, 200.0))

        // 7-Eisen mit ~78 mph Schlägerkopf, leicht in-to-out, Face etwas geschlossen dazu: Draw
        playSwing(detector, scene, { SyntheticScene.Swing(35.0, 3.0, 0.5, -4.0, it) }, Vec2(480.0, 200.0))

        assertEquals(1, events.size)
        val e = events[0]
        assertEquals("shot_detected", e.event)
        assertEquals("2026-12-19T15:30:00Z", e.timestamp)
        assertEquals("Anna", e.player)
        assertEquals("7-Eisen", e.club)
        assertEquals(78.3, e.clubData.speedMph, 0.5)
        assertEquals(3.0, e.clubData.pathDeg, 0.5)
        assertEquals(0.5, e.clubData.faceAngleDeg, 0.5)
        assertEquals(-4.0, e.clubData.impactOffsetMm, 2.0)
        assertTrue(e.simulatedBallData.sidespinRpm < 0, "Face unter Pfad -> Draw")
        assertTrue(e.simulatedBallData.carryYards in 120.0..160.0, "Carry ${e.simulatedBallData.carryYards}")
        assertTrue(e.trajectoryPoints.size > 20)
        // Werte sind wie in der Ziel-Payload gerundet (z. B. mph auf 0,1)
        assertEquals(Math.round(e.clubData.speedMph * 10) / 10.0, e.clubData.speedMph, 0.0)
        assertEquals(Math.round(e.simulatedBallData.backspinRpm).toDouble(), e.simulatedBallData.backspinRpm, 0.0)

        // Session und Connector haben den Schlag
        assertEquals(1, session.snapshot().history.size)
        assertEquals(anna.id, session.snapshot().history[0].playerId)
        assertEquals(1, connector.shots.size)
        assertEquals(1, connector.shots[0].shotNumber)
        assertEquals(e.simulatedBallData, connector.shots[0].ball)
        // ARMED -> bereit gemeldet, danach IMPACT -> nicht bereit
        assertEquals(listOf(true to true, false to false), connector.readiness.take(2))
    }

    @Test
    fun `Schlaegerwechsel durch den Simulator wirkt auf den naechsten Schlag`() {
        val session = SessionState("I7")
        session.addPlayer("Anna")
        val connector = FakeConnector()
        val monitor = LaunchMonitor(session, connector = connector)
        connector.listener!!.onClubRequested("DR")
        assertEquals("DR", session.club.id)
        connector.listener!!.onClubRequested("ZZ") // unbekannt: ignorieren
        assertEquals("DR", session.club.id)

        val event = monitor.onMeasurement(
            de.monaco85.golf.vision.ClubMeasurement(0.0, 40.0, 0.0, 0.0, 0.0, 3),
        )
        assertEquals("Driver", event.club)
        assertNotNull(event.simulatedBallData)
        assertTrue(event.simulatedBallData.carryYards in 180.0..215.0, "Driver mit 90 mph: ${event.simulatedBallData.carryYards}")
    }

    @Test
    fun `Spielerwechsel auf Linkshaender stellt den Detektor um`() {
        val session = SessionState()
        session.addPlayer("Rechts")
        val lefty = session.addPlayer("Links", rightHanded = false)
        val monitor = LaunchMonitor(session)
        val scene = SyntheticScene(toeSign = -1)
        val detector = ShotDetector(scene.width, scene.height, scene.calibration, DetectorConfig())
        monitor.attach(detector)
        val events = ArrayList<ShotEvent>()
        monitor.addShotListener { events += it }
        session.selectPlayer(lefty.id)
        detector.setManualBallPosition(Vec2(480.0, 200.0))
        playSwing(detector, scene, { SyntheticScene.Swing(33.0, -2.0, -3.0, 8.0, it) }, Vec2(480.0, 200.0))
        assertEquals(1, events.size)
        assertEquals(8.0, events[0].clubData.impactOffsetMm, 2.0)
        assertEquals("Links", events[0].player)
    }
}
