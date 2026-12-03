"""
output_io.py
OC_M Project Leader app — output file I/O and validation.
Version: 2026.12.02_01

## ChangeLog

2026.12.02_01: Split in two (app-folder reorganization). The pure
grading logic - CastEntry, DumpEntry (resolved_cast_grade/
resolved_depth_grade), CruiseYearEntry, CastProblem, the validation
rules and a shared JSON parser - moved UNCHANGED to oc_m_grading_core.py,
so one identical file can be copied to dm_tools. This module keeps
OCMSubmission (payload-level facts, save/load) and a thin
validate_submission(sub, ...) wrapper so entry_window.py's calls are
unaffected; CastEntry/DumpEntry are re-exported for the same reason.
Two small changes: from_payload() now calls
build_cruise_years_from_payload() instead of its own copy of the parsing
loop, and save() is atomic - it writes to a temporary file in the same
folder and swaps it in with os.replace(), so a crash or a OneDrive sync
mid-write can no longer leave a half-written or truncated submission.
The historical entries below describe logic that now lives in
oc_m_grading_core.py.

2026.10.20_02: No functional change to this module. Version bump only,
to reflect entry_window.py's new sensor-grade-propagation feature
(conductivity/temperature grades propagating to salinity/sigma_t) -
propagation is entirely a UI-layer decision about WHICH sensors to
apply an already-existing action to, and reuses every mechanism this
module already provides (resolved_cast_grade/resolved_depth_grade's
independent per-sensor cascades, the Dump -> Cast -> Depth clamp) with
no changes needed here. See entry_window.py's matching changelog entry
for the full feature.

2026.10.19_02: Full-file structural parity fix. OCMSubmission was
claimed, across several prior changelog entries (2026.10.13_01,
2026.10.16_01), to share "one JSON structure" with the pre-loader's own
output - that claim was only ever true for the PER-CAST shape
(sensor_cast_grades/depth_quality_ids); it was never actually true for
the file as a whole, and nobody verified the payload-level keys before
writing that claim down. Confirmed via direct diff against a real
pre-loader file and a real PI-saved file (both supplied by the
developer) that to_json_payload() silently dropped SEVEN top-level
keys the pre-loader emits (generated_date, start_year, end_year,
data_quality_ids, thresholds, graded_sensors,
defective_sensor_columns) plus one dump-level key (defective_sensors) -
none of these were ever modeled on OCMSubmission/DumpEntry at all, so
a PI save followed by a reopen would have silently and permanently
lost all of them.

Fixed by adding these as plain pass-through fields:
  - OCMSubmission gains: extraction_date (renamed from the pre-
    loader's "generated_date" on read - the PI app's own save-time
    concept keeps its own name, saved_date, so the two timestamps
    stay distinct: WHEN THE SNAPSHOT WAS QUERIED vs WHEN THE PI LAST
    SAVED), start_year, end_year, data_quality_ids, thresholds,
    graded_sensors, defective_sensor_columns.
  - DumpEntry gains: defective_sensors (per-dump list of sensor names
    the pre-loader's own NULL-column inference flagged - distinct
    from the similarly-named top-level defective_sensor_columns,
    which is the fixed 6-of-9 candidate list, not a per-dump result).
  - "submitted_date" (the PI app's own save timestamp) is renamed to
    saved_date for clarity, per explicit developer request, now that
    it sits alongside extraction_date and the two names being
    confusingly similar ("generated"/"submitted") was part of how this
    went unnoticed for two sessions.

As of 2026.10.20_01, oc_m_preloader_service.py also emits
"extraction_date" natively (was "generated_date") and this module's
from_payload() reads ONLY the new key names (extraction_date,
saved_date) - no backward-compatibility fallback is kept for the old
key names, per explicit developer instruction that already-saved files
are not a concern right now.

None of this changes the per-cast/per-dump GRADING shape, which was
already correct - this is purely restoring the payload-level facts
that were always supposed to round-trip and never did.

2026.10.20_01 (CastEntry.cast_dirty): Added CastEntry.cast_dirty: bool,
to support a streamlined UPDATE process in the Data Manager's future
ingestion service (discussed and designed in the companion ingestion-
service chat, brought here for implementation). Starts False; set to
True by entry_window.py at every point that mutates a cast's grades,
comment, or depth array - six call sites, not the four originally
proposed, since _on_depth_range_reset/_on_all_depth_ranges_cleared were
missed in the first pass. Once dirty, always dirty for the life of the
file - no "un-dirty" path, since a redundant write costs nothing and
there is no feedback loop telling the PI app ingestion already happened
for a given save. Persisted in the saved JSON (round-tripped by
to_json_payload()/from_payload()) rather than kept in-memory-only,
since multi-sitting grading is an explicitly supported workflow.

A finer-grained per-depth-index dirty tracking scheme was considered
and REJECTED as unnecessary complexity: once cast_dirty is True, the
ingestion service is expected to rewrite every depth row in that cast
regardless (cast-level grades and the comment already apply uniformly
to every row in the cast, so there is no scenario where ingestion would
want cast-level granularity finer than "this whole cast changed or it
didn't").

This module does not itself set or read cast_dirty beyond round-
tripping it - it is pure pass-through data, same treatment as station.

2026.10.16_01: Single-shape unification. REPLACES CastEntry.
depth_overrides (a list of DepthRangeOverride range-objects needing
overlap/"last-applied-wins" resolution) with CastEntry.
depth_quality_ids (dict[str, list[int]]) - one resolved quality_id per
depth, per sensor, parallel-indexed with depths/readings[sensor]
exactly like a reading itself. sensor_cast_grades is also now ALWAYS
fully populated (every graded sensor, every cast - no sparseness, no
omission for "nothing graded"), matching oc_m_preloader_service.py's
own output shape exactly for the per-cast portion. This removes the
entire "two overlapping depth overrides for the same depth" bug class
by construction (there is only ever one slot per depth, nothing to
overlap) and eliminates the translation step that previously had to
exist between what the preloader emitted and what the PI app's save
format expected - both ends now read and write the identical per-cast
shape. DepthRangeOverride is removed entirely. resolved_depth_grade()
is now a direct array-index lookup instead of a reverse-order range
scan.

2026.10.13_02: Added CastEntry.station (read-only, DB-sourced) -
round-tripped through to_json_payload()/from_payload() the same way
depths/readings are. Needed so entry_window.py's cast list can show
the station alongside the cast number.

2026.10.13_01: Single-file architecture pivot. REPLACES the two-file
(pre-loader snapshot + PI delta) design with one JSON structure used for
both the pre-loader's output and the PI's save/load. CastEntry now holds
the full per-depth reading series (depths/readings) alongside grade
data, not just overrides - this is the structural fix for the
"no graphs showing" bug from the prior session (see handoff doc): there
is no longer a separate raw pre-loader payload for entry_window.py to
keep in sync with OCMSubmission, so that class of desync bug is no
longer representable.

Removed entirely (not deprecated/kept dormant - per explicit developer
decision, the pre-pivot delta-based code was checked into GitHub first
so it remains recoverable there if ever needed):
    - restrict_onto_preload_shell()
    - the old new_from_preload() (merged into load() - see below)
    - the delta-only shape of to_json_payload() (now emits the full
      structure, readings included, so a saved file is fully
      self-contained and re-openable without re-running the
      pre-loader - this is what lets the PI open/save across multiple
      sittings without the Data Manager re-running the pre-loader each
      time)
    - _depth_overrides_from_preload_grades() - this function existed to
      solve a two-file-design-only problem (how does a freshly-loaded
      pre-loader shell initially represent the database's own stored
      grades as editable overrides). Under the single-file design,
      load() always reads an actual saved submission shape (whether
      it's a brand-new pre-loader-emitted file the PI has never graded,
      or a file the PI already saved once) - there is no separate
      "shell" state to seed.

OCMSubmission.load() is now the ONE load path, used both for a fresh
pre-loader-emitted file and for re-opening the PI's own prior save -
there is no longer a meaningful distinction between the two at the
file-shape level, since both are the same JSON shape now. A fresh
pre-loader file simply has every cast's sensor_cast_grades/
depth_quality_ids fully populated at Good, which already resolves
correctly via the existing cascade - no special-case handling needed
for "first open."

2026.10.08_02: removed the hardcoded GRADED_SENSORS list and GOOD_ID
constant. Both are now caller-supplied parameters, sourced from the
pre-loader JSON (graded_sensors list; good_id = the id whose
data_quality_code is "0", found in data_quality_ids) rather than
hand-typed copies of facts OC.tbl_data_quality/tbl_oc_cast already own.

Per-sensor, per-depth grading redesign (2026-10-08): this is a
REPLACEMENT of the prior single-value grading model (dump-level default
code/comment, per-cast override, destructive defective-sensor NULL-out),
not an addition alongside it - see oc_m_preloader_service.py's module
docstring for the full rationale. The old CastEntry.quality_code/comment
and DumpEntry.default_quality_code/default_comment/defective_sensors
fields are gone; there is nothing left for them to do once every sensor
has its own grade at three granularities (dump/cast/depth). NOTE
(2026.10.19): DumpEntry.defective_sensors is RE-ADDED as of that
session's fix, but with a DIFFERENT meaning than the old, removed
field - the old one was a destructive NULL-out mechanism; the new one
is a read-only, pass-through copy of the pre-loader's own inference
result, never written to or acted on by this module, kept only so the
PI's saved file doesn't silently lose that information.

Defines the on-disk shape of the PI's saved OC_M submission (the single
file now shared by the pre-loader's output and the PI's save/load) and
the logic to:
- resolve each sensor's effective grade id, for a given cast and
      optionally a given depth, via a 3-tier cascade:
          depth-specific stored value (CastEntry.depth_quality_ids - a
          direct per-depth array lookup, not a range scan; "depth" tier
          applies whenever the stored value differs from the cast-level
          resolved grade)
              -> cast-level grade (CastEntry.sensor_cast_grades)
              -> dump-level override (DumpEntry.sensor_dump_grades)
              -> the Good id (caller-supplied; this module never
                 assumes which id that is).
    - flag problems that must block ingestion on the Data Manager's
      side, without ever blocking the PI's own Save. The 2026-10
      redesign reduces the original THREE validation rules to ONE
      (a cast with any non-Good grade - cast-level or depth-level, any
      sensor - must have a comment); the other two no longer apply
      under per-sensor grading. As of 2026.10.19, two more rules were
      ADDED (not retired) - the dump_vs_cast/cast_vs_depth hierarchy
      checks - see that function's docstring.
    - save / load the submission JSON (one shape, full structure,
      readings included)

This module has no Qt dependency, so it can be unit tested and reused
verbatim by the Data Manager's ingestion service later. As of
2026.10.19, severity_by_id (a plain dict, not a Qt-adjacent object) is
also needed by several functions here - the ingestion service will need
to supply its own copy of the same {quality_id: severity_order} mapping,
sourced from the same OC.tbl_data_quality table this module has always
assumed a caller-supplied good_id/graded_sensors would come from (now
also directly available as OCMSubmission.data_quality_ids/
graded_sensors after loading a file).

Comments remain UNCHANGED from the original per-cast design, per
explicit developer instruction: the Project Leader confirmed the single
free-text data_quality_comment per cast is sufficient and no additional
per-sensor or per-depth comment fields are needed, even though grading
itself is now per-sensor/per-depth. This file keeps CastEntry.comment
for that purpose; only the grade-code side of the model is replaced.
"""

import json
import os
import tempfile
from datetime import datetime

from oc_m_grading_core import (  # noqa: F401  (CastEntry/DumpEntry re-exported)
    CastEntry,
    CastProblem,
    CruiseYearEntry,
    DumpEntry,
    build_cruise_years_from_payload,
    validate_submission as _validate_cruise_years,
)


class OCMSubmission:
    """
    In-memory representation of the PI's full OC_M submission, spanning
    possibly-multiple cruise years. This is the ONE in-memory model for
    both a fresh pre-loader-emitted file and a file the PI has already
    graded and saved - both are the same JSON shape, loaded via the
    same load() classmethod.

    Also holds the pre-loader's PAYLOAD-LEVEL facts (extraction_date,
    start_year, end_year, data_quality_ids, thresholds, graded_sensors,
    defective_sensor_columns) as plain pass-through fields, plus its own
    saved_date.
    """

    def __init__(self):
        self.cruise_years: dict[str, CruiseYearEntry] = {}
        # Payload-level pass-through facts. None of these are read or
        # interpreted by this module beyond storing and round-tripping
        # them - entry_window.py is the consumer.
        self.extraction_date: str | None = None
        self.start_year: str | None = None
        self.end_year: str | None = None
        self.data_quality_ids: list[dict] = []
        self.thresholds: list[dict] = []
        self.graded_sensors: list[str] = []
        self.defective_sensor_columns: list[str] = []
        self.saved_date: str | None = None

    # ------------------------------------------------------------------
    def to_json_payload(self) -> dict:
        """
        Emits the FULL structure - readings included - not a delta.
        This is what allows a saved file to be reopened directly without
        re-running the pre-loader.

        Also emits every payload-level fact this instance was
        constructed with or loaded from, and the PI app's own
        saved_date (this save's timestamp, freshly generated every call
        - distinct from extraction_date, which is carried through
        UNCHANGED from whenever the pre-loader actually queried the
        database). Always writes the current key names (extraction_date/
        saved_date); does not preserve any older on-disk key names - per
        explicit developer instruction, backward compatibility with
        files saved before the 2026.10.19 fix is not a concern.

        Casts are NOT omitted when they have nothing graded - every
        cast's readings/depths must be written regardless of grading
        state, since this file is now the only record of that data for
        this submission.
        """
        cruise_years_out = []
        for year, cy in sorted(self.cruise_years.items()):
            dumps_out = []
            for dump, d in sorted(cy.dumps.items()):
                casts_out = {}
                for cast, c in sorted(d.casts.items()):
                    casts_out[cast] = {
                        "station": c.station,
                        "depths": list(c.depths),
                        "readings": {s: list(v) for s, v in c.readings.items()},
                        "comment": c.comment,
                        "sensor_cast_grades": dict(c.sensor_cast_grades),
                        "depth_quality_ids": {s: list(v) for s, v in c.depth_quality_ids.items()},
                        "cast_dirty": c.cast_dirty,
                    }
                dumps_out.append({
                    "dump": dump,
                    "ctd": d.ctd,
                    "start_date": d.start_date,
                    "sensor_dump_grades": dict(d.sensor_dump_grades),
                    "analyst_comments": d.analyst_comments,
                    "defective_sensors": list(d.defective_sensors),
                    "casts": casts_out,
                })
            cruise_years_out.append({
                "cruise_year": year,
                "dumps": dumps_out,
            })

        return {
            "extraction_date": self.extraction_date,
            "saved_date": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "start_year": self.start_year,
            "end_year": self.end_year,
            "data_quality_ids": self.data_quality_ids,
            "thresholds": self.thresholds,
            "graded_sensors": self.graded_sensors,
            "defective_sensor_columns": self.defective_sensor_columns,
            "cruise_years": cruise_years_out,
        }

    def save(self, filepath: str) -> None:
        """Atomic: write to a temp file in the same folder, then swap it
        in with os.replace(), so the target is either the old complete
        file or the new complete file - never a partial one. The temp
        file is removed if anything fails."""
        payload = self.to_json_payload()
        folder = os.path.dirname(os.path.abspath(filepath))
        fd, tmp_path = tempfile.mkstemp(dir=folder, prefix=".oc_m_save_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, filepath)
        except BaseException:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise

    # ------------------------------------------------------------------
    @classmethod
    def from_payload(cls, payload: dict) -> "OCMSubmission":
        """
        The ONE parse path - used identically whether payload came from
        a fresh pre-loader-emitted file or a file the PI already graded
        and saved.

        Reads extraction_date/saved_date directly under their current
        names only - no fallback to older key names is kept, per
        explicit developer instruction.

        Takes an already-parsed dict rather than a filepath, since
        main.py already loads the JSON into memory before OCMEntryWindow
        is constructed - this avoids reading the same file twice under
        two different code paths. load() below is a thin convenience
        wrapper for callers that only have a bare filepath.
        """
        sub = cls()

        sub.extraction_date = payload.get("extraction_date")
        sub.saved_date = payload.get("saved_date")
        sub.start_year = payload.get("start_year")
        sub.end_year = payload.get("end_year")
        sub.data_quality_ids = payload.get("data_quality_ids", [])
        sub.thresholds = payload.get("thresholds", [])
        sub.graded_sensors = payload.get("graded_sensors", [])
        sub.defective_sensor_columns = payload.get("defective_sensor_columns", [])

        sub.cruise_years = build_cruise_years_from_payload(payload)
        return sub

    @classmethod
    def load(cls, filepath: str) -> "OCMSubmission":
        """Convenience wrapper around from_payload() for callers that
        only have a bare filepath (entry_window.py's Open and Recent
        Files menu)."""
        with open(filepath, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        return cls.from_payload(payload)


def validate_submission(
    sub: OCMSubmission, graded_sensors: list[str], good_id: int, severity_by_id: dict[int, int]
) -> list[CastProblem]:
    """Thin wrapper kept so entry_window.py can pass an OCMSubmission.
    The rules themselves live in oc_m_grading_core.validate_submission()."""
    return _validate_cruise_years(sub.cruise_years, graded_sensors, good_id, severity_by_id)
