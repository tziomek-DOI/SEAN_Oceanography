# Change Log - OC Station Metadata Form

## 2026.12.08_01

Reorganization and the hex tool. The form's behavior is unchanged.

- **Folder layout:** all `.py` files and `write_metadata_to_hex_files.ps1` are in `src\`; the project folder holds the two launchers (`oc_station_metadata_form.bat`, `write_metadata_to_hex_files.bat`), `resources\`, `libs\` and `tests\`. `app_paths.app_dir()` is now the project folder (one level above `src\`), so `resources\` is found there; `libs\` is found the same way. Both launchers point into `src\`.
- **Hex tool joins this project.** `write_metadata_to_hex_files.ps1` 1.3: started with no arguments it opens two Windows Open dialogs (the .hex folder, then the CSV file), starting in the folders used last time (first run: the form's data folder, or `%LOCALAPPDATA%`). With two arguments it works as before. New exit code -4 = cancelled. The log moved to `%LOCALAPPDATA%\write_metadata_to_hex_files\` (temp folder if that cannot be written). No folder layout is assumed any more.
- `write_metadata_to_hex_files.bat` only starts the script.
- Removed the per-file "Version:" header lines from the eight modules; `version.py` is the only version number.
- Wording: the observer stored in the database and written to the `.hex` file is the first observer in the comma-separated list, not a "first name". Code comments and the field tooltip still say "first name"; they will be reworded with the next code change.
- Help file: new steps for the hex tool, and a note on Bluetooth GPS (stays listed when off; baud has no effect).
- Tests: `tests\conftest.py` makes pytest find `src\`; one new test checks that the shipped defaults are where `app_paths` looks (109 tests).

## 2026.12.04_07

- **GPS error text no longer fills the status bar.** The full error (for example "Failed to open GPS port: ...") was written into the permanent GPS label at the right. Together with the default-file notice it filled the whole bar, was cut off, and left no room for temporary messages such as the Refresh COM Ports confirmation. Now the error is a temporary status-bar message (20 s, `GPS_ERROR_MESSAGE_MS`), and the GPS label keeps a short "GPS: connection failed" with the full text as its tooltip. The note clears on the next Connect or on Disconnect. The pop-up and the log are unchanged.

## 2026.12.04_06

Code clean-up for PyCharm warnings; no change in what the app does.
- `form_config.Config` now declares every setting as a typed attribute (latitude_min ... gps_require_checksum). They were created with `setattr()`, which editors cannot see. A new test fails if this list and `SETTINGS` ever differ.
- COM ports: the `serial` import moved into a small function `list_serial_ports()`, so there is no module-level name that can be `None`.
- `_baud_prev_index`, the Recent Files menu, the "Show GPS errors" item and the GPS Connect/Disconnect items are now created in `__init__`.
- Removed an unused variable in the close prompt.

## 2026.12.04_05

- **File paths moved out of message text.** Message boxes now name a file by its name only (for example 'oc_station_metadata_records.json') and put the full path and the technical error text under **Show Details**. This avoids the odd line break after `C:` in long paths, and is easier for non-IT users to read. 22 message boxes were changed. The wider-box rule from _04 was removed because it made no difference.
- Not changed: boxes that carry no path (input errors, GPS messages, the close prompt).

## 2026.12.04_04

- **Persistent "use Save As" notice.** While the app is on the default records file, a bold black-on-yellow notice stays in the status bar: "Using the default file - use File > Save Data File As to name this survey". It disappears when the user does Save As or loads a named file, and comes back if the default file is loaded again. It replaces the three 15-second status messages that were too easy to miss. Colour and wording are `DEFAULT_NOTICE_STYLE` / `DEFAULT_FILE_NOTICE` near the top of the main file (the yellow is `EDIT_TITLE_COLOR`).

## 2026.12.04_03

- **Fixed: Clear fields / Submit could wipe cruise details that were locked.** If a saved record was clicked first and Lock Cruise Details was ticked afterwards, leaving edit mode put back the older (often blank) cruise details that had been held aside when the record was clicked. Locking now takes what is on screen at that moment as the details to keep. Found by reproducing it with the window test (the new tests fail on the old code and pass now).
- Help file: says plainly that there is no Save button because every Submit and Update record is saved at once.

## 2026.12.04_02

Fixes from the first run of the pre-release checklist.
- **Old records no longer come back at start-up.** Before, Save As copied the records to the new file but left them in the default file, so the next start showed them again and a click on one filled the form. Now: (1) after a successful Save As from the default file, the default file is emptied (only after the new file reads back with every record); (2) if the default file still holds records at start-up (app closed without Save As), they are moved to `oc_station_metadata_records_<date-time>.json` in the data folder, added to File > Recent Files, the list starts empty, and a one-time message says where they went. If they cannot be moved, they stay on screen with a warning so the first Submit cannot overwrite them unseen.
- The close reminder and the help file say what happens to records left in the default file.
- The "Station Survey - editing cast ... / station ..." title is yellow while a saved record is edited (`EDIT_TITLE_COLOR` near the top of the main file; `"#00ff00"` gives the lime green; `None` turns it off).
- Unchanged on purpose: coordinates fill only when "Get Current Coordinates" is clicked (the original app's automatic fill was already commented out).

## 2026.12.04_01

A rework with no change to the layout of the form. Based on the audit of 2026-12-04 (see AUDIT_2026-12-04.md, DESIGN_2026-12-04.md). The code is split into small modules; everything except the window and the serial port has automated tests.

**Field limits (the main reason for this release)**
- All limits that must match the OC database are in one table (`form_config.LIMITS`) and are used by the widgets AND the Submit checks. Fixed: Submit rejected vessel names of 21-24 characters (the database allows 24); comments were allowed up to 1000 (database 512) and the box had no character limit; observer was checked only against a config value; cruise had two different limits.
- Cruise is 50 characters (not in the database). Observer is up to 200 characters in total; the first name (the one stored in the database) must be 50 or fewer.
- Comments are limited while typing (including paste), counted as they are stored (a line break counts as 2); a "123/512" counter is shown under the box. Editing a saved record now shows real line breaks instead of a literal `\n`.
- `comments_max_length` was used as a pixel height; the box height is now a code constant.
- Station: `stations.txt` entries must be 1-2 letters/digits; numeric stations are padded to 2 digits, others are used as typed (for example M1).

**Config file**
- The config now holds only operating settings. Retired keys (`*_max_length`, `app_window_width/height`) are ignored. New keys: `ctd_values`, `gps_baud_default`, `gps_baud_rates`, `gps_probe_seconds`, `gps_nmea_timeout_s`, `gps_lost_seconds`, `gps_button_max_age_s`, `position_max_age_s`, `gps_require_checksum`.
- Values are checked. A missing, blank or wrong value falls back to its default and is reported once at start-up; a line without a comma no longer crashes the app. **Edit Config** checks the text and will not save it if it has errors.
- New keys are appended to an existing user config at start-up (the user's values are untouched; `.bak` copy made).

**Records**
- Saves are atomic (temp file, then replace) and keep a `.bak` of the previous save. A damaged file is renamed `.corrupt-<time>` and the backup is offered; it is never overwritten with an empty list. Records that cannot be read are skipped with a message and a copy of the original file is kept.
- Load, Save As and Export CSV start in the local data folder on first use, then in the last folder used. **File > Recent Files** lists the last 10 survey files. The app still always starts on the default file.
- The window title shows the current file name. The close reminder encourages Save As, only appears when the default file holds records, and no longer closes the app if the Save As dialog is cancelled.
- A same station + cast warning at Submit (the hex tool refuses duplicates). **Export CSV** checks the records first and lists everything that would stop the hex tool or the database load.
- A locked running CSV (open in Excel) no longer crashes Submit; the record is kept and the user is told.
- Records now carry `recordId`, `positionSource` and `positionTime`.
- Editing: the box title and button show "editing cast ... / station ..." and "Update record"; the cruise details that were in the form are restored afterwards.

**GPS**
- Baud rate dropdown beside the COM port: Auto, the configured rates (4800, 9600, 38400, 115200) and Other.... The default stays a fixed 4800.
- Connecting: any valid NMEA 0183 sentence (checksum checked) counts as "GPS detected"; then the app waits for a fix without a time limit. Any talker is accepted (`$GNRMC` as well as `$GPRMC`). Status bar and button colour show the state (connecting, NMEA detected, fix, fix lost).
- Fixed: Disconnect after a GPS error crashed the app; the 5-second handshake timeout contradicted the "may take a few minutes" message; a device without a fix yet was reported as a failure.
- Position age: coordinates taken from the GPS and older than `position_max_age_s` (60 s) trigger a choice at Submit (use current position / submit anyway / cancel). "Get Current Coordinates" refuses a GPS position older than `gps_button_max_age_s` (5 s). Removed Submit's own GPS read and its two pop-ups, which had no effect on the saved record.
- `--nmea-file` test mode with `resources\test_nmea_sample.txt`.

**Other**
- The app writes its own log (`oc_station_metadata_form_app.log`, rotating) as it runs, and an uncaught error is logged and shown as a message instead of closing the app. New menu items: Help > Help, Help > Open Log Folder. The GPS menu enables only the item that applies.
- About box text corrected; GPS pop-ups for "connected/disconnected" are now status messages.
- Removed the old commented-out code.

**Not changed:** form layout, field order, menus, the CSV columns, one-row-per-Submit running CSV (edits add a row on purpose), no delete function.

**write_metadata_to_hex_files.ps1 1.2** (separate script): stations such as M1 no longer crash it; the whole CSV is checked before any file is written and all problems are reported together; a failed write no longer silently skips the remaining files; the exit code is returned; two logging typos fixed. See `tests/ps1_manual\README.md`.

## 2026.12.03_01

Versioning changes from SemVer (last was v0.9.0) to CalVer (YYYY.MM.DD_NN). The version now lives only in `version.py`; the change log that used to be in the header of `oc_station_metadata_form.py` was moved here (entries below; wording unchanged, only reformatted as Markdown).

- Where files live (new `app_paths.py`): the user's working config files (config CSV, `stations.txt`, stylesheet) and the auto-saved data now live under `%LOCALAPPDATA%\oc_station_metadata_form\` (`config\`, `data\`, `logs\`), so replacing the app folder with a newer download no longer overwrites them. Home_Drive/OneDrive is deliberately not used: the app is run offline at sea.
- The app's old `config\` folder is now `resources\` (read-only shipped defaults). On launch, any of the three files missing from the user's config folder is copied from `resources\`; an existing user file is never overwritten.
- The app's old `data\` folder is gone. There is no migration: back up your data files and `config\` before replacing the app, then use File -> Load Data File.
- The running CSV appended on every Submit was renamed from `gps_log.csv` to `oc_station_metadata_records.csv`. The built-in fallback name for the records JSON is now `oc_station_metadata_records.json` (matches the shipped config CSV).
- Libraries: looks in the app's own `libs\` folder first, then the old shared `..\libs`.
- New menu items: File -> Open Data Folder, Settings -> Open Config Folder (they open the real folder, even when a packaged Company Portal Python redirects %LOCALAPPDATA%).
- Load Data File / Save Data File As / Export CSV now open in the user's Documents folder (then the last folder used) instead of an empty path.
- Removed the `try/except` around the old path setup (it could never fire); a failure to create the config/data folders now shows a clear message and exits.
- `.bat` launcher: Company Portal Python 3.12 only; no pip check; log moved to `%LOCALAPPDATA%\oc_station_metadata_form\logs\` (then `%TEMP%`); no longer pauses after a normal run.

---

# Earlier history (moved from the header of oc_station_metadata_form.py)

## v0.9.0

Added "Edit Config" and "Edit Stations" menu items under Settings, each opening a simple
text-editor dialog (shared helper: edit_text_file_dialog) that lets the user edit the
config CSV or the new stations.txt directly and save in place.
Config and widget settings (field max-lengths, lat/long validator ranges, comments box
height) now live-reload immediately after saving via Edit Config, with no app restart
required. Extracted this logic into new method apply_config_to_widgets().
Station dropdown (previously hardcoded 00-24) is now populated from config/stations.txt,
one station code per line, allowing alphanumeric entries (e.g. "M1") alongside the
numeric range. New method load_stations() handles loading, and auto-creates the file
pre-populated with 00-24 if missing on startup.
Bug fix: gps_disconnect() now checks hasattr(self, "gps_worker") before referencing it,
matching the guard already used elsewhere (submit(), on_gps_error()).
Bug fix: longitude_edit was missing its QDoubleValidator (lon_validator was constructed
but never attached) - now attached, matching latitude's validator.

## v0.8.0

Reconfigured the imports to point to a shared 'libs/' directory, positioned at the sibling
level with this (and other) apps. Primarily done due to large size of PyQt6.

## v0.7.0

A number of bug fixes and UI tweaks were made, to allow more seamless disconnecting from GPS.
In practice, one external USB device would be shared between two separate apps - this one, and SeaLog.
So, having a clean disconnect seems necessary, as SeaLog tends to be very finicky in connecting to GPS pucks.
New QListWidget on right-side pane allows for editing of records, which persist as JSON.
New menu options to export CSV, and load/save the data (JSON) files.

## v0.6.0

Added an app menu bar with the following features:
- File -> Exit
- Settings -> Config file - used to edit the config file (in future version)
- Settings -> Show GPS errors - allows user to toggle on/off popup messages, in case GPS goes down.
- Settings -> Refresh Styles - allows user to tweak styles (especially colors) and apply without closing the app.
- GPS -> Connect (another place to connect to GPS... original button still in place for now)
- GPS -> Refresh COM Ports - Refreshes the dropdown list of COM ports in case USB is plugged in while app is running.
- Help -> About (version number only, currently)
Added a config file with various settings that are user-configurable.
Changed timestamp in output CSV to UTC time.
Added various Q*Validators to the fields for additional QA.
Configured to allow for manual entry of lat/long if GPS is not enabled.
Added tooltips to the fields.
Clear the Station group fields upon successful submission, and move focus to Cast field.
Added descriptive text for the COM port dropdown items.
Added status bar at bottom of window.
  - Moved live GPS readings to status bar.
  - Moved some informational messaging from popups to status bar.

## v0.5.0

Renamed the app to 'oc_station_metadata_form.py'.
Added file '__version__.py' to track version number.
Added file '__init__.py' (indicates 'this folder is a package' for now; could be more useful later.

## v0.4

Attempt to add some validation UI indicators, such as, red asterisks for fields which are required and/or have invalid input.

## v0.3c

Adds a checkbox between the two left-pane groups of widgets, allowing user to toggle locking of the "survey" widgets.

## v0.3b

Implements a QThread-based GPS solution, instead of the QTimer.
This would work best if we want to add a map (such as, to replace SeaLog).
