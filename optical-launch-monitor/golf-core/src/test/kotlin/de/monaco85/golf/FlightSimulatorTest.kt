package de.monaco85.golf

import de.monaco85.golf.model.ClubCatalog
import de.monaco85.golf.model.ClubData
import de.monaco85.golf.model.Units
import de.monaco85.golf.physics.Environment
import de.monaco85.golf.physics.FlightSimulator
import de.monaco85.golf.physics.LaunchConditions
import de.monaco85.golf.physics.Vec3
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class FlightSimulatorTest {
    private val sim = FlightSimulator()

    private fun straight(speedMph: Double, offset: Double = 0.0) =
        ClubData(speedMph = speedMph, pathDeg = 0.0, faceAngleDeg = 0.0, impactOffsetMm = offset)

    @Test
    fun `Carry liegt im Bereich bekannter Trackman-Durchschnittswerte`() {
        // (Schläger, Ballgeschwindigkeit mph, Startwinkel, Backspin) -> erwarteter Carry in Yards ±5 %
        data class Ref(val ballMph: Double, val vla: Double, val spin: Double, val carryYd: Double)
        val refs = listOf(
            Ref(167.0, 10.9, 2686.0, 275.0), // Driver
            Ref(120.0, 16.3, 7097.0, 172.0), // 7-Eisen
            Ref(102.0, 24.2, 9304.0, 136.0), // Pitching Wedge
        )
        for (r in refs) {
            val flight = sim.simulate(LaunchConditions(Units.mphToMps(r.ballMph), r.vla, 0.0, r.spin, 0.0))
            val carry = Units.metersToYards(flight.carryM)
            assertTrue(abs(carry - r.carryYd) / r.carryYd < 0.05, "Carry $carry yd statt ${r.carryYd} yd bei ${r.ballMph} mph")
            assertTrue(flight.totalM > flight.carryM, "Ausrollen muss positiv sein")
            assertEquals(0.0, flight.trajectory.last().y, 1e-9)
        }
    }

    @Test
    fun `7-Eisen mit Beispiel-Schlaegerdaten ergibt plausible Ballwerte`() {
        val shot = sim.shot(ClubCatalog.require("I7"), ClubData(82.4, 2.1, -0.5, -4.0))
        val b = shot.ballData
        assertTrue(b.ballSpeedMph in 105.0..112.0, "Ballspeed ${b.ballSpeedMph}")
        assertTrue(b.launchAngleDeg in 16.0..20.0, "VLA ${b.launchAngleDeg}")
        assertTrue(b.backspinRpm in 6000.0..8000.0, "Backspin ${b.backspinRpm}")
        assertTrue(b.sidespinRpm < 0, "Face links vom Pfad -> Kurve nach links, war ${b.sidespinRpm}")
        assertTrue(b.carryYards in 135.0..165.0, "Carry ${b.carryYards}")
        assertTrue(b.totalYards > b.carryYards)
    }

    @Test
    fun `Startrichtung ist 80 Prozent Face und 20 Prozent Pfad`() {
        val l = sim.computeLaunch(ClubCatalog.require("I7"), ClubData(80.0, pathDeg = 5.0, faceAngleDeg = 2.0, impactOffsetMm = 0.0))
        assertEquals(0.8 * 2.0 + 0.2 * 5.0, l.launchDirectionDeg, 1e-9)
    }

    @Test
    fun `Face relativ zum Pfad bestimmt die Kurve`() {
        val club = ClubCatalog.require("I7")
        val fade = sim.computeLaunch(club, ClubData(80.0, pathDeg = 0.0, faceAngleDeg = 3.0, impactOffsetMm = 0.0))
        val draw = sim.computeLaunch(club, ClubData(80.0, pathDeg = 0.0, faceAngleDeg = -3.0, impactOffsetMm = 0.0))
        val straight = sim.computeLaunch(club, straight(80.0))
        assertTrue(fade.sidespinRpm > 100, "Fade ${fade.sidespinRpm}")
        assertEquals(-fade.sidespinRpm, draw.sidespinRpm, 1e-6)
        assertEquals(0.0, straight.sidespinRpm, 1e-9)

        val fadeFlight = sim.simulate(fade)
        val drawFlight = sim.simulate(draw)
        assertTrue(fadeFlight.lateralCarryM > 3, "Fade muss nach rechts landen: ${fadeFlight.lateralCarryM}")
        assertTrue(drawFlight.lateralCarryM < -3, "Draw muss nach links landen: ${drawFlight.lateralCarryM}")
        assertEquals(fadeFlight.lateralCarryM, -drawFlight.lateralCarryM, 0.05, "Flugbahn spiegelsymmetrisch")
    }

    @Test
    fun `Gear-Effekt Toe gleich Draw fuer Rechtshaender und umgekehrt fuer Linkshaender`() {
        val club = ClubCatalog.require("DR")
        val toe = ClubData(95.0, 0.0, 0.0, impactOffsetMm = 15.0)
        assertTrue(sim.computeLaunch(club, toe, rightHanded = true).sidespinRpm < -300)
        assertTrue(sim.computeLaunch(club, toe, rightHanded = false).sidespinRpm > 300)
        val heel = toe.copy(impactOffsetMm = -15.0)
        assertTrue(sim.computeLaunch(club, heel, rightHanded = true).sidespinRpm > 300)
    }

    @Test
    fun `Off-Center-Treffer kosten Ballgeschwindigkeit`() {
        val club = ClubCatalog.require("I7")
        val center = sim.computeLaunch(club, straight(80.0)).ballSpeedMps
        val off20 = sim.computeLaunch(club, straight(80.0, 20.0)).ballSpeedMps
        val off20heel = sim.computeLaunch(club, straight(80.0, -20.0)).ballSpeedMps
        val off40 = sim.computeLaunch(club, straight(80.0, 40.0)).ballSpeedMps
        assertTrue(off20 < center && off40 < off20)
        assertEquals(off20, off20heel, 1e-9)
        assertTrue(off20 / center in 0.90..0.99, "20 mm kosten ${(1 - off20 / center) * 100} %")
        assertEquals(Units.mphToMps(80.0) * club.smashFactor, center, 1e-9)
    }

    @Test
    fun `Schlaeger-Reihenfolge Loft hoeher bedeutet steiler und kuerzer`() {
        var lastCarry = Double.MAX_VALUE
        var lastVla = 0.0
        for (id in listOf("I5", "I6", "I7", "I8", "I9", "PW", "SW")) {
            val preset = ClubCatalog.require(id)
            // gleiche Schlägerkopfgeschwindigkeit, nur der Loft ändert sich
            val shot = sim.shot(preset, straight(80.0))
            assertTrue(shot.ballData.carryYards < lastCarry, "$id Carry ${shot.ballData.carryYards} nicht kürzer als zuvor")
            assertTrue(shot.ballData.launchAngleDeg > lastVla, "$id VLA nicht steiler")
            lastCarry = shot.ballData.carryYards
            lastVla = shot.ballData.launchAngleDeg
        }
    }

    @Test
    fun `Gegenwind verkuerzt, Rueckenwind verlaengert den Flug`() {
        val club = ClubCatalog.require("I7")
        val data = straight(82.0)
        val calm = FlightSimulator().shot(club, data).ballData.carryYards
        val head = FlightSimulator(Environment(wind = Vec3(-5.0, 0.0, 0.0))).shot(club, data).ballData.carryYards
        val tail = FlightSimulator(Environment(wind = Vec3(5.0, 0.0, 0.0))).shot(club, data).ballData.carryYards
        assertTrue(head < calm && calm < tail, "head=$head calm=$calm tail=$tail")
    }

    @Test
    fun `Flugbahn beginnt im Ursprung, steigt, faellt und hat gleichmaessige Abtastung`() {
        val shot = sim.shot(ClubCatalog.require("DR"), straight(95.0))
        val pts = shot.trajectory
        assertEquals(0.0, pts.first().x, 0.0)
        assertEquals(0.0, pts.first().y, 0.0)
        assertTrue(pts.maxOf { it.y } in 20.0..45.0, "Apex ${pts.maxOf { it.y }}")
        assertTrue(pts.all { it.y >= 0.0 })
        assertTrue(pts.size in 40..200, "Punkte: ${pts.size}")
    }
}
