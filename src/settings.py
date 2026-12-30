import os
import re
import secrets
from dataclasses import dataclass

from src.ball_flight import MAX_PERCENT
from src.phone_capture import BALL_TYPES
from src.settings_base import SettingsBase
from src.simulators import CLUBHOUSE, GSPRO, OLD_NAME, PROFILE_KEYS, SIMULATORS, defaults, find_program


@dataclass
class LaunchMonitor:
    MLM2PRO = "Rapsodo MLM2PRO"
    MLM2PRO_BT = 'Rapsodo MLM2PRO BT'
    R10_BT = "Garmin R10 BT"
    R50 = "Garmin R50"
    FSKIT = "Fullswing Kit"
    MEVOPLUS = "MEVO+"
    TRACKMAN = "Trackman"
    TRUGOLF_APOGEE = "TruGolf Apogee Apex"
    TRUGOLF_APOGEE_AID = "TruGolf Apogee Apex AID"
    RELAY_SERVER = "Relay Server"
    UNEEKOR = "Uneekor Eye Mini/Lite"
    UNEEKOR_IPAD = "Uneekor Eye Mini/iPad"
    SKYTRAKPLUS = "Skytrak+"
    XSWINGPRO = "XSwingPro"
    SQUARE = "Square"
    SC4 = "Voice Caddie SC4"

class Settings(SettingsBase):
    version = "2"

    def __init__(self, app_paths):
        SettingsBase.__init__(self,
            app_paths.get_config_path(
                name='settings',
                ext='.json'
            ), {
                "simulator": CLUBHOUSE,
                "simulator_profiles": {},
                **SIMULATORS[CLUBHOUSE]["werte"],
                "api_version": "1",
                "device_id": LaunchMonitor.R10_BT,
                "units": "Yards",
                "gspro_path": "",
                "gspro_config_window_name": "GSPro Configuration",
                "gspro_play_button_label": "Play!",
                "default_device": "None",
                "create_debug_images": "No",
                "colour_threshold": 180,
                "zoom_images": "No",
                "relay_server_ip_address": "127.0.0.1",
                "relay_server_port": 9234,
                'auto_start_all_apps': 'Yes',
                'keep_log_history': 'No'
            }
        )
        # Removed this from the settings file, specifies the
        # number of ms between screenshots
        self.screenshot_interval = 250

    def load(self):
        super().load()
        save = False
        if type(getattr(self, 'phone_capture_enabled', None)) is not bool:
            self.phone_capture_enabled = False
            save = True
        if getattr(self, 'phone_ball_type', None) not in tuple(BALL_TYPES):
            self.phone_ball_type = 'original'
            save = True
        if getattr(self, 'phone_trigger_source', None) not in ('r10', 'camera'):
            self.phone_trigger_source = 'camera' if self.phone_ball_type == 'foam' else 'r10'
            save = True
        if not isinstance(getattr(self, 'phone_training_club', None), str):
            self.phone_training_club = ''
            save = True
        if type(getattr(self, 'phone_live_view', None)) is not bool:
            self.phone_live_view = True
            save = True
        if getattr(self, 'phone_video_turns', None) not in (0, 1, 2, 3):
            self.phone_video_turns = 0
            save = True
        if type(getattr(self, 'phone_camera_play', None)) is not bool:
            self.phone_camera_play = False
            save = True
        if type(getattr(self, 'sensor_enabled', None)) is not bool:
            self.sensor_enabled = False
            save = True
        if getattr(self, 'sensor_mode', None) not in ('lernen', 'spielen'):
            self.sensor_mode = 'lernen'
            save = True
        if type(getattr(self, 'sensor_sound', None)) is not bool:
            self.sensor_sound = True
            save = True
        if type(getattr(self, 'sensor_camera', None)) is not bool:
            self.sensor_camera = True
            save = True
        percent = getattr(self, 'length_percent', None)
        if type(percent) is not int or abs(percent) > MAX_PERCENT:
            self.length_percent = 0
            save = True
        code = getattr(self, 'phone_capture_code', None)
        if not isinstance(code, str) or not re.fullmatch(r'[A-F0-9]{8}', code):
            self.phone_capture_code = secrets.token_hex(4).upper()
            save = True
        if self.__load_simulator():
            save = True
        if not hasattr(self, 'gspro_config_window_name'):
            self.gspro_config_window_name = "GSPro Configuration"
            save = True
        if not hasattr(self, 'gspro_play_button_label'):
            self.gspro_play_button_label = "Play!"
            save = True
        if not hasattr(self, 'create_debug_images'):
            self.create_debug_images = "No"
            save = True
        if not hasattr(self, 'zoom_images'):
            self.zoom_images = "No"
            save = True
        if not hasattr(self, 'keep_log_history'):
            self.keep_log_history = "No"
            save = True
        if not hasattr(self, 'colour_threshold'):
            self.colour_threshold = 180
            save = True
        if not hasattr(self, 'settings_version'):
            self.settings_version = Settings.version
            save = True
        if not hasattr(self, 'relay_server_ip_address'):
            self.relay_server_ip_address = "127.0.0.1"
            save = True
        if not hasattr(self, 'relay_server_port'):
            self.relay_server_port = 9234
            save = True
        if not hasattr(self, 'auto_start_all_apps'):
            value = 'No'
            if hasattr(self, 'default_device') and self.default_device != 'None':
                value = 'Yes'
            self.auto_start_all_apps = value
            save = True
        if not hasattr(self, 'web_api'):
            self.web_api = {
                "url": "https://mlm.rapsodo.com/api/simulator/user/",
                "token": "",
                "user_id": 0,
                "token_expiry": 0,
                "device_id": 0
            }
            save = True
        if self.web_api.pop('secret', None):  # Rapsodos Zugang gehört nicht in dieses Programm
            save = True
        if self.device_id == LaunchMonitor.MLM2PRO_BT:  # geht ohne diesen Zugang nicht, die Bildschirmerkennung schon
            self.device_id = LaunchMonitor.MLM2PRO
            save = True
        if not hasattr(self, 'r10_bluetooth'):
            self.r10_bluetooth = {
                "device_name": "Approach R10",
                "altitude": 0,
                "humidity": 0.5,
                "temperature": 60,
                "air_density": 1.225,
                "tee_distance": 7
            }
            save = True
        if not hasattr(self, 'mevo_plus'):
            self.mevo_plus = {
                "offline_mode": "No"
            }
            save = True
        if save:
            super().save()

    def __load_simulator(self):
        """Gewählten Simulator prüfen, Einstellungen von früher übernehmen. True, wenn sich etwas geändert hat."""
        before = {key: getattr(self, key, None) for key in ("simulator", *PROFILE_KEYS)}
        if not isinstance(getattr(self, "simulator_profiles", None), dict):
            self.simulator_profiles = {}
        path = getattr(self, "gspro_path", "") or ""
        if getattr(self, "simulator", None) not in SIMULATORS:
            # Einstellungen von vor der Auswahl: weiter mit The Clubhouse, ein GSPro-Pfad bleibt für die Auswahl erhalten
            self.simulator = CLUBHOUSE
            if path and os.path.basename(path) not in (f"{OLD_NAME}.exe", *SIMULATORS[CLUBHOUSE]["programme"]):
                self.simulator_profiles[GSPRO] = {**SIMULATORS[GSPRO]["werte"], "gspro_path": path}
                path = ""
            for key in ("grspo_window_name", "gspro_api_window_name"):
                setattr(self, key, SIMULATORS[CLUBHOUSE]["werte"][key])
        # Ein eingetragener Pfad bleibt stehen, auch wenn die Datei gerade fehlt
        self.gspro_path = path if os.path.isfile(path) else find_program(self.simulator) or path
        return before != {key: getattr(self, key, None) for key in before}

    @property
    def simulator_name(self):
        return SIMULATORS[self.simulator]["name"]

    def select_simulator(self, simulator):
        """Wechselt den Simulator. Beim ersten Mal gelten seine Standardwerte, danach die zuletzt benutzten."""
        if simulator == self.simulator:
            return
        self.simulator_profiles[self.simulator] = {key: getattr(self, key) for key in PROFILE_KEYS}
        values = {**defaults(simulator), **self.simulator_profiles.get(simulator, {})}
        self.simulator = simulator
        for key in PROFILE_KEYS:
            setattr(self, key, values[key])
        if not self.gspro_path:
            self.gspro_path = find_program(simulator)
        self.save()

    def local_gspro(self):
        local = False
        if self.ip_address == '127.0.0.1' or self.ip_address == 'localhost':
            local = True
        return local
