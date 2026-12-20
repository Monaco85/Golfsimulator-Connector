# Handy-Schlagerkennung einrichten

Android-Quellcode liegt unter `android/`. Die signierte [Kamera-App](https://github.com/Monaco85/Golfsimulator-Connector/releases/tag/connector-cam-latest) einmal aus diesem Repository installieren. Der Update-Dialog benötigt einen Fine-grained GitHub-Token für **Golfsimulator-Connector** mit **Contents: Read-only**, solange das Repository privat ist.

1. Entpacke die Windows-ZIP vollständig und starte `Golfsimulator-Connector.exe` aus dem entpackten Ordner. Beim ersten Start kannst du die Einstellungen deines bisherigen Connectors übernehmen.
2. Im Hauptfenster des Connectors steht der Block **Handy-Schlagerkennung**; Änderungen gelten sofort. Erlaube die Handyverbindung, wähle den Balltyp und stelle **Aufnahmeauslöser** auf **Garmin R10** oder **Handykamera**. Den Verbindungscode findest du im selben Fenster.
3. Öffne **Golf Connector Kamera** unter Android 10 oder neuer. Verbinde Handy und PC mit demselben lokalen Netzwerk. Gib die IPv4-Adresse des PCs und den Verbindungscode ein.
4. Warte, bis der Connector das Handy als **aufnahmebereit** anzeigt. Tippe auf **Testclip**. Unten im Connector erscheint der letzte empfangene Clip.

## Bildrate und Belichtung

Für die Schlägerkopf-Auswertung brauchst du **240 fps / 720p**. Der Knopf **Modus** muss „240 fps / 720p“ zeigen, und in der Statuszeile muss „gemessen 240 fps“ stehen. Erscheint dort eine Warnung wie „NUR 120 fps“, tippe auf **Modus** oder lass das Handy abkühlen.

Mit **Belichtung** stellst du auto, −1 EV oder −2 EV ein. Weniger EV bedeutet eine kürzere Verschlusszeit und weniger Unschärfe, aber ein dunkleres Bild. Die Statuszeile zeigt die tatsächliche Verschlusszeit, z. B. „Verschluss 1/1000 s“. Ziel ist 1/1000 s oder kürzer. Gelingt das nicht, hilft mehr Licht auf Ball und Abschlagmatte am meisten. Tippe danach auf **Belichtung/Fokus sperren**, damit die Belichtung nicht pumpt, wenn du ins Bild trittst.

Prüfe die ersten Schläge am PC mit

```
python tools/schlaganalyse/schlag_check.py appdata/phone-shots ausgabe
```

Das Skript legt pro Schlag einen Kontaktbogen um den Treffmoment und `uebersicht.csv` an. Die Spalte `ballspur_d` ist die Länge des Ballstreifens direkt nach dem Treffer in Balldurchmessern. Kleinere Werte bedeuten schärfere Bilder.

## Debugger

Mit **Debugger** im Block „Handy-Schlagerkennung“ öffnet sich ein eigenes Fenster. Am besten lässt du es am Golf-PC beim Einrichten und Testen offen.

- **Live-Bild:** Oben siehst du jede verbundene Kamera mit ca. 5 Bildern pro Sekunde, solange das Fenster offen ist. Ein grüner Kreis zeigt den erkannten Ball. Darunter stehen Bildrate, Verschlusszeit, ISO, Fokus, Puffer, Temperatur und Schläger. Gelbe Warnungen erscheinen bei weniger als 240 fps, bei einem Verschluss länger als 1/1000 s oder bei einem sehr dunklen Bild.
- **Scharfstellen:** Ein Klick ins Live-Bild stellt die Kamera auf diese Stelle scharf, **Autofokus** stellt zurück.
- **Schläge:** Jeder neue Clip wird nach etwa einer Sekunde ausgewertet. Du siehst den Kontaktbogen um den Treffmoment (rote Linie = erkannter Ballstreifen) und daneben die Kamerawerte und die R10-Werte. Ältere Schläge wertest du per Klick aus, **Schlag neu auswerten** rechnet erneut.
- **Protokoll:** Unten stehen die Meldungen von Handy und Auswertung.

Die Ergebnisse liegen als `debug-hinten.jpg` und `debug-hinten.json` (bzw. `seitlich`) im Schlagordner.

## Garmin R10 als Auslöser

Wähle **Garmin R10 BT** als Launch Monitor und **Originalball** als Balltyp. Sobald der R10 einen Schlag meldet, sichert die App den Clip rückwirkend aus dem Kamerapuffer. Der Connector speichert den Clip und die originalen R10-Messwerte unter derselben Schlag-ID. Die R10-Messwerte laufen wie gewohnt zum Simulator.

## Handykamera als Auslöser

Stelle das Handy fest auf und richte es so aus, dass Ball und Schlägerkopf beim Ansprechen gut sichtbar sind. Tippe auf **Ansprechposition markieren**, dann auf die noch freie Stelle direkt hinter dem Ball, an der der Schlägerkopf stehen wird. Warte, bis die App zum Ansprechen auffordert. Halte den Schlägerkopf dort ruhig, bis der Kreis grün wird, und hole aus. Sobald der Kopf die markierte Stelle verlässt, sichert die App zwei Sekunden Vorlauf und sieben Sekunden nach dem Auslöser. Markiere die Stelle für jeden weiteren Schlag erneut. Die Vorschau-Erkennung reagiert auch, wenn der Schlägerkopf ohne Schlag aus dem markierten Bereich genommen wird.

Mit **Originalball** kann der Garmin R10 parallel Referenzwerte liefern. Bei einem eindeutigen anstehenden Kamera-Clip innerhalb von zwölf Sekunden hängt der Connector die Werte an dessen Schlag-ID. Teste mit jeweils einem Handy und einem Schlag zur selben Zeit. Der R10 löst in diesem Modus keinen Clip und keinen Simulatorschlag aus.

Die Dateien liegen unter `appdata/phone-shots`. Falls die Verbindung scheitert, prüfe die lokale PC-Adresse und die TCP-Ports 9300 und 8090. Erlaube den Netzwerkzugriff beim ersten Start für das private Netzwerk.

## Trainingsdaten aufnehmen und exportieren

1. Wähle **Garmin R10 BT** als Launch Monitor sowie **Originalball** und für die erste Messreihe **Garmin R10** als Aufnahmeauslöser. Verbinde den R10 und die Handy-App. Warte, bis das Handy im Connector als aufnahmebereit angezeigt wird.
2. Wähle den Schläger im Simulator oder trage unter **Hauptfenster → Handy-Schlagerkennung → Trainingsschläger** das tatsächlich verwendete Kürzel ein, z. B. `I7` oder `DR`. Einfacher geht es am Handy mit dem Knopf **Schläger**. Die Wahl am Handy hat Vorrang vor der PC-Einstellung, und der Connector zeigt sie in der Statuszeile an. Ein eingetragenes Kürzel muss beim Schlägerwechsel angepasst werden. Ist an beiden Stellen nichts gewählt, übernimmt der Connector den Simulator-Schläger. Putts über den R10 sind in dieser Aufnahmefunktion nicht vorgesehen.
3. Schlage einen Ball nach dem anderen und warte nach dem letzten Schlag, bis die Clips angekommen sind. Klicke **Trainingsdaten exportieren** und wähle einen Zielordner.

Der Export legt pro Schläger eine Datei wie `schlaeger-I7.jsonl` an. Jede Zeile enthält einen Schlag mit R10-Referenz und relativen Pfaden zu allen vorhandenen Kamera-Clips. Der Ordner `clips/` enthält die Videos. `uebersicht.json` zählt die Datensätze pro Schläger. In `zur-pruefung.jsonl` stehen Testclips, Luftballaufnahmen und Datensätze mit fehlenden Angaben samt Grund.

### Misshits erfassen

Wähle für eine Misshit-Messreihe **Handykamera** als Aufnahmeauslöser. Markiere am Handy die Ansprechposition wie oben beschrieben. So kann beim Rückschwung eine Aufnahme beginnen, auch wenn der R10 beim Treffer keine Messwerte liefert. Wenn die Kamera nicht ausgelöst hat, kannst du unmittelbar nach dem Schlag **Testclip** in der App antippen und prüfen, ob der Schlag im kurzen Vorlauf sichtbar ist.

Sobald der Clip angekommen ist, klicke im Connector **Misshit markieren**, wähle die Aufnahme aus und bestätige den tatsächlich benutzten Schläger. Über denselben Knopf kannst du den Schläger korrigieren oder die Markierung entfernen. Manuell bestätigte Misshits kommen auch ohne R10-Referenz in die Schlägerdatei und tragen das Feld `outcome: "misshit"`. Fehlende Messwerte stehen dort als `reference: null`.

Die Metadaten enthalten die Zeit des Auslösers im Clip. Der genaue Treffmoment bleibt als `impact_time_seconds: null` offen. Für die spätere Auswertung gemeinsam aufgenommene Kameraansichten einer Schlag-ID (`group_id`) im selben Trainings- oder Testsplit lassen. Für ein Modell, das auch Probeschwünge oder leere Szenen abweisen soll, brauchst du zusätzlich geprüfte Aufnahmen ohne Schlag.
