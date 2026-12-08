"""
gps_worker.py
OC Station Metadata Form - the Qt thread that runs the GPS engine.

This file is deliberately thin. All the GPS logic (connecting, baud detection,
NMEA checks, fix / fix-lost) is in gps_core.py, which is tested without Qt.
The worker only runs that engine on a background thread and turns its callbacks
into Qt signals for the window.

Signals (all delivered to the window on the GUI thread):
  position_update(lat, lon, speed_kn, course)   a valid fix
  state(name, text)    name: connecting / nmea / fix / lost / stopped
  error(text)          something the user should be told
  baud_found(rate)     the baud rate at which NMEA was detected
"""

from PyQt6.QtCore import QThread, pyqtSignal

import app_log
import gps_core


class GPSWorker(QThread):
    position_update = pyqtSignal(float, float, float, float)
    state = pyqtSignal(str, str)
    error = pyqtSignal(str)
    baud_found = pyqtSignal(int)

    def __init__(self, port, baud, cfg, parent=None):
        """port: a COM port name, or "REPLAY:<file>". baud: an int, or None for Auto.
        cfg: the form_config.Config (rates, timeouts, checksum setting)."""
        super().__init__(parent)
        self.port = port
        self.baud = baud
        self.cfg = cfg
        self._running = True

    def run(self):
        try:
            engine = gps_core.GPSEngine(
                self.port, self.baud, self.cfg.gps_baud_rates,
                probe_s=self.cfg.gps_probe_seconds,
                nmea_timeout_s=self.cfg.gps_nmea_timeout_s,
                lost_s=self.cfg.gps_lost_seconds,
                require_checksum=self.cfg.require_checksum,
                should_stop=lambda: not self._running,
                emit_state=self.state.emit,
                emit_fix=self.position_update.emit,
                emit_error=self.error.emit,
                emit_baud=self.baud_found.emit,
            )
            engine.run()
        except Exception as exc:   # never let a thread die silently
            app_log.get().exception("GPS worker failed")
            self.error.emit(f"GPS error: {exc}")
            self.state.emit("stopped", "GPS stopped.")

    def stop(self):
        """Ask the thread to end and wait for it (at most about a second)."""
        self._running = False
        self.wait()
