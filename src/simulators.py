"""Die beiden Simulatoren, mit denen der Connector spielt, und ihre Standardeinstellungen."""
import os

CLUBHOUSE, GSPRO = "clubhouse", "gspro"
OLD_NAME = "Golfsimulator"  # Fenstertitel und Programmname von The Clubhouse vor der Umbenennung

SIMULATORS = {
    CLUBHOUSE: {
        "name": "The Clubhouse",
        "programme": ("TheClubhouse.exe",),
        "ordner": ("../TheClubhouse", "TheClubhouse", "..", ".", "C:/golfplatzbuilder/Programm/TheClubhouse"),
        "werte": {"ip_address": "127.0.0.1", "port": 921, "grspo_window_name": "Golf Bitches The Clubhouse",
                  "gspro_api_window_name": ""},
    },
    GSPRO: {
        "name": "GSPro",
        "programme": ("GSPLauncher.exe", "GSPro.exe"),
        "ordner": ("C:/GSPro", "C:/GSProV1", "C:/GSProV1/Core/GSP", "C:/Program Files/GSPro"),
        "werte": {"ip_address": "127.0.0.1", "port": 921, "grspo_window_name": "GSPro",
                  "gspro_api_window_name": "APIv1 Connect"},
    },
}
PROFILE_KEYS = ("ip_address", "port", "grspo_window_name", "gspro_api_window_name", "gspro_path")


def find_program(simulator):
    """Pfad der Programmdatei an den üblichen Orten oder ''."""
    for folder in SIMULATORS[simulator]["ordner"]:
        for program in SIMULATORS[simulator]["programme"]:
            path = os.path.join(folder, program)
            if os.path.isfile(path):
                return os.path.abspath(path)
    return ""


def defaults(simulator):
    return {**SIMULATORS[simulator]["werte"], "gspro_path": find_program(simulator)}
