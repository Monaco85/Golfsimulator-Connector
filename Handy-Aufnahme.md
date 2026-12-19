# Handy-Schlagerkennung einrichten

1. Entpacke die Windows-ZIP vollständig und starte `Golfsimulator-Connector.exe` aus dem entpackten Ordner. Beim ersten Start kannst du die Einstellungen deines bisherigen Connectors übernehmen.
2. Öffne im Connector **Settings → Handy-Schlagerkennung**. Erlaube die Handyverbindung und wähle **Originalball** oder **Luftball**. Speichere die Einstellungen. Den Verbindungscode findest du im selben Fenster.
3. Öffne **Golf Connector Kamera** unter Android 10 oder neuer. Verbinde Handy und PC mit demselben lokalen Netzwerk. Gib die IPv4-Adresse des PCs und den Verbindungscode ein.
4. Warte, bis der Connector das Handy als **aufnahmebereit** anzeigt. Tippe auf **Testclip**. Unten im Connector erscheint der letzte empfangene Clip.

## Originalball mit Garmin R10

Wähle **Garmin R10 BT** als Launch Monitor und **Originalball** als Balltyp. Sobald der R10 einen Schlag meldet, sichert die App den Clip rückwirkend aus dem Kamerapuffer. Der Connector speichert den Clip und die originalen R10-Messwerte unter derselben Schlag-ID. Die R10-Messwerte laufen wie gewohnt zum Simulator.

## Luftball mit Kamera

Wähle **Luftball**. Stelle das Handy fest auf und bringe den ruhenden Ball mit etwas Abstand zum Bildrand ins Bild. Tippe auf **Ball markieren**, dann auf die Ballmitte. Warte auf den grünen Kreis, bevor du schlägst. Die App speichert einen Clip, wenn sich das Bild am Ball über mehrere Vorschaubilder ändert. Markiere den Ball für jeden weiteren Schlag erneut. Die Clips dienen der Auswertung und Kalibrierung.

Die Dateien liegen unter `appdata/phone-shots`. Falls die Verbindung scheitert, prüfe die lokale PC-Adresse und die TCP-Ports 9300 und 8090. Erlaube den Netzwerkzugriff beim ersten Start für das private Netzwerk.
