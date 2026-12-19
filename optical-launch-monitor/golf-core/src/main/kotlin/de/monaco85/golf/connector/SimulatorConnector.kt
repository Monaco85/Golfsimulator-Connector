package de.monaco85.golf.connector

import de.monaco85.golf.model.ClubData
import de.monaco85.golf.model.SimulatedBallData

enum class ConnectionState { DISCONNECTED, CONNECTING, CONNECTED, FAILED }

/** Alles, was ein Golfsimulator pro Schlag braucht. */
data class ShotMessage(
    val shotNumber: Int,
    val ball: SimulatedBallData,
    val club: ClubData,
)

/** Rückmeldungen des Simulators an das Launch-Monitor-System. */
interface ConnectorListener {
    fun onConnectionState(state: ConnectionState, detail: String? = null) {}

    /** Der Simulator hat einen Schlägerwechsel verlangt, z. B. GSPro-Code "DR", "I7", "PW". */
    fun onClubRequested(clubCode: String) {}

    /** Der Simulator meldet den aktiven Spieler (falls er das tut). */
    fun onPlayerInfo(handedRight: Boolean?, distanceToTarget: Double?) {}

    /** Antwort des Simulators auf einen gesendeten Schlag. */
    fun onShotAcknowledged(code: Int, message: String) {}
}

/** Gemeinsame Schnittstelle für alle Simulator-Anbindungen (GSPro, später ggf. weitere). */
interface SimulatorConnector : AutoCloseable {
    var listener: ConnectorListener?
    val state: ConnectionState

    fun connect()
    fun sendShot(message: ShotMessage)

    /** Meldet, ob der Launch Monitor schussbereit ist (Ball erkannt, Kamera läuft). */
    fun sendReadiness(ready: Boolean, ballDetected: Boolean)
}
