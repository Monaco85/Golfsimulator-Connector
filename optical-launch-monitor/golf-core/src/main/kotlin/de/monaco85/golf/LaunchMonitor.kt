package de.monaco85.golf

import de.monaco85.golf.connector.ConnectionState
import de.monaco85.golf.connector.ConnectorListener
import de.monaco85.golf.connector.ShotMessage
import de.monaco85.golf.connector.SimulatorConnector
import de.monaco85.golf.model.ClubCatalog
import de.monaco85.golf.model.ClubData
import de.monaco85.golf.model.ShotEvent
import de.monaco85.golf.model.TrajectoryPoint
import de.monaco85.golf.model.Units
import de.monaco85.golf.physics.FlightSimulator
import de.monaco85.golf.session.Player
import de.monaco85.golf.session.SessionListener
import de.monaco85.golf.session.SessionSnapshot
import de.monaco85.golf.session.SessionState
import de.monaco85.golf.vision.ClubMeasurement
import de.monaco85.golf.vision.DetectorState
import de.monaco85.golf.vision.RejectReason
import de.monaco85.golf.vision.ShotDetector
import de.monaco85.golf.vision.ShotDetectorListener
import java.time.Instant
import java.util.concurrent.CopyOnWriteArrayList

fun interface ShotEventListener {
    fun onShotEvent(event: ShotEvent)
}

/**
 * Verbindet die drei Komponenten:
 * camera_tracker (liefert [ClubMeasurement]) -> flight_simulator -> session_state + Simulator-Connector.
 *
 * Als [ShotDetectorListener] direkt an den ShotDetector hängbar.
 */
class LaunchMonitor(
    val session: SessionState,
    private val simulator: FlightSimulator = FlightSimulator(),
    private val connector: SimulatorConnector? = null,
    private val clock: () -> Instant = Instant::now,
) : ShotDetectorListener {

    private val shotListeners = CopyOnWriteArrayList<ShotEventListener>()
    private val errorListeners = CopyOnWriteArrayList<(String) -> Unit>()

    init {
        connector?.listener = object : ConnectorListener {
            override fun onClubRequested(clubCode: String) {
                // Unbekannte Codes (z. B. Hybride mit anderem Namen) werden ignoriert
                if (ClubCatalog.find(clubCode) != null) session.selectClub(clubCode)
            }

            override fun onConnectionState(state: ConnectionState, detail: String?) {
                if (state == ConnectionState.FAILED) errorListeners.forEach { it("Simulator: ${detail ?: "Verbindungsfehler"}") }
            }
        }
    }

    /** Koppelt einen Detektor an den Spieler: Händigkeit des aktiven Spielers wird übernommen. */
    fun attach(detector: ShotDetector) {
        detector.listener = this
        session.activePlayer?.let { detector.setRightHanded(it.rightHanded) }
        session.addListener(object : SessionListener {
            override fun onActivePlayerChanged(player: Player?, snapshot: SessionSnapshot) {
                player?.let { detector.setRightHanded(it.rightHanded) }
            }
        })
    }

    fun addShotListener(l: ShotEventListener) { shotListeners += l }
    fun addErrorListener(l: (String) -> Unit) { errorListeners += l }

    /** Verarbeitet einen gemessenen Schlag und gibt das fertige Ereignis zurück. */
    fun onMeasurement(m: ClubMeasurement): ShotEvent {
        val player = session.activePlayer
        val club = session.club
        // Gerundet wie in der Ziel-Payload; die Simulation rechnet mit genau diesen Werten weiter.
        val clubData = ClubData(
            speedMph = round(Units.mpsToMph(m.speedMps), 1),
            pathDeg = round(m.pathDeg, 2),
            faceAngleDeg = round(m.faceAngleDeg, 2),
            impactOffsetMm = round(m.impactOffsetMm, 1),
        )
        val shot = simulator.shot(club, clubData, rightHanded = player?.rightHanded ?: true)
        val ball = shot.ballData.let {
            it.copy(
                ballSpeedMph = round(it.ballSpeedMph, 1),
                launchAngleDeg = round(it.launchAngleDeg, 2),
                launchDirectionDeg = round(it.launchDirectionDeg, 2),
                backspinRpm = round(it.backspinRpm, 0),
                sidespinRpm = round(it.sidespinRpm, 0),
                carryYards = round(it.carryYards, 1),
                totalYards = round(it.totalYards, 1),
            )
        }
        val event = ShotEvent(
            timestamp = clock().toString(),
            player = player?.name ?: "Spieler 1",
            club = club.name,
            clubData = clubData,
            simulatedBallData = ball,
            trajectoryPoints = shot.trajectory.map { TrajectoryPoint(round(it.x, 2), round(it.y, 2), round(it.z, 2)) },
        )
        val record = session.recordShot(event)
        try {
            connector?.sendShot(ShotMessage(record.shotNumber, ball, clubData))
        } catch (e: Exception) {
            errorListeners.forEach { it("Schlag konnte nicht an den Simulator gesendet werden: ${e.message}") }
        }
        shotListeners.forEach { it.onShotEvent(event) }
        return event
    }

    override fun onShot(measurement: ClubMeasurement) {
        onMeasurement(measurement)
    }

    override fun onStateChanged(old: DetectorState, new: DetectorState) {
        val c = connector ?: return
        if (c.state != ConnectionState.CONNECTED) return
        try {
            c.sendReadiness(ready = new == DetectorState.ARMED, ballDetected = new == DetectorState.ARMED)
        } catch (_: Exception) {
            // Verbindungsfehler werden über den ConnectorListener gemeldet
        }
    }

    override fun onRejected(reason: RejectReason) {
        val text = when (reason) {
            RejectReason.NOT_ENOUGH_FRAMES -> "Schlag nicht erfasst: zu wenige Bilder vom Schläger vor dem Treffer"
            RejectReason.WHIFF -> "Luftschlag/Fehltreffer: Ball blieb liegen"
            RejectReason.IMPLAUSIBLE_SPEED -> "Schlag verworfen: unplausible Geschwindigkeit"
            RejectReason.WRONG_DIRECTION -> "Schlag verworfen: Schläger bewegte sich nicht Richtung Ziel"
        }
        errorListeners.forEach { it(text) }
    }
}

private fun round(v: Double, decimals: Int): Double {
    val f = Math.pow(10.0, decimals.toDouble())
    return Math.round(v * f) / f
}
