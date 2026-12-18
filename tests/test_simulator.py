"""Prüft den ganzen Weg mit laufendem Simulator (Port 921), ohne R10 und ohne Kamera:
echtes Connector-Fenster, R10-Messwerte als Protobuf-Nachricht, Putts per HTTP wie von ball_tracking.exe.
Aufruf:  python tests/test_simulator.py <leerer Arbeitsordner> r10|putt|serie"""
import json, os, sys, time, urllib.request, threading
wurzel = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, wurzel)
ordner, art = sys.argv[1], sys.argv[2]
os.makedirs(os.path.join(ordner, 'appdata'), exist_ok=True); os.chdir(ordner)
# Wie eine übernommene GSPro-Einstellung, aber ohne Autostart (keine Kamera, kein Bluetooth)
json.dump({"ip_address": "127.0.0.1", "port": 921, "api_version": "1", "device_id": "Garmin R10 BT", "units": "Yards", "gspro_path": "C:/GSProV1/Core/GSP/GSPro.exe",
           "grspo_window_name": "GSPro", "gspro_api_window_name": "APIv1 Connect", "default_device": "None", "auto_start_all_apps": "No"}, open('appdata/settings.json', 'w'))
from PySide6 import QtWidgets
from PySide6.QtCore import QTimer, QObject, Signal
from src.MainWindow import MainWindow
from src.ball_data import BallData
from src.bluetooth.r10_pb2 import Metrics
from src.bluetooth.r10_device import R10Device

QtWidgets.QMessageBox.warning = lambda *a: print('WARNUNG', a[1:])
app = QtWidgets.QApplication(sys.argv); w = MainWindow(app); w.putting_settings.webcam['auto_start'] = 'No'
print('Einstellungen:', w.settings.grspo_window_name, '|', w.settings.gspro_api_window_name, '|', w.settings.gspro_path or 'kein Pfad', '|', w.putting_settings.system)
w.show()
class Quelle(QObject): shot = Signal(object)
q = Quelle(); q.shot.connect(w.gspro_connection.send_shot_worker.run)
w.gspro_connection.send_shot_worker.sent.connect(lambda b: print(f'{time.time()-t0:.1f}s gesendet', b.club, b.speed, b.vla, b.hla, b.total_spin, b.spin_axis))
w.gspro_connection.club_selected.connect(lambda c: print(f'{time.time()-t0:.1f}s Schläger', c['Player']['Club']))
t0 = time.time()

def r10(tempo, winkel, richtung, spin, achse):
    m = Metrics(); b = m.ball_metrics
    b.ball_speed, b.launch_angle, b.launch_direction, b.total_spin, b.spin_axis = tempo, winkel, richtung, spin, achse   # m/s, Grad, U/min wie vom R10
    m.club_metrics.club_head_speed = tempo / 1.45
    d = BallData(); d.club = w.gspro_connection.current_club; d.from_r10_bt(m.ball_metrics, m.club_metrics); q.shot.emit(d)

def putt(mph, richtung):
    def los():
        r = urllib.request.Request('http://127.0.0.1:8888/putting', json.dumps({'ballData': {'BallSpeed': str(mph), 'TotalSpin': 0, 'LaunchDirection': str(richtung)}}).encode(), {'Content-Type': 'application/json'})
        print('Kamera-Antwort', urllib.request.urlopen(r, timeout=5).read().decode())
    threading.Thread(target=los).start()

QTimer.singleShot(500, w.gspro_connection.connect_to_gspro); QTimer.singleShot(1500, w.putting.putting_stop_start)
if art == 'r10': plan = [(4, lambda: r10(66.7, 12, -3, 2700, -5)), (5, lambda: r10(50, 20, 0, 5000, 0))]; ende = 22   # zweiter Schlag fällt in den Flug des ersten
elif art == 'putt': plan = [(3, lambda: putt(5.2, 1.5)), (5, lambda: r10(*map(float, sys.argv[3:8]))), (20, lambda: putt(6.3, 2)), (32, lambda: putt(3, 0))]; ende = 40   # erster Putt ohne Putter: muss ignoriert werden; dann Schlag aufs Grün (Werte als Argumente), zwei Putts
else: plan = [(4 + 14 * i, (lambda z: lambda: r10(*z))(z)) for i, z in enumerate([(40, 18, 5, 6000, 0), (30, -4, 0, 2000, 0), (3, 2, 0, 500, 0)])]; ende = 46
for s, f in plan: QTimer.singleShot(int(s * 1000), f)
def schluss(): w.grab().save(os.path.join(ordner, f'connector_{art}.png')); w.close(); app.quit()
QTimer.singleShot(ende * 1000, schluss); app.exec(); print('Ende')
