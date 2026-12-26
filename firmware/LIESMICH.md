# Firmware für den Golfsensor

`golfsensor.ino.bin` ist die fertige Firmware für den Golfsensor (ESP32-C3). Der Connector spielt sie auf der Seite **Sensor** per Bluetooth auf.

## Lizenz

Die Golfsensor-Firmware ist ein eigenes Programm und steht nicht unter der GPL des Connectors. Du darfst sie benutzen und unverändert weitergeben. Der Quellcode ist nicht veröffentlicht. Es gibt keine Gewährleistung.

Sie enthält fremde Bestandteile. Lizenztexte: `licenses/ESP32-Firmware.txt` im Repository, in der Windows-ZIP im Ordner `Lizenzen`.

| Bestandteil | Lizenz | Quellcode |
|---|---|---|
| Arduino-Kern für ESP32 3.3.6 mit Wire und Preferences | LGPL-2.1-or-later | https://github.com/espressif/arduino-esp32/tree/3.3.6 |
| BLE-Bibliothek, ESP-IDF 5.5, NimBLE, Mbed TLS | Apache-2.0 | https://github.com/espressif/esp-idf |
| FreeRTOS-Kernel | MIT | https://github.com/espressif/esp-idf |
| Newlib | BSD und ähnliche | https://github.com/espressif/newlib-esp32 |
| libgcc, libstdc++ | GPL-3.0 mit GCC Runtime Library Exception | https://gcc.gnu.org |

**Mit einem geänderten Arduino-Kern neu zusammensetzen (LGPL):** Dafür liegt der übersetzte Teil der Firmware als `golfsensor.ino.cpp.o` bei. In der Arduino IDE das Paket „esp32“ 3.3.6 und das Board „Nologo ESP32C3 Super Mini“ mit den Voreinstellungen wählen, einen leeren Sketch mit `BLEDevice.h`, `Preferences.h` und `Wire.h` übersetzen und den ausgegebenen Link-Befehl mit `golfsensor.ino.cpp.o` statt der eigenen Sketch-Datei wiederholen. Änderungen für den eigenen Gebrauch und das dafür nötige Reverse Engineering sind erlaubt.

## English

`golfsensor.ino.bin` is the compiled firmware for the golf sensor (ESP32-C3). It is a separate program, not covered by the GPL of the Connector. You may use it and pass it on unmodified. Its source code is not published. There is no warranty. The third-party components are listed above. To relink it against a modified Arduino core (LGPL), use the object file `golfsensor.ino.cpp.o` with the “esp32” 3.3.6 package and the board “Nologo ESP32C3 Super Mini”: build an empty sketch that includes `BLEDevice.h`, `Preferences.h` and `Wire.h`, then repeat the link command with this object file. Modification for your own use and reverse engineering for debugging such modifications are permitted.
