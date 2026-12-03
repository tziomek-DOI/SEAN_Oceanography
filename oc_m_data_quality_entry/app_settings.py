"""
app_settings.py
OC_M Project Leader app — small persisted application settings.
Version: 2026.12.02_01

## ChangeLog

2026.12.02_01: Moved out of the app folder. The settings file now lives
in the per-user config folder (see app_paths.config_dir()), so
downloading a new app version can never overwrite it - the caller
(entry_window.py) passes that path in, so no logic here depends on where
it is. Added last_dir (the last folder used by Save/Open), persisted
alongside the other settings via set_last_dir(). A stale last_dir that no
longer exists is the caller's to ignore.

2026.10.14_01: Added show_depth_tooltips (default True) - persisted
toggle for the depth-strip's cursor-pinned QToolTip (see
depth_strip_widget.py's 2026.10.14 changelog). Same persistence
pattern as style_mode: loaded with a default in __init__, written via
_save() alongside the existing fields, no separate file/schema.

2026.10.08_01: Initial version. Currently holds only the stylesheet
preference (whether to use the shared dm_tools stylesheet, or a custom
.qss path, or neither). Modeled after recent_files.py's own restraint -
a small local JSON file in the user's config folder, no timestamps or
metadata beyond what's actually needed.

Default (first-ever launch, no settings file yet): no stylesheet at
all, letting Qt's native style follow the OS theme (Windows dark mode
included) - per explicit developer instruction, this is the preferred
default, not the shared dm_tools stylesheet. Once the user chooses a
stylesheet option via the Settings menu, that choice persists and
becomes the default for future launches.
"""

import json
from pathlib import Path

# Mutually exclusive modes for "which stylesheet, if any, should be
# applied." Only one is ever active at a time.
STYLE_MODE_NONE = "none"          # no stylesheet - Qt native/OS theme
STYLE_MODE_SHARED = "shared"      # the bundled resources/dm_styles.qss
STYLE_MODE_CUSTOM = "custom"      # an arbitrary .qss file the user picked


class AppSettings:
    def __init__(self, settings_path: Path):
        self._settings_path = settings_path
        data = self._load()
        self.style_mode: str = data.get("style_mode", STYLE_MODE_NONE)
        self.custom_style_path: str | None = data.get("custom_style_path")
        # Depth-strip hover tooltip (2026.10.14) - default True, matching
        # the always-on behavior before this toggle existed, so existing
        # users see no behavior change until they explicitly turn it off.
        self.show_depth_tooltips: bool = data.get("show_depth_tooltips", True)
        # Last folder used by Save/Open (2026.12.02). None until the first
        # Save/Open; the caller checks it still exists before using it.
        self.last_dir: str | None = data.get("last_dir")

    def _load(self) -> dict:
        if not self._settings_path.is_file():
            return {}
        try:
            with self._settings_path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            # A corrupted/unreadable settings file should never block
            # startup - fall back to defaults, same philosophy as
            # recent_files.py's own _load().
            return {}

    def _save(self):
        try:
            self._settings_path.parent.mkdir(parents=True, exist_ok=True)
            with self._settings_path.open("w", encoding="utf-8") as fh:
                json.dump({
                    "style_mode": self.style_mode,
                    "custom_style_path": self.custom_style_path,
                    "show_depth_tooltips": self.show_depth_tooltips,
                    "last_dir": self.last_dir,
                }, fh, indent=2)
        except OSError:
            # Settings persistence is a convenience, not core
            # functionality - a write failure here should never
            # interrupt the PI's actual grading workflow.
            pass

    def set_last_dir(self, path: str | None):
        if path == self.last_dir:
            return
        self.last_dir = path
        self._save()

    def set_show_depth_tooltips(self, show: bool):
        self.show_depth_tooltips = show
        self._save()

    def set_none(self):
        self.style_mode = STYLE_MODE_NONE
        self.custom_style_path = None
        self._save()

    def set_shared(self):
        self.style_mode = STYLE_MODE_SHARED
        self.custom_style_path = None
        self._save()

    def set_custom(self, path: str):
        self.style_mode = STYLE_MODE_CUSTOM
        self.custom_style_path = path
        self._save()
