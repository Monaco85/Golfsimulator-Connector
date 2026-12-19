# golf-core – optischer Launch Monitor (Kern)

Reines Kotlin/JVM, keine Android-Abhängigkeit: läuft unverändert im Handy und in den Tests auf dem PC.
Ziel: Pendant zum Garmin R10 für **GSPro** – Schlägerkopf im Treffmoment filmen (Schaumstoffball im Garten),
daraus den Ballflug eines echten Golfballs berechnen und an den Simulator schicken.

```
Frames (240 fps) ──► camera_tracker ──► ClubMeasurement ──► flight_simulator ──► ShotEvent
   vision/ShotDetector                   (Speed, Pfad,        physics/FlightSimulator   │
                                          Face, Treffpunkt)                              ├─► session_state (Spieler, Schläger, Historie)
                                                                                         └─► connector/GsProConnector ──TCP 921──► GSPro
```

| Komponente | Paket | Aufgabe |
|---|---|---|
| camera_tracker | `vision` | Zustandsautomat IDLE → ARMED → IMPACT; Ball sperren, 2 Marker verfolgen, Werte aus den letzten 2–3 Frames vor dem Treffer |
| flight_simulator | `physics` | D-Plane-Abschlussbedingungen + RK4-Trajektorie (Schwerkraft, Luftwiderstand, Magnus), Aufprall und Ausrollen |
| session_state | `session` | Spieler (Multiplayer, Händigkeit), Schläger je Spieler, Schlaghistorie, Listener |
| connector | `connector` | `SimulatorConnector`-Schnittstelle, GSPro Open Connect (TCP, Port 921) |
| `LaunchMonitor` | Wurzel | verbindet alles; `attach(detector)` übernimmt die Händigkeit des aktiven Spielers |

## Koordinaten und Vorzeichen

Überall: **x = Richtung Ziel, z = rechts vom Ziel**, Winkel positiv = rechts.
Rechtshänder: Pfad > 0 = in-to-out, Face > 0 = offen, Seitendrall > 0 = Kurve nach rechts (Fade/Slice).
Treffpunkt: `impact_offset_mm` > 0 = Richtung Toe, < 0 = Richtung Heel.

## Bildverarbeitung

- **Marker:** zwei kontraststarke Punkte auf der Krone, 40 mm Abstand, **Verbindungslinie parallel zur Schlagfläche**,
  symmetrisch zur Schlagflächenmitte. Heel/Toe wird über die Händigkeit zugeordnet (`MarkerConfig.toeSign`).
  `markerToFaceMm` = Abstand Markerlinie → Schlagfläche (bitte am echten Schläger ausmessen).
- **Kalibrierung:** `Calibration.overhead(mmPerPixel, targetAngleRad)` für senkrechte Draufsicht oder
  `Calibration.fromQuad(...)` mit vier Mattenpunkten (Homographie) für leicht schräge Kameras.
- **Ball:** automatisch über eine „Rotanteil“-Ebene des Bildes (`Frame.redness`, z. B. aus der V-Ebene von YUV)
  oder per Antippen (`setManualBallPosition`).
- **Berechnung:** Treffzeitpunkt = Schlagfläche erreicht die Ballvorderkante (Interpolation zwischen den Frames).
  Speed/Pfad aus der Ausgleichsgeraden durch die Schlägermitte der letzten 2–3 Frames davor, Face aus der Markerlinie,
  Treffpunkt aus dem Versatz Ball ↔ Schlagflächenmitte entlang der Schlagfläche.
- Luftschläge (Schläger passiert den Ball, Ball bleibt liegen) werden als `WHIFF` verworfen.

**Physikalische Grenze:** Bei 240 fps und 80 mph (36 m/s) legt der Schlägerkopf pro Bild ~15 cm zurück.
Für drei Bilder vor dem Treffer muss das Bild vor dem Ball mindestens ~45 cm Anflugweg zeigen
(Zielrichtung entlang der langen Bildachse, Ball im hinteren Drittel).

## Ballflug

- Ballgeschwindigkeit = Kopfgeschwindigkeit × Smash-Faktor × Treffer-Abzug (quadratisch im Versatz, max. 40 % bei 40 mm)
- Starthöhenwinkel = 0,85 · dynamischer Loft + 0,15 · Angriffswinkel (Preset)
- Startrichtung = 0,8 · Face + 0,2 · Pfad
- Drallachse = atan(sin(Face−Pfad) / tan(Spin-Loft)); Gear-Effekt zusätzlich je mm Versatz
- Aerodynamik auf Trackman-Durchschnittswerte abgestimmt (Driver 275, 7-Eisen 172, PW 136 Yards Carry, ±3 %)
- Schläger-Presets: `ClubCatalog` (Codes wie bei GSPro: `DR`, `W3`, `I7`, `PW`, …) – alles Näherungswerte, bitte anpassen

## Tests

```
cd optical-launch-monitor
gradle :golf-core:test
```

31 Tests: synthetisch gerenderte 240-fps-Szenen mit bekannter Wahrheit (inkl. Rauschen, Linkshänder, gedrehte
Kamera, 120 fps, Luftschlag), Physik gegen Referenzweiten, GSPro-Protokoll gegen einen Fake-Server auf localhost,
und der komplette Weg Frame → Schlag → Simulator.

## Noch nicht gebaut / nicht geprüft

- **Android-App** (Camera2 mit 240 fps, Vorschau, Kalibrierung, Bedienung): fehlt noch. Ob das Handy 240 fps
  an Drittanbieter-Apps durchreicht (Camera2 „constrained high speed“), muss auf dem Gerät geprüft werden.
- Die Vision-Tests nutzen saubere, synthetische Bilder. Echte Bewegungsunschärfe, Linsenverzeichnung und die
  Höhe der Marker über der Matte (Parallaxe) sind nicht abgebildet.
- Das GSPro-Format ist nach der öffentlichen Open-Connect-Beschreibung nachgebaut, aber noch nicht gegen einen
  laufenden GSPro-Client getestet. Die Schlägercodes für Hybride können abweichen.
- Der Angriffswinkel ist ein Preset-Wert (von oben nicht messbar); GSPro bekommt `AngleOfAttack = 0`.
