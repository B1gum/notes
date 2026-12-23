"""Read the observed TestSuite ZIP/XML/HDF5 layout without vendor software."""
from __future__ import annotations

import hashlib
import io
import json
import math
import uuid
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import h5py
import numpy as np

from .models import Catalog, FoamError, Issue, Run, Session, Source, Variant

SIGNALS = {"time": "_Time", "displacement": "_Extension", "force": "_Load"}
FACTORS = {
    "time": {"s": 1., "sec": 1., "second": 1., "seconds": 1., "ms": .001, "min": 60.},
    "displacement": {"m": 1000., "mm": 1., "cm": 10., "um": .001, "µm": .001,
                     "μm": .001, "in": 25.4, "inch": 25.4, "inches": 25.4},
    "force": {"N": 1., "kN": 1000., "mN": .001, "lbf": 4.4482216152605, "kgf": 9.80665},
}


def text(v) -> str:
    return v.decode("utf-8") if isinstance(v, bytes) else str(v)


def canonical_uuid(value: str) -> str:
    try:
        return str(uuid.UUID(value.strip().strip("{}")))
    except (ValueError, AttributeError) as exc:
        raise FoamError(f"Invalid or missing run UUID: {value!r}") from exc


def xml(data: bytes) -> ET.Element:
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise FoamError("XML entity/DTD declarations are not supported")
    root = ET.fromstring(data)
    for e in root.iter():
        e.tag = e.tag.rsplit("}", 1)[-1]
    return root


def scalar_value(node: ET.Element | None) -> float | None:
    if node is not None:
        for t in node.itertext():
            try:
                v = float(t.strip())
                if math.isfinite(v):
                    return v
            except ValueError:
                pass
    return None


def settings_from_xml(data: bytes) -> dict:
    root = xml(data)
    names = {"Width": "mts_width_mm", "Thickness": "mts_thickness_mm", "GageLength": "mts_gauge_mm",
             "InitialSpeed": "mts_initial_speed_mm_min", "SecondarySpeed": "mts_secondary_speed_mm_min",
             "GageAdjPreLoad": "mts_gauge_adjustment_preload_n", "SlackPreLoad": "mts_slack_preload_n",
             "GageAdjustment": "mts_gauge_adjustment", "DataAcqRate": "mts_sample_rate_hz"}
    out = {}
    for v in root.iter("Variable"):
        name = v.findtext("Name")
        if name in names:
            value = scalar_value(v.find("Value"))
            if value is not None:
                factor = 1000. if name in ("Width", "Thickness", "GageLength") else (
                    60000. if name in ("InitialSpeed", "SecondarySpeed") else 1.)
                out[names[name]] = value * factor
    return out


def discover(paths: list[Path]) -> list[Path]:
    files = set()
    for p in paths:
        if p.is_file() and p.suffix.lower() == ".tsproj":
            files.add(p.resolve())
        elif p.is_dir():
            files.update(f.resolve() for f in p.rglob("*") if f.is_file() and f.suffix.lower() == ".tsproj")
        else:
            raise FoamError(f"Input is not a .tsproj file or directory: {p}")
    if not files:
        raise FoamError("No .tsproj files found in the configured inputs")
    return sorted(files, key=lambda p: str(p).casefold())


def read_sessions(data: bytes, file_name: str) -> tuple[list[Session], list[Issue]]:
    sessions, issues = [], []
    with h5py.File(io.BytesIO(data), "r") as h:
        groups = []
        h.visititems(lambda name, obj: groups.append(obj) if isinstance(obj, h5py.Group)
                     and "Signals" in obj and "Scans" in obj else None)
        for g in sorted(groups, key=lambda v: (int(v.attrs.get("SessionIndex", 0)), v.name)):
            key = file_name + ":" + g.name
            try:
                table = g["Signals"][()]
                required = {"Identifier", "Name", "Dimension", "Unit"}
                if not required.issubset(table.dtype.names or ()):
                    raise FoamError("Signals table lacks Identifier/Name/Dimension/Unit fields")
                sig = [{k: text(r[k]) for k in required} for r in table]
                raw = np.asarray(g["Scans"][()], dtype=np.float64)
                if raw.ndim != 2 or raw.shape[1] != len(sig) or not len(raw):
                    raise FoamError(f"Scans shape {raw.shape} does not match a nonempty Signals table")
                ids = [s["Identifier"] for s in sig]
                if len(ids) != len(set(ids)):
                    raise FoamError("Duplicate identifiers in Signals table")
                columns, converted = {}, {}
                for quantity, identifier in SIGNALS.items():
                    if identifier not in ids:
                        raise FoamError(f"Missing required signal {identifier}")
                    col = ids.index(identifier)
                    unit = sig[col]["Unit"].strip()
                    if unit not in FACTORS[quantity]:
                        raise FoamError(f"Unsupported {quantity} unit {unit!r} for {identifier}")
                    expected = {"time": "time", "force": "force", "displacement": "length"}[quantity]
                    if sig[col]["Dimension"].strip().lower() != expected:
                        raise FoamError(f"Signal {identifier} has incompatible dimension {sig[col]['Dimension']!r}")
                    columns[quantity] = col
                    converted[quantity] = raw[:, col] * FACTORS[quantity][unit]
                if int(g.attrs.get("AcquiredDataFormatVersion", 1)) != 1:
                    issues.append(Issue("unverified_acquisition_version", "Acquisition version is not the observed version 1", "critical", session=key))
                sessions.append(Session(key, converted["time"], converted["displacement"], converted["force"], raw, sig, columns))
            except (FoamError, ValueError, TypeError, KeyError) as exc:
                issues.append(Issue("unsupported_acquisition", f"{key}: {exc}", "error", session=key))
        if not groups:
            issues.append(Issue("unsupported_acquisition", f"{file_name}: no Signals/Scans session found", "error"))
    return sessions, issues


def reference_scalars(data: bytes) -> dict[str, float]:
    out = {}
    with h5py.File(io.BytesIO(data), "r") as h:
        if "Values" in h and h["Values"].size:
            v = h["Values"][0]
            for name in ("Modulus", "PeakLoad", "PeakStress", "AdjGage", "Area", "SlackVal"):
                if name in (v.dtype.names or ()):
                    value = v[name]
                    if np.isscalar(value) and np.isfinite(value):
                        out["mts_" + name] = float(value)
    return out


def curve_digest(sessions: list[Session], fallback: list[bytes]) -> str:
    digest = hashlib.sha256()
    for s in sessions:
        digest.update(json.dumps(s.signals, sort_keys=True).encode())
        digest.update(str(s.raw.shape).encode())
        digest.update(np.asarray(s.raw, dtype="<f8").tobytes())
    # Invalid acquisitions must not be treated as identical simply because neither decoded.
    if not sessions:
        for data in fallback:
            digest.update(data)
    return digest.hexdigest()


def read_projects(paths: list[Path], overrides: dict[str, str] | None = None) -> Catalog:
    catalog = Catalog()
    for path in discover(paths):
        try:
            with path.open("rb") as stream:
                archive_hash = hashlib.file_digest(stream, "sha256").hexdigest()
            catalog.archives[str(path)] = archive_hash
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                traits = sorted(n for n in names if "/TestRuns/" in n and n.endswith("/TestRun.Traits"))
                if not traits:
                    catalog.issues.append((str(path), Issue("no_test_runs", "Archive has no recognised TestRuns/.../TestRun.Traits", "error")))
                for p in traits:
                    try:
                        root = xml(z.read(p))
                        uid = canonical_uuid(root.findtext("UniqueId", ""))
                        prefix = p.rsplit("/", 1)[0]
                        schema = root.get("version", "unknown")
                        issues = []
                        if schema != "4.10":
                            issues.append(Issue("unverified_schema", f"Run schema {schema}; initially validated against 4.10", "critical"))
                        sessions, payloads = [], []
                        for n in sorted(n for n in names if n.startswith(prefix + "/Data/") and n.lower().endswith(".h5")):
                            if z.getinfo(n).file_size > 512 * 1024 * 1024:
                                raise FoamError(f"Acquisition exceeds the 512 MiB per-file reading limit: {n}")
                            payload = z.read(n)
                            payloads.append(payload)
                            try:
                                ss, ii = read_sessions(payload, n[len(prefix)+1:])
                                sessions.extend(ss)
                                issues.extend(ii)
                            except (OSError, ValueError, KeyError) as exc:
                                issues.append(Issue("unreadable_hdf5", f"{n}: {exc}", "error"))
                        if not sessions:
                            issues.append(Issue("missing_acquisition", "No readable acquisition session", "error"))
                        elif len(sessions) > 1:
                            issues.append(Issue("multiple_sessions", "Multiple acquisition sessions are exported separately; automatic specimen results are blocked", "error"))
                        settings, reference = {}, {}
                        detail = prefix + "/TestRun.1.Traits"
                        if detail in names:
                            try:
                                settings = settings_from_xml(z.read(detail))
                            except (ET.ParseError, FoamError, ValueError) as exc:
                                issues.append(Issue("settings_unreadable", str(exc)))
                        refs = [n for n in names if n.startswith(prefix + "/AnalysisRuns/") and n.endswith("/persistent.h5")]
                        if len(refs) == 1:
                            try:
                                reference = reference_scalars(z.read(refs[0]))
                            except (OSError, ValueError, KeyError):
                                issues.append(Issue("reference_results_unreadable", "Optional MTS reference results could not be read"))
                        digest = curve_digest(sessions, payloads)
                        source = Source(str(path), archive_hash, prefix, schema, digest, settings, reference)
                        if uid not in catalog.runs:
                            catalog.runs[uid] = Run(uid, root.findtext("Name", ""), root.findtext("Date", ""), [])
                        run = catalog.runs[uid]
                        variant = next((v for v in run.variants if v.digest == digest), None)
                        if variant:
                            variant.sources.append(source)
                            # Do not let a malformed alias silently disappear behind a good one.
                            existing = {(i.code, i.message) for i in variant.issues}
                            variant.issues.extend(i for i in issues if (i.code, i.message) not in existing)
                        else:
                            run.variants.append(Variant(digest, sessions, issues, [source]))
                    except (ET.ParseError, FoamError, OSError, ValueError, KeyError) as exc:
                        catalog.issues.append((f"{path}:{p}", Issue("run_import_failed", str(exc), "error")))
        except (OSError, zipfile.BadZipFile) as exc:
            catalog.issues.append((str(path), Issue("archive_import_failed", str(exc), "error")))
    for run in catalog.runs.values():
        if len(run.variants) > 1:
            run.selected = None
            choice = (overrides or {}).get(run.uuid, (overrides or {}).get("{" + run.uuid + "}"))
            matches = [i for i, v in enumerate(run.variants) if any(s.archive_sha256 == choice for s in v.sources)] if choice else []
            if len(matches) == 1:
                run.selected = matches[0]
                run.selection_message = f"Conflict resolved explicitly with archive SHA256 {choice}"
            else:
                run.selection_message = "Conflicting acquired data under one UUID; set source_overrides in project.toml to the chosen full archive SHA256"
    return catalog
