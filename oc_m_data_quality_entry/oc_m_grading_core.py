"""
oc_m_grading_core.py
OC_M grade-resolution and validation logic - pure Python.
Version: 2026.12.02_01

================================ OWNERSHIP ================================
The authoritative copy of this file lives in the oc_m_data_quality_entry
repo (the Project Leader's grading app), as oc_m_grading_core.py.

dm_tools keeps an IDENTICAL, read-only copy at
utils/oc_m_grading_shared.py (same text - only the file name differs).
Do not edit the dm_tools copy. Change the logic in the app repo, bump the
version line above, and copy the whole file over. If the two files ever
differ by anything but their name, the app's copy wins.
===========================================================================

Contents (no Qt, no database, no file I/O, so it can be imported by the
PI app and by the DM Tools ingestion service alike):
  - CastEntry / DumpEntry / CruiseYearEntry dataclasses
  - DumpEntry.resolved_cast_grade() / resolved_depth_grade(): the
    Dump -> Cast -> Depth -> Good cascade, with read-time clamps
  - build_cruise_years_from_payload(): the one JSON-dict parser
  - validate_submission(): the missing_comment / dump_vs_cast /
    cast_vs_depth checks, over a cruise_years dict

Save/load of the PI's file (OCMSubmission) stays in output_io.py in the
app repo; DM Tools reads the raw JSON dict itself.

## ChangeLog

2026.12.02_01: Split out of output_io.py (version 2026.10.20_02 logic,
unchanged). Two adaptations, no behaviour change:
  - validate_submission() takes a cruise_years dict instead of an
    OCMSubmission, so the PI app and DM Tools share one signature.
  - build_cruise_years_from_payload() lives here, replacing the
    duplicate parsing code that existed in both OCMSubmission.
    from_payload() and the old dm_tools oc_m_grading_shared.py.
The full pre-split history of this logic is in output_io.py's changelog.
"""

from dataclasses import dataclass, field


@dataclass
class CastEntry:
    cast: str
    # Read-only, DB-sourced - never edited by the PI, never written
    # back with a different value than what was loaded.
    station: str | None = None
    # UNCHANGED from the original design, per explicit developer
    # instruction - one free-text comment per cast remains sufficient;
    # no per-sensor or per-depth comment fields are being added.
    comment: str | None = None
    # The full per-depth reading series for this cast. depths and each
    # sensor's readings list are kept in parallel (same length, same
    # order) - depths[i] corresponds to readings[sensor][i] for every
    # sensor. A sensor's reading at index i may be None (no reading at
    # that depth for that sensor - instrument gap, not a grading
    # decision).
    depths: list[int] = field(default_factory=list)
    readings: dict[str, list[float | None]] = field(default_factory=dict)
    # sensor_cast_grades is ALWAYS fully populated - one quality_id per
    # graded sensor, every cast, no sparseness, no omission for
    # "nothing graded." Matches oc_m_preloader_service.py's own output
    # shape exactly for the per-cast portion.
    sensor_cast_grades: dict[str, int] = field(default_factory=dict)
    # One resolved quality_id PER DEPTH, parallel-indexed with
    # depths/readings[sensor] exactly like a reading itself. There is
    # only ever one slot per depth, so there is nothing to overlap.
    # Writing a new grade for a depth range is a direct slot
    # assignment, not an append; "reset to cast grade" is a direct slot
    # assignment back to sensor_cast_grades[sensor], not a filter.
    depth_quality_ids: dict[str, list[int]] = field(default_factory=dict)
    # Added 2026.10.20_01 for the Data Manager's future ingestion
    # service. Starts False; set True by entry_window.py at every
    # grade/comment/depth mutation site. Once True, stays True for the
    # life of the file - no "un-dirty" path. This module only
    # round-trips it; it never sets or reads it for any decision of its
    # own.
    cast_dirty: bool = False


@dataclass
class DumpEntry:
    dump: str
    ctd: str | None = None
    start_date: str | None = None
    # Per-sensor dump-level override. Sparse dict - absence means
    # "falls through to Good".
    sensor_dump_grades: dict[str, int] = field(default_factory=dict)
    analyst_comments: str = ""          # free-text; NOT applied to the database
    # Read-only, pass-through copy of the pre-loader's own defective-
    # sensor inference for this dump (a sensor whose reading column is
    # NULL for every row in the dump). This module never writes to or
    # acts on this field. NOT the same concept as the top-level, fixed
    # candidate list defective_sensor_columns - this is the per-dump
    # RESULT of applying that inference, specific to this one dump.
    defective_sensors: list[str] = field(default_factory=list)
    casts: dict[str, CastEntry] = field(default_factory=dict)  # cast -> CastEntry

    # ------------------------------------------------------------------
    def resolved_cast_grade(
        self, sensor: str, cast: str, good_id: int, severity_by_id: dict[int, int]
    ) -> tuple[int, str]:
        """
        Return (quality_id, tier) for one sensor's GENERAL (non-depth-
        specific) grade on one cast. tier is one of "cast", "dump",
        "default" - purely informational, useful for UI display.

        good_id is the id whose data_quality_code is "0" (Good) - caller
        supplies it, since this module has no DB access of its own.

        severity_by_id maps quality_id -> severity_order, lower = better
        - same convention as depth_strip_widget.QualityLookup.
        severity_by_id, passed as a plain dict rather than that
        Qt-adjacent object so this module stays free of any Qt
        dependency. Used to enforce the Dump -> Cast -> Depth invariant
        (nothing downstream may be BETTER than upstream) at read time:
        if a cast-level override exists but is better than the
        dump-level value, it is ignored and the dump's own resolved
        value/tier is returned instead. The illegal stored override
        itself is never mutated or removed here - this is a pure
        read-time clamp, so a stray illegal value left over from a
        manual JSON edit (or any future bug) is rendered harmless
        everywhere this cascade is consulted, without needing to repair
        the underlying data.
        """
        dump_value = self.sensor_dump_grades.get(sensor, good_id)
        dump_tier = "dump" if sensor in self.sensor_dump_grades else "default"

        entry = self.casts.get(cast)
        if entry is not None and sensor in entry.sensor_cast_grades:
            cast_value = entry.sensor_cast_grades[sensor]
            if severity_by_id[cast_value] < severity_by_id[dump_value]:
                # Illegal: cast is better than dump. Clamp - ignore the
                # stored cast override, fall through to the dump's own
                # resolved value instead.
                return dump_value, dump_tier
            return cast_value, "cast"

        return dump_value, dump_tier

    def resolved_depth_grade(
        self, sensor: str, cast: str, depth: int, good_id: int, severity_by_id: dict[int, int]
    ) -> tuple[int, str]:
        """
        Return (quality_id, tier) for one sensor's grade at one specific
        depth row of one cast. depth_quality_ids[sensor] is a flat
        array, parallel-indexed with CastEntry.depths - the depth-level
        grade is a direct slot lookup, not a range scan.

        tier is "depth" whenever the stored value differs from the
        cast-level resolved grade, else falls through to resolved_
        cast_grade()'s own tier ("cast"/"dump"/"default").

        severity_by_id is forwarded to resolved_cast_grade() for its
        own cast-vs-dump clamp, AND used here for a second, symmetric
        clamp: if the stored depth value is BETTER than the cast-level
        resolved value, it is ignored and the cast-level value/tier is
        returned instead - same pattern as resolved_cast_grade()'s
        cast-vs-dump clamp, one level down. A depth re-stamped with the
        SAME value as the cast level still resolves as "cast" tier, not
        "depth." validate_submission()'s cast_vs_depth check still
        separately reports the underlying bad stored value - the clamp
        fixes the LIVE SESSION's displayed/computed values; validation
        is what tells the PI something in the file needs fixing.
        """
        cast_level_id, cast_level_tier = self.resolved_cast_grade(sensor, cast, good_id, severity_by_id)
        entry = self.casts.get(cast)
        if entry is not None:
            depth_ids = entry.depth_quality_ids.get(sensor)
            if depth_ids is not None and depth in entry.depths:
                idx = entry.depths.index(depth)
                if idx < len(depth_ids):
                    stored = depth_ids[idx]
                    if severity_by_id[stored] < severity_by_id[cast_level_id]:
                        # Illegal: depth is better than its cast's
                        # resolved value. Clamp - ignore the stored
                        # depth value, fall through to the cast-level
                        # tier instead.
                        return cast_level_id, cast_level_tier
                    if stored != cast_level_id:
                        return stored, "depth"
        return cast_level_id, cast_level_tier


@dataclass
class CruiseYearEntry:
    cruise_year: str
    dumps: dict[str, DumpEntry] = field(default_factory=dict)  # dump -> DumpEntry


def build_cruise_years_from_payload(payload: dict) -> dict[str, CruiseYearEntry]:
    """
    Parses the "cruise_years" portion of an OC_M submission JSON (a
    pre-loader-emitted file or a PI-saved one - same shape) into the
    dataclasses above. This is the ONE parser: the PI app's
    OCMSubmission.from_payload() and the DM Tools ingestion service both
    call it. Payload-level facts (graded_sensors, data_quality_ids,
    etc.) are read by the callers directly off the raw dict.
    """
    cruise_years: dict[str, CruiseYearEntry] = {}
    for cy in payload.get("cruise_years", []):
        year = cy["cruise_year"]
        cy_entry = CruiseYearEntry(cruise_year=year)
        for d in cy.get("dumps", []):
            dump_entry = DumpEntry(
                dump=d["dump"],
                ctd=d.get("ctd"),
                start_date=d.get("start_date"),
                sensor_dump_grades=dict(d.get("sensor_dump_grades", {})),
                analyst_comments=d.get("analyst_comments", ""),
                defective_sensors=list(d.get("defective_sensors", [])),
            )
            for cast, c in d.get("casts", {}).items():
                dump_entry.casts[cast] = CastEntry(
                    cast=cast,
                    station=c.get("station"),
                    depths=list(c.get("depths", [])),
                    readings={s: list(v) for s, v in c.get("readings", {}).items()},
                    comment=c.get("comment"),
                    sensor_cast_grades=dict(c.get("sensor_cast_grades", {})),
                    depth_quality_ids={s: list(v) for s, v in c.get("depth_quality_ids", {}).items()},
                    cast_dirty=c.get("cast_dirty", False),
                )
            cy_entry.dumps[d["dump"]] = dump_entry
        cruise_years[year] = cy_entry
    return cruise_years


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
# The original design had THREE rules, all defined for a single grade per
# cast. Only one survives the 2026-10 redesign unchanged in spirit:
#
#   1. "Cast has no resolved quality code at all" - RETIRED. Every sensor
#      now ALWAYS resolves to something via the dump -> cast -> depth ->
#      Good cascade.
#
#   2. "Resolved code is Good but has a non-empty comment" - RETIRED.
#      The comment field is shared across all 9 sensors on a cast. A
#      cast where conductivity is Bad (needs a comment) and temperature
#      is Good would trip this rule on temperature's behalf even though
#      the comment is legitimately explaining conductivity.
#
#   3. "Resolved code is non-Good but has an empty comment" - KEPT, but
#      restated at the CAST level rather than per-sensor: if ANY
#      sensor's resolved grade is non-Good anywhere on the cast, and the
#      comment is empty, that's still a legitimate signal. One problem
#      per cast, not one per sensor.
#
# As of 2026.10.19, TWO MORE RULES were ADDED - see
# _hierarchy_problems_for_cast() below. These detect Dump -> Cast ->
# Depth hierarchy violations already present in STORED data (most likely
# cause: a manually edited JSON file, or a file predating these fixes).
# Like the existing missing_comment rule, these are informational only
# and never block Save.
@dataclass
class CastProblem:
    cruise_year: str
    dump: str
    cast: str
    kind: str    # "missing_comment" | "dump_vs_cast" | "cast_vs_depth"
    detail: str


def _cast_has_any_non_good_grade(
    dump_entry: DumpEntry, cast: str, graded_sensors: list[str], good_id: int,
    severity_by_id: dict[int, int]
) -> bool:
    """True if any sensor resolves non-Good anywhere on this cast - a
    cast-level grade for any sensor, or a depth-specific grade for any
    sensor at any depth."""
    for sensor in graded_sensors:
        grade_id, _tier = dump_entry.resolved_cast_grade(sensor, cast, good_id, severity_by_id)
        if grade_id != good_id:
            return True
    cast_entry = dump_entry.casts.get(cast)
    if cast_entry is not None:
        for sensor, depth_ids in cast_entry.depth_quality_ids.items():
            if any(v != good_id for v in depth_ids):
                return True
    return False


def _hierarchy_problems_for_cast(
    dump_entry: DumpEntry, cast: str, graded_sensors: list[str], good_id: int,
    severity_by_id: dict[int, int]
) -> list[tuple[str, str]]:
    """Returns (kind, detail) pairs for every Dump -> Cast -> Depth
    invariant violation found on this one cast, across all graded
    sensors - the DETECTIVE counterpart to resolved_cast_grade()'s/
    resolved_depth_grade()'s read-time clamps.

    dump_vs_cast: compares the RAW stored cast-level override against
    the RAW stored dump-level value.

    cast_vs_depth: compares each stored depth_quality_ids value against
    the EFFECTIVE (already-clamped) cast-level resolved value, not the
    raw one - avoids flooding redundant violations when the raw cast
    value is itself already illegal. Summarized as one entry per
    (cast, sensor) with an affected-depth count."""
    out: list[tuple[str, str]] = []
    cast_entry = dump_entry.casts.get(cast)
    if cast_entry is None:
        return out

    for sensor in graded_sensors:
        raw_cast_value = cast_entry.sensor_cast_grades.get(sensor)
        raw_dump_value = dump_entry.sensor_dump_grades.get(sensor, good_id)

        if raw_cast_value is not None and severity_by_id[raw_cast_value] < severity_by_id[raw_dump_value]:
            out.append((
                "dump_vs_cast",
                f"sensor {sensor}: cast is graded better than its dump "
                f"(cast={raw_cast_value}, dump={raw_dump_value})."
            ))

        effective_cast_value, _tier = dump_entry.resolved_cast_grade(
            sensor, cast, good_id, severity_by_id
        )
        depth_ids = cast_entry.depth_quality_ids.get(sensor, [])
        worse_count = sum(
            1 for v in depth_ids if severity_by_id[v] < severity_by_id[effective_cast_value]
        )
        if worse_count > 0:
            label = "1 depth is" if worse_count == 1 else f"{worse_count} depths are"
            out.append((
                "cast_vs_depth",
                f"sensor {sensor}: {label} graded better than the cast's "
                f"resolved grade (id={effective_cast_value})."
            ))

    return out


def validate_submission(
    cruise_years: dict[str, CruiseYearEntry],
    graded_sensors: list[str],
    good_id: int,
    severity_by_id: dict[int, int],
) -> list[CastProblem]:
    """
    Never blocks the PI's Save. Returns a flat list of problems for
    display (dialog + grid highlighting). The Data Manager's ingestion
    service runs this same function as a hard mandatory-error gate.

    Takes the plain cruise_years dict (OCMSubmission.cruise_years in the
    PI app, or build_cruise_years_from_payload() on the DM Tools side)
    so this module needs no knowledge of OCMSubmission.

    Produces "missing_comment" problems and "dump_vs_cast"/
    "cast_vs_depth" problems - see _hierarchy_problems_for_cast() for
    what these detect and why.
    """
    problems: list[CastProblem] = []

    for year, cy in sorted(cruise_years.items()):
        for dump, d in sorted(cy.dumps.items()):
            for cast in sorted(d.casts.keys()):
                comment = (d.casts[cast].comment or "").strip()
                if not comment and _cast_has_any_non_good_grade(d, cast, graded_sensors, good_id, severity_by_id):
                    problems.append(CastProblem(
                        year, dump, cast, "missing_comment",
                        f"Cast {cast} (dump {dump}, {year}) has at least one "
                        "sensor graded non-Good (cast-level or depth-level) "
                        "but no comment. Non-Good grades require an "
                        "explanatory comment."
                    ))

                for kind, detail in _hierarchy_problems_for_cast(d, cast, graded_sensors, good_id, severity_by_id):
                    problems.append(CastProblem(
                        year, dump, cast, kind,
                        f"Cast {cast} (dump {dump}, {year}): {detail}"
                    ))

    return problems
