"""
form_config.py
OC Station Metadata Form - field limits, config file handling and form validation.

Standard library only (no Qt), so it can be tested without the GUI.

Two kinds of numbers live here, and they are kept apart on purpose:

  LIMITS    Sizes that must match the OC database (OC.tbl_oc_cast) and the
            hex-file tool. They are fixed in code. Users cannot change them
            in the config file, so they cannot get out of step with the
            database again. When the database changes, change LIMITS (and
            nothing else).

  SETTINGS  Operating settings users may change in the config CSV
            (coordinate ranges, GPS timeouts, baud list, ...). Each has a
            type, a default and an allowed range. A missing or bad value
            falls back to the default and is reported; it never crashes
            the app.
"""

import csv
import os
import re
import shutil
from datetime import datetime
from typing import NamedTuple, Optional

import fileio


# --------------------------------------------------------------------------
# LIMITS - must match the database. Not user-editable.
# --------------------------------------------------------------------------
class Limit(NamedTuple):
    min_len: int
    max_len: int


LIMITS = {
    "cruise": Limit(1, 50),            # not in the DB; an organising label for the PIs
    "vessel": Limit(1, 24),            # DB varchar(24)
    "observer": Limit(2, 200),         # whole crew list (JSON/CSV)
    "observer_first": Limit(1, 50),    # first name only: this is what reaches the hex file and the DB (varchar(50))
    "ctd": Limit(1, 1),                # DB varchar(1)
    "dump": Limit(4, 4),               # exactly 4 digits
    "cast": Limit(1, 3),               # DB varchar(3)
    "station": Limit(1, 2),            # DB varchar(2)
    "comments": Limit(0, 512),         # DB varchar(512), counted on the STORED text (newline = 2 characters)
}

CAST_MIN, CAST_MAX = 0, 199            # value range for the cast number
DEPTH_MIN, DEPTH_MAX = 1, 999          # fathometer and target depth, metres

# --------------------------------------------------------------------------
# SETTINGS - user-editable in the config CSV.
#   key: (kind, default, minimum, maximum)    kinds: float, int, str, intlist, strlist
# --------------------------------------------------------------------------
SETTINGS = {
    "latitude_min": ("float", 58.0, -90.0, 90.0),
    "latitude_max": ("float", 60.0, -90.0, 90.0),
    "latitude_decimal_places": ("int", 6, 0, 8),
    "longitude_min": ("float", -137.0, -180.0, 180.0),
    "longitude_max": ("float", -134.0, -180.0, 180.0),
    "longitude_decimal_places": ("int", 6, 0, 8),
    "json_records": ("str", "oc_station_metadata_records.json", None, None),
    "ctd_values": ("strlist", ["7", "8"], None, None),
    "gps_baud_default": ("int", 4800, 300, 921600),
    "gps_baud_rates": ("intlist", [4800, 9600, 38400, 115200], 300, 921600),
    "gps_probe_seconds": ("float", 4.0, 1.0, 30.0),
    "gps_nmea_timeout_s": ("float", 5.0, 1.0, 120.0),
    "gps_lost_seconds": ("float", 10.0, 2.0, 300.0),
    "gps_button_max_age_s": ("float", 5.0, 1.0, 300.0),
    "position_max_age_s": ("float", 60.0, 5.0, 3600.0),
    "gps_require_checksum": ("int", 1, 0, 1),
}

# Settings that older versions had. They are ignored now (the limits are fixed
# in code, or the setting was never used). Not an error if a user's file has them.
RETIRED_KEYS = {
    "app_window_width", "app_window_height", "cruise_max_length", "vessel_max_length",
    "observer_max_length", "comments_max_length", "dump_max_length", "cast_max_length",
}

HEADER_LINE = "parameter,value"


# --------------------------------------------------------------------------
# Reading the config text
# --------------------------------------------------------------------------
class ParsedLines(NamedTuple):
    values: dict      # key -> raw string value (last one wins)
    problems: list    # lines that cannot be used (block a save in Edit Config)
    notes: list       # harmless remarks (duplicate keys, retired keys, unknown keys)


def parse_lines(text: str) -> ParsedLines:
    """Split config text into key/value pairs. Lines starting with # and blank
    lines are skipped. The header line 'parameter,value' is optional."""
    values: dict = {}
    problems: list = []
    notes: list = []
    seen_data = False

    for number, raw in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), start=1):
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        if not seen_data:
            seen_data = True
            if line.replace(" ", "").lower() == HEADER_LINE:
                continue
        try:
            row = next(csv.reader([line]))
        except (csv.Error, StopIteration):
            problems.append(f"Line {number}: cannot read '{line}'.")
            continue
        if len(row) < 2 or not row[0].strip():
            problems.append(f"Line {number}: '{line}' needs the form  name,value")
            continue
        key = row[0].strip()
        value = ",".join(row[1:]).strip()   # a value may itself contain commas (lists)
        if key in values:
            notes.append(f"'{key}' appears more than once; the last one is used.")
        values[key] = value
    return ParsedLines(values, problems, notes)


def _split_list(raw: str) -> list:
    return [p for p in re.split(r"[;,\s]+", raw.strip()) if p]


class Config:
    """The settings, checked and typed. Every SETTINGS key is an attribute.
    `problems` lists values that were bad (the default was used instead)."""

    # Declared here so editors (PyCharm) and type checkers know every setting: __init__ creates
    # them with setattr(), which they cannot see. The test suite checks that this list and
    # SETTINGS stay in step (test_config_annotations_match_settings).
    latitude_min: float
    latitude_max: float
    latitude_decimal_places: int
    longitude_min: float
    longitude_max: float
    longitude_decimal_places: int
    json_records: str
    ctd_values: list[str]
    gps_baud_default: int
    gps_baud_rates: list[int]
    gps_probe_seconds: float
    gps_nmea_timeout_s: float
    gps_lost_seconds: float
    gps_button_max_age_s: float
    position_max_age_s: float
    gps_require_checksum: int

    def __init__(self, values: Optional[dict] = None):
        self.problems: list = []
        self.notes: list = []
        values = values or {}

        for key, (kind, default, lo, hi) in SETTINGS.items():
            raw = values.get(key)
            if raw is None or str(raw).strip() == "":
                setattr(self, key, _copy_default(default))
                continue
            parsed, error = _convert(kind, str(raw), lo, hi)
            if error:
                self.problems.append(f"{key}: {error} (using the default: {_show(default)})")
                setattr(self, key, _copy_default(default))
            else:
                setattr(self, key, parsed)

        for key in values:
            if key in RETIRED_KEYS:
                self.notes.append(f"'{key}' is no longer used and was ignored.")
            elif key not in SETTINGS:
                self.notes.append(f"Unknown setting '{key}' was ignored (check the spelling).")

        self._cross_check()

    def _cross_check(self):
        for lo_key, hi_key in (("latitude_min", "latitude_max"), ("longitude_min", "longitude_max")):
            if getattr(self, lo_key) >= getattr(self, hi_key):
                self.problems.append(
                    f"{lo_key} must be less than {hi_key} (using the defaults for both).")
                setattr(self, lo_key, SETTINGS[lo_key][1])
                setattr(self, hi_key, SETTINGS[hi_key][1])

        name = self.json_records
        if (os.path.basename(name) != name or "\\" in name or "/" in name
                or not name.lower().endswith(".json")):
            self.problems.append(
                "json_records must be a plain file name ending in .json, with no folder "
                f"(using the default: {SETTINGS['json_records'][1]}).")
            self.json_records = SETTINGS["json_records"][1]

        bad_ctd = [v for v in self.ctd_values if len(v) != LIMITS["ctd"].max_len]
        if bad_ctd or not self.ctd_values:
            self.problems.append("ctd_values must be single characters, such as 7;8 "
                                 "(using the default: 7;8).")
            self.ctd_values = _copy_default(SETTINGS["ctd_values"][1])

        # Rates in a sensible order, without repeats; the default rate is always allowed.
        seen, rates = set(), []
        for r in self.gps_baud_rates:
            if r not in seen:
                seen.add(r)
                rates.append(r)
        self.gps_baud_rates = rates

    @property
    def require_checksum(self) -> bool:
        return bool(self.gps_require_checksum)


def _copy_default(default):
    return list(default) if isinstance(default, list) else default


def _show(default) -> str:
    return ";".join(str(x) for x in default) if isinstance(default, list) else str(default)


def _convert(kind: str, raw: str, lo, hi):
    """Return (value, error_text). error_text is None when the value is good."""
    raw = raw.strip()
    try:
        if kind == "int":
            if not re.fullmatch(r"[+-]?\d+", raw):
                return None, f"'{raw}' is not a whole number"
            value = int(raw)
        elif kind == "float":
            value = float(raw)
            if value != value or value in (float("inf"), float("-inf")):
                return None, f"'{raw}' is not a usable number"
        elif kind == "str":
            return raw, None
        elif kind == "strlist":
            items = _split_list(raw)
            if not items:
                return None, "no values given"
            return items, None
        elif kind == "intlist":
            items = _split_list(raw)
            if not items:
                return None, "no values given"
            out = []
            for item in items:
                if not re.fullmatch(r"\d+", item):
                    return None, f"'{item}' is not a whole number"
                n = int(item)
                if (lo is not None and n < lo) or (hi is not None and n > hi):
                    return None, f"{n} is outside {lo} to {hi}"
                out.append(n)
            return out, None
        else:
            return None, f"unknown kind {kind}"
    except ValueError:
        return None, f"'{raw}' is not a number"

    if (lo is not None and value < lo) or (hi is not None and value > hi):
        return None, f"{value} is outside {lo} to {hi}"
    return value, None


def load_config(text: str) -> Config:
    parsed = parse_lines(text)
    cfg = Config(parsed.values)
    cfg.problems = list(parsed.problems) + cfg.problems
    cfg.notes = list(parsed.notes) + cfg.notes
    return cfg


def check_config_text(text: str):
    """For the Edit Config dialog. Returns (errors, warnings). Errors mean the
    file should not be saved."""
    parsed = parse_lines(text)
    cfg = Config(parsed.values)
    errors = list(parsed.problems) + list(cfg.problems)
    warnings = list(parsed.notes) + list(cfg.notes)
    return errors, warnings


# --------------------------------------------------------------------------
# Adding new settings to a user's existing config file
# --------------------------------------------------------------------------
def _shipped_blocks(shipped_text: str) -> dict:
    """key -> (comment_lines, 'key,value' line) for every setting in the shipped file."""
    blocks = {}
    comments: list = []
    seen_data = False
    for raw in shipped_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip().lstrip("\ufeff")
        if not line:
            comments = []
        elif line.startswith("#"):
            comments.append(line)
        else:
            if not seen_data:
                seen_data = True
                if line.replace(" ", "").lower() == HEADER_LINE:
                    comments = []
                    continue
            key = line.split(",", 1)[0].strip()
            blocks[key] = (comments, line)
            comments = []
    return blocks


def merge_missing_keys(user_text: str, shipped_text: str, version: str = "", today: str = ""):
    """Return (new_text, added_keys). Settings that are in the shipped file but
    not in the user's file are appended at the end, with their comments. Nothing
    the user wrote is changed, moved or removed."""
    user_keys = set(parse_lines(user_text).values)
    blocks = _shipped_blocks(shipped_text)
    missing = [k for k in blocks if k not in user_keys]
    if not missing:
        return user_text, []

    eol = "\r\n" if "\r\n" in user_text else "\n"
    out = user_text
    if out and not out.endswith("\n"):
        out += eol
    label = f"# ---- Settings added by version {version} {today}".rstrip() + " ----"
    out += eol + label + eol
    for key in missing:
        comments, line = blocks[key]
        for c in comments:
            out += c + eol
        out += line + eol
    return out, missing


def merge_config_file(user_path, shipped_path, version: str = "") -> list:
    """Merge into the user's config file on disk. Makes '<file>.bak' first.
    Returns the list of keys added (empty if nothing changed). Raises OSError."""
    user_text = fileio.read_text(user_path)
    shipped_text = fileio.read_text(shipped_path)
    # Keep the user's own line endings when comparing; read_text normalised them,
    # so detect them from the raw bytes instead.
    with open(user_path, "rb") as f:
        raw = f.read()
    eol = "\r\n" if b"\r\n" in raw else "\n"
    new_text, added = merge_missing_keys(user_text.replace("\n", eol), shipped_text, version,
                                         datetime.now().strftime("%Y-%m-%d"))
    if not added:
        return []
    shutil.copyfile(user_path, str(user_path) + ".bak")
    fileio.atomic_write_text(user_path, new_text, newline=eol)
    return added


# --------------------------------------------------------------------------
# Stations
# --------------------------------------------------------------------------
_STATION_RE = re.compile(r"^[A-Za-z0-9]{1,2}$")


def normalize_station(text: str) -> str:
    """'3' -> '03', '03' -> '03', 'm1' -> 'M1'. Numeric stations are padded to
    2 digits; anything else is used as typed (upper case)."""
    s = (text or "").strip()
    if s.isascii() and s.isdigit():
        return s.zfill(LIMITS["station"].max_len) if len(s) < LIMITS["station"].max_len else s
    return s.upper()


def check_stations_text(text: str):
    """Returns (stations, problems). `stations` are the usable entries,
    normalised, in file order, without repeats. `problems` describes every
    entry that is too long, has odd characters or repeats."""
    stations: list = []
    problems: list = []
    seen = set()
    for number, raw in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), start=1):
        s = raw.strip()
        if not s:
            continue
        if not _STATION_RE.match(s):
            problems.append(
                f"Line {number}: '{s}' is not allowed. A station is 1 or 2 letters or digits "
                f"(the database allows {LIMITS['station'].max_len} characters).")
            continue
        norm = normalize_station(s)
        if norm in seen:
            problems.append(f"Line {number}: station '{norm}' is listed more than once.")
            continue
        seen.add(norm)
        stations.append(norm)
    return stations, problems


def default_stations() -> list:
    return [f"{i:02d}" for i in range(0, 25)]


# --------------------------------------------------------------------------
# Comments: newlines are stored as the two characters backslash + n
# --------------------------------------------------------------------------
def stored_comment(text: str) -> str:
    """What is saved: line breaks become the 2-character sequence \\n."""
    t = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u2028", "\n").replace("\u2029", "\n")
    return t.strip().replace("\n", "\\n")


def display_comment(stored: str) -> str:
    """What is shown when a saved record is edited: \\n becomes a real line break."""
    return (stored or "").replace("\\n", "\n")


def first_observer(text: str) -> str:
    """The name that reaches the hex file and the database: everything before
    the first comma."""
    return (text or "").split(",", 1)[0].strip()


def stored_length(text: str) -> int:
    """Length of `text` once saved (a line break counts as 2 characters), without
    trimming. Used for the live counter and the limit while typing."""
    t = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u2028", "\n").replace("\u2029", "\n")
    return len(t.replace("\n", "\\n"))


# --------------------------------------------------------------------------
# Form validation (used by Submit)
# --------------------------------------------------------------------------
FIELD_LABELS = {
    "cruise": "Cruise", "vessel": "Vessel", "observer": "Observer", "ctd": "CTD#", "dump": "Dump#",
    "cast": "Cast#", "station": "Station", "fathometer": "Fathometer depth", "target": "Target depth",
    "latitude": "Latitude", "longitude": "Longitude", "comments": "Comments",
}

_DIGITS = re.compile(r"^[0-9]+$")


def validate_form(v: dict, cfg: Config) -> list:
    """Check the typed values. `v` has the keys of FIELD_LABELS, all as text
    (comments as typed, with real line breaks). Returns a list of
    (field_key, message), in form order; empty when everything is fine."""
    errors: list = []

    def add(key, message):
        errors.append((key, message))

    def text(key):
        return (v.get(key) or "").strip()

    # cruise
    cruise = text("cruise")
    lim = LIMITS["cruise"]
    if not cruise:
        add("cruise", "Cruise is required.")
    elif len(cruise) > lim.max_len:
        add("cruise", f"Cruise must be {lim.max_len} characters or fewer.")

    # vessel
    vessel = text("vessel")
    lim = LIMITS["vessel"]
    if not vessel:
        add("vessel", "Vessel is required.")
    elif len(vessel) > lim.max_len:
        add("vessel", f"Vessel must be {lim.max_len} characters or fewer (database limit).")

    # observer
    observer = text("observer")
    lim = LIMITS["observer"]
    first_lim = LIMITS["observer_first"]
    if not observer:
        add("observer", "Observer is required.")
    elif len(observer) < lim.min_len:
        add("observer", f"Observer must be at least {lim.min_len} characters.")
    elif len(observer) > lim.max_len:
        add("observer", f"The observer list must be {lim.max_len} characters or fewer.")
    else:
        first = first_observer(observer)
        if not first:
            add("observer", "The first observer name is empty. Start with a name; separate more names with commas.")
        elif len(first) > first_lim.max_len:
            add("observer",
                f"The first observer name must be {first_lim.max_len} characters or fewer: it is the "
                "name stored in the database. Separate more names with commas.")

    # ctd
    ctd = text("ctd")
    if not ctd:
        add("ctd", "CTD# is required.")
    elif ctd not in cfg.ctd_values:
        add("ctd", f"CTD# must be one of: {', '.join(cfg.ctd_values)}.")

    # dump
    dump = text("dump")
    lim = LIMITS["dump"]
    if not dump:
        add("dump", "Dump# is required.")
    elif not _DIGITS.match(dump) or len(dump) != lim.max_len:
        add("dump", f"Dump# must be {lim.max_len} digits (pad with leading 0, such as '0334').")

    # cast
    cast = text("cast")
    lim = LIMITS["cast"]
    if not cast:
        add("cast", "Cast# is required.")
    elif not _DIGITS.match(cast) or len(cast) > lim.max_len:
        add("cast", f"Cast# must be numeric, 1 to {lim.max_len} digits.")
    elif not (CAST_MIN <= int(cast) <= CAST_MAX):
        add("cast", f"Cast# must be between {CAST_MIN} and {CAST_MAX}.")

    # station
    station = text("station")
    lim = LIMITS["station"]
    if not station:
        add("station", "Station is required.")
    elif not _STATION_RE.match(station) or len(station) > lim.max_len:
        add("station", f"Station must be 1 or {lim.max_len} letters or digits.")

    # depths
    for key in ("fathometer", "target"):
        value = text(key)
        label = FIELD_LABELS[key]
        if not value:
            add(key, f"{label} is required.")
        elif not _DIGITS.match(value) or not (DEPTH_MIN <= int(value) <= DEPTH_MAX):
            add(key, f"{label} must be a whole number of metres, {DEPTH_MIN} to {DEPTH_MAX}.")

    # latitude / longitude
    for key, lo, hi in (("latitude", cfg.latitude_min, cfg.latitude_max),
                        ("longitude", cfg.longitude_min, cfg.longitude_max)):
        value = text(key)
        label = FIELD_LABELS[key]
        if not value:
            add(key, f"{label} is required.")
            continue
        try:
            number = float(value)
        except ValueError:
            number = None
        if number is None or not (lo <= number <= hi):
            add(key, f"{label} must be a decimal value between {lo} and {hi}.")

    # comments (optional). The limit applies to the stored text.
    stored = stored_comment(v.get("comments") or "")
    lim = LIMITS["comments"]
    if len(stored) > lim.max_len:
        add("comments",
            f"Comments are {len(stored)} characters when saved (a line break counts as 2). "
            f"The limit is {lim.max_len}.")

    return errors
