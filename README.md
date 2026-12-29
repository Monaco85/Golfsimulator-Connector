# The Clubconnector

Free, optional connector between your launch monitor and the golf simulator [The Clubhouse](https://theclubhouse.monaco85.de). It also works with GSPro. [Deutsche Kurzanleitung](#deutsch)

![The Clubconnector](images/clubconnector.png)

This is an unofficial, modified version of the [MLM2PRO-GSPro-Connector](https://github.com/springbok/MLM2PRO-GSPro-Connector) by springbok. It is not made or supported by springbok, GSPro or Garmin.

## What it does

- Sends shots from the Garmin R10 (Bluetooth) to the simulator.
- Lets you choose between The Clubhouse and GSPro, each with its own settings.
- Supports webcam putting with [cam-putting-py](https://github.com/alleexx/cam-putting-py) by alleexx, which is built in.
- Experimental: records swings with a 240 fps phone camera, compares them with the R10 and learns from them.

The screen-reading support for other launch monitors comes from the original project. We have not tested it in this version.

## Getting started

1. Download the Windows ZIP from the [releases](https://github.com/Monaco85/Golfsimulator-Connector/releases), extract all of it and run `TheClubconnector.exe`. Place the folder next to your `TheClubhouse` folder so the game is found automatically.
2. Choose **The Clubhouse** or **GSPro** in the **Simulator** box. Only run one of them, because both use port 921.
3. Turn on the R10 and disconnect it from the Garmin app on your phone.
4. If Windows asks about network access, allow it for private networks. Only the phone camera needs this.

**Without handling ZIP files:** paste this once into PowerShell. It downloads the newest build, or uses the folder you already have, and puts a shortcut “The Clubconnector” on your desktop. The shortcut checks for a newer build, installs it and starts the program.

```powershell
irm https://raw.githubusercontent.com/Monaco85/Golfsimulator-Connector/handy-schlagaufnahme/starter/Starter.ps1 | iex
```

To update, click the download arrow at the top right. The program checks GitHub for a newer build and installs it if you agree. Your settings, shots and videos are kept.

GSPro also needs its “APIv1 Connect” window. The Clubhouse does not. The guide for the phone camera is in [Handy-Aufnahme.md](Handy-Aufnahme.md) (German).

## Deutsch

Kostenloser, optionaler Connector zwischen deinem Launch Monitor und dem Golfsimulator [The Clubhouse](https://theclubhouse.monaco85.de). Er funktioniert auch mit GSPro.

1. Lade die Windows-ZIP bei den [Releases](https://github.com/Monaco85/Golfsimulator-Connector/releases) herunter, entpacke sie vollständig und starte `TheClubconnector.exe`. Lege den Ordner neben deinen Ordner `TheClubhouse`, dann wird das Spiel von selbst gefunden.
2. Wähle im Block **Simulator** zwischen **The Clubhouse** und **GSPro**. Lass nur einen von beiden laufen, denn beide nutzen Port 921.
3. Schalte den R10 ein und trenne ihn von der Garmin-App auf dem Handy.
4. Fragt Windows nach dem Netzwerkzugriff, erlaube ihn für private Netzwerke. Das braucht nur die Handykamera.

**Ohne Simulator ausprobieren:** Das Fahnensymbol oben öffnet die **Driving Range**. Sie zeigt Schläge vom Golfsensor oder R10 in 3D. **Testschlag** geht auch ganz ohne Geräte, F11 schaltet auf Vollbild.

**Ohne ZIP:** Füge einmal diese Zeile in PowerShell ein. Sie lädt die neueste Fassung oder nimmt deinen vorhandenen Ordner und legt die Verknüpfung „The Clubconnector“ auf den Desktop. Die Verknüpfung holt bei jedem Start zuerst die neueste Fassung und startet dann das Programm.

```powershell
irm https://raw.githubusercontent.com/Monaco85/Golfsimulator-Connector/handy-schlagaufnahme/starter/Starter.ps1 | iex
```

**Putten mit der Webcam:** Klicke auf der Seite **Simulator** im Block **Putting** auf **Start**. Das Kamerafenster öffnet sich von selbst, eine eigene `ball_tracking.exe` brauchst du nicht mehr. Kamera und Ballfarbe wählst du in den Putting-Einstellungen. Im Kamerafenster öffnet **a** die Einstellungen für Bereich, Ballradius und Kamera, **d** die Ballfarbe, **q** beendet es. Die Werte stehen in `config.ini`.

Zum Aktualisieren klickst du oben rechts auf den Pfeil nach unten. Das Programm sucht dann bei GitHub nach einem neueren Build und installiert ihn, wenn du zustimmst. Einstellungen, Schläge und Videos bleiben erhalten.

Die Anleitung zur Handykamera steht in [Handy-Aufnahme.md](Handy-Aufnahme.md), alle Neuerungen in [AENDERUNGEN.md](AENDERUNGEN.md).

## Credits

- [springbok](https://github.com/springbok) for the original connector. If you want to support someone, [support springbok](https://ko-fi.com/springbok_dev).
- [rowengb](https://github.com/rowengb) for the first [connector](https://github.com/rowengb/GSPro-MLM2PRO-OCR-Connector).
- [Paul McMahon (wonder99)](https://github.com/wonder99) for putting and testing.
- [alleexx](https://github.com/alleexx) for [cam-putting-py](https://github.com/alleexx/cam-putting-py), the webcam putting built into this program, and [natterman12](https://github.com/natterman12/Golf-Ball-Tracking-and-Speed-Detection), whose ball tracking it is based on.
- Jarad Cohen, Joe Lagowski and Ben Barratt for testing the original.

## Build it yourself

Python 3.12 on Windows, then `pip install -r requirements.txt` and `python MLM2Pro-GSPro-Connector.py`. The [workflow](.github/workflows/handy-connector-windows.yml) shows all tests and the Windows build.

## License

[GNU GPL version 3](LICENSE), without any warranty. The GB crest and the names are not covered by it, see [HINWEISE.md](HINWEISE.md).
