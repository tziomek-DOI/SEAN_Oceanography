# oc_station_metadata_form.py
# Author: T. Ziomek with AI help (ChatGPT, Grok and Claude)
#
# Version: see version.py (CalVer). Change history: see CHANGELOG.md.
#
# This file is the window only (layout, menus, Submit / edit flow). The logic lives in
# small modules that are tested without the GUI:
#   form_config.py    field limits (must match the OC database), config file, form validation
#   records_store.py  loading / saving / exporting the records, recent files, remembered folders
#   nmea.py           NMEA 0183 parsing
#   gps_core.py       GPS connection logic (baud detection, fix / fix lost)
#   gps_worker.py     the Qt thread that runs gps_core
#   app_log.py        the app's own log file and the "something went wrong" hook
#   app_paths.py      where config / data / logs live on disk
#
# Where things live on disk is decided in app_paths.py:
#   resources/   shipped defaults (config CSV, stations.txt, stylesheet, help) - read-only
#   %LOCALAPPDATA%\oc_station_metadata_form\config\   the user's working copies
#   %LOCALAPPDATA%\oc_station_metadata_form\data\     auto-saved records (JSON + CSV)
#   %LOCALAPPDATA%\oc_station_metadata_form\logs\     launcher log and the app's own log
#
# Test without a GPS:  python oc_station_metadata_form.py --nmea-file resources\test_nmea_sample.txt
#
from version import __version__
import app_paths  # standard library only; decides where config/data/logs live

import sys
import os
import time
import threading
from pathlib import Path

# Vendored dependencies (PyQt6, pyserial, etc.). This file is in the project's src/ folder; libs/ is in the
# project folder, one level up. A shared libs/ next to the project folder (the old layout, where sibling apps
# shared one copy) is used as a fallback. Whichever exist are added; the project's own libs/ ends up first.
_PROJECT_DIR = Path(__file__).resolve().parent.parent
_LIBS_DIR = _PROJECT_DIR / "libs"
for _libs in (_PROJECT_DIR.parent / "libs", _LIBS_DIR):
    if _libs.is_dir():
        sys.path.insert(0, str(_libs))

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFormLayout, QVBoxLayout, QHBoxLayout, QLineEdit, QCheckBox,
    QFileDialog, QComboBox, QTextEdit, QPushButton, QLabel, QSplitter, QMessageBox, QGroupBox, QFrame,
    QListWidget, QListWidgetItem, QDialog, QInputDialog, QTextBrowser, QMenu
)
from PyQt6.QtCore import Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDoubleValidator, QIntValidator, QAction, QDesktopServices


def list_serial_ports():
    """The serial ports on this computer as (description, device) pairs, for the COM port dropdown,
    e.g. ("USB Serial Port (COM3)", "COM3"). Empty if pyserial is not installed (the form still works
    with typed coordinates and in replay mode)."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    return [(p.description, p.device) for p in list_ports.comports()]


import app_log
import fileio
import form_config
import records_store as rs
from gps_worker import GPSWorker

DEFAULT_RECORDS_NAME = "oc_station_metadata_records.json"
RUNNING_CSV_NAME = "oc_station_metadata_records.csv"
WINDOW_TITLE = "SEAN Oceanography Station Metadata"

# The comments box height limit, in PIXELS (this is about layout only; the character limit
# for comments is form_config.LIMITS["comments"]).
COMMENTS_BOX_MAX_HEIGHT_PX = 512

BUTTON_RED = "background-color: red; color: white;"
BUTTON_AMBER = "background-color: #d98c00; color: white;"
BUTTON_GREEN = "background-color: green; color: white;"

# Colour of the "Station Survey - editing cast ..." box title while a saved record is being edited.
# Yellow, as in the focus border of the stylesheet. For the lime green of the window borders use "#00ff00".
# Set to None to switch the colour off.
EDIT_TITLE_COLOR = "#ffcc00"

# How long (ms) a GPS error stays in the status bar's message area. The GPS label at the right keeps
# only a short "connection failed" note (the full text is its tooltip and is in the log).
GPS_ERROR_MESSAGE_MS = 20000

# Notice shown in the status bar for as long as the app is using the default records file. It goes
# away when the user does Save As or loads a named file.
DEFAULT_FILE_NOTICE = "Using the default file - use File > Save Data File As to name this survey"
DEFAULT_NOTICE_STYLE = (f"background-color: {EDIT_TITLE_COLOR or '#ffcc00'}; color: #000000; "
                        "font-weight: bold; padding: 2px 8px;")


# The "Comments" box. Tab leaves the box (instead of typing a tab character) and moves to the
# next widget, currently the Submit button. It also enforces the character limit while typing:
# the limit is counted on the text as it will be SAVED (a line break is stored as the two
# characters backslash-n, so it counts as 2).
class LimitedTextEdit(QTextEdit):
    limitReached = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._max = None
        self.setTabChangesFocus(True)
        self.setAcceptRichText(False)

    def set_max_stored(self, n):
        self._max = n

    def _room(self):
        current = form_config.stored_length(self.toPlainText())
        selected = self.textCursor().selectedText().replace("\u2029", "\n")
        return self._max - current + form_config.stored_length(selected)

    def keyPressEvent(self, event):
        if self._max is not None:
            key = event.key()
            text = event.text()
            mods = event.modifiers()
            ctrl_only = bool(mods & Qt.KeyboardModifier.ControlModifier) and not bool(mods & Qt.KeyboardModifier.AltModifier)
            is_newline = key in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            adds = is_newline or (bool(text) and text.isprintable() and not ctrl_only)
            if adds:
                cost = 2 if is_newline else len(text)
                if cost > self._room():
                    self.limitReached.emit()
                    event.ignore()
                    return
        super().keyPressEvent(event)

    def insertFromMimeData(self, source):
        if self._max is None or not source.hasText():
            super().insertFromMimeData(source)
            return
        text = source.text().replace("\r\n", "\n").replace("\r", "\n")
        room = self._room()
        out, used = [], 0
        for ch in text:
            cost = 2 if ch == "\n" else 1
            if used + cost > room:
                break
            out.append(ch)
            used += cost
        if len(out) < len(text):
            self.limitReached.emit()
        self.insertPlainText("".join(out))


class HelpDialog(QDialog):
    """Shows the plain-language help file (Markdown)."""

    def __init__(self, parent, text):
        super().__init__(parent)
        self.setWindowTitle("Help - OC Station Metadata Form")
        self.resize(760, 640)
        layout = QVBoxLayout(self)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(False)
        browser.setMarkdown(text)
        layout.addWidget(browser)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(close_btn)
        layout.addLayout(row)


# This class defines the overall application structure, particularly the UI.
class GPSApp(QMainWindow):
    def __init__(self, replay_file=None):
        super().__init__()
        self.log = app_log.get()

        self.config_dir = str(app_paths.config_dir())
        self.data_dir = str(app_paths.data_dir())

        # First run (or a deleted file): copy the shipped defaults from resources/ into the
        # user's config folder. An existing user file is never overwritten.
        copied, problems = app_paths.ensure_default_config_files()
        for name in copied:
            self.log.info("First run: copied default '%s' to %s", name, app_paths.config_dir())
        if problems:
            self.log.warning("Some default files could not be set up: %s", "; ".join(problems))
            self.message("warning", "Default Files",
                         "Some default files could not be set up. Click Show Details to see which.",
                         "\n".join(problems))
        self.log.info("Config folder: %s", app_paths.real_config_dir())
        self.log.info("Data folder:   %s", app_paths.real_data_dir())

        # Things the app remembers between runs (not edited by the user):
        self.settings = rs.AppSettings(app_paths.app_settings_path())
        self.recent = rs.RecentFiles(app_paths.recent_files_path())

        # Config CSV (checked; a bad value falls back to its default and is reported):
        self.cfg = form_config.Config()
        config_problems = self.read_config()

        self.stations_file = str(app_paths.stations_path())

        # The default records file. The app always starts on it (it never reopens the last file).
        self.json_recs_file_default = os.path.join(self.data_dir, self.cfg.json_records or DEFAULT_RECORDS_NAME)
        self.json_recs_file_current = self.json_recs_file_default
        self.running_csv = os.path.join(self.data_dir, RUNNING_CSV_NAME)

        # GPS state
        self.gps_worker = None
        self._gps_gen = 0                 # signals from an older worker are ignored
        self._gps_error_text = None
        self.last_lat = None
        self.last_lon = None
        self.last_fix_mono = None         # time.monotonic() of the last valid fix
        self.last_fix_utc = None
        # Where the coordinates in the form came from, and when (for the "position too old" check):
        self.pos_source = None            # "gps", "manual" or None (unknown, e.g. an old record)
        self.pos_mono = None
        self.pos_utc = None

        self.current_item = None          # the list entry being edited (None = new record)
        self._saved_cruise = None         # cruise details held aside while a record is edited
        self._custom_bauds = []
        self._baud_prev_index = 0   # the baud choice before 'Other...' was picked
        self._replay_file = replay_file

        self.setWindowTitle(WINDOW_TITLE)
        self.resize(1000, 700)

        self.statusBar().showMessage("Loading stylesheet file...")
        self.load_stylesheet()
        self.statusBar().showMessage("Stylesheet file loaded.", 3000)

        # ---- widgets ----
        self.com_combo = QComboBox()
        self.baud_combo = QComboBox()
        self.baud_combo.setToolTip("GPS baud rate. 'Auto' tries each rate in the list until NMEA data arrives.\n"
                                   "'Other...' lets you type a rate that is not in the list.")
        self.baud_combo.setFixedWidth(110)
        self.baud_combo.activated.connect(self.on_baud_chosen)

        self.connect_btn = QPushButton("Connect GPS")
        self.connect_btn.clicked.connect(self.toggle_gps_connection)
        self.connect_btn.setStyleSheet(BUTTON_RED)
        self.connect_btn.setFixedWidth(150)
        self.default_notice = QLabel(DEFAULT_FILE_NOTICE)
        self.default_notice.setStyleSheet(DEFAULT_NOTICE_STYLE)
        self.default_notice.setVisible(False)
        self.statusBar().addPermanentWidget(self.default_notice)  # shown while on the default file
        self.gps_label = QLabel("GPS: Not connected")
        self.statusBar().addPermanentWidget(self.gps_label)  # always shows the GPS state

        self.cruise_edit = QLineEdit()
        self.vessel_edit = QLineEdit()
        self.observer_edit = QLineEdit()
        self.observer_edit.setToolTip("Names of everyone on the cruise, separated by commas. "
                                      "The FIRST name is the one stored in the database.")
        self.ctd_combo = QComboBox()
        self.dump_edit = QLineEdit()
        self.dump_edit.setInputMask("0000")
        self.dump_edit.setToolTip("Enter 4-digit dump value, using leading zero (e.g., 0135).")

        self.cast_edit = QLineEdit()
        self.cast_edit.setValidator(QIntValidator(form_config.CAST_MIN, form_config.CAST_MAX))
        self.cast_edit.setToolTip(f"Enter a cast number, {form_config.CAST_MIN}-{form_config.CAST_MAX}.")
        self.station_combo = QComboBox()

        depth_validator = QIntValidator(form_config.DEPTH_MIN, form_config.DEPTH_MAX)
        self.fathometer_edit = QLineEdit()
        self.fathometer_edit.setValidator(depth_validator)
        self.fathometer_edit.setToolTip("Enter value between 1-999 for fathometer depth, in meters (m).")
        self.target_edit = QLineEdit()
        self.target_edit.setValidator(depth_validator)
        self.target_edit.setToolTip("Enter value between 1-999 for target depth, in meters (m).")
        self.latitude_edit = QLineEdit()
        self.longitude_edit = QLineEdit()
        # textEdited fires only when the USER types (not when the program fills the box):
        self.latitude_edit.textEdited.connect(self.on_position_typed)
        self.longitude_edit.textEdited.connect(self.on_position_typed)
        self.current_coords_btn = QPushButton("Get Current Coordinates")
        self.current_coords_btn.clicked.connect(self.get_current_coordinates)

        self.comments_edit = LimitedTextEdit()
        self.comments_edit.setMaximumHeight(COMMENTS_BOX_MAX_HEIGHT_PX)
        self.comments_counter = QLabel("")
        self.comments_counter.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.comments_edit.textChanged.connect(self.update_comments_counter)
        self.comments_edit.limitReached.connect(
            lambda: self.statusBar().showMessage(
                f"Comments are at the {form_config.LIMITS['comments'].max_len}-character limit "
                "(a line break counts as 2).", 5000))

        self.submit_btn = QPushButton("Submit")
        self.submit_btn.clicked.connect(self.submit)
        self.clear_btn = QPushButton("Clear fields")
        self.clear_btn.clicked.connect(self.cancel_clear)

        # Config-driven settings (limits, validator ranges, CTD list, baud list):
        self.apply_config_to_widgets()
        self.load_stations()
        self.gps_refresh_ports()

        # Right side list of records (click one to edit it):
        self.log_list = QListWidget()
        self.log_list.itemClicked.connect(self.load_record)

        # Load the default records file (the app always starts on it):
        self.load_metadata_records(self.json_recs_file_default, startup=True)

        # ---- layout ----
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(10, 10, 10, 10)

        form_top = QFormLayout()
        connect_hbox = QHBoxLayout()
        connect_hbox.addWidget(self.com_combo, 1)
        connect_hbox.addWidget(self.baud_combo)
        connect_hbox.addWidget(self.connect_btn)
        form_top.addRow("COM Port:", connect_hbox)
        left_layout.addLayout(form_top)

        cruise_group = QGroupBox("Cruise details")
        cruise_form = QFormLayout()
        cruise_form.addRow("Cruise:", self.cruise_edit)
        cruise_form.addRow("Vessel:", self.vessel_edit)
        cruise_form.addRow("Observer:", self.observer_edit)
        cruise_form.addRow("CTD#:", self.ctd_combo)
        cruise_form.addRow("Dump#:", self.dump_edit)
        cruise_group.setLayout(cruise_form)
        left_layout.addWidget(cruise_group)

        # Checkbox that toggles locking of the Cruise details section above:
        self.lock_cruise_chk = QCheckBox("Lock Cruise Details")
        self.lock_cruise_chk.stateChanged.connect(self.toggle_cruise_lock)
        left_layout.addWidget(self.lock_cruise_chk)

        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        left_layout.addWidget(separator)

        self.station_group = QGroupBox(self.STATION_TITLE)
        station_form = QFormLayout()
        station_form.addRow("Cast#:", self.cast_edit)
        station_form.addRow("Station:", self.station_combo)
        station_form.addRow("Fathometer Depth (m):", self.fathometer_edit)
        station_form.addRow("Target Depth (m):", self.target_edit)
        station_form.addRow("Latitude (dd):", self.latitude_edit)
        station_form.addRow("Longitude (dd):", self.longitude_edit)

        coords_hbox = QHBoxLayout()
        coords_hbox.addWidget(self.current_coords_btn)
        coords_hbox.addStretch()
        station_form.addRow("", coords_hbox)

        comments_box = QWidget()
        comments_layout = QVBoxLayout(comments_box)
        comments_layout.setContentsMargins(0, 0, 0, 0)
        comments_layout.setSpacing(2)
        comments_layout.addWidget(self.comments_edit)
        comments_layout.addWidget(self.comments_counter)
        station_form.addRow("Comments:", comments_box)
        self.station_group.setLayout(station_form)
        left_layout.addWidget(self.station_group)

        buttons_hbox = QHBoxLayout()
        buttons_hbox.addStretch()
        buttons_hbox.addWidget(self.submit_btn)
        buttons_hbox.addWidget(self.clear_btn)
        buttons_hbox.addStretch()
        self.submit_btn.setFixedWidth(150)
        self.clear_btn.setFixedWidth(150)
        left_layout.addLayout(buttons_hbox)
        left_layout.addStretch()

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(10, 10, 10, 10)
        self.log_list_header = QLabel("Cast | Station | Timestamp")
        self.log_list_header.setStyleSheet("font-family: monospace; font-weight: bold;")
        self.log_list.setStyleSheet("font-family: monospace;")
        right_layout.addWidget(self.log_list_header)
        right_layout.addWidget(self.log_list)

        splitter = QSplitter()
        splitter.addWidget(left_widget)
        splitter.addWidget(right_widget)
        splitter.setSizes([500, 500])
        self.setCentralWidget(splitter)

        # Menu items that other methods use later. Created here so every attribute is set in __init__.
        self.recent_menu = QMenu("Recent &Files", self)
        self.recent_menu.aboutToShow.connect(self.rebuild_recent_menu)
        self.toggle_gps_errors_action = QAction("Show GPS errors", self)
        self.toggle_gps_errors_action.setCheckable(True)
        self.toggle_gps_errors_action.setChecked(True)
        self.toggle_gps_errors_action.toggled.connect(self.toggle_gps_errors)
        self.gps_connect_action = self._action("&Connect", self.gps_connect)
        self.gps_disconnect_action = self._action("&Disconnect", self.gps_disconnect)
        self.create_menubar()
        self.set_gps_ui("disconnected")
        self.update_title()
        self.update_comments_counter()

        if config_problems:
            QMessageBox.warning(
                self, "Config file",
                "Some values in the config file could not be used, so the defaults were used instead:\n\n"
                + "\n".join(config_problems)
                + "\n\nUse Settings > Edit Config to fix them.")
        if replay_file:
            self.statusBar().showMessage(f"Test mode: GPS replay file '{os.path.basename(replay_file)}' "
                                         "is in the COM port list.", 15000)

    STATION_TITLE = "Station Survey"

    # ------------------------------------------------------------------ menus
    def create_menubar(self):
        menubar = self.menuBar()

        file_menu = menubar.addMenu("&File")
        file_menu.addAction(self._action("&Load Data File", self.open_metadata_file))
        file_menu.addAction(self._action("S&ave Data File As...", self.save_metadata_file_as))
        file_menu.addMenu(self.recent_menu)
        file_menu.addAction(self._action("&Export CSV File", self.export_csv))
        file_menu.addAction(self._action("Open &Data Folder", self.open_data_folder))
        file_menu.addSeparator()
        file_menu.addAction(self._action("E&xit", self.close))

        settings_menu = menubar.addMenu("&Settings")
        settings_menu.addAction(self._action("&Edit Config", self.show_config))
        settings_menu.addAction(self._action("Edit &Stations", self.show_stations_editor))
        settings_menu.addAction(self._action("Open Config &Folder", self.open_config_folder))
        settings_menu.addAction(self.toggle_gps_errors_action)
        settings_menu.addAction(self._action("Refresh S&tyles", self.load_stylesheet))

        gps_menu = menubar.addMenu("&GPS")
        gps_menu.addAction(self.gps_connect_action)
        gps_menu.addAction(self.gps_disconnect_action)
        gps_menu.addSeparator()
        gps_menu.addAction(self._action("&Refresh COM Ports", self.gps_refresh_ports))

        help_menu = menubar.addMenu("&Help")
        help_menu.addAction(self._action("&Help", self.show_help))
        help_menu.addAction(self._action("Open &Log Folder", self.open_log_folder))
        help_menu.addAction(self._action("&About", self.show_about))

    def _action(self, text, callback):
        action = QAction(text, self)
        action.triggered.connect(lambda checked=False: callback())
        return action

    def rebuild_recent_menu(self):
        self.recent_menu.clear()
        existing = list(self.recent.files)
        if not existing:
            empty = QAction("(none)", self)
            empty.setEnabled(False)
            self.recent_menu.addAction(empty)
            return
        for i, path in enumerate(existing, start=1):
            label = f"&{i} {os.path.basename(path)}" if i < 10 else os.path.basename(path)
            action = QAction(label, self)
            action.setToolTip(path)
            action.setStatusTip(path)
            action.triggered.connect(lambda checked=False, p=path: self.open_recent(p))
            self.recent_menu.addAction(action)

    # ------------------------------------------------------------------ config, stations, styles
    def read_config(self):
        """Read the user's config CSV into self.cfg. Settings that are new in this version
        are appended to the user's file first (their own values are never changed).
        Returns the list of problems found (bad values were replaced by defaults)."""
        path = app_paths.config_csv_path()
        try:
            added = form_config.merge_config_file(path, app_paths.shipped_config_csv_path(), __version__)
            if added:
                self.log.info("Added new settings to the config file: %s (backup: %s.bak)", ", ".join(added), path)
        except OSError as exc:
            self.log.warning("Could not add new settings to the config file: %s", exc)
        try:
            text = fileio.read_text(path)
        except OSError as exc:
            self.log.warning("Config file '%s' could not be read: %s", path, exc)
            self.cfg = form_config.load_config("")
            return [f"The config file could not be read ({exc}). Defaults are in use."]
        self.cfg = form_config.load_config(text)
        for problem in self.cfg.problems:
            self.log.warning("Config: %s", problem)
        for note in self.cfg.notes:
            self.log.info("Config: %s", note)
        return list(self.cfg.problems)

    def apply_config_to_widgets(self):
        """(Re)apply the limits and settings to the widgets. Called at start-up and after
        Edit Config is saved, so changes take effect without restarting."""
        L = form_config.LIMITS
        self.cruise_edit.setMaxLength(L["cruise"].max_len)
        self.vessel_edit.setMaxLength(L["vessel"].max_len)
        self.observer_edit.setMaxLength(L["observer"].max_len)
        self.comments_edit.set_max_stored(L["comments"].max_len)

        lat_validator = QDoubleValidator(self.cfg.latitude_min, self.cfg.latitude_max, self.cfg.latitude_decimal_places)
        lat_validator.setNotation(QDoubleValidator.Notation.StandardNotation)
        self.latitude_edit.setValidator(lat_validator)
        lon_validator = QDoubleValidator(self.cfg.longitude_min, self.cfg.longitude_max, self.cfg.longitude_decimal_places)
        lon_validator.setNotation(QDoubleValidator.Notation.StandardNotation)
        self.longitude_edit.setValidator(lon_validator)

        previous = self.ctd_combo.currentText()
        self.ctd_combo.clear()
        self.ctd_combo.addItems(self.cfg.ctd_values)
        if previous in self.cfg.ctd_values:
            self.ctd_combo.setCurrentText(previous)

        self.populate_baud_combo()
        self.update_comments_counter()

    def load_stylesheet(self):
        """Lets the user tweak colours/fonts and reload without closing the app."""
        ss = str(app_paths.stylesheet_path())
        try:
            self.setStyleSheet(fileio.read_text(ss))
        except OSError:
            self.log.warning("Stylesheet '%s' not found, using default styling.", ss)
            self.message("warning", "Stylesheet error",
                         f"The style sheet file '{os.path.basename(ss)}' could not be loaded, so plain styling is used.",
                         f"File: {ss}")
            self.setStyleSheet("""
                QWidget { font-family: Arial; font-size: 12px; }
                QLineEdit, QComboBox, QTextEdit { border: 1px solid #ccc; padding: 5px; }
                QPushButton { background-color: #f0f0f0; border: 1px solid #ccc; padding: 5px; }
            """)

    # ------------------------------------------------------------------ message boxes
    def message(self, kind, title, text, details=None, parent=None):
        """Show a message box. 'text' says WHAT happened and names files by NAME only. Full paths and
        technical error text go in 'details' (the Show Details button), because a long path in the main
        text wraps in odd places (for example right after 'C:'). kind: warning, information, critical."""
        box = QMessageBox(parent or self)
        box.setIcon(getattr(QMessageBox.Icon, kind.capitalize()))
        box.setWindowTitle(title)
        box.setText(text)
        if details:
            box.setDetailedText(details)
        box.exec()

    def ask_yes_no(self, title, text, details=None, default_yes=True):
        """A Yes/No question (same rules as message()). Returns True for Yes."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(title)
        box.setText(text)
        if details:
            box.setDetailedText(details)
        yes = box.addButton("Yes", QMessageBox.ButtonRole.YesRole)
        no = box.addButton("No", QMessageBox.ButtonRole.NoRole)
        box.setDefaultButton(yes if default_yes else no)
        box.exec()
        return box.clickedButton() is yes

    def load_stations(self):
        """Fill the Station dropdown from stations.txt (one station per line, 1-2 letters/digits)."""
        previous = self.station_combo.currentText()
        self.station_combo.clear()

        if not os.path.exists(self.stations_file):
            self.message("warning", "Stations File Missing",
                         f"The stations file '{os.path.basename(self.stations_file)}' was not found. "
                         "Creating it with the default stations (00-24).",
                         f"File: {self.stations_file}")
            stations = form_config.default_stations()
            try:
                fileio.atomic_write_text(self.stations_file, "\n".join(stations) + "\n", newline="\r\n")
            except OSError as exc:
                self.log.warning("Could not create stations file: %s", exc)
                self.message("warning", "Stations File Error",
                             f"The stations file '{os.path.basename(self.stations_file)}' could not be created.\n"
                             "Try creating the file manually.",
                             f"File: {self.stations_file}\nError: {exc}")
            self.station_combo.addItems(stations)
            return

        try:
            text = fileio.read_text(self.stations_file)
        except OSError as exc:
            self.log.warning("Could not read stations file: %s", exc)
            self.message("warning", "Stations File Error",
                         f"The stations file '{os.path.basename(self.stations_file)}' could not be read.",
                         f"File: {self.stations_file}\nError: {exc}")
            self.station_combo.addItems(form_config.default_stations())
            return

        stations, problems = form_config.check_stations_text(text)
        if problems:
            self.log.warning("stations.txt: %s", "; ".join(problems))
            QMessageBox.warning(self, "Stations File",
                                "Some lines in the stations file were skipped:\n\n" + "\n".join(problems[:10])
                                + "\n\nUse Settings > Edit Stations to fix them.")
        if not stations:
            self.message("warning", "Stations File Empty",
                         f"'{os.path.basename(self.stations_file)}' contains no usable station entries. "
                         "The default stations (00-24) are used for now.",
                         f"File: {self.stations_file}")
            stations = form_config.default_stations()
        self.station_combo.addItems(stations)
        if previous in stations:
            self.station_combo.setCurrentText(previous)

    def show_config(self):
        def check(text):
            return form_config.check_config_text(text)

        def reload_config_and_widgets():
            self.read_config()
            self.apply_config_to_widgets()

        self.edit_text_file_dialog(
            file_path=str(app_paths.config_csv_path()), title="Edit Config",
            check=check, on_save=reload_config_and_widgets)

    def show_stations_editor(self):
        def check(text):
            stations, problems = form_config.check_stations_text(text)
            if not stations and not problems:
                problems = ["The list is empty. Add at least one station."]
            return problems, []

        self.edit_text_file_dialog(
            file_path=self.stations_file, title="Edit Stations", check=check, on_save=self.load_stations)

    def edit_text_file_dialog(self, file_path, title, check, on_save):
        """A small text editor for the config CSV and stations.txt. Save checks the text first and
        refuses to save if it has errors, so a typo cannot break the next start-up."""
        try:
            contents = fileio.read_text(file_path)
        except OSError as e:
            self.message("warning", f"{title} Error", f"Could not open '{os.path.basename(file_path)}' for editing.",
                         f"File: {file_path}\nError: {e}")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(640, 520)

        layout = QVBoxLayout(dialog)
        text_edit = QTextEdit()
        text_edit.setAcceptRichText(False)
        text_edit.setPlainText(contents)
        text_edit.setFontFamily("Courier")
        layout.addWidget(text_edit)

        button_row = QHBoxLayout()
        save_btn = QPushButton("Save")
        cancel_btn = QPushButton("Cancel")
        button_row.addStretch()
        button_row.addWidget(save_btn)
        button_row.addWidget(cancel_btn)
        layout.addLayout(button_row)

        def do_save():
            new_text = text_edit.toPlainText()
            errors, warnings = check(new_text)
            if errors:
                QMessageBox.warning(dialog, f"{title} - not saved",
                                    "The file was NOT saved because of these problems:\n\n"
                                    + "\n".join(errors[:12]))
                return
            try:
                fileio.atomic_write_text(file_path, new_text, newline="\r\n")
            except OSError as e:
                self.message("warning", f"{title} Error", f"Failed to save '{os.path.basename(file_path)}'.",
                             f"File: {file_path}\nError: {e}", parent=dialog)
                return
            self.log.info("%s saved: %s", title, file_path)
            dialog.accept()
            on_save()
            note = f"{title}: file saved."
            if warnings:
                note += f" ({len(warnings)} note(s): see the log)"
                for w in warnings:
                    self.log.info("%s: %s", title, w)
            self.statusBar().showMessage(note, 8000)

        save_btn.clicked.connect(do_save)
        cancel_btn.clicked.connect(dialog.reject)
        dialog.exec()

    # ------------------------------------------------------------------ title, folders, dialogs
    def update_title(self):
        name = os.path.basename(self.json_recs_file_current)
        suffix = "  (default file)" if self.is_default_file() else ""
        self.setWindowTitle(f"{WINDOW_TITLE} - {name}{suffix}")
        self.default_notice.setVisible(self.is_default_file())

    def is_default_file(self):
        return (os.path.normcase(os.path.abspath(self.json_recs_file_current)) ==
                os.path.normcase(os.path.abspath(self.json_recs_file_default)))

    def dialog_dir(self):
        """Where the Load / Save As / Export dialogs start: the last folder used, or on first
        use the app's data folder."""
        return self.settings.usable_folder("last_dialog_dir", self.data_dir)

    def remember_dialog_dir(self, file_path):
        folder = os.path.dirname(os.path.abspath(file_path))
        self.settings.set("last_dialog_dir", folder)

    def open_data_folder(self):
        self._open_folder(app_paths.real_data_dir())

    def open_config_folder(self):
        self._open_folder(app_paths.real_config_dir())

    def open_log_folder(self):
        self._open_folder(app_paths.real_logs_dir())

    def _open_folder(self, folder):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            name = os.path.basename(str(folder).rstrip("\\/")) or str(folder)
            self.message("warning", "Open Folder", f"Could not open the folder '{name}'.", f"Folder: {folder}")

    def show_help(self):
        try:
            text = fileio.read_text(app_paths.help_file_path())
        except OSError:
            hp = str(app_paths.help_file_path())
            self.message("information", "Help", f"The help file '{os.path.basename(hp)}' was not found.", f"File: {hp}")
            return
        HelpDialog(self, text).exec()

    def show_about(self):
        QMessageBox.information(self, "About", f"OC Station Metadata Form v{__version__}\nAuthor: T. Ziomek")

    # ------------------------------------------------------------------ records: load / save
    def collect_records(self):
        return [self.log_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.log_list.count())]

    @staticmethod
    def record_display(record):
        return f"{record['cast']} | {record['station']} | {record['eventDate']}"

    def fill_list(self, records):
        self.log_list.clear()
        self.current_item = None
        for record in records:
            item = QListWidgetItem(self.record_display(record))
            item.setData(Qt.ItemDataRole.UserRole, record)
            self.log_list.addItem(item)

    def open_metadata_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Load Metadata File", self.dialog_dir(), "JSON Files (*.json);;All Files (*)")
        if not file_path:
            return
        self.remember_dialog_dir(file_path)
        self.load_metadata_records(file_path)

    def open_recent(self, path):
        self.load_metadata_records(path)

    def load_metadata_records(self, file_path, startup=False):
        """Load a records file into the list. Used at start-up for the default file and for
        File > Load / Recent Files. A damaged file is never overwritten."""
        res = rs.load_records(file_path)

        if res.status == "missing":
            if startup:
                try:
                    rs.ensure_records_file(file_path)
                except OSError as exc:
                    self.log.warning("Could not create '%s': %s", file_path, exc)
                    self.message("warning", "Load Metadata Error",
                                 f"The records file '{os.path.basename(file_path)}' could not be created.",
                                 f"File: {file_path}\nError: {exc}")
                self.fill_list([])
                self.json_recs_file_current = file_path
                self.update_title()
                self.log.info("Started with a new, empty default records file: %s", file_path)
                return
            self.message("warning", "Load Metadata Error", f"The file '{os.path.basename(file_path)}' was not found.",
                         f"File: {file_path}")
            self.recent.remove(file_path)
            return

        if res.status == "corrupt":
            self.handle_corrupt_file(file_path, res.detail, startup)
            return

        if res.skipped:
            try:
                copy = rs.keep_copy(file_path, "skipped-entries")
                where = "A copy of the original file was kept (Show Details says where)."
                where_detail = f"File: {file_path}\nCopy of the original: {copy}"
            except OSError:
                where = "A copy of the original file could NOT be made."
                where_detail = f"File: {file_path}"
            shown = "\n".join(res.skipped[:10]) + ("\n..." if len(res.skipped) > 10 else "")
            self.message(
                "warning", "Some entries could not be used",
                f"{len(res.skipped)} entr{'y' if len(res.skipped) == 1 else 'ies'} in this file could not be "
                f"used and will not be shown:\n\n{shown}\n\n{where}", where_detail)
            self.log.warning("Loaded %s with %d skipped entries: %s", file_path, len(res.skipped), "; ".join(res.skipped))

        self.fill_list(res.records)
        self.json_recs_file_current = file_path
        self.finish_load(file_path, len(res.records), startup)

    def finish_load(self, file_path, count, startup):
        self.update_title()
        if startup and count > 0:
            # The default file still holds records from an earlier session (the app was closed
            # before Save As). A new session must not start on top of them.
            if self.archive_default_file(file_path, count):
                return
        if not self.is_default_file():
            self.recent.add(file_path)
        self.statusBar().showMessage(f"{count} record(s) loaded from {os.path.basename(file_path)}.", 8000)
        self.log.info("Loaded %d record(s) from %s", count, file_path)

    def archive_default_file(self, file_path, count):
        """Move the default file's old records to a dated file, leave the default empty and add the
        dated file to Recent Files. Returns True if done. If it cannot be done, the records stay on
        screen (so the first Submit cannot overwrite them unseen) and the user is told."""
        try:
            new = rs.archive_records_file(file_path)
        except OSError as exc:
            self.log.error("Could not move the old default file aside: %s", exc)
            self.message(
                "warning", "Earlier records found",
                f"The default records file holds {count} record(s) from an earlier session, and they could not be "
                "moved aside.\n\nThey are shown so nothing is lost. Use File > Save Data File As "
                "right away to keep them under their own name.",
                f"File: {file_path}\nError: {exc}")
            return False
        try:
            rs.ensure_records_file(file_path)
        except OSError as exc:
            self.log.warning("Could not recreate the default file: %s", exc)   # the first Submit creates it
        self.fill_list([])
        self.json_recs_file_current = file_path
        self.recent.add(new)
        self.update_title()
        self.log.info("Default file held %d record(s) from an earlier session; moved to %s", count, new)
        self.message(
            "information", "Earlier records found",
            f"The default records file still held {count} record(s) from an earlier session (the app was "
            "probably closed before Save As).\n\n"
            "So that surveys do not get mixed, they were moved to a file named:\n"
            f"{os.path.basename(new)}\n\n"
            "It is listed under File > Recent Files; load it to carry on with that survey.\n"
            "This session starts with an empty list.",
            f"Full path: {new}")
        return True

    def handle_corrupt_file(self, file_path, detail, startup):
        """The file cannot be read as records. Offer the backup copy if there is a good one.
        The damaged file is renamed (never overwritten)."""
        self.log.error("Records file is damaged: %s (%s)", file_path, detail)
        backup = rs.backup_path(file_path)
        bak = rs.load_records(backup)
        use_backup = False
        if bak.status == "ok" and bak.records:
            use_backup = self.ask_yes_no(
                "Damaged records file",
                f"The records file '{os.path.basename(file_path)}' could not be read.\n\n"
                f"A backup copy from the previous save has {len(bak.records)} record(s).\n"
                "Open the backup instead? (The damaged file will be renamed, not deleted.)",
                f"File: {file_path}\nProblem: {detail}")
        else:
            self.message("warning", "Damaged records file",
                         f"The records file '{os.path.basename(file_path)}' could not be read.\n\n"
                         "There is no usable backup copy.",
                         f"File: {file_path}\nProblem: {detail}")

        if not use_backup and not startup:
            self.message("information", "Damaged records file",
                         "The file was left unchanged and nothing was loaded.", f"File: {file_path}")
            return

        # Move the damaged file aside so it is never overwritten.
        try:
            moved = rs.quarantine(file_path)
            self.log.info("Damaged file renamed to %s", moved)
            note = "The damaged file was renamed (Show Details says to what)."
            note_detail = f"Damaged file renamed to: {moved}"
        except OSError as exc:
            note = "The damaged file could not be renamed."
            note_detail = f"File: {file_path}\nError: {exc}"
            self.log.error(note)

        records = bak.records if use_backup else []
        self.fill_list(records)
        self.json_recs_file_current = file_path
        try:
            rs.save_records(file_path, records)
        except OSError as exc:
            self.log.error("Could not recreate %s: %s", file_path, exc)
        self.message("information", "Damaged records file",
                     f"{'Backup loaded' if use_backup else 'Started with an empty file'} "
                     f"({len(records)} record(s)).\n\n{note}", note_detail)
        self.finish_load(file_path, len(records), startup)

    def save_records(self):
        """Save the list to the current records file. Returns True on success."""
        try:
            rs.save_records(self.json_recs_file_current, self.collect_records())
            return True
        except OSError as exc:
            self.log.error("Failed to save records to %s: %s", self.json_recs_file_current, exc)
            self.message(
                "warning", "Save Error",
                f"Failed to save the records to '{os.path.basename(self.json_recs_file_current)}'.\n\n"
                "Your records are still on screen. Try File > Save Data File As to save them somewhere else.",
                f"File: {self.json_recs_file_current}\nError: {exc}")
            return False

    def save_metadata_file_as(self):
        """Returns True if the records were saved to the chosen file. When the records came from
        the default file, the default file is then emptied: the survey now lives in its own file
        and must not come back at the next start."""
        was_default = self.is_default_file()
        suggestion = os.path.join(self.dialog_dir(), f"oc_station_metadata_{time.strftime('%Y%m%d')}.json")
        file_path, _ = QFileDialog.getSaveFileName(self, "Save As", suggestion, "JSON Files (*.json)")
        if not file_path:
            return False
        if not file_path.lower().endswith(".json"):
            file_path += ".json"
        self.remember_dialog_dir(file_path)
        records = self.collect_records()
        try:
            rs.save_records(file_path, records)
        except OSError as exc:
            self.log.error("Save As failed for %s: %s", file_path, exc)
            self.message("warning", "File Error",
                         f"The records could not be saved to '{os.path.basename(file_path)}'.",
                         f"File: {file_path}\nError: {exc}")
            return False
        self.json_recs_file_current = file_path
        if not self.is_default_file():
            self.recent.add(file_path)
        self.update_title()
        self.statusBar().showMessage(f"Saved to {file_path}", 8000)
        self.log.info("Saved records to %s", file_path)

        if was_default and not self.is_default_file():
            # Only empty the default once the new file is confirmed to hold every record.
            check = rs.load_records(file_path)
            if check.status == "ok" and len(check.records) == len(records):
                try:
                    rs.reset_records_file(self.json_recs_file_default)
                    self.log.info("Default records file emptied after Save As.")
                except OSError as exc:
                    # Harmless: the next start-up moves any old records aside anyway.
                    self.log.warning("Could not empty the default file after Save As: %s", exc)
            else:
                self.log.warning("Default file NOT emptied: the new file did not read back correctly.")
        return True

    def export_csv(self):
        records = self.collect_records()
        problems = rs.preflight(records)
        if problems:
            shown = "\n".join(problems[:12]) + ("\n..." if len(problems) > 12 else "")
            answer = QMessageBox.warning(
                self, "Check before exporting",
                f"These problems would stop write_metadata_to_hex_files.ps1 or the database load:\n\n{shown}\n\n"
                "Export anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return

        suggestion = os.path.join(self.dialog_dir(), "oc_station_metadata.csv")
        file_path, _ = QFileDialog.getSaveFileName(self, "Export CSV", suggestion, "CSV Files (*.csv)")
        if not file_path:
            return
        if not file_path.lower().endswith(".csv"):
            file_path += ".csv"
        self.remember_dialog_dir(file_path)
        try:
            rs.export_csv(file_path, records)
        except OSError as e:
            self.log.error("CSV export failed for %s: %s", file_path, e)
            self.message("warning", "Export CSV", f"The CSV file '{os.path.basename(file_path)}' could not be written.",
                         f"File: {file_path}\nError: {e}")
            return
        self.log.info("Exported %d record(s) to %s", len(records), file_path)
        QMessageBox.information(self, "Export CSV", f"CSV export complete ({len(records)} record(s)).")

    def closeEvent(self, event):
        # Every Submit is saved to the default file, so nothing is lost here. The reminder is about
        # giving this survey its own file: records left in the default file are moved aside to a
        # dated file at the next start-up, and are no longer shown in the list.
        if self.is_default_file() and self.log_list.count() > 0:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle("Save As before exiting?")
            box.setText("Your records are only in the default data file.\n\n"
                        "Use Save As to keep this survey under its own name (recommended).\n\n"
                        "If you exit without Save As, the next start begins with an empty list. These records "
                        "are moved to a dated file that you can open from File > Recent Files.")
            save_btn = box.addButton("Save As...", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Exit without Save As", QMessageBox.ButtonRole.DestructiveRole)   # needs no handling: any other click exits
            cancel_btn = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(save_btn)
            box.exec()
            clicked = box.clickedButton()
            if clicked is cancel_btn or clicked is None:
                event.ignore()
                return
            if clicked is save_btn and not self.save_metadata_file_as():
                event.ignore()   # Save As was cancelled or failed: stay open
                return
        self.stop_gps_worker()
        self.log.info("App closed.")
        event.accept()

    # ------------------------------------------------------------------ cruise lock, comments counter
    def cruise_snapshot(self):
        return {
            "cruise": self.cruise_edit.text(), "vessel": self.vessel_edit.text(),
            "observer": self.observer_edit.text(), "ctd": self.ctd_combo.currentText(),
            "dump": self.dump_edit.text(),
        }

    def toggle_cruise_lock(self, _):
        is_locked = self.lock_cruise_chk.isChecked()
        self.cruise_edit.setReadOnly(is_locked)
        self.vessel_edit.setReadOnly(is_locked)
        self.observer_edit.setReadOnly(is_locked)
        self.ctd_combo.setEnabled(not is_locked)
        self.dump_edit.setReadOnly(is_locked)
        if is_locked and self.current_item is not None:
            # Locking while a saved record is on screen: what is in the boxes NOW is what the user
            # is locking. Without this, leaving edit mode (Clear fields / Submit) would put back the
            # older cruise details that were held aside when the record was clicked, i.e. wipe them.
            self._saved_cruise = self.cruise_snapshot()

    def update_comments_counter(self):
        limit = form_config.LIMITS["comments"].max_len
        n = form_config.stored_length(self.comments_edit.toPlainText())
        self.comments_counter.setText(f"{n}/{limit}")
        self.comments_counter.setStyleSheet("color: #b00000;" if n >= limit else "")

    # ------------------------------------------------------------------ GPS
    def populate_baud_combo(self):
        """Auto, the configured rates, any custom rate, then 'Other...'."""
        previous = self.baud_combo.currentData() if self.baud_combo.count() else None
        if previous is None:
            saved = self.settings.get("gps_baud")
            previous = saved if saved is not None else self.cfg.gps_baud_default
        rates = list(self.cfg.gps_baud_rates)
        if isinstance(previous, int) and previous not in rates and previous not in self._custom_bauds:
            self._custom_bauds.append(previous)

        self.baud_combo.blockSignals(True)
        self.baud_combo.clear()
        self.baud_combo.addItem("Auto", "auto")
        for r in rates:
            self.baud_combo.addItem(str(r), r)
        for r in self._custom_bauds:
            if r not in rates:
                self.baud_combo.addItem(f"{r} (custom)", r)
        self.baud_combo.addItem("Other...", "other")
        index = self.baud_combo.findData(previous)
        if index < 0:
            index = self.baud_combo.findData(self.cfg.gps_baud_default)
        self.baud_combo.setCurrentIndex(max(index, 0))
        self.baud_combo.blockSignals(False)
        self._baud_prev_index = self.baud_combo.currentIndex()

    def on_baud_chosen(self, index):
        data = self.baud_combo.itemData(index)
        if data == "other":
            start = self.baud_combo.itemData(self._baud_prev_index)
            start = start if isinstance(start, int) else self.cfg.gps_baud_default
            value, ok = QInputDialog.getInt(self, "Baud rate", "Baud rate (300 to 921600):", start, 300, 921600)
            if not ok:
                self.baud_combo.setCurrentIndex(self._baud_prev_index)
                return
            if value not in self._custom_bauds and value not in self.cfg.gps_baud_rates:
                self._custom_bauds.append(value)
            self.baud_combo.blockSignals(True)
            self.populate_baud_combo_select(value)
            self.baud_combo.blockSignals(False)
            data = value
        self._baud_prev_index = self.baud_combo.currentIndex()
        self.settings.set("gps_baud", data)

    def populate_baud_combo_select(self, value):
        self.baud_combo.clear()
        self.baud_combo.addItem("Auto", "auto")
        for r in self.cfg.gps_baud_rates:
            self.baud_combo.addItem(str(r), r)
        for r in self._custom_bauds:
            if r not in self.cfg.gps_baud_rates:
                self.baud_combo.addItem(f"{r} (custom)", r)
        self.baud_combo.addItem("Other...", "other")
        self.baud_combo.setCurrentIndex(max(self.baud_combo.findData(value), 0))

    def gps_refresh_ports(self):
        try:
            previous = self.com_combo.currentData() if self.com_combo.count() else None
            self.com_combo.clear()
            if self._replay_file:
                self.com_combo.addItem(f"Replay: {os.path.basename(self._replay_file)}",
                                       "REPLAY:" + self._replay_file)
            for description, device in list_serial_ports():
                self.com_combo.addItem(description, device)  # description shown, device (COMx) kept
            index = self.com_combo.findData(previous) if previous else -1
            if index >= 0:
                self.com_combo.setCurrentIndex(index)
            self.statusBar().showMessage("COM Ports list has been updated.", 4000)
        except Exception as exc:
            self.log.warning("Failed to refresh COM ports: %s", exc)
            QMessageBox.warning(self, "COM Ports", "Failed to refresh the COM Ports.\nTry restarting the app.")

    def set_gps_ui(self, state):
        """Button colour/text and menu items follow the GPS state."""
        looks = {
            "disconnected": ("Connect GPS", BUTTON_RED),
            "connecting": ("Cancel", BUTTON_AMBER),
            "nmea": ("Disconnect GPS", BUTTON_AMBER),
            "lost": ("Disconnect GPS", BUTTON_AMBER),
            "fix": ("Disconnect GPS", BUTTON_GREEN),
        }
        text, style = looks.get(state, looks["disconnected"])
        self.connect_btn.setText(text)
        self.connect_btn.setStyleSheet(style)
        active = state != "disconnected"
        self.gps_connect_action.setEnabled(not active)
        self.gps_disconnect_action.setEnabled(active)

    def toggle_gps_connection(self):
        if self.gps_worker is None:
            self.gps_connect()
        else:
            self.gps_disconnect()

    def gps_connect(self):
        if self.gps_worker is not None:
            return
        port = self.com_combo.currentData()
        if not port:
            QMessageBox.warning(self, "GPS", "No COM port is selected.\nPlug in the GPS and use GPS > Refresh COM Ports.")
            return
        baud_data = self.baud_combo.currentData()
        baud = None if baud_data == "auto" else (baud_data if isinstance(baud_data, int) else self.cfg.gps_baud_default)

        self._gps_gen += 1
        gen = self._gps_gen
        self._gps_error_text = None
        self.gps_label.setToolTip("")
        worker = GPSWorker(port, baud, self.cfg, self)
        worker.position_update.connect(lambda la, lo, sp, co, g=gen: self.on_gps_update(g, la, lo, sp, co))
        worker.state.connect(lambda n, t, g=gen: self.on_gps_state(g, n, t))
        worker.error.connect(lambda t, g=gen: self.on_gps_error(g, t))
        worker.baud_found.connect(lambda r, g=gen: self.on_gps_baud_found(g, r))
        self.gps_worker = worker
        self.gps_label.setText("Connecting to GPS...")
        self.set_gps_ui("connecting")
        self.log.info("GPS connect: port=%s baud=%s", port, "auto" if baud is None else baud)
        worker.start()

    def stop_gps_worker(self):
        worker = self.gps_worker
        if worker is not None:
            self._gps_gen += 1       # ignore anything the old worker still sends
            worker.stop()
            self.gps_worker = None

    def gps_disconnect(self):
        if self.gps_worker is None:
            return
        self.stop_gps_worker()
        self.last_lat = self.last_lon = None
        self.last_fix_mono = self.last_fix_utc = None
        # Coordinates that came from the GPS are cleared (as before); typed ones are kept.
        if self.pos_source == "gps":
            self.latitude_edit.setText("")
            self.longitude_edit.setText("")
            self.reset_position_tracking()
        self.set_gps_ui("disconnected")
        self._gps_error_text = None
        self.gps_label.setToolTip("")
        self.gps_label.setText("GPS Disconnected.")
        self.statusBar().showMessage("GPS disconnected.", 5000)
        self.log.info("GPS disconnected by user.")

    def on_gps_state(self, gen, name, text):
        if gen != self._gps_gen:
            return
        self.log.info("GPS state: %s - %s", name, text)
        if name == "stopped":
            worker, self.gps_worker = self.gps_worker, None
            if worker is not None:
                worker.wait(1500)
            self.last_fix_mono = self.last_fix_utc = None
            self.set_gps_ui("disconnected")
            if self._gps_error_text:
                self.gps_label.setText("GPS: connection failed")     # full text: tooltip, status bar, log
            else:
                self.gps_label.setText("GPS: Not connected")
                self.gps_label.setToolTip("")
            return
        self.set_gps_ui(name)
        self.gps_label.setText(text)

    def on_gps_baud_found(self, gen, rate):
        if gen != self._gps_gen:
            return
        self.log.info("GPS: NMEA detected at %s baud", rate)
        self.statusBar().showMessage(f"GPS data found at {rate} baud.", 8000)

    def on_gps_update(self, gen, lat, lon, speed, course):
        if gen != self._gps_gen:
            return
        self.gps_label.setText(f"Lat: {lat:.6f}, Lon: {lon:.6f}, Speed: {speed:.1f} kn, Course: {course:.1f}° ")
        self.last_lat, self.last_lon = lat, lon
        self.last_fix_mono = time.monotonic()
        self.last_fix_utc = rs.utc_stamp()

    def on_gps_error(self, gen, msg):
        if gen != self._gps_gen:
            return
        self.log.error("GPS error: %s", msg)
        self._gps_error_text = msg.splitlines()[0] if msg else "GPS error"
        # Long error text must not sit in the permanent status-bar items: together with the default-file
        # notice it fills the whole bar, and the temporary messages (Refresh COM Ports ...) no longer fit.
        self.statusBar().showMessage(self._gps_error_text, GPS_ERROR_MESSAGE_MS)
        self.gps_label.setText("GPS: connection failed")
        self.gps_label.setToolTip(self._gps_error_text)
        if self.toggle_gps_errors_action.isChecked():
            QMessageBox.critical(self, "GPS Error", msg)

    def toggle_gps_errors(self, checked):
        self.statusBar().showMessage(f"GPS error pop-ups are {'ON' if checked else 'OFF'}.", 5000)

    # ---- position captured from the GPS ----
    def reset_position_tracking(self):
        self.pos_source = None
        self.pos_mono = None
        self.pos_utc = None

    def on_position_typed(self, _text):
        """The user typed in a coordinate box: from now on the position counts as manual."""
        self.pos_source = "manual"
        self.pos_mono = None
        self.pos_utc = None

    def fresh_fix_available(self):
        return (self.gps_worker is not None and self.last_fix_mono is not None and
                time.monotonic() - self.last_fix_mono <= self.cfg.gps_button_max_age_s)

    def fill_position_from_gps(self):
        self.latitude_edit.setText(f"{self.last_lat:.{self.cfg.latitude_decimal_places}f}")
        self.longitude_edit.setText(f"{self.last_lon:.{self.cfg.longitude_decimal_places}f}")
        self.pos_source = "gps"
        self.pos_mono = self.last_fix_mono
        self.pos_utc = self.last_fix_utc

    def get_current_coordinates(self):
        if self.gps_worker is None or self.last_fix_mono is None:
            QMessageBox.warning(self, "GPS Error",
                                "There is no GPS position yet.\nConnect the GPS and wait for a fix, "
                                "or type the coordinates.")
            return
        age = time.monotonic() - self.last_fix_mono
        if age > self.cfg.gps_button_max_age_s:
            QMessageBox.warning(self, "GPS Error",
                                f"The last GPS position is {age:.0f} seconds old (the fix may have been lost), "
                                "so it was not used.\nCheck the GPS status in the lower right corner, "
                                "or type the coordinates.")
            return
        self.fill_position_from_gps()

    def check_position_age(self):
        """Called at Submit. Returns True to go on, False to stop (the user cancelled, or the
        coordinates were refreshed and should be reviewed)."""
        if self.pos_source != "gps" or self.pos_mono is None:
            return True
        age = time.monotonic() - self.pos_mono
        if age <= self.cfg.position_max_age_s:
            return True

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("GPS position is old")
        box.setText(f"The coordinates in the form were taken from the GPS {age:.0f} seconds ago.\n"
                    "The vessel may have moved since then.")
        use_btn = None
        if self.fresh_fix_available():
            use_btn = box.addButton("Use current position", QMessageBox.ButtonRole.AcceptRole)
        anyway_btn = box.addButton("Submit anyway", QMessageBox.ButtonRole.ActionRole)
        cancel_btn = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(use_btn or cancel_btn)
        box.exec()
        clicked = box.clickedButton()
        if use_btn is not None and clicked is use_btn:
            self.fill_position_from_gps()
            self.statusBar().showMessage("Coordinates refreshed from the GPS. Check them, then click Submit.", 8000)
            return False
        return clicked is anyway_btn

    # ------------------------------------------------------------------ Submit / edit
    def form_values(self):
        return {
            "cruise": self.cruise_edit.text(), "vessel": self.vessel_edit.text(),
            "observer": self.observer_edit.text(), "ctd": self.ctd_combo.currentText(),
            "dump": self.dump_edit.text(), "cast": self.cast_edit.text(),
            "station": self.station_combo.currentText(), "fathometer": self.fathometer_edit.text(),
            "target": self.target_edit.text(), "latitude": self.latitude_edit.text(),
            "longitude": self.longitude_edit.text(), "comments": self.comments_edit.toPlainText(),
        }

    def field_widgets(self):
        return {
            "cruise": self.cruise_edit, "vessel": self.vessel_edit, "observer": self.observer_edit,
            "ctd": self.ctd_combo, "dump": self.dump_edit, "cast": self.cast_edit,
            "station": self.station_combo, "fathometer": self.fathometer_edit, "target": self.target_edit,
            "latitude": self.latitude_edit, "longitude": self.longitude_edit, "comments": self.comments_edit,
        }

    def submit(self):
        values = {k: (v or "").strip() if k != "comments" else v for k, v in self.form_values().items()}
        widgets = self.field_widgets()
        for w in widgets.values():
            clear_invalid(w)

        errors = form_config.validate_form(values, self.cfg)
        if errors:
            for key, _msg in errors:
                mark_invalid(widgets[key])
            QMessageBox.warning(self, "Input Error", "\n".join(msg for _key, msg in errors))
            widgets[errors[0][0]].setFocus()
            return

        # Normalised values (the form checks above guarantee these conversions work):
        cruise, vessel, observer, ctd = values["cruise"], values["vessel"], values["observer"], values["ctd"]
        dump_padded = values["dump"]
        cast_padded = f"{int(values['cast']):03d}"
        station = form_config.normalize_station(values["station"])
        fathometer = int(values["fathometer"])
        target = int(values["target"])
        latitude = round(float(values["latitude"]), self.cfg.latitude_decimal_places)
        longitude = round(float(values["longitude"]), self.cfg.longitude_decimal_places)
        comments_stored = form_config.stored_comment(values["comments"])

        # 1. Coordinates taken from the GPS a while ago?
        if not self.check_position_age():
            return

        # 2. Same station and cast already in the list? (the hex tool refuses duplicates)
        records = self.collect_records()
        edit_row = self.log_list.row(self.current_item) if self.current_item is not None else None
        dupes = rs.find_duplicates(records, station, cast_padded, ignore_index=edit_row)
        if dupes:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Duplicate station and cast")
            box.setText(f"Station {station}, cast {cast_padded} is already in the list "
                        f"(entry {dupes[0] + 1}).\n\n"
                        "write_metadata_to_hex_files.ps1 refuses a CSV that has the same station and cast twice.")
            cancel_btn = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            anyway_btn = box.addButton("Submit anyway", QMessageBox.ButtonRole.AcceptRole)
            box.setDefaultButton(cancel_btn)
            box.exec()
            if box.clickedButton() is not anyway_btn:
                return

        # 3. Build the record
        if self.current_item is not None:
            record = dict(self.current_item.data(Qt.ItemDataRole.UserRole))   # keep eventDate and recordId
            is_edit = True
        else:
            record = {"eventDate": rs.utc_stamp(), "recordId": rs.new_record_id()}
            is_edit = False
        record.update({
            "cruise": cruise, "vessel": vessel, "observers": observer, "ctd": ctd, "dump": dump_padded,
            "cast": cast_padded, "station": station, "fathometer_depth": fathometer, "target_depth": target,
            "decimalLatitude": latitude, "decimalLongitude": longitude, "fieldNotes": comments_stored,
        })
        if self.pos_source == "gps":
            record["positionSource"] = "gps"
            record["positionTime"] = self.pos_utc or ""
        elif self.pos_source == "manual" or not is_edit:
            record["positionSource"] = "manual"
            record["positionTime"] = ""
        # (an edited old record whose position was not touched keeps what it had)

        # 4. Update the list, then save
        text = self.record_display(record)
        if is_edit:
            self.current_item.setText(text)
            self.current_item.setData(Qt.ItemDataRole.UserRole, record)
        else:
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, record)
            self.log_list.addItem(item)

        saved = self.save_records()
        csv_ok = True
        try:
            rs.append_running_csv(self.running_csv, record)
        except OSError as exc:
            csv_ok = False
            self.log.error("Could not append to %s: %s", self.running_csv, exc)
            self.message(
                "warning", "Running CSV",
                "The record was saved, but it could not be added to the running CSV file "
                f"'{os.path.basename(self.running_csv)}'.\n\n"
                "If the file is open in Excel, close it. The records file is not affected.",
                f"File: {self.running_csv}\nError: {exc}")
        self.log.info("Submit: cast %s, station %s, %s, records file %s, running CSV %s",
                      cast_padded, station, "EDIT" if is_edit else "NEW",
                      "saved" if saved else "NOT SAVED", "ok" if csv_ok else "FAILED")

        # 5. Leave edit mode, clear the station fields (as before), ready for the next record
        self.exit_edit_mode(restore_cruise=True)
        for field in self.station_group.findChildren(QLineEdit):
            field.clear()
        self.comments_edit.clear()
        self.reset_position_tracking()
        self.log_list.clearSelection()
        self.cast_edit.setFocus()
        if saved:
            self.statusBar().showMessage(
                f"Record {'updated' if is_edit else 'saved'}: cast {cast_padded}, station {station}.", 6000)

    def cancel_clear(self):
        """Clear fields: start a new record."""
        if self.current_item is not None:
            self.exit_edit_mode(restore_cruise=True)
        form_fields = []
        if not self.lock_cruise_chk.isChecked():
            form_fields.extend([self.cruise_edit, self.vessel_edit, self.observer_edit, self.dump_edit])
        form_fields.extend([self.cast_edit, self.fathometer_edit, self.target_edit, self.comments_edit,
                            self.latitude_edit, self.longitude_edit])
        for field in form_fields:
            field.clear()
        self.reset_position_tracking()
        self.log_list.clearSelection()
        self.log_list.clearFocus()

    def load_record(self, item):
        """Click a record in the list: its values go back into the form to be edited."""
        if self.current_item is None:
            # Hold the form's own cruise details aside so a locked cruise is not
            # overwritten by the old record's values for the NEXT new record.
            self._saved_cruise = self.cruise_snapshot()
        self.current_item = item
        record = item.data(Qt.ItemDataRole.UserRole)
        self.cruise_edit.setText(str(record['cruise']))
        self.vessel_edit.setText(str(record['vessel']))
        self.observer_edit.setText(str(record['observers']))
        self.ctd_combo.setCurrentText(str(record['ctd']))
        self.dump_edit.setText(str(record['dump']))
        self.cast_edit.setText(str(record['cast']))
        self.station_combo.setCurrentText(str(record['station']))
        self.fathometer_edit.setText(str(record['fathometer_depth']))
        self.target_edit.setText(str(record['target_depth']))
        self.latitude_edit.setText(f"{float(record['decimalLatitude']):.{self.cfg.latitude_decimal_places}f}")
        self.longitude_edit.setText(f"{float(record['decimalLongitude']):.{self.cfg.longitude_decimal_places}f}")
        self.comments_edit.setPlainText(form_config.display_comment(record['fieldNotes']))
        # Where the stored position came from (its age is not checked again when editing):
        self.pos_source = record.get("positionSource")
        self.pos_mono = None
        self.pos_utc = record.get("positionTime") or None
        self.station_group.setTitle(f"{self.STATION_TITLE} - editing cast {record['cast']} / station {record['station']}")
        if EDIT_TITLE_COLOR:
            self.station_group.setStyleSheet(f"QGroupBox::title {{ color: {EDIT_TITLE_COLOR}; }}")
        self.submit_btn.setText("Update record")

    def exit_edit_mode(self, restore_cruise):
        self.current_item = None
        self.station_group.setTitle(self.STATION_TITLE)
        self.station_group.setStyleSheet("")
        self.submit_btn.setText("Submit")
        if restore_cruise and self._saved_cruise:
            s = self._saved_cruise
            self.cruise_edit.setText(s["cruise"])
            self.vessel_edit.setText(s["vessel"])
            self.observer_edit.setText(s["observer"])
            self.ctd_combo.setCurrentText(s["ctd"])
            self.dump_edit.setText(s["dump"])
        self._saved_cruise = None


# Makes a red border around a widget which is not passing input validation.
def mark_invalid(widget):
    widget.setStyleSheet("border: 2px solid red;")


# Clears the red border around a widget if it passes input validation.
def clear_invalid(widget):
    widget.setStyleSheet("")


def parse_args(argv):
    """--nmea-file <path>: use a text file of NMEA sentences instead of a real GPS (for testing)."""
    replay = None
    for i, arg in enumerate(argv):
        if arg == "--nmea-file" and i + 1 < len(argv):
            replay = os.path.abspath(argv[i + 1])
        elif arg.startswith("--nmea-file="):
            replay = os.path.abspath(arg.split("=", 1)[1])
    return replay


def main():
    app = QApplication([sys.argv[0]])
    try:
        app_paths.ensure_dirs()
    except OSError as e:
        print(f"Could not create the app's config/data folders under {app_paths.local_root()}: {e}")
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("Folder Error")
        box.setText("The app's config and data folders could not be created. The app cannot start.")
        box.setDetailedText(f"Folder: {app_paths.local_root()}\nError: {e}")
        box.exec()
        sys.exit(1)

    app_log.setup(app_paths.logs_dir(), __version__)

    def show_error(text):
        # Only the GUI (main) thread may show a message box.
        if threading.current_thread() is threading.main_thread():
            QMessageBox.critical(None, "Unexpected error", text)

    app_log.install_excepthook(show_error)

    replay = parse_args(sys.argv[1:])
    window = GPSApp(replay_file=replay)
    window.show()
    sys.exit(app.exec())   # Do not step into this when debugging. It will get lost in the Qt library.


if __name__ == '__main__':
    main()
