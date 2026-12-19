package de.monaco85.golf.connector

import java.io.IOException
import java.net.InetSocketAddress
import java.net.Socket

/**
 * Verbindet sich per TCP mit GSPro (Open Connect, Standardport 921) und schickt Schläge.
 * Der Leser-Thread wertet Antworten aus (Schlägerwechsel, Spielerdaten).
 */
class GsProConnector(
    private val host: String,
    private val port: Int = GsProProtocol.DEFAULT_PORT,
    private val deviceId: String = "DIY Optical Launch Monitor",
    private val connectTimeoutMs: Int = 3000,
) : SimulatorConnector {

    @Volatile override var listener: ConnectorListener? = null
    @Volatile override var state: ConnectionState = ConnectionState.DISCONNECTED
        private set

    private val writeLock = Any()
    @Volatile private var socket: Socket? = null
    private var reader: Thread? = null

    override fun connect() {
        if (state == ConnectionState.CONNECTED || state == ConnectionState.CONNECTING) return
        setState(ConnectionState.CONNECTING, null)
        try {
            val s = Socket()
            s.tcpNoDelay = true
            s.connect(InetSocketAddress(host, port), connectTimeoutMs)
            socket = s
            reader = Thread({ readLoop(s) }, "gspro-reader").apply { isDaemon = true; start() }
            setState(ConnectionState.CONNECTED, "$host:$port")
        } catch (e: IOException) {
            setState(ConnectionState.FAILED, e.message)
            throw e
        }
    }

    override fun sendShot(message: ShotMessage) = send(GsProProtocol.encodeShot(deviceId, message))

    override fun sendReadiness(ready: Boolean, ballDetected: Boolean) =
        send(GsProProtocol.encodeReadiness(deviceId, ready, ballDetected))

    private fun send(json: String) {
        val s = socket ?: throw IOException("Nicht mit GSPro verbunden")
        try {
            synchronized(writeLock) {
                s.getOutputStream().apply { write(json.toByteArray(Charsets.UTF_8)); flush() }
            }
        } catch (e: IOException) {
            setState(ConnectionState.FAILED, e.message)
            throw e
        }
    }

    private fun readLoop(s: Socket) {
        val framer = JsonObjectFramer()
        val buf = ByteArray(4096)
        try {
            val input = s.getInputStream()
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                for (json in framer.feed(String(buf, 0, n, Charsets.UTF_8))) handle(json)
            }
            if (socket === s) setState(ConnectionState.DISCONNECTED, "Verbindung vom Simulator beendet")
        } catch (e: IOException) {
            if (socket === s) setState(ConnectionState.FAILED, e.message)
        }
    }

    private fun handle(json: String) {
        val r = GsProProtocol.parseResponse(json) ?: return
        val l = listener ?: return
        l.onShotAcknowledged(r.code, r.message)
        if (r.rightHanded != null || r.distanceToTarget != null) l.onPlayerInfo(r.rightHanded, r.distanceToTarget)
        r.clubCode?.let { l.onClubRequested(it) }
    }

    private fun setState(newState: ConnectionState, detail: String?) {
        state = newState
        listener?.onConnectionState(newState, detail)
    }

    override fun close() {
        val s = socket
        socket = null
        try { s?.close() } catch (_: IOException) {}
        state = ConnectionState.DISCONNECTED
        listener?.onConnectionState(ConnectionState.DISCONNECTED, null)
    }
}
