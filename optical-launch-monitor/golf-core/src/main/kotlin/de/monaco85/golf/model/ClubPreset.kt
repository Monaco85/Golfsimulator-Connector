package de.monaco85.golf.model

enum class ClubType { DRIVER, WOOD, HYBRID, IRON, WEDGE }

/**
 * Schläger-Preset für die Ballflug-Berechnung.
 *
 * Alle Werte sind Näherungen für Amateur-Schwünge und bewusst Parameter, die man
 * nachjustieren kann. Winkelkonvention überall: positiv = rechts vom Ziel.
 *
 * @property id kurzer Code, entspricht den Codes von GSPro ("DR", "W3", "I7", "PW" ...)
 * @property loftDeg statischer Loft
 * @property smashFactor Ballgeschwindigkeit / Schlägerkopfgeschwindigkeit bei mittigem Treffer
 * @property deloftDeg Verringerung des Lofts durch Schaftneigung beim Treffen
 *   (negativ = zusätzlicher dynamischer Loft, z. B. beim Driver mit positivem Angriffswinkel)
 * @property attackAngleDeg typischer Angriffswinkel (Kamera von oben kann ihn nicht messen)
 * @property backspinRpm typischer Backspin bei [referenceClubSpeedMph]
 * @property referenceClubSpeedMph Schlägerkopfgeschwindigkeit, auf die [backspinRpm] zutrifft
 * @property gearRpmPerMm Gear-Effekt: zusätzlicher Seitendrall je mm Abstand von der Schlagflächenmitte
 */
data class ClubPreset(
    val id: String,
    val name: String,
    val type: ClubType,
    val loftDeg: Double,
    val smashFactor: Double,
    val deloftDeg: Double,
    val attackAngleDeg: Double,
    val backspinRpm: Double,
    val referenceClubSpeedMph: Double,
    val gearRpmPerMm: Double,
) {
    /** Loft, mit dem der Ball tatsächlich getroffen wird. */
    val dynamicLoftDeg: Double get() = loftDeg - deloftDeg

    /** Dynamischer Loft minus Angriffswinkel: bestimmt Backspin und Seitendrall-Neigung. */
    val spinLoftDeg: Double get() = dynamicLoftDeg - attackAngleDeg
}

object ClubCatalog {
    val all: List<ClubPreset> = listOf(
        //             id    name         type              loft  smash deloft aoa   spin   refMph gear
        ClubPreset("DR", "Driver",     ClubType.DRIVER,  10.5, 1.45, -2.5,  3.0, 2500.0, 100.0, 35.0),
        ClubPreset("W3", "3-Holz",     ClubType.WOOD,    15.0, 1.41,  2.0, -1.0, 3600.0,  95.0, 30.0),
        ClubPreset("W5", "5-Holz",     ClubType.WOOD,    18.0, 1.38,  3.0, -2.0, 4300.0,  90.0, 28.0),
        ClubPreset("H3", "Hybrid",     ClubType.HYBRID,  21.0, 1.35,  4.0, -2.5, 4700.0,  87.0, 20.0),
        ClubPreset("I4", "4-Eisen",    ClubType.IRON,    24.0, 1.35,  8.0, -2.5, 4800.0,  85.0, 10.0),
        ClubPreset("I5", "5-Eisen",    ClubType.IRON,    27.0, 1.34,  9.0, -3.0, 5500.0,  83.0, 9.0),
        ClubPreset("I6", "6-Eisen",    ClubType.IRON,    30.0, 1.34, 10.0, -3.5, 6200.0,  81.5, 8.0),
        ClubPreset("I7", "7-Eisen",    ClubType.IRON,    34.0, 1.33, 12.0, -4.0, 7000.0,  80.0, 8.0),
        ClubPreset("I8", "8-Eisen",    ClubType.IRON,    38.0, 1.31, 13.5, -4.5, 7800.0,  78.0, 7.0),
        ClubPreset("I9", "9-Eisen",    ClubType.IRON,    42.0, 1.28, 15.0, -5.0, 8400.0,  76.0, 6.0),
        ClubPreset("PW", "Pitching Wedge", ClubType.WEDGE, 46.0, 1.25, 17.0, -5.0, 9000.0,  74.0, 5.0),
        ClubPreset("GW", "Gap Wedge",   ClubType.WEDGE,   50.0, 1.23, 18.0, -5.5, 9500.0,  72.0, 4.0),
        ClubPreset("SW", "Sand Wedge",  ClubType.WEDGE,   54.0, 1.20, 20.0, -5.5, 9800.0,  70.0, 4.0),
        ClubPreset("LW", "Lob Wedge",   ClubType.WEDGE,   58.0, 1.18, 22.0, -5.5, 10000.0, 68.0, 3.0),
    )

    private val byId = all.associateBy { it.id }

    fun find(id: String): ClubPreset? = byId[id.uppercase()]
    fun require(id: String): ClubPreset = find(id) ?: throw IllegalArgumentException("Unbekannter Schläger: $id")
}
