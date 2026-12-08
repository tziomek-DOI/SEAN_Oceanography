"""
nmea.py
OC Station Metadata Form - NMEA 0183 parsing (standard library only, no Qt).

Only what the app needs: check that a line is a well-formed NMEA 0183
sentence (checksum verified) and read a position out of an RMC sentence.
Any talker is accepted ($GPRMC, $GNRMC, $GLRMC, ...).
"""

import re
from typing import NamedTuple, Optional


class Sentence(NamedTuple):
    talker: str      # "GP", "GN", ... ("" for proprietary sentences)
    kind: str        # "RMC", "GGA", ... (or the whole id for proprietary ones)
    fields: list     # all comma-separated fields, fields[0] is the sentence id
    raw: str


class Rmc(NamedTuple):
    valid: bool      # True only when status is A and the position parsed
    lat: float
    lon: float
    speed_kn: float
    course: float


_ID_RE = re.compile(r"^[A-Z0-9]{3,8}$")
_LAT_RE = re.compile(r"^(\d{2})(\d{2}(?:\.\d*)?)$")
_LON_RE = re.compile(r"^(\d{3})(\d{2}(?:\.\d*)?)$")


def checksum(body: str) -> int:
    """XOR of every character between '$' and '*'."""
    value = 0
    for ch in body:
        value ^= ord(ch)
    return value


def make_sentence(body: str) -> str:
    """Build a complete sentence with a correct checksum, e.g.
    make_sentence("GPRMC,...") -> "$GPRMC,...*6A". Used by tests and to
    make the sample replay file."""
    return f"${body}*{checksum(body):02X}"


def parse_sentence(line: str, require_checksum: bool = True) -> Optional[Sentence]:
    """Return a Sentence if `line` holds a well-formed NMEA 0183 sentence,
    otherwise None. A checksum that is present must be correct. If
    require_checksum is True a sentence without one is rejected."""
    if not line:
        return None
    line = line.strip()
    start = line.find("$")
    if start < 0:
        return None
    line = line[start:]

    body, star, cs = line[1:].partition("*")
    if not body:
        return None
    if any(ord(c) < 32 or ord(c) > 126 for c in body):
        return None

    if star:
        cs = cs.strip()
        if len(cs) != 2:
            return None
        try:
            expected = int(cs, 16)
        except ValueError:
            return None
        if checksum(body) != expected:
            return None
    elif require_checksum:
        return None

    fields = body.split(",")
    ident = fields[0]
    if not _ID_RE.match(ident):
        return None

    if len(ident) == 5 and ident.isalpha():
        talker, kind = ident[:2], ident[2:]
    else:
        talker, kind = "", ident
    return Sentence(talker, kind, fields, line)


def parse_rmc(sentence: Sentence) -> Optional[Rmc]:
    """Read an RMC sentence. Returns None if the sentence is not RMC or is
    malformed; Rmc(valid=False, ...) when it is well-formed but has no fix
    (status V)."""
    if sentence is None or sentence.kind != "RMC":
        return None
    f = sentence.fields
    if len(f) < 7:
        return None

    if f[2] != "A":
        return Rmc(False, 0.0, 0.0, 0.0, 0.0)

    m_lat = _LAT_RE.match(f[3])
    m_lon = _LON_RE.match(f[5])
    if not m_lat or not m_lon:
        return None
    if f[4] not in ("N", "S") or f[6] not in ("E", "W"):
        return None

    try:
        lat_deg, lat_min = int(m_lat.group(1)), float(m_lat.group(2))
        lon_deg, lon_min = int(m_lon.group(1)), float(m_lon.group(2))
    except ValueError:
        return None
    if lat_min >= 60 or lon_min >= 60 or lat_deg > 90 or lon_deg > 180:
        return None

    lat = lat_deg + lat_min / 60.0
    lon = lon_deg + lon_min / 60.0
    if f[4] == "S":
        lat = -lat
    if f[6] == "W":
        lon = -lon

    speed = _to_float(f[7]) if len(f) > 7 else 0.0
    course = _to_float(f[8]) if len(f) > 8 else 0.0
    return Rmc(True, lat, lon, speed, course)


def _to_float(text: str) -> float:
    try:
        return float(text) if text else 0.0
    except ValueError:
        return 0.0
