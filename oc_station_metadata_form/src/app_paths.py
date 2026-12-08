"""
app_paths.py
OC Station Metadata Form - where things live on disk.

One place that answers "where does X go?", so no other module builds a
path from __file__ or hard-codes a folder name.

  resources_dir()   resources\\ in the project folder (one level above src\\), under source control. Read-only
                    shipped defaults: oc_station_metadata_form_config.csv,
                    stations.txt, stylesheet_minimal.qss, the help file and
                    the sample NMEA replay file.
  config_dir()      %LOCALAPPDATA%\\oc_station_metadata_form\\config\\
                    The user's working copies of the three default files,
                    plus two small files the app keeps for itself:
                    recent_files.json and app_settings.json.
                    Created on first run by copying from resources_dir();
                    an existing file is NEVER overwritten, so a user's
                    edits survive a new app download.
  data_dir()        %LOCALAPPDATA%\\oc_station_metadata_form\\data\\
                    The auto-saved records JSON and the running
                    oc_station_metadata_records.csv.
  logs_dir()        %LOCALAPPDATA%\\oc_station_metadata_form\\logs\\
                    The .bat launcher's log and the app's own log.

  real_local_root() The folder to show the user in Explorer. Normally the
                    same as local_root(). If Python was installed as a
                    Microsoft Store / Company Portal package, Windows
                    redirects its writes under %LOCALAPPDATA% into
                    %LOCALAPPDATA%\\Packages\\PythonSoftwareFoundation.Python.
                    <version>_<id>\\LocalCache\\Local\\ - Explorer shows
                    that copy, not the path Python reports - so this
                    returns that real location when it exists.

No OneDrive / Home_Drive is used by this app: it is run offline at sea,
and the records are submitted by the user once back on the network.

Standard library only, so the main script can import this before the
vendored libs are on sys.path.
"""

import os
import shutil
from pathlib import Path

APP_NAME = "oc_station_metadata_form"

CONFIG_CSV_NAME = "oc_station_metadata_form_config.csv"
STATIONS_NAME = "stations.txt"
STYLESHEET_NAME = "stylesheet_minimal.qss"
HELP_NAME = "help_station_metadata_form.md"
SAMPLE_NMEA_NAME = "test_nmea_sample.txt"

# The files shipped in resources/ and copied (once) into config_dir().
DEFAULT_CONFIG_FILES = (CONFIG_CSV_NAME, STATIONS_NAME, STYLESHEET_NAME)


def app_dir() -> Path:
    """The project folder: the one that holds resources/ and libs/. This file lives in its src/ folder."""
    return Path(__file__).resolve().parent.parent


def resources_dir() -> Path:
    return app_dir() / "resources"


def local_root() -> Path:
    """%LOCALAPPDATA%\\oc_station_metadata_form (not created here)."""
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / APP_NAME


def real_local_root() -> Path:
    """Where local_root() really is, as Explorer sees it. See module
    docstring. Falls back to local_root() when no packaged-Python copy
    exists."""
    base = os.environ.get("LOCALAPPDATA")
    if base:
        packages = Path(base) / "Packages"
        try:
            for pkg in sorted(packages.glob("PythonSoftwareFoundation.Python.*")):
                candidate = pkg / "LocalCache" / "Local" / APP_NAME
                if candidate.is_dir():
                    return candidate
        except OSError:
            pass
    return local_root()


def config_dir() -> Path:
    return local_root() / "config"


def data_dir() -> Path:
    return local_root() / "data"


def logs_dir() -> Path:
    return local_root() / "logs"


def real_config_dir() -> Path:
    return real_local_root() / "config"


def real_data_dir() -> Path:
    return real_local_root() / "data"


def real_logs_dir() -> Path:
    return real_local_root() / "logs"


def config_csv_path() -> Path:
    return config_dir() / CONFIG_CSV_NAME


def shipped_config_csv_path() -> Path:
    return resources_dir() / CONFIG_CSV_NAME


def stations_path() -> Path:
    return config_dir() / STATIONS_NAME


def stylesheet_path() -> Path:
    return config_dir() / STYLESHEET_NAME


def recent_files_path() -> Path:
    return config_dir() / "recent_files.json"


def app_settings_path() -> Path:
    return config_dir() / "app_settings.json"


def help_file_path() -> Path:
    return resources_dir() / HELP_NAME


def documents_dir() -> Path:
    """The user's Documents folder. No longer used as a starting folder (the
    file dialogs now start in the data folder); kept for reference."""
    docs = Path.home() / "Documents"
    return docs if docs.is_dir() else Path.home()


def ensure_dirs() -> None:
    """Create the config and data folders if they are missing. Raises
    OSError if that is not possible."""
    config_dir().mkdir(parents=True, exist_ok=True)
    data_dir().mkdir(parents=True, exist_ok=True)


def ensure_default_config_files() -> tuple[list[str], list[str]]:
    """Copy each shipped default into config_dir() ONLY if the user does
    not already have that file. Returns (copied, problems): the names
    copied, and plain-language descriptions of anything that could not be
    copied (default missing from resources/, or the copy failed)."""
    copied: list[str] = []
    problems: list[str] = []
    for name in DEFAULT_CONFIG_FILES:
        dest = config_dir() / name
        if dest.exists():
            continue
        src = resources_dir() / name
        if not src.is_file():
            problems.append(f"Default file '{name}' is missing from {resources_dir()}")
            continue
        try:
            shutil.copyfile(src, dest)
            copied.append(name)
        except OSError as exc:
            problems.append(f"Could not copy '{name}' to {config_dir()} ({exc})")
    return copied, problems
