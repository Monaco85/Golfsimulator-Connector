# Handy-Schlagerkennung einrichten

Android-Quellcode liegt unter `android/`. Die signierte [Kamera-App](https://github.com/Monaco85/Golfsimulator-Connector/releases/tag/connector-cam-latest) einmal aus diesem Repository installieren. Der Update-Dialog benötigt einen Fine-grained GitHub-Token für **Golfsimulator-Connector** mit **Contents: Read-only**, solange das Repository privat ist.

1. Entpacke die Windows-ZIP vollständig und starte `Golfsimulator-Connector.exe` aus dem entpackten Ordner. Beim ersten Start kannst du die Einstellungen deines bisherigen Connectors übernehmen.
2. Öffne im Connector **Settings → Handy-Schlagerkennung**. Erlaube die Handyverbindung, wähle den Balltyp und stelle **Aufnahmeauslöser** auf **Garmin R10** oder **Handykamera**. Den Verbindungscode findest du im selben Fenster.
3. Öffne **Golf Connector Kamera** unter Android 10 oder neuer. Verbinde Handy und PC mit demselben lokalen Netzwerk. Gib die IPv4-Adresse des PCs und den Verbindungscode ein.
4. Warte, bis der Connector das Handy als **aufnahmebereit** anzeigt. Tippe auf **Testclip**. Unten im Connector erscheint der letzte empfangene Clip.

## Garmin R10 als Auslöser

Wähle **Garmin R10 BT** als Launch Monitor und **Originalball** als Balltyp. Sobald der R10 einen Schlag meldet, sichert die App den Clip rückwirkend aus dem Kamerapuffer. Der Connector speichert den Clip und die originalen R10-Messwerte unter derselben Schlag-ID. Die R10-Messwerte laufen wie gewohnt zum Simulator.

## Handykamera als Auslöser

Stelle das Handy fest auf und richte es so aus, dass Ball und Schlägerkopf beim Ansprechen gut sichtbar sind. Tippe auf **Ansprechposition markieren**, dann auf die noch freie Stelle direkt hinter dem Ball, an der der Schlägerkopf stehen wird. Warte, bis die App zum Ansprechen auffordert. Halte den Schlägerkopf dort ruhig, bis der Kreis grün wird, und hole aus. Sobald der Kopf die markierte Stelle verlässt, sichert die App zwei Sekunden Vorlauf und sieben Sekunden nach dem Auslöser. Markiere die Stelle für jeden weiteren Schlag erneut. Die Vorschau-Erkennung reagiert auch, wenn der Schlägerkopf ohne Schlag aus dem markierten Bereich genommen wird.

Mit **Originalball** kann der Garmin R10 parallel Referenzwerte liefern. Bei einem eindeutigen anstehenden Kamera-Clip innerhalb von zwölf Sekunden hängt der Connector die Werte an dessen Schlag-ID. Teste mit jeweils einem Handy und einem Schlag zur selben Zeit. Der R10 löst in diesem Modus keinen Clip und keinen Simulatorschlag aus.

Die Dateien liegen unter `appdata/phone-shots`. Falls die Verbindung scheitert, prüfe die lokale PC-Adresse und die TCP-Ports 9300 und 8090. Erlaube den Netzwerkzugriff beim ersten Start für das private Netzwerk.
