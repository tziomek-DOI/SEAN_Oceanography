# OC Station Metadata Form

A small data-entry form used during SEAN Oceanography surveys. For each CTD cast the observer records the cruise, vessel, observer, CTD, dump, cast, station, fathometer and target depths, position, and comments. The position can come from a GPS (USB puck, Bluetooth GPS that appears as a COM port, or the vessel's navigation feed) or be typed in by hand. The records are saved as JSON and exported as CSV. The CSV is the input to the hex tool (`write_metadata_to_hex_files.bat` and `.ps1`, described below), which writes the station metadata into the CTD `.hex` files. From there the data go into the OC database (`OC.tbl_oc_cast`).

The app is written in Python with PyQt6 (user interface) and pyserial (GPS over a COM port). It is designed to work **offline**: nothing in it needs a network connection.

Users: read `resources\help_station_metadata_form.md` (also under **Help > Help** in the app).

## Requirements

- Windows computer.
- **Python 3.12 from Company Portal.** The launcher uses only that Python and tells you if it is missing.
- The app's libraries (PyQt6, pyserial, etc.) are included in a `libs\` folder. Nothing is installed with pip.
- Optional: a GPS that sends NMEA 0183 `RMC` sentences (any talker: `$GPRMC`, `$GNRMC`, ...).

## Starting the app

Double-click **`oc_station_metadata_form.bat`**. A console window opens, starts the app, and closes by itself when the app exits normally. If something goes wrong the window stays open.

**Test without a GPS:** `python src\oc_station_metadata_form.py --nmea-file resources\test_nmea_sample.txt`. A "Replay" entry appears in the COM port list; the file replays sentences with no fix, a fix, bad lines, and a silence long enough to show "fix lost".

## The files

```
oc_station_metadata_form\
    oc_station_metadata_form.bat         launcher for the form
    write_metadata_to_hex_files.bat      launcher for the hex tool
    src\                                 all the code (.py) and write_metadata_to_hex_files.ps1
    resources\                           shipped defaults (config CSV, stations, stylesheet, help, sample NMEA)
    libs\                                bundled libraries
    tests\                               automated tests and the manual hex-tool tests
```

Inside `src\`:

| File | Purpose |
|---|---|
| `oc_station_metadata_form.py` | The window: layout, menus, Submit / edit flow |
| `form_config.py` | **Field limits that match the database**, config-file reading and checking, form validation |
| `records_store.py` | Loading, saving and exporting records; duplicate check; recent files; remembered folders |
| `nmea.py` | NMEA 0183 checksum and RMC parsing |
| `gps_core.py` | GPS connection logic: fixed baud or Auto, NMEA detection, fix / fix lost, replay source |
| `gps_worker.py` | The Qt thread that runs `gps_core` |
| `app_log.py` | The app's own log file and the "something went wrong" hook |
| `fileio.py` | Safe file writing (temp file, then replace) |
| `app_paths.py` | Where config, data and logs live |
| `version.py` | Version number (CalVer, `YYYY.MM.DD_NN`) |
| `write_metadata_to_hex_files.ps1` | The hex tool script, started by `write_metadata_to_hex_files.bat` in the project folder (see "The hex tool" below) |

## Where things are stored

| What | Where |
|---|---|
| Records (auto-saved JSON) and the running `oc_station_metadata_records.csv` | `%LOCALAPPDATA%\oc_station_metadata_form\data\` |
| Working copies of the config CSV, `stations.txt`, stylesheet; `recent_files.json`, `app_settings.json` | `%LOCALAPPDATA%\oc_station_metadata_form\config\` |
| Launcher log and the app's own log (`oc_station_metadata_form_app.log`, rotating) | `%LOCALAPPDATA%\oc_station_metadata_form\logs\` |
| Shipped defaults (read-only) | `resources\` in the project folder |

Python from Company Portal is a packaged app, so Windows may show these folders under `%LOCALAPPDATA%\Packages\PythonSoftwareFoundation.Python.3.12_...\LocalCache\Local\`. **File > Open Data Folder**, **Settings > Open Config Folder** and **Help > Open Log Folder** open the folder you can actually see.

**Coming from the older layout:** earlier versions kept `config\` and `data\` folders inside the app folder. Those are no longer used and nothing is moved automatically. To keep a customized `stations.txt` or config CSV, copy it into the config folder above (**Settings > Open Config Folder**). Settings that the old file lacks are added the next time the app starts, and the user's own values are kept. Old records are not needed: each survey is its own file.

An existing file in the config folder is never overwritten by a new app version. New settings are appended to the user's config file (their own values are never changed); a copy is kept as `...config.csv.bak`.

## Field limits

They are in one table (`form_config.LIMITS`) and are not user-editable, because they must match the database. When the database changes, change that table.

| Field | Limit | Source |
|---|---|---|
| cruise | 1-50 characters | not in the database; an organising label |
| vessel | 1-24 | DB varchar(24) |
| observer | 2-200 in total; the first observer in the comma-separated list (text before the first comma) 1-50 | DB stores that first observer, varchar(50) |
| ctd | 1 character, from `ctd_values` in the config | DB varchar(1) |
| dump | exactly 4 digits | |
| cast | 1-3 digits, value 0-199 | DB varchar(3) NOT NULL |
| station | 1-2 letters/digits; numeric padded to 2 | DB varchar(2) NOT NULL |
| comments | 512 characters as stored; a line break is stored as the two characters `\n` | DB varchar(512) |

These sizes were checked against the database table (2026-12-08).

## The CSV contract with the PowerShell tool

Columns (do not rename them without changing `write_metadata_to_hex_files.ps1`): `eventDate`, `cruise`, `vessel`, `observers`, `ctd`, `dump`, `cast`, `station`, `fathometer_depth`, `target_depth`, `decimalLatitude`, `decimalLongitude`, `fieldNotes`. The JSON records also carry `recordId`, `positionSource` (`gps` or `manual`) and `positionTime`; these are not written to the CSV.

Characters outside plain ASCII are not supported (stated in the help file).

## The hex tool (`write_metadata_to_hex_files`)

Writes the station metadata from the exported CSV into copies of the CTD `.hex` files. It needs no particular folder layout: the user chooses the folders.

1. In the form: **File > Export CSV File** (saved wherever the user likes).
2. Double-click `write_metadata_to_hex_files.bat` in the project folder. It starts `src\write_metadata_to_hex_files.ps1`, so keep the folder layout as it is.
3. Window 1: open the folder with the `.hex` files and click Open (the files are listed; a folder path can be typed or pasted in the File name box). Window 2: choose the CSV file. A summary is shown; press Enter to run.
4. The updated copies go into `hex_files_with_metadata` inside the `.hex` folder. The originals are never changed.

Details:
- A `.hex` file is matched by name: `<yyMM>_<ctd>_<dump>_<cast>_<station>.hex` (for example `2612_7_0135_001_01.hex`). Records with no matching file are reported as unmatched.
- The whole CSV is checked before any file is touched, and every problem is reported together.
- The observer written to the `.hex` file is the **first observer** in the comma-separated list.
- The windows start in the folders used last time (first run: the form's data folder, or `%LOCALAPPDATA%`). That is remembered in `%LOCALAPPDATA%\write_metadata_to_hex_files\last_folders.txt`.
- The log is `%LOCALAPPDATA%\write_metadata_to_hex_files\write_metadata_to_hex_files.log` (the temp folder if that cannot be written).
- Exit codes: 0 done; -1 a problem, nothing or not everything done; -2 some `.hex` files could not be written; -3 wrong number of arguments; -4 cancelled.
- Advanced: `src\write_metadata_to_hex_files.ps1 <hex folder> <csv file>` runs with no windows.
- To try it by hand with dummy data, see `tests\ps1_manual\PS1_MANUAL_TESTS.md`.

## Behavior decisions worth knowing

- The app **always starts on the default records file, and that file is empty at start-up**; it never reopens the last file. Save As from the default file empties the default file; if records are still in it at start-up (closed without Save As), they are moved to a dated `oc_station_metadata_records_<time>.json` and listed in Recent Files. Use **File > Recent Files** or **File > Load Data File** to continue a survey.
- Every Submit saves the JSON, then appends one row to the running CSV. An edit appends another row; the older row stays as a backup. There is no delete function.
- Coordinates taken from the GPS that are older than `position_max_age_s` (default 60 s) trigger a warning at Submit. Typed coordinates are never checked.
- A damaged records file is renamed `.corrupt-<time>`, never overwritten; the previous save is kept as `<file>.bak`.

## Developing and testing

Install `pytest` in your own Python (it is not bundled in `libs\`), then from the project folder run `python -m pytest tests` (`tests\conftest.py` points pytest at `src\`). The tests cover everything except the window and a real serial port. There is no automated test for the hex tool; use `tests\ps1_manual\`.

Do not put a version number in the file headers. `version.py` is the only version number (it shows in About and at the top of the log); git tracks the history and `CHANGELOG.md` is the readable list.

## Troubleshooting

- **"Python 3.12 from Company Portal was not found":** open Company Portal, install Python 3.12, and start the app again.
- **The window flashes and closes:** the launcher log has the details.
- **GPS will not connect:** another program (for example SeaLog) may be using the COM port. Use GPS > Refresh COM Ports, try **Auto** for the baud rate, and see the message the app shows.
- **A field has a red border on Submit:** that field failed validation. The message lists every problem.
- **The hex tool says nothing was chosen:** a window was closed or cancelled. Run it again.
- **The hex tool reports problems in the CSV:** it lists every row at fault and writes nothing. Fix the records in the form (or the CSV) and export again.
- **The hex tool's windows do not appear:** look for them behind other windows and in the taskbar.
