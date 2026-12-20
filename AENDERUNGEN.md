# Änderungen am Golfsimulator-Connector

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
- Der Connector startet The Clubhouse beim Programmstart und verbindet sich sofort. Er wartet ohne Zeitlimit, bis der Simulator seinen Anschluss öffnet, und verbindet sich nach jedem Abbruch von selbst neu, bis man auf Disconnect klickt.
- Schläge ohne Verbindung werden als „nicht gesendet“ protokolliert statt als „Success“. Eine vom Simulator geschlossene Verbindung wird erkannt; vorher lief die Abfrage dabei in einer Endlosschleife.
- Handy-Schlagerkennung aus dem Einstellungsfenster ins Hauptfenster verschoben, mit Misshit- und Exportknopf. Änderungen gelten und speichern sofort.
