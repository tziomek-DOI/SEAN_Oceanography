"""
records_store.py
OC Station Metadata Form - saving, loading and exporting the station records.

Standard library only (no Qt), so it can be tested without the GUI.

The records are a JSON list of dicts. Each record has the 13 fields of the CSV
contract (see CSV_FIELDS: do not rename them, write_metadata_to_hex_files.ps1
reads them by name), plus three optional keys the form adds:

    recordId        random id (for the future map and for editing)
    positionSource  "gps" or "manual"
    positionTime    UTC time the coordinates were captured (GPS only)

Old files without those keys load fine, and the old app version ignores them.
"""

import csv
import io
import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from typing import NamedTuple, Optional

import fileio
import form_config

# The CSV contract with write_metadata_to_hex_files.ps1. Order matters to nobody
# (Import-Csv reads by name) but is kept the same as it always was.
CSV_FIELDS = [
    "eventDate", "cruise", "vessel", "observers", "ctd", "dump", "cast", "station",
    "fathometer_depth", "target_depth", "decimalLatitude", "decimalLongitude", "fieldNotes",
]
EXTRA_KEYS = ["recordId", "positionSource", "positionTime"]


def new_record_id() -> str:
    return uuid.uuid4().hex[:12]


def utc_stamp() -> str:
    """Same format as the old app: 2026-12-04 21:03:07Z"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


# --------------------------------------------------------------------------
# One record
# --------------------------------------------------------------------------
def clean_record(raw) -> tuple:
    """Check one loaded record for STRUCTURE only (it must be usable by the
    form and the exporter). Limits are not enforced here, so older data is
    never thrown away; preflight() reports limit problems at export time.
    Returns (record, None) or (None, reason). Adds a recordId if missing."""
    if not isinstance(raw, dict):
        return None, "not a record (expected a JSON object)"
    missing = [k for k in CSV_FIELDS if k not in raw]
    if missing:
        return None, "missing " + ", ".join(missing)

    rec = dict(raw)
    try:
        rec["fathometer_depth"] = int(float(str(rec["fathometer_depth"]).strip()))
        rec["target_depth"] = int(float(str(rec["target_depth"]).strip()))
        rec["decimalLatitude"] = float(rec["decimalLatitude"])
        rec["decimalLongitude"] = float(rec["decimalLongitude"])
    except (TypeError, ValueError):
        return None, "depth, latitude or longitude is not a number"

    for key in ("eventDate", "cruise", "vessel", "observers", "ctd", "dump", "cast", "station", "fieldNotes"):
        value = rec[key]
        rec[key] = "" if value is None else str(value)

    if not rec.get("recordId"):
        rec["recordId"] = new_record_id()
    return rec, None


def csv_row(record: dict) -> dict:
    return {k: record.get(k) for k in CSV_FIELDS}


def same_station_cast(a: dict, b: dict) -> bool:
    return (form_config.normalize_station(a.get("station", "")) ==
            form_config.normalize_station(b.get("station", ""))
            and _cast_number(a.get("cast")) == _cast_number(b.get("cast")))


def _cast_number(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return str(value).strip()


def find_duplicates(records: list, station: str, cast: str, ignore_index: Optional[int] = None) -> list:
    """Indexes of records with the same station and cast. `ignore_index` is the
    record being edited, so it is not compared with itself."""
    probe = {"station": station, "cast": cast}
    return [i for i, r in enumerate(records) if i != ignore_index and same_station_cast(r, probe)]


def preflight(records: list) -> list:
    """Everything write_metadata_to_hex_files.ps1 (or the database) would object
    to. Returns a list of plain-language problems; empty means the CSV is clean."""
    problems: list = []

    seen: dict = {}
    for i, r in enumerate(records):
        key = (form_config.normalize_station(r.get("station", "")), _cast_number(r.get("cast")))
        seen.setdefault(key, []).append(i + 1)
    for (station, cast), rows in seen.items():
        if len(rows) > 1:
            problems.append(
                f"Station {station}, cast {cast} appears {len(rows)} times (list entries "
                f"{', '.join(map(str, rows))}). The hex tool refuses a CSV with duplicates.")

    L = form_config.LIMITS
    for i, r in enumerate(records, start=1):
        who = f"Entry {i} (cast {r.get('cast')}, station {r.get('station')})"
        for key, field in (("cruise", "cruise"), ("vessel", "vessel"), ("observers", "observer")):
            n = len(str(r.get(key, "")).strip())
            if n < L[field].min_len or n > L[field].max_len:
                problems.append(f"{who}: {field} is {n} characters; allowed {L[field].min_len}-{L[field].max_len}.")
        first = form_config.first_observer(str(r.get("observers", "")))
        if not first or len(first) > L["observer_first"].max_len:
            problems.append(f"{who}: the first observer name must be 1-{L['observer_first'].max_len} characters.")
        if len(str(r.get("comments", r.get("fieldNotes", "")))) > L["comments"].max_len:
            problems.append(f"{who}: comments exceed {L['comments'].max_len} characters.")
        st = str(r.get("station", ""))
        if not (1 <= len(st) <= L["station"].max_len):
            problems.append(f"{who}: station must be 1-{L['station'].max_len} characters.")
        if len(str(r.get("cast", ""))) > L["cast"].max_len:
            problems.append(f"{who}: cast is longer than {L['cast'].max_len} characters.")
        if len(str(r.get("dump", ""))) != L["dump"].max_len:
            problems.append(f"{who}: dump must be {L['dump'].max_len} digits.")
        if str(r.get("ctd", "")) == "" or len(str(r.get("ctd", ""))) > L["ctd"].max_len:
            problems.append(f"{who}: CTD must be {L['ctd'].max_len} character.")
        try:
            datetime.strptime(str(r.get("eventDate", "")), "%Y-%m-%d %H:%M:%SZ")
        except ValueError:
            problems.append(f"{who}: eventDate '{r.get('eventDate')}' is not a valid UTC time.")
    return problems


# --------------------------------------------------------------------------
# Loading and saving the JSON file
# --------------------------------------------------------------------------
class LoadResult(NamedTuple):
    status: str        # "ok", "missing", "corrupt"
    records: list      # usable records (empty unless status is "ok")
    skipped: list      # "entry 4: missing cast" ... records that could not be used
    detail: str        # reason for "corrupt"


def load_records(path) -> LoadResult:
    """Read a records file. Never changes any file."""
    path = os.fspath(path)
    if not os.path.exists(path):
        return LoadResult("missing", [], [], "")
    try:
        text = fileio.read_text(path)
    except OSError as exc:
        return LoadResult("corrupt", [], [], f"the file cannot be read ({exc})")
    if not text.strip():
        return LoadResult("corrupt", [], [], "the file is empty")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return LoadResult("corrupt", [], [], f"the JSON is damaged ({exc.msg}, line {exc.lineno})")
    if not isinstance(data, list):
        return LoadResult("corrupt", [], [], "the file is not a list of records")

    records, skipped = [], []
    for i, raw in enumerate(data, start=1):
        rec, reason = clean_record(raw)
        if rec is None:
            skipped.append(f"entry {i}: {reason}")
        else:
            records.append(rec)
    return LoadResult("ok", records, skipped, "")


def backup_path(path) -> str:
    return os.fspath(path) + ".bak"


def save_records(path, records: list) -> None:
    """Write the records atomically. The previous version is kept as '<file>.bak'
    (only if it was itself a valid records file, so a bad file never replaces a
    good backup). Raises OSError."""
    path = os.fspath(path)
    text = json.dumps(records, indent=2)
    if os.path.exists(path) and load_records(path).status == "ok":
        try:
            shutil.copyfile(path, backup_path(path))
        except OSError:
            pass   # a failed backup must not block saving the data
    fileio.atomic_write_text(path, text + "\n", newline="\n")


def quarantine(path) -> str:
    """Rename a damaged file to '<name>.corrupt-<time>' so it is never
    overwritten. Returns the new path. Raises OSError."""
    path = os.fspath(path)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    new = f"{path}.corrupt-{stamp}"
    n = 1
    while os.path.exists(new):
        n += 1
        new = f"{path}.corrupt-{stamp}-{n}"
    os.replace(path, new)
    return new


def ensure_records_file(path) -> None:
    """Create an empty records file if there is none. Raises OSError."""
    if not os.path.exists(os.fspath(path)):
        fileio.atomic_write_text(path, "[]\n", newline="\n")


def archive_records_file(path) -> str:
    """Move a records file (and its '.bak', if any) aside to
    '<name>_<YYYYmmdd-HHMMSS>.json' in the same folder, so nothing is deleted.
    Used at start-up when the default file still holds records from an earlier
    session. Returns the new path. Raises OSError."""
    path = os.fspath(path)
    folder, name = os.path.split(path)
    stem, ext = os.path.splitext(name)
    ext = ext or ".json"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    new = os.path.join(folder, f"{stem}_{stamp}{ext}")
    n = 1
    while os.path.exists(new):
        n += 1
        new = os.path.join(folder, f"{stem}_{stamp}-{n}{ext}")
    os.replace(path, new)
    bak = backup_path(path)
    if os.path.exists(bak):
        try:
            os.replace(bak, backup_path(new))
        except OSError:
            pass
    return new


def reset_records_file(path) -> None:
    """Make a records file empty ('[]') and delete its '.bak', so an old survey
    cannot come back through the default file. Only call this once the records
    are safely in another file. Raises OSError if the empty file cannot be written."""
    path = os.fspath(path)
    fileio.atomic_write_text(path, "[]\n", newline="\n")
    try:
        os.remove(backup_path(path))
    except OSError:
        pass   # no .bak, or it could not be removed: harmless


# --------------------------------------------------------------------------
# CSV: the running file (one row per Submit) and the Export CSV file
# --------------------------------------------------------------------------
def append_running_csv(path, record: dict) -> None:
    """Append one row, with a header if the file is new. Plain ASCII/UTF-8
    without a byte-order mark: non-ASCII text is not supported (see the help
    file), and a BOM could upset the hex tool's CSV reader.
    Every Submit appends, including edits: the older row stays as a backup.
    Raises OSError (for example when the file is open in Excel)."""
    path = os.fspath(path)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    is_new = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, quoting=csv.QUOTE_NONNUMERIC,
                                extrasaction="ignore", lineterminator="\r\n")
        if is_new:
            writer.writeheader()
        writer.writerow(csv_row(record))


def export_csv(path, records: list) -> None:
    """Write the Export CSV file (header plus one row per record) atomically,
    UTF-8 without a byte-order mark. Raises OSError."""
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=CSV_FIELDS, quoting=csv.QUOTE_NONNUMERIC,
                            extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for r in records:
        writer.writerow(csv_row(r))
    fileio.atomic_write_text(path, buf.getvalue(), newline="\r\n", encoding="utf-8")


def keep_copy(path, tag: str) -> str:
    """Copy a file to '<name>.<tag>-<time>.bak' and return the new path. Used before
    the app saves over a file that had unusable entries, so nothing is lost.
    Raises OSError."""
    path = os.fspath(path)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    new = f"{path}.{tag}-{stamp}.bak"
    shutil.copyfile(path, new)
    return new


# --------------------------------------------------------------------------
# Small remembered state: recent files, last folder, last baud choice
# --------------------------------------------------------------------------
def _read_json_dict(path) -> dict:
    try:
        data = json.loads(fileio.read_text(path))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class RecentFiles:
    """The File > Recent Files list (newest first). Stored in a small JSON file;
    any problem reading or writing it is ignored (it is only a convenience)."""

    def __init__(self, path, limit: int = 10):
        self.path = os.fspath(path)
        self.limit = limit
        data = _read_json_dict(self.path)
        files = data.get("files", [])
        self.files: list = [f for f in files if isinstance(f, str)][:limit]

    def add(self, file_path) -> None:
        p = os.path.abspath(os.fspath(file_path))
        key = os.path.normcase(p)
        self.files = [f for f in self.files if os.path.normcase(f) != key]
        self.files.insert(0, p)
        del self.files[self.limit:]
        self._save()

    def remove(self, file_path) -> None:
        key = os.path.normcase(os.path.abspath(os.fspath(file_path)))
        self.files = [f for f in self.files if os.path.normcase(f) != key]
        self._save()

    def _save(self) -> None:
        try:
            fileio.atomic_write_text(self.path, json.dumps({"files": self.files}, indent=2) + "\n", newline="\n")
        except OSError:
            pass


class AppSettings:
    """Things the app remembers between runs (not user-edited): the last folder
    used in the file dialogs and the last baud-rate choice."""

    def __init__(self, path):
        self.path = os.fspath(path)
        self.data = _read_json_dict(self.path)

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def set(self, key: str, value) -> None:
        if self.data.get(key) == value:
            return
        self.data[key] = value
        try:
            fileio.atomic_write_text(self.path, json.dumps(self.data, indent=2) + "\n", newline="\n")
        except OSError:
            pass

    def usable_folder(self, key: str, fallback) -> str:
        """The remembered folder if it still exists, otherwise `fallback`."""
        folder = self.data.get(key)
        if isinstance(folder, str) and os.path.isdir(folder):
            return folder
        return os.fspath(fallback)
