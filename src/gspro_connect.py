import socket
import logging
import json
from copy import copy
from threading import Event

import select
from PySide6.QtCore import QObject

from src.ball_data import BallData
from src.ball_flight import speed_for_length
from src.custom_exception import GSProNotConnected, GSProConnectionTimeout, GSProConnectionUknownError, \
    GSProConnectionGSProClosedConnection, GSProConnectionSocketError


class GSProConnect(QObject):

    successful_send = 200

    def __init__(self, device_id, units, api_version) -> None:
        self._socket = None
        self._device_id = device_id
        self._units = units
        self._api_version = api_version
        self._shot_number = 1
        self._connected = False
        self.length_percent = 0  # Länge voller Schläge im Spiel, -10 bis +10 %
        super(GSProConnect, self).__init__()

    def init_socket(self, ip_address: str, port: int) -> None:
        self._socket = socket.create_connection((ip_address, port), timeout=2)
        self._connected = True

    def connected(self):
        return self._connected

    def send_msg(self, payload, attempts=2):
        if self._connected:
            for attempt in range(attempts):
                try:
                    logging.info(f"Sending to GSPro data: {payload}")
                    self._socket.sendall(payload)
                    msg = self._socket.recv(2048)
                except socket.timeout:
                    logging.info('Timed out. Retrying...')
                    if attempt >= attempts-1:
                        raise GSProConnectionTimeout(f'Failed to send shot to Golfsimulator after {attempts} attempts.')
                    Event().wait(0.5)
                    continue
                except socket.error as e:
                    msg = f'GSPro Connector socket error when trying to send shot, Exception: {format(e)}'
                    logging.debug(msg)
                    raise GSProConnectionSocketError(msg)
                except Exception as e:
                    msg = f"GSPro Connector unknown error when trying to send shot, Exception: {format(e)}"
                    logging.debug(msg)
                    raise GSProConnectionUknownError(msg)
                else:
                    if len(msg) == 0:
                        msg = "Golfsimulator closed the connection"
                        logging.debug(msg)
                        raise GSProConnectionGSProClosedConnection(msg)
                    else:
                        logging.debug(f"Response from GSPro: {msg}")
                        return msg

    def launch_ball(self, ball_data: BallData) -> None:
        if not self._connected:
            raise GSProNotConnected("Keine Verbindung zum Golfsimulator, Schlag nicht gesendet")
        if self._connected:
            device = {
                "DeviceID": self._device_id,
                "Units": self._units,
                "ShotNumber": self._shot_number,
                "APIversion": self._api_version
            }
            payload = device | self.adjust_length(ball_data).to_gspro()
            logging.debug(f'Launch Ball payload: {payload} ball_data.to_gspro(): {ball_data.to_gspro()}')
            self.send_msg(json.dumps(payload).encode("utf-8"))
            self._shot_number += 1

    def adjust_length(self, ball_data: BallData) -> BallData:
        """Kopie mit angepasstem Balltempo. Der gemessene Schlag bleibt für Anzeige und Lernen unverändert, Putts immer."""
        percent = self.length_percent
        if not percent or ball_data.putt_type is not None or ball_data.club == 'PT':
            return ball_data
        adjusted = copy(ball_data)
        adjusted.speed = speed_for_length(ball_data.speed, ball_data.vla, ball_data.total_spin, percent)
        logging.info(f'Länge {percent:+d} %: Ball {ball_data.speed} mph -> {adjusted.speed} mph')
        return adjusted

    def check_for_message(self):
        message = bytes(0)
        if self._connected:
            read_socket, write_socket, error_socket = select.select([self._socket], [], [], 0)
            while read_socket:
                chunk = self._socket.recv(1024)
                if not chunk:  # lesbar, aber leer: der Simulator hat die Verbindung geschlossen
                    raise GSProConnectionGSProClosedConnection("Golfsimulator closed the connection")
                message = message + chunk
                read_socket, write_socket, error_socket = select.select([self._socket], [], [], 0)
        return message

    def terminate_session(self):
        if self._socket:
            self._socket.close()
            self._connected = False
