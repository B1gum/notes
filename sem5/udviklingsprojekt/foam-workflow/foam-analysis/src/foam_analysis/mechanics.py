from __future__ import annotations

import math
from collections import defaultdict

import numpy as np
from scipy import stats

from .metadata import parse_metadata
from .force_zero import apply_force_zero, sample_force_reference
from .config import force_zero_settings
from .models import Analysis, Fit, ForceReference, Issue, Run
from .strain_alignment import strain_alignment


def linear_fit(x: np.ndarray, y: np.ndarray, indices: np.ndarray, area: float, length: float, origin: str) -> Fit | None:
    if len(indices) < 3 or np.unique(x[indices]).size < 3:
        return None
    r = stats.linregress(x[indices], y[indices])
    if not math.isfinite(r.slope) or r.slope <= 0:
        return None
    residual = y[indices] - (r.intercept + r.slope * x[indices])
    return Fit(indices, origin, float(r.slope), float(r.slope * area / length), float(r.intercept),
               float(r.rvalue**2), float(np.sqrt(np.mean(residual**2))), float(r.stderr),
               float(np.min(x[indices])), float(np.max(x[indices])))


def auto_indices(x: np.ndarray, force: np.ndarray, peak: int, f: dict) -> np.ndarray | None:
    """Longest qualifying early contiguous window; vectorised prefix-sum regressions."""
    finite = np.isfinite(x) & np.isfinite(force)
    high = force[peak]
    mask = finite & (force >= f["force_fraction_min"] * high) & (force <= f["force_fraction_max"] * high)
    mask[peak + 1:] = False
    edges = np.diff(np.r_[False, mask, False].astype(int))
    best, best_key = None, None
    min_n = f["min_points"]
    for left, right in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
        if right - left < min_n:
            continue
        xx, yy = x[left:right] - x[left], force[left:right] - force[left]
        sums = [np.r_[0., np.cumsum(v)] for v in (xx, yy, xx*xx, yy*yy, xx*yy)]
        for start in range(right - left - min_n + 1):
            ends = np.arange(start + min_n, right - left + 1)
            n = ends - start
            sx, sy, sxx, syy, sxy = [s[ends] - s[start] for s in sums]
            vx, vy, cov = sxx - sx*sx/n, syy - sy*sy/n, sxy - sx*sy/n
            with np.errstate(divide="ignore", invalid="ignore"):
                r2 = cov*cov / (vx*vy)
            span = xx[ends - 1] - xx[start]
            good = ((vx > 0) & (vy > 0) & (cov > 0) & (r2 >= f["min_r_squared"])
                    & (span >= f["min_span_pct"] / 100.))
            if good.any():
                # At a fixed start only the widest qualifying endpoint can win.
                # Avoid a Python loop over every qualifying window in long records.
                widest = np.max(span[good])
                j = int(np.flatnonzero(good & (span == widest))[-1])
                key = (float(span[j]), int(n[j]), -int(left + start))
                if best_key is None or key > best_key:
                    best_key = key
                    best = (left + start, left + int(ends[j]))
    return np.arange(*best) if best else None


def interval_sensitivity(fit: Fit, strain: np.ndarray, stress: np.ndarray, peak: int, cfg: dict) -> None:
    delta = (fit.strain_max - fit.strain_min) * cfg["fit"]["sensitivity_fraction"]
    values = [fit.modulus_mpa]
    g = cfg["geometry"]
    for lo, hi in ((fit.strain_min - delta, fit.strain_max), (fit.strain_min + delta, fit.strain_max),
                   (fit.strain_min, fit.strain_max - delta), (fit.strain_min, fit.strain_max + delta)):
        idx = np.flatnonzero(np.isfinite(strain) & np.isfinite(stress) & (strain >= lo) & (strain <= hi)
                             & (np.arange(len(strain)) <= peak))
        candidate = linear_fit(strain, stress, idx, g["width_mm"] * g["thickness_mm"], g["reference_length_mm"], "sensitivity")
        if candidate:
            values.append(candidate.modulus_mpa)
    fit.interval_low_mpa, fit.interval_high_mpa = min(values), max(values)


def analyze_run(run: Run, row: dict, cfg: dict, *, normalize: bool = False) -> Analysis:
    meta, issues = parse_metadata(row, cfg)
    method = meta['force_zero_method'] or ('manual' if meta['force_offset_n'] is not None else force_zero_settings(cfg)['method'])
    if method != 'strain_origin' and not normalize:
        return _analyze_run(run, row, cfg)
    if any(i.severity == 'error' and i.property == 'run' for i in issues):
        return Analysis(run, meta, issues, force_zero_method='strain_origin')
    if method == 'strain_origin' and meta['force_offset_n'] is not None:
        return Analysis(run, meta, issues+[Issue('invalid_force_zero', 'Clear force_offset_n when using strain_origin', 'error')], force_zero_method='strain_origin')
    # Resolve the horizontal origin once using the existing fit. Refitting the
    # intercept after subtracting its measured load would otherwise move that
    # origin again. Freeze the selected fit membership too.
    preliminary_row = row | {'force_zero_method': 'first_sample', 'force_offset_n': ''} if method == 'strain_origin' else row
    initial = _analyze_run(run, preliminary_row, cfg)
    initial.metadata = meta
    if initial.session is None or initial.peak_index is None or any(i.severity == 'error' and i.property == 'run' for i in initial.issues):
        return Analysis(run, meta, [i for i in initial.issues if i.severity == 'error']+[Issue('invalid_force_zero', 'Cannot determine a shared origin from this acquisition', 'error')], force_zero_method='strain_origin')
    alignment = strain_alignment(initial, cfg)
    if alignment.method == 'invalid_override':
        return Analysis(run, meta, issues+[Issue('invalid_force_zero', 'Fix plot_strain_shift_pct before sharing the force reference', 'error')], force_zero_method='strain_origin')
    length = cfg['geometry']['reference_length_mm']
    first = float(initial.session.displacement_mm[0])
    shift = alignment.shift_pct
    strain_method = alignment.method
    fallback = False
    if shift is None or (strain_method == 'fit_intercept' and -shift/100.*length < first):
        # No positive slack is identifiable outside the acquisition. Keep both
        # signals on the same observed first point rather than inventing a load.
        shift, strain_method, fallback = -first/length*100., 'first_recorded', True
    origin = -shift/100.*length
    try:
        reference = sample_force_reference(initial.session, origin, initial.peak_index, shift, strain_method)
    except ValueError as exc:
        return Analysis(run, meta, issues+[Issue('invalid_force_zero', str(exc), 'error')], force_zero_method='strain_origin')
    shared_row = row | {'force_zero_method': 'strain_origin', 'force_offset_n': ''}
    a = _analyze_run(run, shared_row, cfg, reference=reference,
                     fixed_fit=initial.fit, freeze_fit=True)
    a.metadata = meta
    a.issues.extend(i for i in initial.issues if i.severity == 'error' and i.property == 'modulus'
                    and not any(j.code == i.code and j.property == i.property for j in a.issues))
    for issue in initial.issues:
        if issue.code == 'large_force_zero_offset':
            a.issues.append(Issue(issue.code, issue.message.replace('Applied offset', 'Preliminary offset', 1), 'critical'))
    if fallback:
        a.issues.append(Issue('shared_origin_first_recorded', 'No usable fitted origin inside the acquisition; both signals use the first recorded point. Supply a manual strain shift to choose another observed origin.', 'warning'))
    return a


def _analyze_run(run: Run, row: dict, cfg: dict, *, reference: ForceReference | None = None,
                 fixed_fit: Fit | None = None, freeze_fit=False) -> Analysis:
    meta, issues = parse_metadata(row, cfg)
    a = Analysis(run, meta, issues)
    a.force_reference = reference
    if run.variant is None:
        a.issues.append(Issue("conflicting_run", run.selection_message, "error"))
        return a
    a.issues.extend(run.variant.issues)
    if run.selection_message:
        a.issues.append(Issue("explicit_source_selection", run.selection_message, "info"))
    if len(run.variant.sessions) != 1 or any(i.severity == "error" for i in run.variant.issues):
        return a
    s = a.session
    if not apply_force_zero(a, cfg):
        return a
    force = a.corrected_force_n
    g, u = cfg["geometry"], cfg["uncertainty"]
    area, length = g["width_mm"] * g["thickness_mm"], g["reference_length_mm"]
    x, y = s.displacement_mm / length, force / area
    finite = np.isfinite(s.time_s) & np.isfinite(x) & np.isfinite(y)
    if not finite.all():
        a.issues.append(Issue("nonfinite_measurements", "Non-finite scans are retained and flagged; finite values alone cannot certify a missing peak", "critical"))
    if np.any(np.diff(s.time_s)[np.isfinite(np.diff(s.time_s))] <= 0):
        a.issues.append(Issue("nonincreasing_time", "Time repeats or resets; automatic specimen results are blocked", "error"))
        return a
    dt = np.diff(s.time_s)
    positive_dt = dt[np.isfinite(dt) & (dt > 0)]
    if len(positive_dt) and np.max(positive_dt) > cfg["quality"]["time_gap_factor"] * np.median(positive_dt):
        a.issues.append(Issue("time_gap", "Time contains a gap larger than the configured multiple of the median interval"))
    ff = np.flatnonzero(np.isfinite(force))
    if not len(ff) or np.max(force[ff]) <= 0:
        a.issues.append(Issue("no_tensile_force", "No finite positive tensile force", "error"))
        return a
    peak = int(ff[np.argmax(force[ff])])
    a.peak_index, a.peak_force_n = peak, float(force[peak])
    a.strength_mpa = a.peak_force_n / area
    a.strain_at_peak = float(x[peak]) if np.isfinite(x[peak]) else None
    if peak == len(force) - 1:
        a.issues.append(Issue("peak_at_record_end", "Peak is at the last recorded point; completion/rupture needs review", "critical", "strength"))
    range_force = a.range_check_force_n
    if range_force[peak] < u["force_min_n"] or range_force[peak] > u["force_max_n"]:
        a.issues.append(Issue("force_accuracy_out_of_range", "Peak force lies outside the configured accuracy range", "critical", "strength"))
    if meta["failure_mode"] != "gauge":
        a.issues.append(Issue("failure_requires_review", f"Failure mode is {meta['failure_mode']}; observed peak is not automatically valid tensile strength", "critical", "strength"))
    if not u["force_specification_verified"]:
        a.issues.append(Issue("provisional_force_specification", "Force accuracy/range uses reported/generic specifications, not a verified instrument calibration"))
    reverse = np.any(np.diff(s.displacement_mm[:peak+1]) < -1e-9)
    if reverse:
        a.issues.append(Issue("motion_reversal", "Displacement decreases before the peak; choose a fit interval manually", "critical", "modulus"))
    source = run.variant.sources[0]
    for key, expected in (("mts_width_mm", g["width_mm"]), ("mts_thickness_mm", g["thickness_mm"]), ("mts_gauge_mm", length)):
        if key in source.settings and not np.isclose(source.settings[key], expected, rtol=1e-8, atol=1e-8):
            a.issues.append(Issue("geometry_setting_mismatch", f"{key}={source.settings[key]:g}; project uses {expected:g} mm"))
    if peak > 0:
        xx, tt = np.diff(s.displacement_mm[:peak+1]), np.diff(s.time_s[:peak+1])
        valid = np.isfinite(xx) & np.isfinite(tt) & (tt > 0)
        if valid.any():
            a.observed_speed_mm_min = float(np.median(xx[valid] / tt[valid]) * 60.)
            saved = source.settings.get("mts_initial_speed_mm_min")
            if saved is not None and abs(a.observed_speed_mm_min - saved) > max(.1, abs(saved)*cfg["quality"]["speed_relative_tolerance"]):
                a.issues.append(Issue("motion_rate_mismatch", f"Observed pre-peak median speed {a.observed_speed_mm_min:g} mm/min differs from saved initial speed {saved:g} mm/min", "critical"))
    lo, hi = meta["fit_strain_min_pct"], meta["fit_strain_max_pct"]
    bad_override = any(i.code == "invalid_metadata" and i.property == "modulus" for i in issues)
    idx, origin = None, "automatic"
    if freeze_fit:
        origin = fixed_fit.origin if fixed_fit else ('manual' if lo is not None or hi is not None else 'automatic')
        idx = fixed_fit.indices if fixed_fit else None
    elif (lo is not None or hi is not None) and not bad_override:
        origin = "manual"
        if lo is None or hi is None or lo >= hi:
            a.issues.append(Issue("invalid_fit_override", "Supply both fit bounds with minimum < maximum, in percent", "error", "modulus"))
        else:
            idx = np.flatnonzero(finite & (x >= lo/100.) & (x <= hi/100.) & (np.arange(len(x)) <= peak))
    elif not bad_override and not reverse:
        idx = auto_indices(np.where(finite, x, np.nan), force, peak, cfg["fit"])
    if idx is not None:
        a.fit = linear_fit(x, y, idx, area, length, origin)
    if a.fit is None:
        a.issues.append(Issue("no_auto_fit" if origin == "automatic" else "invalid_manual_fit",
                              "No qualifying positive-slope fit; inspect the diagnostic plot and set CSV bounds", "critical", "modulus"))
    else:
        fit = a.fit
        if fit.r_squared < cfg["fit"]["min_r_squared"]:
            a.issues.append(Issue("poor_linearity", f"Selected fit R²={fit.r_squared:.6g} is below the configured threshold", "critical", "modulus"))
        fs = range_force[fit.indices]
        if np.min(fs) < u["force_min_n"] or np.max(fs) > u["force_max_n"]:
            a.issues.append(Issue("force_accuracy_out_of_range", "At least one selected modulus-fit force lies outside the configured accuracy range", "critical", "modulus"))
        interval_sensitivity(fit, x, y, peak, cfg)
    return a


def finalize_eligibility(analyses: list[Analysis]) -> None:
    for a in analyses:
        for short, prop in (("modulus", "modulus_mpa"), ("strength", "strength_mpa")):
            requested = a.metadata[short + "_status"] == "include"
            relevant = [i for i in a.issues if i.property in ("run", short)]
            blocked = any(i.severity == "error" for i in relevant)
            critical = any(i.severity == "critical" for i in relevant)
            reason = bool(a.metadata[short + "_reason"].strip())
            if requested and critical and not reason:
                a.issues.append(Issue("review_reason_required", "Inclusion despite critical flags requires a property-specific reason", "critical", short))
            value = a.value(prop)
            eligible = (requested and a.metadata["role"] == "study" and not blocked
                        and (not critical or reason) and value is not None and math.isfinite(value))
            setattr(a, "eligible_" + short, eligible)
    for short in ("modulus", "strength"):
        by_id = defaultdict(list)
        for a in analyses:
            if getattr(a, "eligible_" + short):
                by_id[a.metadata["specimen_id"]].append(a)
        for specimen_id, aa in by_id.items():
            if len(aa) > 1:
                for a in aa:
                    setattr(a, "eligible_" + short, False)
                    a.issues.append(Issue("duplicate_specimen_id", f"Multiple included runs use specimen_id={specimen_id!r}; resolve the repeated observation", "error", short))
