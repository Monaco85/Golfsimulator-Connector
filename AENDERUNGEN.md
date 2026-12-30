# Änderungen an The Clubconnector

Diese Fassung wurde von Monaco85 auf Basis von [springbok/MLM2PRO-GSPro-Connector](https://github.com/springbok/MLM2PRO-GSPro-Connector) weiterentwickelt. Ausgangspunkt war Version 1.04.51, Commit `6d503e6`. Die Lizenz des Connectors ist GNU GPL Version 3. Der vollständige Lizenztext steht in [LICENSE](LICENSE).

## 18. Dezember 2026

- Für den lokalen Golfsimulator beim GC Bruchsal angepasst. Erststart-Dialog zum Übernehmen vorhandener Einstellungen und Hilfen zum Simulatorstart hinzugefügt.
- Garmin R10 per Bluetooth und Webcam-Putten als Vorgaben eingerichtet. Verbindungs- und Schlagtests für den Simulator ergänzt.
- Anzeigen auf „Golfsimulator“ umgestellt und beim automatischen Start mehr Zeit für die Platzwahl gegeben.

## 19. Dezember 2026

- Handyverbindung im lokalen Netzwerk mit Kopplungscode, Balltypen Originalball und Luftball sowie Upload von MP4-Clips hinzugefügt.
- R10-Referenzwerte und Hochgeschwindigkeitsclips unter derselben Schlag-ID gespeichert. Auslöser zwischen Garmin R10 und Handykamera wählbar gemacht.
- In der Android-App die Erkennung von Ansprechen und Beginn des Rückschwungs an einer markierten Schlägerkopfposition ergänzt. Der R10 liefert im Kameramodus Referenzwerte zu Originalball-Clips.
- Windows-Build und Veröffentlichung über GitHub Actions eingerichtet. Android-Quellcode aus GSProTracer übernommen und Android-Build sowie den Kanal für signierte Updates in dieses Repository verschoben.
- Manuelle Simulatorverbindung über die konfigurierte TCP-Adresse vom Fenstertitel entkoppelt. Den erneuten Verbindungsversuch nach einem Fehler korrigiert.

## 20. Dezember 2026

- Trainingsschläger für Aufnahmen auswählbar gemacht. Trainingsdaten je Schläger als JSONL mit MP4-Clips, R10-Referenzen, Videometadaten und separater Prüfliste exportiert.
- Misshits im Connector nachträglich markierbar gemacht. Bestätigte Misshits werden auch ohne R10-Messung mit Schläger und Video exportiert.
- Kamera-App stellt nach dem Update einmalig auf 240 fps / 720p zurück. Wenn keine 240 fps laufen, warnt die Statusanzeige deutlich.
- Knopf **Belichtung** in der Kamera-App ergänzt (auto, −1 EV, −2 EV). Eine kürzere Verschlusszeit verringert die Unschärfe von Schlägerkopf und Ball. Verschlusszeit und ISO erscheinen in der Statuszeile und werden mit jedem Clip gespeichert (`exp_us`, `iso`).
- Prüfwerkzeug `tools/schlaganalyse/schlag_check.py` hinzugefügt. Es zeigt pro Clip Bildrate, Verschlusszeit, Treffmoment und Schärfe des Ballstreifens und legt Kontaktbögen um den Treffmoment an.
- Trainingsschläger direkt in der Kamera-App wählbar (Knopf **Schläger**). Die Wahl am Handy hat Vorrang vor der PC-Einstellung, wird mit jedem Clip gespeichert und in der Statuszeile des Connectors angezeigt.
- Der Connector startet The Clubhouse beim Programmstart und verbindet sich sofort. Er wartet ohne Zeitlimit, bis der Simulator seinen Anschluss öffnet, und verbindet sich nach jedem Abbruch von selbst neu, bis man auf Disconnect klickt.
- Schläge ohne Verbindung werden als „nicht gesendet“ protokolliert statt als „Success“. Eine vom Simulator geschlossene Verbindung wird erkannt; vorher lief die Abfrage dabei in einer Endlosschleife.
- Handy-Schlagerkennung aus dem Einstellungsfenster ins Hauptfenster verschoben, mit Misshit- und Exportknopf. Änderungen gelten und speichern sofort.
- Das Ausgabefenster des Connectors zeigt jetzt, was mit jedem Schlag passiert: R10-Messwerte, nicht lesbare R10-Schläge, Kameraauslösungen, angehängte oder verworfene R10-Werte samt Grund, angeforderte und angekommene Clips mit Bildrate und Verschlusszeit sowie abgelehnte Uploads. Die Kamera-App meldet Ansprechen, Luftball-Abflug und Clip-Status an den PC.
- Kamera-App: Nachrichten an den PC laufen in einem eigenen Thread. Vorher schloss die Meldung „Kamera hat ausgelöst“ aus dem UI-Thread die Verbindung, und der Connector erfuhr nichts von der Auslösung.
- **Debugger** im Connector (Knopf neben „Trainingsdaten exportieren“). Er zeigt das Live-Bild jeder Handykamera mit Helligkeit und erkanntem Ball sowie Bildrate, Verschlusszeit, ISO, Fokus, Puffer und Temperatur, mit Warnungen bei zu wenig Licht oder fehlenden 240 fps. Ein Klick ins Live-Bild stellt die Kamera dort scharf. Jeder neue Clip wird sofort ausgewertet: Kontaktbogen um den Treffmoment mit markiertem Ballstreifen, Messwerte neben den R10-Werten. Ältere Schläge lassen sich anklicken und neu auswerten. Die Ergebnisse liegen als `debug-<kamera>.jpg/.json` im Schlagordner.
- Die Auswertung steckt jetzt in `src/shot_analysis.py` und wird von Debugger und `schlag_check.py` gemeinsam genutzt. Sie misst zusätzlich den Winkel des Ballstreifens im Bild und die Bildhelligkeit.
- Kamera-App: Live-Bilder an den PC tragen den Verbindungscode; der Connector nimmt Live-Bilder nur mit passendem Code an.

## 22. Dezember 2026

- Neue Hauptseite **Schläge**: Schlagliste, Video in Zeitlupe mit eingezeichnetem Schlägerkopf, Ball und Ballflug sowie Vergleich der Modellwerte mit dem Garmin R10. Live-Bild und Kamerastatus sind eingebaut, das Debugger-Fenster entfällt.
- Handyeinstellungen, Garmin-Verbindung und Simulatorverbindung stehen auf der Hauptseite. Messfelder, Putten und Verlauf liegen auf der Seite **Simulator**.
- Schlägerkopf, Ball, Treffmoment und Ballflug lassen sich im Video von Hand setzen. Schläger, Balltyp, Notiz, Misshit und Trainingsteilnahme sind je Schlag änderbar und gelten auch im Export.
- Das Modell lernt auf Knopfdruck nach: Schlägerkopf-Erkennung aus den geprüften Schlägen und Vorhersage der R10-Werte. Die Seite **Modell** prüft jeden Wert an Schlägen, die das Modell nicht kennt.
- Aussehen an The Clubhouse angelehnt.
- Der Erststart übernimmt auch die Handyschläge eines bisherigen Connectors.
- Der Treffmoment wird aus der Ballspur auf Bruchteile eines Bilds bestimmt. Meldet sich der R10 ungewöhnlich spät, wird der ganze Clip abgesucht.
- Neue Seite **Sensor**: Der Golfsensor (ESP32 am Schläger) verbindet sich per Bluetooth, wird selbst gefunden und läuft gleichzeitig mit dem Garmin R10. Beim Anlernen spielt der R10, und aus gemeinsamen Schlägen wird gelernt, den Sensor an den R10 anzugleichen. Beim Spielen gehen die angeglichenen Sensorwerte an den Simulator. Gemeinsame Schläge liegen in `appdata/sensor-schlaege.json`.
- Seite **Sensor** zeigt groß „Bereit“ und gibt einen Ton, sobald der Schläger 0,5 s ruhig am Ball steht. Beim Anlernen muss auch der R10 messbereit sein.

## 23. Dezember 2026

- Neuer Schalter **Kamerawerte an den Simulator senden** im Block **Handy**, ab Werk aus. Im Modus „Handykamera“ schickt der Connector die Modellwerte als Schlag an den Simulator, zum Beispiel bei Luftbällen. Gesendet wird nur, wenn Ballgeschwindigkeit, Abflugwinkel, Richtung und Spin für den aktuellen Schläger „brauchbar“ sind. Sonst nennt das Ausgabefenster den Grund.
- Das Modell merkt sich, mit welchen Schlägern jeder Wert gelernt wurde.
- Simulator auf der Hauptseite wählbar: **The Clubhouse** oder **GSPro**, jeweils mit passenden Standardeinstellungen und eigenen gemerkten Werten. Bei GSPro wartet der Connector wieder auf das Fenster „APIv1 Connect“.
- Der Connector findet und startet jetzt `TheClubhouse.exe`. Bisher suchte er noch nach dem alten Namen `Golfsimulator.exe`. Der Simulator startet nur noch mit, wenn der automatische Start in den Einstellungen eingeschaltet ist.
- Läuft beim Verbinden der andere Simulator, warnt das Protokoll.
- Der Connector heißt jetzt **The Clubconnector** (vorher „Golfsimulator Connector“). Das Programm heißt `TheClubconnector.exe` und trägt das GB-Wappen.
- Für das öffentliche Verteilen vorbereitet: eigene README, Hinweise zu Lizenz, Herkunft und Wappen in `HINWEISE.md`, Lizenztexte aller fremden Bestandteile in der Windows-ZIP. Für GSPro steht ein neutrales Golfsymbol statt des GSPro-Logos.
- Rapsodos Zugangswert und die Auswahl „Rapsodo MLM2PRO BT“ entfernt. Sie funktionierte in dieser Fassung nicht. Der MLM2PRO über die Bildschirmerkennung bleibt.
- Das GB-Wappen oben rechts öffnet die Webseite von The Clubhouse. Spenden- und Shop-Knopf entfernt. springbok, der Autor des Originals, steht im „About“-Fenster und in der README.
- **Updates im Programm:** Der Pfeil oben rechts sucht bei GitHub nach einem neueren Build, lädt ihn, prüft ihn und startet neu. Einstellungen, Schläge, Videos und die Putt-Kamera bleiben. Klappt der Tausch nicht, kommt die bisherige Fassung zurück.
- Den Knopf „Beenden“ (Tür) entfernt. Das Programm schließt über das X am Fenster.

## 26. Dezember 2026

- Der Golfsensor verbindet sich jetzt per **Bluetooth** statt über WLAN. Kalibrieren, Schläger, Linkshänder und „Schwünge ohne Ball zählen“ lassen sich auf der Seite **Sensor** einstellen. Bluetooth läuft getrennt vom Fenster, damit der Connector nicht einfriert.
- Neuer Haken **Mit Luftbällen spielen** auf der Seite **Sensor**: Schläge zählen auch ohne spürbaren Treffer. „Bereit“ kommt dann erst nach 1,5 Sekunden Ruhe, damit Probeschwünge ohne diese Pause nicht zählen. Dafür braucht der Sensor die beiliegende Firmware.
- Neuer Knopf **Firmware aktualisieren …** auf der Seite **Sensor**: spielt eine neue Firmware per Bluetooth auf den Golfsensor. Die aktuelle Firmware liegt bei, und ist sie neuer als die im Sensor, weist der Connector darauf hin. Reißt der Funk ab, geht es an derselben Stelle weiter. Startet sie nicht richtig, kehrt der Sensor von selbst zur bisherigen zurück.
- Neuer **Starter**: Eine Verknüpfung auf dem Desktop holt bei jedem Start die neueste Fassung von GitHub und startet dann das Programm. Einrichten mit einer Zeile, siehe README. Ohne Internet startet die vorhandene Fassung.
- Golfsensor und R10 dürfen einen Schlag jetzt in beliebiger Reihenfolge melden. Vorher ging er verloren, wenn der R10 schneller war.
- War das Gyro des Golfsensors höchstens 5 ms am Anschlag, zählt der Schlag trotzdem zum Lernen. Der Stoß beim Treffer gilt nicht mehr als Anschlag. Die Dauer steht in der Meldung zum Schlag.
- Der Golfsensor schickt nach jedem Schwung seine **Rohdaten** und meldet schnelle Schwünge, die nicht gezählt wurden, mit Grund. Die letzten 60 liegen in `appdata/sensor-rohdaten`. **Testdaten sichern** auf der Seite **Sensor** legt sie mit Schlagliste und Sensor-Protokoll als ZIP auf den Desktop.
- Neu: **Driving Range** in 3D, über das Fahnensymbol oben oder auf der Seite **Sensor**. Sie zeigt Ballflug, Weite und Ausrollen mit derselben Ballphysik wie The Clubhouse und braucht keinen Simulator. Schläge kommen vom Golfsensor oder vom Garmin R10. Melden beide, steht der R10 in Blau daneben. Ohne Geräte gibt es den **Testschlag**.
- Sind die Rohdaten des Golfsensors da und liegt der Ball, zeigt die Driving Range den gemessenen **Schwung in 3D** in Zeitlupe. Ohne Rohdaten schwingt die Figur passend zu den Schlagwerten, das steht dann dabei.
- Ohne verbundenen Simulator wählt man den Schläger direkt auf der Driving Range, und er geht auch an den Golfsensor. Testschläge gehen nie an den Simulator.
- Die Driving Range startet jetzt auch auf PCs, auf denen „WebGL2 ist hier nicht verfügbar“ stand, weil die Grafikkarte vorsorglich gesperrt war. Klappt es trotzdem nicht, nennt die Meldung die Grafikkarte.

## 27. Dezember 2026

- **Neue Firmware für den Golfsensor:** „Bereit“ kommt schon nach 0,2 statt 0,5 Sekunden und verträgt eine leicht unruhige Hand. Die Rohdaten reichen 3,4 statt 2,5 Sekunden zurück und enthalten die Kalibrierung. Die falsche Meldung „Kein Treffer erkannt“ am höchsten Punkt des Schwungs entfällt.
- **Driving Range ohne Ruckeln:** Schwünge werden neben der Anzeige gerechnet. Der gemessene Schwung erscheint, sobald der Ball liegt. Auch die Schlagliste auf der Seite **Sensor** hält das Programm bei einem R10-Schlag nicht mehr auf.
- **Schwungfigur berichtigt:** Sie schwang teilweise hinter dem Rücken, weil die Einbaulage des Sensors für jeden Schwung neu geschätzt wurde und der Treffmoment daneben lag. Die neue Firmware schickt die Einbaulage mit. Ohne sie wird sie aus allen Schwüngen gemeinsam bestimmt.
- Neuer Haken **Richtung von der Kamera** auf der Seite **Sensor**, ab Werk an: Spielt der Sensor, kommen Startrichtung und Schlagfläche vom Handy, Tempo und Spin vom Sensor. Der Ball fliegt dadurch einige Sekunden später. Das gilt nur, wenn die Kamera beide Werte für den Schläger „brauchbar“ gelernt hat. Kommt nach 8 Sekunden nichts, fliegt der Ball mit den Werten des Sensors.
- Klare Fehltreffer (Spinachse am Anschlag des R10, mehr als 12° zur Seite oder fast kein Abflugwinkel) zählen beim Golfsensor nicht mehr zum Lernen. Bisher gelernte werden einmal abgewählt und lassen sich wieder anhaken.

## 28. Dezember 2026

- **Rote und orange Luftbälle:** Die Kameraauswertung erkennt jetzt neben weißen auch rote und orange Bälle, im Live-Bild und in den Clips. Bisher zählte nur die Helligkeit, dafür waren farbige Bälle zu dunkel. Unter dem Live-Bild steht, wie viele weiße und farbige Bälle gefunden wurden.
- **Videos bei Luftbällen:** Meldet der Golfsensor einen Schlag mit Luftball, holt der Connector jetzt immer den Clip vom Handy, beim Spielen und beim Anlernen. Bisher fehlte das Video, weil der R10 Luftbälle nicht misst und man im Modus „Handykamera“ vor jedem Schlag die Ansprechposition antippen musste.
- Der Treffmoment farbiger Bälle wird jetzt am Farbanteil erkannt. Flackerndes Lampenlicht stört dabei nicht mehr.
- **Neue Firmware für den Golfsensor:** „Gyro am Anschlag“ erscheint nur noch, wenn die Werte wirklich unsicher sind. Bisher kam die Meldung schon bei Schlägen um 70 mph, obwohl nur die Drehung um den Schaft am Limit war und das Tempo stimmte. Die fehlende Drehung der Schlagfläche wird jetzt ergänzt, und diese Schläge zählen auch zum Lernen.
- Eine misslungene **Kalibrierung** lehnt der Golfsensor jetzt ab, wenn die beiden Haltungen weniger als 22° auseinanderliegen. Bisher nahm er sie an und zählte danach kaum noch Schwünge. Bei „Treffer mit unmöglichen Werten“ rät der Connector, neu zu kalibrieren.

## 29. Dezember 2026

- **Webcam-Putten integriert:** Das Putt-Programm [cam-putting-py](https://github.com/alleexx/cam-putting-py) von alleexx (Fassung 1.6, GPL-3.0) steckt jetzt im Connector. Eine eigene `ball_tracking.exe` ist nicht mehr nötig, eine vorhandene wird nicht mehr benutzt. Die Ballerkennung ist unverändert, und eine vorhandene `config.ini` gilt weiter.
- Das Kamerafenster schließt sich jetzt mit dem Connector.
- `Calibration.mp4` entsteht nur noch beim Kalibrieren. Bisher schrieb das Putt-Programm bei jedem Putten alle Bilder mit, dadurch wurde die Datei mehrere hundert MB groß.

## 30. Dezember 2026

- Neue Auswahl **Länge** im Block **Simulator**: Volle Schläge fliegen im Simulator bis zu 10 % weiter oder kürzer als gemessen, zum Beispiel wenn der Garmin R10 zu kurz misst. Gerechnet wird mit der Ballphysik von The Clubhouse, damit 5 % auch bei jedem Schläger 5 % Carry sind. Putts, Schlagliste, Driving Range und Lernen bleiben bei den gemessenen Werten. Beim Relay Server geht es nicht.
- Der Garmin R10 spielt jetzt auch dann, wenn auf der Seite **Sensor** „Spielen“ eingestellt, der Golfsensor aber nicht verbunden ist. Bisher kam in dem Fall kein Schlag im Simulator an.
