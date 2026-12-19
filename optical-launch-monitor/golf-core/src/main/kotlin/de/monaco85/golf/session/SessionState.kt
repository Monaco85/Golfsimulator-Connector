package de.monaco85.golf.session

import de.monaco85.golf.model.ClubCatalog
import de.monaco85.golf.model.ClubPreset
import de.monaco85.golf.model.ShotEvent

data class Player(
    val id: String,
    val name: String,
    val rightHanded: Boolean = true,
)

data class ShotRecord(
    val shotNumber: Int,
    val playerId: String,
    val event: ShotEvent,
)

/** Unveränderlicher Schnappschuss, z. B. für die UI. */
data class SessionSnapshot(
    val players: List<Player>,
    val activePlayer: Player?,
    val club: ClubPreset,
    val history: List<ShotRecord>,
)

interface SessionListener {
    fun onPlayersChanged(snapshot: SessionSnapshot) {}
    fun onActivePlayerChanged(player: Player?, snapshot: SessionSnapshot) {}
    fun onClubChanged(club: ClubPreset, snapshot: SessionSnapshot) {}
    fun onShotRecorded(record: ShotRecord, snapshot: SessionSnapshot) {}
}

/**
 * session_state: aktive Spieler (Multiplayer im Garten), gewählter Schläger je Spieler und Schlaghistorie.
 * Thread-sicher; Listener werden außerhalb der Sperre aufgerufen.
 */
class SessionState(initialClubId: String = "I7") {
    private val lock = Any()
    private val players = ArrayList<Player>()
    private val clubByPlayer = HashMap<String, String>()
    private val history = ArrayList<ShotRecord>()
    private val listeners = java.util.concurrent.CopyOnWriteArrayList<SessionListener>()
    private var activeId: String? = null
    private var nextShotNumber = 1
    private var nextPlayerNumber = 1
    private val defaultClubId: String = ClubCatalog.require(initialClubId).id

    fun addListener(l: SessionListener) { listeners += l }
    fun removeListener(l: SessionListener) { listeners -= l }

    fun addPlayer(name: String, rightHanded: Boolean = true): Player {
        require(name.isNotBlank()) { "Name darf nicht leer sein" }
        val (player, snap, becameActive) = synchronized(lock) {
            val p = Player("p${nextPlayerNumber++}", name.trim(), rightHanded)
            players += p
            val first = activeId == null
            if (first) activeId = p.id
            Triple(p, snapshotLocked(), first)
        }
        listeners.forEach { it.onPlayersChanged(snap) }
        if (becameActive) listeners.forEach { it.onActivePlayerChanged(player, snap) }
        return player
    }

    fun removePlayer(id: String) {
        val result = synchronized(lock) {
            if (!players.removeAll { it.id == id }) return
            clubByPlayer.remove(id)
            val activeRemoved = activeId == id
            if (activeRemoved) activeId = players.firstOrNull()?.id
            Triple(activeRemoved, snapshotLocked(), players.firstOrNull { it.id == activeId })
        }
        listeners.forEach { it.onPlayersChanged(result.second) }
        if (result.first) listeners.forEach { it.onActivePlayerChanged(result.third, result.second) }
    }

    fun selectPlayer(id: String) {
        val (player, snap) = synchronized(lock) {
            val p = players.firstOrNull { it.id == id } ?: throw IllegalArgumentException("Unbekannter Spieler: $id")
            if (activeId == id) return
            activeId = id
            p to snapshotLocked()
        }
        listeners.forEach { it.onActivePlayerChanged(player, snap) }
    }

    /** Wechselt reihum zum nächsten Spieler (z. B. nach jedem Schlag im Multiplayer). */
    fun nextPlayer(): Player? {
        val next = synchronized(lock) {
            if (players.isEmpty()) return null
            val idx = players.indexOfFirst { it.id == activeId }
            players[(idx + 1) % players.size]
        }
        selectPlayer(next.id)
        return next
    }

    /** Wählt den Schläger des aktiven Spielers. */
    fun selectClub(clubId: String): ClubPreset {
        val club = ClubCatalog.require(clubId)
        val snap = synchronized(lock) {
            clubByPlayer[activeId ?: NO_PLAYER] = club.id
            snapshotLocked()
        }
        listeners.forEach { it.onClubChanged(club, snap) }
        return club
    }

    fun recordShot(event: ShotEvent): ShotRecord {
        val (record, snap) = synchronized(lock) {
            val r = ShotRecord(nextShotNumber++, activeId ?: NO_PLAYER, event)
            history += r
            r to snapshotLocked()
        }
        listeners.forEach { it.onShotRecorded(record, snap) }
        return record
    }

    fun clearHistory() = synchronized(lock) { history.clear(); nextShotNumber = 1 }

    fun snapshot(): SessionSnapshot = synchronized(lock) { snapshotLocked() }

    val activePlayer: Player? get() = synchronized(lock) { players.firstOrNull { it.id == activeId } }
    val club: ClubPreset get() = synchronized(lock) { currentClubLocked() }

    private fun currentClubLocked(): ClubPreset =
        ClubCatalog.require(clubByPlayer[activeId ?: NO_PLAYER] ?: defaultClubId)

    private fun snapshotLocked() = SessionSnapshot(
        players = players.toList(),
        activePlayer = players.firstOrNull { it.id == activeId },
        club = currentClubLocked(),
        history = history.toList(),
    )

    private companion object {
        const val NO_PLAYER = "_none"
    }
}
