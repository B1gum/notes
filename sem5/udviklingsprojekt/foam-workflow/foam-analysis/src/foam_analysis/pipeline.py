from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import platform
import shutil
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import __version__
from .config import input_paths, load_config, validate
from .force_zero import normalized_curve
from .importer import read_projects
from .mechanics import analyze_run, finalize_eligibility
from .metadata import FIELDS, read_rows, sync_metadata, write_csv
from .models import FoamError, Issue
from .offset_yield import find_offset_yield
from .local_curve_repairs import apply_local_curve_repair, AUDIT_FIELDS
from .post_yield import GROUP_FIELDS, MEAN_FIELDS, SPECIMEN_FIELDS, mean_rows, post_yield_means
from .statistics import comparisons, summaries, temperature_models
from .strain_alignment import strain_alignment
from .uncertainty import BUDGET_FIELDS, add_temperature_sensitivity, budget

INVENTORY_FIELDS = ["run_uuid", "mts_run_name", "test_datetime", "archive", "archive_sha256", "internal_path",
                    "schema_version", "curve_sha256", "selected_variant", "source_occurrences", "variant_count",
                    "session_count", "scan_count", "signals_json", "mts_settings_json", "mts_reference_results_si_json"]
FLAG_FIELDS = ["run_uuid", "specimen_id", "role", "property", "severity", "code", "message", "session", "sample_index", "source"]
CURVE_FIELDS = ["run_uuid", "specimen_id", "role", "material", "temperature_setpoint_c", "variant_sha256", "variant_selected",
                "session", "sample_index", "time_s", "displacement_mm", "recorded_force_n", "force_n", "force_zero_method",
                "force_offset_n", "first_sample_force_n", "recorded_stress_mpa", "stress_mpa", "apparent_strain_fraction", "plot_strain_fraction",
                "applied_plot_strain_shift_pct", "plot_strain_alignment_method",
                "fit_member", "point_flags", "original_time", "original_time_unit", "original_displacement",
                "original_displacement_unit", "original_force", "original_force_unit"]
NORMALIZED_CURVE_FIELDS = ["run_uuid", "specimen_id", "role", "material", "temperature_setpoint_c", "session",
                           "point_kind", "sample_index", "time_since_origin_s", "strain_fraction", "stress_mpa"]
RESULT_FIELDS = FIELDS + ["study_included_modulus", "study_included_strength", "width_mm", "thickness_mm", "reference_length_mm",
    "area_mm2", "session_count", "scan_count", "recorded_first_force_n", "recorded_peak_force_n", "peak_scan_index", "peak_force_n", "strength_mpa", "apparent_strain_at_peak_fraction",
    "modulus_mpa", "stiffness_n_per_mm", "fit_origin", "selected_fit_min_pct", "selected_fit_max_pct", "fit_start_scan",
    "fit_end_scan", "fit_sample_count", "fit_force_min_n", "fit_force_max_n", "fit_intercept_mpa", "fit_r_squared",
    "fit_residual_rmse_mpa", "fit_slope_se_diagnostic_mpa", "fit_interval_sensitivity_low_mpa", "fit_interval_sensitivity_high_mpa",
    "applied_plot_strain_shift_pct", "plot_strain_alignment_method", "plot_strain_at_peak_fraction", "plot_fit_min_pct", "plot_fit_max_pct",
    "stress_reference", "force_reference_displacement_mm", "force_reference_time_s", "force_reference_left_scan", "force_reference_right_scan",
    "force_reference_interpolation_fraction", "first_sample_force_offset_n", "first_sample_peak_force_n", "first_sample_strength_mpa",
    "observed_prepeak_speed_mm_min", "modulus_partial_standard_uncertainty_mpa", "strength_partial_standard_uncertainty_mpa",
    "displacement_sensitivity_low_mpa", "displacement_sensitivity_high_mpa", "uncertainty_status", "quality_codes"]
YIELD_FIELDS = ["yield_offset_pct", "yield_status", "yield_stress_mpa", "yield_strain_pct", "yield_recorded_strain_pct",
                "yield_left_scan", "yield_right_scan", "yield_interpolation_fraction"]


def inventory_rows(catalog):
    for uid, run in sorted(catalog.runs.items()):
        for vi, v in enumerate(run.variants):
            for s in v.sources:
                yield dict(run_uuid=uid, mts_run_name=run.name, test_datetime=run.date, archive=s.archive,
                           archive_sha256=s.archive_sha256, internal_path=s.internal_path, schema_version=s.schema_version,
                           curve_sha256=v.digest, selected_variant=run.selected == vi, source_occurrences=len(run.sources),
                           variant_count=len(run.variants), session_count=len(v.sessions), scan_count=sum(len(ss.time_s) for ss in v.sessions),
                           signals_json=json.dumps([ss.signals for ss in v.sessions], sort_keys=True),
                           mts_settings_json=json.dumps(s.settings, sort_keys=True), mts_reference_results_si_json=json.dumps(s.reference, sort_keys=True))


def scan(project: Path, initial_role="unknown") -> dict:
    cfg = load_config(project)
    catalog = read_projects(input_paths(cfg, project), cfg.get("source_overrides"))
    if not catalog.runs:
        detail = "; ".join(i.message for _, i in catalog.issues)
        raise FoamError("No runs could be inventoried. " + detail)
    added, total = sync_metadata(project/"metadata.csv", catalog, initial_role)
    write_csv(project/"source_inventory.csv", inventory_rows(catalog), INVENTORY_FIELDS)
    flags = [dict(source=source, code=i.code, message=i.message, severity=i.severity) for source, i in catalog.issues]
    for run in catalog.runs.values():
        if run.selected is None:
            flags.append(dict(run_uuid=run.uuid, severity="error", code="conflicting_run", message=run.selection_message))
        for v in run.variants:
            flags.extend(dict(run_uuid=run.uuid, severity=i.severity, code=i.code, message=i.message, session=i.session) for i in v.issues)
    write_csv(project/"scan_flags.csv", flags, FLAG_FIELDS)
    return dict(added=added, metadata_rows=total, unique_runs=len(catalog.runs), source_occurrences=sum(len(r.sources) for r in catalog.runs.values()),
                import_errors=sum(f.get("severity") == "error" for f in flags))


def numeric(value):
    """Retain explicit non-finite original/curve values; result tables use blanks."""
    v = float(value)
    return v if math.isfinite(v) else "NaN" if math.isnan(v) else "Infinity" if v > 0 else "-Infinity"


def curve_rows(analyses, cfg, point_flags):
    area = cfg["geometry"]["width_mm"]*cfg["geometry"]["thickness_mm"]
    length = cfg["geometry"]["reference_length_mm"]
    u = cfg["uncertainty"]
    for a in analyses:
        alignment = strain_alignment(a, cfg)
        for vi, v in enumerate(a.run.variants):
            for s in v.sessions:
                mask = np.zeros(len(s.time_s), dtype=bool)
                corrected = a.corrected_force_n if a.run.selected == vi and s is a.session else None
                range_force = a.range_check_force_n if corrected is not None else None
                display = alignment if (s is a.session or alignment.method in ("manual", "none")) else None
                if a.fit and a.run.selected == vi and len(v.sessions) == 1:
                    mask[a.fit.indices] = True
                times = np.diff(s.time_s); pd = times[np.isfinite(times) & (times > 0)]
                median = np.median(pd) if len(pd) else None
                for j in range(len(s.time_s)):
                    flags = []
                    if not np.isfinite([s.time_s[j], s.displacement_mm[j], s.force_n[j]]).all():
                        flags.append("nonfinite_measurement")
                    if range_force is not None and np.isfinite(range_force[j]) and not u["force_min_n"] <= range_force[j] <= u["force_max_n"]:
                        flags.append("force_outside_accuracy_range")
                    if j and np.isfinite(s.time_s[j] - s.time_s[j-1]):
                        if s.time_s[j] <= s.time_s[j-1]:
                            flags.append("nonincreasing_time")
                        elif median is not None and s.time_s[j]-s.time_s[j-1] > cfg["quality"]["time_gap_factor"]*median:
                            flags.append("time_gap")
                    if j and s.displacement_mm[j] < s.displacement_mm[j-1] - 1e-9:
                        flags.append("motion_reversal")
                    for code in flags:
                        point_flags.append(dict(run_uuid=a.run.uuid, specimen_id=a.metadata["specimen_id"], role=a.metadata["role"],
                                                property="point", severity="info", code=code, message="Original point retained; no interpolation or replacement",
                                                session=s.key, sample_index=j, source=v.digest))
                    row = dict(run_uuid=a.run.uuid, specimen_id=a.metadata["specimen_id"], role=a.metadata["role"],
                               material=a.metadata["material"], temperature_setpoint_c=a.metadata["temperature_setpoint_c"],
                               variant_sha256=v.digest, variant_selected=a.run.selected == vi, session=s.key, sample_index=j,
                               time_s=numeric(s.time_s[j]), displacement_mm=numeric(s.displacement_mm[j]), recorded_force_n=numeric(s.force_n[j]),
                               force_n=numeric(corrected[j]) if corrected is not None else None,
                               force_zero_method=a.force_zero_method if corrected is not None else "",
                               force_offset_n=a.force_offset_n if corrected is not None else None,
                               first_sample_force_n=numeric(s.force_n[j]-a.force_reference.first_sample_force_n)
                                   if a.force_reference is not None and s is a.session else None,
                               recorded_stress_mpa=numeric(s.force_n[j]/area),
                               stress_mpa=numeric(corrected[j]/area) if corrected is not None else None,
                               apparent_strain_fraction=numeric(s.displacement_mm[j]/length),
                               plot_strain_fraction=numeric(s.displacement_mm[j]/length + display.shift_fraction)
                                   if display is not None and display.shift_pct is not None else None,
                               applied_plot_strain_shift_pct=display.shift_pct if display else None,
                               plot_strain_alignment_method=display.method if display else "unavailable",
                               fit_member=bool(mask[j]), point_flags=";".join(flags))
                    for quantity in ("time", "displacement", "force"):
                        col = s.columns[quantity]
                        row["original_"+quantity] = numeric(s.raw[j, col])
                        row["original_"+quantity+"_unit"] = s.signals[col]["Unit"]
                    yield row


def normalized_curve_rows(analyses, cfg):
    geometry = cfg["geometry"]
    length = geometry["reference_length_mm"]
    area = geometry["width_mm"] * geometry["thickness_mm"]
    for a in analyses:
        reference = a.force_reference
        if reference is None or a.corrected_force_n is None:
            continue
        session = a.session
        strain, stress, first = normalized_curve(a, length, area)
        identity = {key: a.metadata[key] for key in ("specimen_id", "role", "material", "temperature_setpoint_c")}
        identity.update(run_uuid=a.run.uuid, session=session.key)
        origin_is_acquired = reference.left_scan == reference.right_scan
        yield identity | dict(point_kind="origin_sample" if origin_is_acquired else "interpolated_origin",
                              sample_index=reference.left_scan if origin_is_acquired else None,
                              time_since_origin_s=0., strain_fraction=0., stress_mpa=0.)
        for j, (x, y) in enumerate(zip(strain[1:], stress[1:]), first):
            yield identity | dict(point_kind="acquired", sample_index=j,
                                  time_since_origin_s=numeric(session.time_s[j] - reference.time_s),
                                  strain_fraction=numeric(x), stress_mpa=numeric(y))


def result_row(a, cfg):
    g = cfg["geometry"]
    v = a.run.variant
    alignment = strain_alignment(a, cfg)
    row = a.metadata | dict(study_included_modulus=a.eligible_modulus, study_included_strength=a.eligible_strength,
                           force_zero_method=a.force_zero_method, force_offset_n=a.force_offset_n,
                           recorded_first_force_n=float(a.session.force_n[0]) if a.session is not None else None,
                           recorded_peak_force_n=float(np.max(a.session.force_n[np.isfinite(a.session.force_n)]))
                               if a.session is not None and np.isfinite(a.session.force_n).any() else None,
                           width_mm=g["width_mm"], thickness_mm=g["thickness_mm"], reference_length_mm=g["reference_length_mm"],
                           area_mm2=g["width_mm"]*g["thickness_mm"], session_count=len(v.sessions) if v else None,
                           scan_count=sum(len(s.time_s) for s in v.sessions) if v else None, peak_scan_index=a.peak_index,
                           peak_force_n=a.peak_force_n, strength_mpa=a.strength_mpa, apparent_strain_at_peak_fraction=a.strain_at_peak,
                           applied_plot_strain_shift_pct=alignment.shift_pct, plot_strain_alignment_method=alignment.method,
                           plot_strain_at_peak_fraction=a.strain_at_peak+alignment.shift_fraction
                               if alignment.shift_pct is not None and a.strain_at_peak is not None else None,
                           modulus_mpa=a.fit.modulus_mpa if a.fit else None, observed_prepeak_speed_mm_min=a.observed_speed_mm_min,
                           modulus_partial_standard_uncertainty_mpa=a.uncertainty.get("modulus_mpa_partial_standard_uncertainty_mpa"),
                           strength_partial_standard_uncertainty_mpa=a.uncertainty.get("strength_mpa_partial_standard_uncertainty_mpa"),
                           displacement_sensitivity_low_mpa=a.uncertainty.get("displacement_low_mpa"),
                           displacement_sensitivity_high_mpa=a.uncertainty.get("displacement_high_mpa"), uncertainty_status="partial",
                           quality_codes=";".join(dict.fromkeys(i.code for i in a.issues)))
    row['stress_reference'] = 'increment_above_strain_origin' if a.force_reference else 'configured_force_reference'
    if a.force_reference is not None:
        ref = a.force_reference
        raw_peak = row['recorded_peak_force_n']
        comparative_peak = raw_peak-ref.first_sample_force_n if raw_peak is not None else None
        row.update(force_reference_displacement_mm=ref.displacement_mm, force_reference_time_s=ref.time_s,
                   force_reference_left_scan=ref.left_scan, force_reference_right_scan=ref.right_scan,
                   force_reference_interpolation_fraction=ref.fraction, first_sample_force_offset_n=ref.first_sample_force_n,
                   first_sample_peak_force_n=comparative_peak,
                   first_sample_strength_mpa=comparative_peak/row['area_mm2'] if comparative_peak is not None else None)
    if a.fit:
        f = a.fit
        row.update(stiffness_n_per_mm=f.stiffness_n_per_mm, fit_origin=f.origin,
                   selected_fit_min_pct=f.strain_min*100, selected_fit_max_pct=f.strain_max*100,
                   fit_start_scan=int(f.indices[0]), fit_end_scan=int(f.indices[-1]), fit_sample_count=len(f.indices),
                   fit_force_min_n=float(np.min(a.corrected_force_n[f.indices])), fit_force_max_n=float(np.max(a.corrected_force_n[f.indices])),
                   fit_intercept_mpa=f.intercept_mpa, fit_r_squared=f.r_squared, fit_residual_rmse_mpa=f.residual_rmse_mpa,
                   fit_slope_se_diagnostic_mpa=f.slope_se_diagnostic_mpa, fit_interval_sensitivity_low_mpa=f.interval_low_mpa,
                   fit_interval_sensitivity_high_mpa=f.interval_high_mpa,
                   plot_fit_min_pct=f.strain_min*100+alignment.shift_pct if alignment.shift_pct is not None else None,
                   plot_fit_max_pct=f.strain_max*100+alignment.shift_pct if alignment.shift_pct is not None else None)
    if a.yield_status:
        row.update(yield_offset_pct=cfg["yield"]["offset_pct"], yield_status=a.yield_status)
        point = a.yield_point
        if point is not None:
            row.update(yield_stress_mpa=point.stress_mpa,
                       yield_strain_pct=(point.strain_fraction + alignment.shift_fraction) * 100,
                       yield_recorded_strain_pct=point.strain_fraction * 100,
                       yield_left_scan=point.left_scan, yield_right_scan=point.right_scan,
                       yield_interpolation_fraction=point.interpolation_fraction)
    return row


def table(path, rows):
    if not rows:
        raise FoamError(f"Internal error: no table schema for {path.name}")
    write_csv(path, rows, list(dict.fromkeys(k for row in rows for k in row)))


def analyze(project: Path, plots=True, force_zero_method: str | None = None, *,
            excluded_tests: str | None = None, yield_offset_pct: float | None = None) -> dict:
    cfg = load_config(project)
    if force_zero_method is not None:
        cfg["force_zero"]["method"] = force_zero_method
    if excluded_tests is not None:
        cfg["plot"]["excluded_tests"] = excluded_tests
    if yield_offset_pct is not None:
        cfg["yield"]["offset_pct"] = yield_offset_pct
    if force_zero_method is not None or excluded_tests is not None or yield_offset_pct is not None:
        validate(cfg)
    offset = cfg["yield"].get("offset_pct")
    if offset is not None:
        if force_zero_method not in (None, "strain_origin"):
            raise FoamError("Offset yield requires --force-zero strain_origin so the curve shares one stress–strain origin")
        cfg["force_zero"]["method"] = "strain_origin"
    normalize = cfg["force_zero"]["method"] == "strain_origin"
    metadata_path = project/"metadata.csv"
    if not metadata_path.exists():
        raise FoamError("No metadata.csv. Run 'foam scan --project PROJECT' first.")
    rows, _ = read_rows(metadata_path)
    meta = {r["run_uuid"]: r for r in rows}
    catalog = read_projects(input_paths(cfg, project), cfg.get("source_overrides"))
    if not catalog.runs:
        raise FoamError("No recognised runs to analyze; run foam scan and inspect scan_flags.csv")
    aa = []
    repair_audit = []
    for uid, run in sorted(catalog.runs.items(), key=lambda r: (r[1].date, r[0])):
        row = meta.get(uid, {"run_uuid": uid, "mts_run_name": run.name})
        a = analyze_run(run, row, cfg, normalize=normalize)
        repair_audit.extend(apply_local_curve_repair(a, cfg))
        if uid not in meta:
            a.issues.append(Issue("missing_metadata_row", "Run has no metadata row; use foam scan to add it"))
        aa.append(a)
    budgets = [r for a in aa for r in budget(a, cfg)]
    finalize_eligibility(aa)
    normalized_runs = sum(a.force_reference is not None and a.corrected_force_n is not None for a in aa)
    post_yield = {}
    post_yield_traces = {} if plots else None
    if offset is not None:
        for a in aa:
            a.yield_point, a.yield_status = find_offset_yield(a, cfg, offset)
        post_yield_groups, post_yield_specimens, post_yield = post_yield_means(aa, cfg, traces=post_yield_traces)
    summary = summaries(aa, cfg)
    contrasts = comparisons(aa, cfg)
    models, details = temperature_models(aa, cfg)
    add_temperature_sensitivity(budgets, aa, models)
    base = (project/cfg["paths"]["output_dir"]).resolve()
    if base == project.resolve() or base.is_file():
        raise FoamError("output_dir must be a separate output directory, not the project root or an existing file")
    digest = hashlib.sha256()
    # SAN_110_2 local offset patch v1
    digest.update(Path(__file__).with_name("local_curve_repairs.py").read_bytes())
    digest.update((project/"project.toml").read_bytes()); digest.update(metadata_path.read_bytes()); digest.update(__version__.encode())
    figure_settings = {"generated": plots, "excluded_tests": cfg["plot"]["excluded_tests"]}
    digest.update(json.dumps({"figures": figure_settings, "force_zero": cfg["force_zero"]["method"], "yield_offset_pct": offset},
                             sort_keys=True).encode())
    environment = {"python": platform.python_version(), "platform": platform.platform()}
    for package in ("numpy", "scipy", "h5py", "matplotlib"):
        try:
            environment[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            environment[package] = "not installed"
    digest.update(json.dumps(environment, sort_keys=True).encode())
    for path, sha in sorted(catalog.archives.items()):
        digest.update(path.encode()); digest.update(sha.encode())
    now = datetime.now(timezone.utc)
    tag = now.strftime("%Y%m%d-%H%M%S")+"_"+digest.hexdigest()[:10]
    dest = base/tag
    counter = 2
    while dest.exists():
        dest = base/(tag+f"_{counter}"); counter += 1
    dest.mkdir(parents=True)
    status_file = dest/"RUN_STATUS.txt"
    status_file.write_text("INCOMPLETE\nAnalysis has not completed. Do not use this folder as a finished result set.\n", encoding="utf-8")
    shutil.copyfile(project/"project.toml", dest/"project_snapshot.toml")
    shutil.copyfile(metadata_path, dest/"metadata_snapshot.csv")
    point_flags = []
    write_csv(dest/"curves.csv", curve_rows(aa, cfg, point_flags), CURVE_FIELDS)
    write_csv(dest/"curve_repair_audit.csv", repair_audit, AUDIT_FIELDS)
    if normalize or normalized_runs:
        write_csv(dest/"normalized_curves.csv", normalized_curve_rows(aa, cfg), NORMALIZED_CURVE_FIELDS)
    result_fields = RESULT_FIELDS + YIELD_FIELDS if offset is not None else RESULT_FIELDS
    specimen_results = [result_row(a, cfg) for a in aa]
    write_csv(dest/"specimen_results.csv", specimen_results, result_fields)
    if offset is not None:
        write_csv(dest/"post_yield_mean_curves.csv", mean_rows(post_yield), MEAN_FIELDS)
        write_csv(dest/"post_yield_group_summary.csv", post_yield_groups, GROUP_FIELDS)
        write_csv(dest/"post_yield_specimens.csv", post_yield_specimens, SPECIMEN_FIELDS)
    write_csv(dest/"source_inventory.csv", inventory_rows(catalog), INVENTORY_FIELDS)
    table(dest/"group_summary.csv", summary); table(dest/"comparisons.csv", contrasts); table(dest/"temperature_models.csv", models)
    write_csv(dest/"uncertainty_budget.csv", budgets, BUDGET_FIELDS)
    flags = [dict(run_uuid=a.run.uuid, specimen_id=a.metadata["specimen_id"], role=a.metadata["role"], property=i.property,
                  severity=i.severity, code=i.code, message=i.message, session=i.session, sample_index=i.sample_index)
             for a in aa for i in a.issues]
    flags.extend(dict(source=source, severity=i.severity, code=i.code, message=i.message, property=i.property) for source, i in catalog.issues)
    flags.extend(dict(run_uuid=uid, code="metadata_without_source", severity="warning", message="Metadata retained, but no matching run was imported")
                 for uid in meta if uid not in catalog.runs)
    write_csv(dest/"quality_flags.csv", flags + point_flags, FLAG_FIELDS)
    manifest = [dict(key="software_version", value=__version__), dict(key="created_utc", value=now.isoformat()),
                dict(key="analysis_fingerprint", value=digest.hexdigest()), dict(key="unique_runs", value=len(aa)),
                dict(key="source_occurrences", value=sum(len(r.sources) for r in catalog.runs.values())),
                dict(key="measurement_basis", value=f"recorded crosshead displacement / configured {cfg['geometry']['reference_length_mm']:g} mm reference; apparent modulus; force reference applied before fitting and strength"),
                dict(key="preload", value="0.5 N reported; neither the shared origin nor a chosen force offset recovers unrecorded preload history"),
                dict(key="force_columns", value="recorded_force_n is unshifted in N; force_n is corrected; original_force retains acquisition units"),
                dict(key="strain_plot_columns", value="plot_strain_fraction = apparent_strain_fraction + applied_plot_strain_shift_pct / 100; manual metadata shifts replace the selected-fit-intercept default; recorded strain and fit bounds remain unchanged"),
                dict(key="invocation.force_zero_method", value=force_zero_method or ''),
                dict(key="figures_generated", value=plots),
                dict(key="shared_origin", value="strain_origin subtracts the interpolated recorded load and displacement at the chosen start. Preliminary fit membership is frozen. Peaks are stress increments. first_sample_* columns provide the first-reading comparison. normalized_curves.csv starts each usable referenced run at an explicit (0, 0)."),
                dict(key="normalized_runs", value=normalized_runs),
                dict(key="uncertainty", value="partial metrology budget; separate sampling intervals and sensitivity envelopes"),
                dict(key="pairwise_family_size", value=len(contrasts)), dict(key="training_excluded", value=True)]
    if offset is not None:
        manifest.append(dict(key="yield_method", value="Parallel to the selected free-intercept modulus fit. First bracketed downward crossing after the fit and through the maximum-load plateau; apparent stress increment and within-scan interpolation."))
        manifest.append(dict(key="post_yield_method", value="Mean proof stress over approved modulus fits with a found proof point, by material and nominal temperature. Retain each strength-approved trace from its first threshold crossing to its pre-unloading endpoint at its original apparent strain coordinates. Interpolate and average stress with equal specimen weights from the latest crossing to the earliest retained endpoint. No mean is exported if the retained traces have no span in common."))
        manifest.append(dict(key="post_yield_interval", value="Pointwise Student-t confidence intervals for mean stress at each shared apparent strain. Bounds use the retained specimens and require at least two usable traces. Uncertainty in the support endpoints is outside this calculation."))
        manifest.append(dict(key="post_yield_proof_stress_interval", value="The group summary reports the sample SD and Student-t confidence interval for the mean of the individual proof stresses used to set the threshold."))
        manifest.append(dict(key="post_yield_fracture_cutoff", value="After peak stress, flag a drop of at least 8% of peak within 1 s (or one acquired interval) that stays below the resulting level. Backtrack from the steepest sustained unloading step through adjacent drops of at least 3% of peak per second. Keep the last sample before unloading and the preceding loading trace."))
    for section, data in cfg.items():
        for key, value in data.items():
            manifest.append(dict(key=section+"."+key, value=json.dumps(value, sort_keys=True)))
    manifest.extend(dict(key="environment."+key, value=value) for key, value in environment.items())
    write_csv(dest/"analysis_manifest.csv", manifest, ["key", "value"])
    if plots:
        from .plotting import generate
        generate(aa, summary, models, details, budgets, cfg, dest/"figures", specimens=specimen_results,
                 contrasts=contrasts, post_yield=post_yield, post_yield_traces=post_yield_traces)
    status_file.write_text("COMPLETE\nOutput generation finished. Review property decisions and quality_flags.csv; completion does not imply scientific approval.\n", encoding="utf-8")
    errors = sum(f.get("severity") == "error" for f in flags)
    return dict(output=str(dest), unique_runs=len(aa), training_runs=sum(a.metadata["role"] == "training" for a in aa),
                source_occurrences=sum(len(r.sources) for r in catalog.runs.values()),
                study_runs=sum(a.metadata["role"] == "study" for a in aa), included_modulus=sum(a.eligible_modulus for a in aa),
                included_strength=sum(a.eligible_strength for a in aa), errors=errors, analyses=aa,
                normalized_curves_generated=normalize or bool(normalized_runs), normalized_runs=normalized_runs,
                yield_offset_pct=offset,
                study_yield_points=sum(a.yield_point is not None and a.metadata["role"] == "study" for a in aa),
                post_yield_conditions=len(post_yield))
