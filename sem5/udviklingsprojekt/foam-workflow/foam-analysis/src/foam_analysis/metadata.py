from __future__ import annotations

import csv
import math
import os
import tempfile
from pathlib import Path

from .importer import canonical_uuid
from .models import Catalog, FoamError, Issue

FIELDS = ["run_uuid", "mts_run_name", "source_file", "test_datetime", "specimen_id", "role", "material",
          "temperature_setpoint_c", "temperature_measured_c", "heating_minutes", "failure_mode",
          "modulus_status", "strength_status", "modulus_reason", "strength_reason",
          "fit_strain_min_pct", "fit_strain_max_pct", "force_zero_method", "force_offset_n",
          "force_offset_standard_uncertainty_n", "plot_strain_shift_pct", "notes"]
NUMERIC = ("temperature_setpoint_c", "temperature_measured_c", "heating_minutes", "fit_strain_min_pct",
           "fit_strain_max_pct", "force_offset_n", "force_offset_standard_uncertainty_n", "plot_strain_shift_pct")


def read_rows(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    if not path.exists():
        return [], FIELDS.copy()
    with path.open(encoding="utf-8-sig", newline="") as f:
        sample = f.read(8192)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(f, dialect=dialect)
        fields = reader.fieldnames or []
        if len(fields) != len(set(fields)):
            raise FoamError(f"{path} contains duplicate column names; resolve them before scanning or analysis")
        if "run_uuid" not in fields:
            raise FoamError(f"{path} requires a run_uuid column")
        rows, seen = [], set()
        for line, row in enumerate(reader, 2):
            if None in row:
                raise FoamError(f"{path}:{line}: too many columns; check quoting/delimiter")
            if not any((v or "").strip() for v in row.values()):
                continue
            r = {k: (v or "").strip() for k, v in row.items()}
            uid = canonical_uuid(r.get("run_uuid", ""))
            if uid in seen:
                raise FoamError(f"Duplicate run_uuid in {path}:{line}: {uid}")
            seen.add(uid)
            r["run_uuid"] = uid
            rows.append(r)
    return rows, fields


def write_csv(path: Path, rows, fields: list[str]) -> None:
    """Atomic CSV write; preserve doubles at Python's round-trip precision."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".foam-", suffix=".csv", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                clean = {}
                for k in fields:
                    v = row.get(k)
                    if isinstance(v, float) and not math.isfinite(v):
                        v = None
                    clean[k] = "" if v is None else v
                writer.writerow(clean)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def sync_metadata(path: Path, catalog: Catalog, role: str = "unknown") -> tuple[int, int]:
    rows, fields = read_rows(path)
    by_id = {r["run_uuid"]: r for r in rows}
    added = 0
    for uid, run in sorted(catalog.runs.items(), key=lambda item: (item[1].date, item[0])):
        if uid in by_id:
            # Preserve every existing user value, including additional user columns.
            continue
        rows.append(dict.fromkeys(FIELDS, "") | {
            "run_uuid": uid, "mts_run_name": run.name,
            "source_file": Path(run.sources[0].archive).name if run.sources else "",
            "test_datetime": run.date, "role": role, "failure_mode": "unknown",
            "modulus_status": "pending", "strength_status": "pending"})
        added += 1
    write_csv(path, rows, FIELDS + [f for f in fields if f not in FIELDS])
    return added, len(rows)


def parse_metadata(row: dict, cfg: dict) -> tuple[dict, list[Issue]]:
    out = dict.fromkeys(FIELDS, "") | row
    issues = []
    choices = {"role": {"study", "training", "unknown"}, "modulus_status": {"pending", "include", "exclude"},
               "strength_status": {"pending", "include", "exclude"},
               "failure_mode": {"gauge", "shoulder", "bond", "grip_slip", "other", "unknown"}}
    for key, values in choices.items():
        value = (out.get(key) or ("unknown" if key in ("role", "failure_mode") else "pending")).lower()
        if value not in values:
            issues.append(Issue("invalid_metadata", f"{key}={value!r}; expected {sorted(values)}", "error"))
        out[key] = value
    out["material"] = out["material"].upper()
    out["force_zero_method"] = (out["force_zero_method"] or "").lower()
    if out["force_zero_method"] not in ("", "first_sample", "strain_origin", "manual", "none"):
        issues.append(Issue("invalid_metadata", "force_zero_method must be blank, first_sample, strain_origin, manual, or none", "error"))
    for key in NUMERIC:
        value = out[key]
        out[key] = None
        if value != "" and value is not None:
            try:
                n = float(str(value).replace(",", "."))
                if (not math.isfinite(n) or (key == "heating_minutes" and n <= 0)
                        or (key == "force_offset_standard_uncertainty_n" and n < 0)):
                    raise ValueError()
                out[key] = n
            except ValueError:
                prop = "plot" if key == "plot_strain_shift_pct" else "modulus" if key.startswith("fit_") else "run"
                issues.append(Issue("invalid_metadata", f"{key} must be finite; heating duration must be positive and force offset standard uncertainty nonnegative", "error", prop))
    if out["role"] == "unknown":
        issues.append(Issue("unknown_role", "Set role to study or training; unknown runs cannot enter study statistics"))
    if out["material"] not in ("PET", "SAN", "PVC"):
        issues.append(Issue("missing_material", "Set material to PET, SAN, or PVC", "error" if out["role"] == "study" else "warning"))
    elif out["temperature_setpoint_c"] is not None and out["temperature_setpoint_c"] not in cfg["plan"][out["material"]]:
        issues.append(Issue("unplanned_temperature", "Nominal temperature is not in this material's configured study plan", "error" if out["role"] == "study" else "warning"))
    if out["temperature_setpoint_c"] is None:
        issues.append(Issue("missing_temperature", "Nominal temperature is required for study grouping", "error" if out["role"] == "study" else "warning"))
    if out["role"] == "study" and not out["specimen_id"]:
        issues.append(Issue("missing_specimen_id", "A specimen_id is required for study statistics", "error"))
    if out["temperature_measured_c"] is None:
        issues.append(Issue("missing_chamber_temperature", "No measured chamber temperature; temperature models will use nominal values consistently if needed"))
    if out["heating_minutes"] is None:
        issues.append(Issue("missing_heating_duration", "Heating duration is unknown; it has not been invented"))
    for prop in ("modulus", "strength"):
        if out[prop + "_status"] == "exclude" and not out[prop + "_reason"]:
            issues.append(Issue("missing_exclusion_reason", f"An exclusion reason is required for {prop}", "critical", prop))
    return out, issues
