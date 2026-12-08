"""
gps_core.py
OC Station Metadata Form - GPS connection logic (standard library only, no Qt).

Everything about talking to a GPS that does not need Qt lives here, so it can be
tested without a window or a real serial port:

  SerialSource   reads lines from a COM port (pyserial is imported only when used)
  FileSource     replays a text file of NMEA sentences (the test mode)
  GPSEngine      connect (fixed baud or Auto), detect NMEA 0183, track fix / fix lost

The Qt thread in gps_worker.py is a thin wrapper that runs GPSEngine and turns its
callbacks into Qt signals.

States reported through emit_state(state, text):
  connecting   opening the port / looking for NMEA
  nmea         valid NMEA 0183 is arriving, no position fix yet
  fix          a valid position (RMC status A) arrived
  lost         no fix, or no data, for gps_lost_seconds
  stopped      the engine ended (the reason, if any, was sent with emit_error)
"""

import os
import time
from typing import Callable, Optional

import nmea

REPLAY_PREFIX = "REPLAY:"


class SourceError(OSError):
    """The GPS source could not be opened or failed while reading."""


# --------------------------------------------------------------------------
# Sources. readline() returns a text line, or None if nothing arrived in about
# a second. It raises SourceError (an OSError) if the device fails.
# --------------------------------------------------------------------------
class SerialSource:
    ignores_baud = False

    def __init__(self, port: str, baud: int, serial_factory: Optional[Callable] = None):
        if serial_factory is None:
            from serial import Serial   # imported here so tests do not need pyserial
            serial_factory = Serial
        try:
            self._ser = serial_factory(port, baud, timeout=1)
        except OSError as exc:           # pyserial's SerialException is an OSError
            raise SourceError(str(exc)) from exc
        self._buf = b""
        self._lines: list = []

    def readline(self) -> Optional[str]:
        try:
            while not self._lines:
                waiting = getattr(self._ser, "in_waiting", 0) or 1
                chunk = self._ser.read(waiting)
                if not chunk:
                    return None
                self._buf += chunk
                if len(self._buf) > 65536:          # a device that never sends a newline
                    self._buf = self._buf[-1024:]
                parts = self._buf.replace(b"\r", b"\n").split(b"\n")
                self._buf = parts[-1]
                self._lines.extend(p.decode("ascii", errors="ignore") for p in parts[:-1] if p.strip())
        except OSError as exc:
            raise SourceError(str(exc)) from exc
        return self._lines.pop(0)

    def close(self) -> None:
        try:
            if self._ser and getattr(self._ser, "is_open", True):
                self._ser.close()
        except OSError:
            pass


class FileSource:
    """Replays a text file as if it were a GPS. One line is returned about every
    `interval` seconds, and the file repeats when it ends. Blank lines and lines
    starting with # are skipped. A line '@pause N' makes the source silent for N
    seconds (to test "fix lost"). The baud rate is ignored."""

    ignores_baud = True

    def __init__(self, path: str, interval: float = 0.2,
                 clock: Callable = time.monotonic, sleep: Callable = time.sleep):
        try:
            with open(path, "r", encoding="ascii", errors="ignore") as f:
                raw = f.read().splitlines()
        except OSError as exc:
            raise SourceError(f"Cannot open the replay file: {exc}") from exc
        self._items = [ln.strip() for ln in raw if ln.strip() and not ln.strip().startswith("#")]
        if not self._items:
            raise SourceError("The replay file has no NMEA lines.")
        self._i = 0
        self._interval = interval
        self._clock = clock
        self._sleep = sleep
        self._pause_until = 0.0

    def readline(self) -> Optional[str]:
        now = self._clock()
        if now < self._pause_until:
            self._sleep(min(1.0, self._pause_until - now))
            return None
        item = self._items[self._i]
        self._i = (self._i + 1) % len(self._items)
        if item.lower().startswith("@pause"):
            try:
                seconds = float(item.split()[1])
            except (IndexError, ValueError):
                seconds = 5.0
            self._pause_until = self._clock() + seconds
            return None
        self._sleep(self._interval)
        return item

    def close(self) -> None:
        pass


def default_open_source(port: str, baud: int):
    """Open the real source: a COM port, or a replay file for 'REPLAY:<path>'."""
    if port and port.upper().startswith(REPLAY_PREFIX):
        return FileSource(port[len(REPLAY_PREFIX):])
    if not port:
        raise SourceError("No COM port is selected.")
    return SerialSource(port, baud)


# --------------------------------------------------------------------------
# The engine
# --------------------------------------------------------------------------
class GPSEngine:
    """Runs on a worker thread. `baud` is an int, or None for Auto (try each of
    `rates` in order). Callbacks: emit_state(state, text), emit_fix(lat, lon,
    speed, course), emit_error(text), emit_baud(rate). `should_stop()` is polled
    at least once a second."""

    NO_RMC_AFTER_S = 10.0

    def __init__(self, port, baud, rates, *, probe_s=4.0, nmea_timeout_s=5.0, lost_s=10.0,
                 require_checksum=True, open_source=default_open_source,
                 clock=time.monotonic, should_stop=lambda: False,
                 emit_state=lambda s, t: None, emit_fix=lambda *a: None,
                 emit_error=lambda t: None, emit_baud=lambda r: None):
        self.port = port
        self.baud = baud
        self.rates = list(rates)
        self.probe_s = probe_s
        self.nmea_timeout_s = nmea_timeout_s
        self.lost_s = lost_s
        self.require_checksum = require_checksum
        self.open_source = open_source
        self.clock = clock
        self.should_stop = should_stop
        self.emit_state = emit_state
        self.emit_fix = emit_fix
        self.emit_error = emit_error
        self.emit_baud = emit_baud
        self._state = None
        self._state_text = None

    # ---- state helper ----
    def _set_state(self, state, text):
        if state != self._state or text != self._state_text:
            self._state, self._state_text = state, text
            self.emit_state(state, text)

    # ---- the whole run ----
    def run(self) -> None:
        source = None
        try:
            self._set_state("connecting", "Connecting to GPS...")
            source, first = self._connect()
            if source is None:
                return
            self._monitor(source, first)
        except SourceError as exc:
            self.emit_error(f"GPS read error: {exc}")
        finally:
            if source is not None:
                source.close()
            self._set_state("stopped", "GPS stopped.")

    # ---- connecting ----
    def _connect(self):
        """Returns (source, first_sentence) or (None, None) after reporting why."""
        if self.baud is not None:
            return self._try_rate(self.baud, self.nmea_timeout_s, auto=False)

        tried = []
        for rate in self.rates:
            if self.should_stop():
                return None, None
            self._set_state("connecting", f"Looking for GPS data at {rate} baud...")
            src, first = self._try_rate(rate, self.probe_s, auto=True)
            if src is not None:
                return src, first
            tried.append(rate)
            if self._fatal:
                return None, None
        if not self.should_stop():
            self.emit_error(
                "No NMEA 0183 data found at any of these baud rates: "
                + ", ".join(str(r) for r in tried) + ".\n"
                "Check that the right COM port is selected, that the GPS is on, and that no other "
                "program (such as SeaLog) is using the port.")
        return None, None

    _fatal = False

    def _try_rate(self, rate, wait_s, auto):
        try:
            src = self.open_source(self.port, rate)
        except SourceError as exc:
            self._fatal = True
            self.emit_error(f"Failed to open GPS port: {exc}")
            return None, None
        first = self._wait_for_nmea(src, wait_s)
        if first is not None:
            if not getattr(src, "ignores_baud", False):
                self.emit_baud(rate)
            who = "replay file" if getattr(src, "ignores_baud", False) else f"{rate} baud"
            self._set_state("nmea", f"NMEA data detected ({who}); waiting for a position fix...")
            return src, first
        src.close()
        if self.should_stop():
            return None, None
        if not auto:
            self.emit_error(
                f"No NMEA 0183 data was received at {rate} baud within {wait_s:g} seconds.\n"
                "Check the COM port and the baud rate, make sure the GPS is on, and that no other "
                "program (such as SeaLog) is using the port.")
            self._fatal = True
        return None, None

    def _wait_for_nmea(self, src, wait_s):
        deadline = self.clock() + wait_s
        while not self.should_stop():
            line = src.readline()
            if line is not None:
                s = nmea.parse_sentence(line, self.require_checksum)
                if s is not None:
                    return s
            if self.clock() >= deadline:
                return None
        return None

    # ---- after NMEA is detected ----
    def _monitor(self, src, first):
        now = self.clock()
        t_connected = now
        last_nmea = now
        last_fix = None
        seen_rmc = False
        warned_no_rmc = False

        def handle(sentence):
            nonlocal seen_rmc, last_fix
            if sentence.kind != "RMC":
                return
            seen_rmc = True
            rmc = nmea.parse_rmc(sentence)
            if rmc is None:
                return
            if rmc.valid:
                last_fix = self.clock()
                self.emit_fix(rmc.lat, rmc.lon, rmc.speed_kn, rmc.course)
                self._set_state("fix", "GPS fix.")

        handle(first)

        while not self.should_stop():
            line = src.readline()
            now = self.clock()
            if line is not None:
                s = nmea.parse_sentence(line, self.require_checksum)
                if s is not None:
                    last_nmea = now
                    handle(s)

            if last_fix is not None and now - last_fix > self.lost_s:
                self._set_state("lost", "GPS fix lost.")
            elif now - last_nmea > self.lost_s:
                self._set_state("lost", "No data from the GPS.")
            elif last_fix is None and not seen_rmc and not warned_no_rmc \
                    and now - t_connected > self.NO_RMC_AFTER_S:
                warned_no_rmc = True
                self._set_state("nmea", "GPS is sending NMEA, but no RMC (position) sentences.")
