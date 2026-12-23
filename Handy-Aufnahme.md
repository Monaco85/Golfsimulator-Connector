# Handy-Schlagerkennung einrichten

Android-Quellcode liegt unter `android/`. Die signierte [Kamera-App](https://github.com/Monaco85/Golfsimulator-Connector/releases/tag/connector-cam-latest) einmal aus diesem Repository installieren. Der Update-Dialog benötigt einen Fine-grained GitHub-Token für **Golfsimulator-Connector** mit **Contents: Read-only**, solange das Repository privat ist.

1. Entpacke die Windows-ZIP vollständig und starte `Golfsimulator-Connector.exe` aus dem entpackten Ordner. Beim ersten Start kannst du Einstellungen und Handyschläge deines bisherigen Connectors übernehmen.
2. Links auf der Hauptseite **Schläge** steht der Block **Handy**; Änderungen gelten sofort. Erlaube die Handyverbindung, wähle den Balltyp und stelle **Aufnahmeauslöser** auf **Garmin R10** oder **Handykamera**. Den Verbindungscode findest du im selben Fenster.
3. Öffne **Golf Connector Kamera** unter Android 10 oder neuer. Verbinde Handy und PC mit demselben lokalen Netzwerk. Gib die IPv4-Adresse des PCs und den Verbindungscode ein.
4. Warte, bis der Connector das Handy als **aufnahmebereit** anzeigt. Tippe auf **Testclip**. Der Clip erscheint nach einigen Sekunden auf der Hauptseite.

## Simulator wählen

Auf der Hauptseite wählst du links im Block **Simulator** zwischen **The Clubhouse** und **GSPro**. Der Connector lädt die passenden Einstellungen und verbindet sich mit dem gewählten Simulator. Jeder Simulator behält seine eigenen Werte für Adresse, Port, Fenstertitel und Programmpfad.

- **The Clubhouse:** Das Spiel öffnet seinen Anschluss selbst. Ein Fenster „APIv1 Connect“ ist nicht nötig.
- **GSPro:** Der Connector verbindet sich, sobald das Fenster „APIv1 Connect“ offen ist.
- Beide nutzen Port 921. Lass deshalb nur einen der beiden Simulatoren laufen.
- Der Connector startet den gewählten Simulator beim Programmstart mit, wenn in den Einstellungen der automatische Start eingeschaltet und die Programmdatei eingetragen ist. Findet er sie nicht selbst, wähle sie dort aus.
- **Standardwerte** in den Einstellungen setzt die Felder des gewählten Simulators zurück.

## Bildrate und Belichtung

Für die Schlägerkopf-Auswertung brauchst du **240 fps / 720p**. Der Knopf **Modus** muss „240 fps / 720p“ zeigen, und in der Statuszeile muss „gemessen 240 fps“ stehen. Erscheint dort eine Warnung wie „NUR 120 fps“, tippe auf **Modus** oder lass das Handy abkühlen.

Mit **Belichtung** stellst du auto, −1 EV oder −2 EV ein. Weniger EV bedeutet eine kürzere Verschlusszeit und weniger Unschärfe, aber ein dunkleres Bild. Die Statuszeile zeigt die tatsächliche Verschlusszeit, z. B. „Verschluss 1/1000 s“. Ziel ist 1/1000 s oder kürzer. Gelingt das nicht, hilft mehr Licht auf Ball und Abschlagmatte am meisten. Tippe danach auf **Belichtung/Fokus sperren**, damit die Belichtung nicht pumpt, wenn du ins Bild trittst.

Prüfe die ersten Schläge am PC mit

```
python tools/schlaganalyse/schlag_check.py appdata/phone-shots ausgabe
```

Das Skript legt pro Schlag einen Kontaktbogen um den Treffmoment und `uebersicht.csv` an. Dieselbe Auswertung läuft im Connector automatisch.

## Schläge ansehen und vergleichen

Jeder neue Clip wird automatisch ausgewertet und auf der Seite **Schläge** gezeigt.

- **Live-Bild:** Links siehst du die verbundene Kamera mit Bildrate, Verschlusszeit, ISO, Fokus und Helligkeit. Gelb steht dort, was die Auswertung stört. Ein Klick ins Bild stellt die Kamera auf diese Stelle scharf.
- **Video:** Abspielen in Zeitlupe, bildweise mit ◀ ▶ oder den Pfeiltasten, **Treffer** springt zum Treffmoment. Blau ist der ruhende Ball, gold der Schlägerkopf mit seiner Bahn, rot der abfliegende Ball. **Drehen** und **Hell** ändern nur die Ansicht.
- **Vergleich:** Rechts stehen R10-Wert, Modellwert und Abweichung. Graue Modellwerte sind noch nicht belastbar, goldene haben die Prüfung bestanden. Bei seitlicher Kamera kommt die Spalte **Direkt** dazu: aus dem Bild gemessen, der Ball dient als Maßstab. Sie stimmt nur, wenn die Kamera waagerecht und im rechten Winkel zur Ziellinie steht.
- **Angaben:** Schläger, Balltyp, Notiz und Misshit lassen sich nachträglich ändern. Mit **Zum Lernen verwenden** nimmst du einen Schlag aus dem Training heraus.

## Korrigieren und nachlernen

1. Wähle **Kopf** und klicke in den Bildern vor dem Treffer die Mitte des Schlägerkopfs an. Die Ansicht springt nach jedem Klick ein Bild weiter. **Punkt weg** entfernt einen falschen Punkt.
2. Liegt der Treffmoment falsch, gehe zum ersten Bild nach dem Treffer und klicke **Treffer hier**. **Ball** und **Ballflug** setzen den ruhenden und den abfliegenden Ball. Findet die Automatik den Ball nicht, hilft ein gesetzter Ball auch bei den folgenden Clips.
3. Stimmen die goldenen Punkte schon, genügt **✓ Stimmt**.
4. Nach mindestens drei geprüften Schlägen klicke **Neu lernen**. Das Modell sucht den Schlägerkopf danach in allen Schlägen neu und rechnet die Vorhersage der R10-Werte neu.

Die Seite **Modell** zeigt, wie weit das Modell bei Schlägen danebenliegt, die es nicht kennt, und vergleicht das mit dem Raten des Durchschnitts. Nur wenn es deutlich besser ist, steht dort „brauchbar“. Unter 15 Schlägen steht dort immer „zu wenig Schläge“, ab etwa 30 wird das Urteil belastbar. Nimm dafür verschieden schnelle Schläge auf. Nach einem Umbau der Kamera passen die alten Schläge nicht mehr dazu, dann nimm sie aus dem Training heraus.

Video und R10-Werte bleiben immer unverändert. Korrekturen stehen im Schlagordner in `marken-<kamera>.json`, Messungen in `messung-<kamera>.json`, das Modell in `phone-shots/handy-modell.json`.

## Garmin R10 als Auslöser

Wähle **Garmin R10 BT** als Launch Monitor und **Originalball** als Balltyp. Sobald der R10 einen Schlag meldet, sichert die App den Clip rückwirkend aus dem Kamerapuffer. Der Connector speichert den Clip und die originalen R10-Messwerte unter derselben Schlag-ID. Die R10-Messwerte laufen wie gewohnt zum Simulator.

## Handykamera als Auslöser

Stelle das Handy fest auf und richte es so aus, dass Ball und Schlägerkopf beim Ansprechen gut sichtbar sind. Tippe auf **Ansprechposition markieren**, dann auf die noch freie Stelle direkt hinter dem Ball, an der der Schlägerkopf stehen wird. Warte, bis die App zum Ansprechen auffordert. Halte den Schlägerkopf dort ruhig, bis der Kreis grün wird, und hole aus. Sobald der Kopf die markierte Stelle verlässt, sichert die App zwei Sekunden Vorlauf und sieben Sekunden nach dem Auslöser. Markiere die Stelle für jeden weiteren Schlag erneut. Die Vorschau-Erkennung reagiert auch, wenn der Schlägerkopf ohne Schlag aus dem markierten Bereich genommen wird.

Mit **Originalball** kann der Garmin R10 parallel Referenzwerte liefern. Bei einem eindeutigen anstehenden Kamera-Clip innerhalb von zwölf Sekunden hängt der Connector die Werte an dessen Schlag-ID. Teste mit jeweils einem Handy und einem Schlag zur selben Zeit. Der R10 löst in diesem Modus keinen Clip und keinen Simulatorschlag aus.

Die Dateien liegen unter `appdata/phone-shots`. Falls die Verbindung scheitert, prüfe die lokale PC-Adresse und die TCP-Ports 9300 und 8090. Erlaube den Netzwerkzugriff beim ersten Start für das private Netzwerk.

### Mit Kamerawerten spielen

Im Modus **Handykamera** kann der Connector die Modellwerte als Schlag an The Clubhouse schicken, zum Beispiel für Luftbälle, die der R10 nicht misst. Setze dazu links im Block **Handy** den Haken bei **Kamerawerte an den Simulator senden**. Ab Werk ist er aus.

- Ein Schlag geht nur raus, wenn Ballgeschwindigkeit, Abflugwinkel, Richtung und Spin auf der Seite **Modell** alle „brauchbar“ sind und je mindestens drei Lernschläge mit dem aktuellen Schläger enthalten. Unter dem Haken steht, was noch fehlt. Nach dem Update einmal **Neu lernen** klicken, damit das Modell die Schläger kennt.
- Gelernt wird aus Originalbällen mit R10-Werten. Beim Luftball schätzt das Modell also, wie ein Originalball mit diesem Schwung geflogen wäre.
- Die Spinachse lernt das Modell nicht. Der Ball fliegt deshalb ohne Kurve.
- Der Ball startet im Spiel erst, wenn der Clip angekommen und ausgewertet ist. Die App nimmt nach dem Ausholen noch sieben Sekunden auf, dazu kommen Übertragung und Auswertung. Clips, die später als 30 Sekunden nach dem Ausholen fertig sind, lösen keinen Ball mehr aus.
- Testclips und Putts zählen nicht, und spielt der Golfsensor, geht nur er an den Simulator. Jeder Schlag wird höchstens einmal gesendet, auch wenn du ihn später korrigierst. Im Ausgabefenster steht, was gesendet wurde oder warum nicht.

## Trainingsdaten aufnehmen und exportieren

1. Wähle **Garmin R10 BT** als Launch Monitor sowie **Originalball** und für die erste Messreihe **Garmin R10** als Aufnahmeauslöser. Verbinde den R10 und die Handy-App. Warte, bis das Handy im Connector als aufnahmebereit angezeigt wird.
2. Wähle den Schläger im Simulator oder trage unter **Schläge → Handy → Trainingsschläger** das tatsächlich verwendete Kürzel ein, z. B. `I7` oder `DR`. Einfacher geht es am Handy mit dem Knopf **Schläger**. Die Wahl am Handy hat Vorrang vor der PC-Einstellung, und der Connector zeigt sie in der Statuszeile an. Ein eingetragenes Kürzel muss beim Schlägerwechsel angepasst werden. Ist an beiden Stellen nichts gewählt, übernimmt der Connector den Simulator-Schläger. Putts über den R10 sind in dieser Aufnahmefunktion nicht vorgesehen.
3. Schlage einen Ball nach dem anderen und warte nach dem letzten Schlag, bis die Clips angekommen sind. Klicke auf der Seite **Modell** auf **Trainingsdaten exportieren** und wähle einen Zielordner.

Der Export legt pro Schläger eine Datei wie `schlaeger-I7.jsonl` an. Jede Zeile enthält einen Schlag mit R10-Referenz und relativen Pfaden zu allen vorhandenen Kamera-Clips. Der Ordner `clips/` enthält die Videos. `uebersicht.json` zählt die Datensätze pro Schläger. In `zur-pruefung.jsonl` stehen Testclips, Luftballaufnahmen und Datensätze mit fehlenden Angaben samt Grund.

### Misshits erfassen

Wähle für eine Misshit-Messreihe **Handykamera** als Aufnahmeauslöser. Markiere am Handy die Ansprechposition wie oben beschrieben. So kann beim Rückschwung eine Aufnahme beginnen, auch wenn der R10 beim Treffer keine Messwerte liefert. Wenn die Kamera nicht ausgelöst hat, kannst du unmittelbar nach dem Schlag **Testclip** in der App antippen und prüfen, ob der Schlag im kurzen Vorlauf sichtbar ist.

Sobald der Clip angekommen ist, wähle ihn auf der Seite **Schläge** aus, stelle den tatsächlich benutzten Schläger ein und setze den Haken bei **Misshit**. Manuell bestätigte Misshits kommen auch ohne R10-Referenz in die Schlägerdatei und tragen das Feld `outcome: "misshit"`. Fehlende Messwerte stehen dort als `reference: null`.

Die Metadaten enthalten die Zeit des Auslösers im Clip. Der genaue Treffmoment bleibt als `impact_time_seconds: null` offen. Für die spätere Auswertung gemeinsam aufgenommene Kameraansichten einer Schlag-ID (`group_id`) im selben Trainings- oder Testsplit lassen. Für ein Modell, das auch Probeschwünge oder leere Szenen abweisen soll, brauchst du zusätzlich geprüfte Aufnahmen ohne Schlag.
