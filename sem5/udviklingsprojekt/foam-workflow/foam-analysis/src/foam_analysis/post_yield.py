from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .force_zero import normalized_curve
from .models import Analysis
from .statistics import MATERIALS, mean_ci_half_width


GROUP_FIELDS = [
    "material", "temperature_setpoint_c", "yield_offset_pct", "study_runs", "n_offset_yield",
    "mean_yield_stress_mpa", "n_strength_approved", "n_curves",
    "common_support_start_strain_pct", "common_support_end_strain_pct",
    "last_supported_strain_pct", "status", "mean_post_yield_end_strain_pct",
    "yield_stress_sd_mpa", "yield_stress_ci_low_mpa", "yield_stress_ci_high_mpa", "confidence_level",
]
SPECIMEN_FIELDS = [
    "material", "temperature_setpoint_c", "specimen_id", "run_uuid", "yield_used_for_threshold",
    "mean_yield_stress_mpa", "threshold_crossing_strain_pct", "post_yield_end_strain_pct",
    "segment_end", "last_retained_scan", "last_retained_stress_mpa", "curve_status",
    "specimen_yield_stress_mpa",
]
MEAN_FIELDS = [
    "material", "temperature_setpoint_c", "mean_yield_stress_mpa", "apparent_strain_pct",
    "mean_stress_mpa", "sd_stress_mpa", "n_specimens", "ci_low_mpa", "ci_high_mpa", "confidence_level",
]


@dataclass(frozen=True)
class PostYieldMean:
    threshold_mpa: float
    strain_pct: np.ndarray
    stress_mpa: np.ndarray
    sd_mpa: np.ndarray
    n_specimens: np.ndarray
    ci_low_mpa: np.ndarray
    ci_high_mpa: np.ndarray
    confidence_level: float


@dataclass(frozen=True)
class PostYieldTrace:
    specimen: Analysis
    strain_pct: np.ndarray
    stress_mpa: np.ndarray
    end_reason: str


def fracture_cutoff(stress: np.ndarray, time: np.ndarray) -> int | None:
    """Identify the last loaded sample before a rapid, unrecovered load drop."""
    peak_index = int(np.argmax(stress))
    peak = stress[peak_index]
    if peak <= 0. or peak_index == len(stress) - 1:
        return None

    starts = np.arange(peak_index, len(stress) - 1)
    end_of_window = np.searchsorted(time, time[starts] + 1.0 + 1e-9, side="right") - 1
    end_of_window = np.maximum(end_of_window, starts + 1)
    # A transient dip fails this check if the specimen later regains the load.
    future_max = np.maximum.accumulate(stress[::-1])[::-1]
    lower_load = stress[starts] - .08 * peak
    windows = np.flatnonzero(future_max[end_of_window] <= lower_load)
    if not len(windows):
        return None

    first = windows[0]
    start, end = starts[first], end_of_window[first]
    confirmation = start + 1 + np.flatnonzero(future_max[start + 1:end + 1] <= lower_load[first])[0]
    steps = np.diff(time)
    # Use at least the typical scan interval for rate estimates at short final scans.
    durations = np.maximum(steps, np.median(steps))
    persistent_rate = (stress[:-1] - future_max[1:]) / durations
    steepest = start + int(np.argmax(persistent_rate[start:confirmation]))
    drop_rate = -np.diff(stress) / durations
    onset_rate = .03 * peak
    while steepest > peak_index and drop_rate[steepest - 1] >= onset_rate:
        steepest -= 1
    return int(steepest)


def post_yield_segment(a: Analysis, threshold: float, cfg: dict) -> tuple[tuple[np.ndarray, np.ndarray] | None, dict]:
    """Trim a loading trace at the threshold crossing, preserving its strain coordinates."""
    if a.force_reference is None or a.session is None or a.corrected_force_n is None:
        return None, dict(curve_status="no_normalized_curve")

    geometry = cfg["geometry"]
    length = geometry["reference_length_mm"]
    area = geometry["width_mm"] * geometry["thickness_mm"]
    strain, stress, first_scan = normalized_curve(a, length, area)
    time = np.r_[a.force_reference.time_s, a.session.time_s[first_scan:]]
    raw_steps = np.diff(a.session.time_s)
    valid_steps = raw_steps[np.isfinite(raw_steps) & (raw_steps > 0)]
    gap_limit = cfg["quality"]["time_gap_factor"] * np.median(valid_steps) if len(valid_steps) else 0.
    dt = np.diff(time)
    finite = np.isfinite(strain) & np.isfinite(stress)
    continuous = finite[:-1] & finite[1:] & (dt > 0) & (dt <= gap_limit) & (np.diff(strain) >= -1e-9 / length)
    breaks = np.flatnonzero(~continuous)
    stop = int(breaks[0]) + 1 if len(breaks) else len(strain)
    audit = dict(segment_end="loading_interrupted" if len(breaks) else "last_scan")
    cutoff = fracture_cutoff(stress[:stop], time[:stop])
    if cutoff is not None:
        stop = cutoff + 1
        audit["segment_end"] = "fracture_drop"
    if stop > 1:
        audit.update(last_retained_scan=first_scan + stop - 2, last_retained_stress_mpa=float(stress[stop-1]))
    strain = np.maximum.accumulate(strain[:stop])  # Suppress sub-tolerance encoder reversals.
    stress = stress[:stop]

    reaching = np.flatnonzero(stress >= threshold)
    if not len(reaching):
        return None, audit | dict(curve_status="threshold_not_reached")
    right = int(reaching[0])
    left = right - 1  # Stress at the shared origin is 0 MPa and the threshold is positive.
    fraction = (threshold - stress[left]) / (stress[right] - stress[left])
    crossing = strain[left] + fraction * (strain[right] - strain[left])
    after = strain[right:]
    # Preserve the crossing's strain. At later repeated strains, use the last sample.
    keep = (after > crossing) & np.r_[np.diff(after) > 0, True]
    audit["threshold_crossing_strain_pct"] = float(crossing * 100)
    if not keep.any():
        return None, audit | dict(curve_status="no_advancing_strain_after_threshold")
    return (np.r_[crossing, after[keep]] * 100, np.r_[threshold, stress[right:][keep]]), audit | dict(
        curve_status="included", post_yield_end_strain_pct=float(after[-1] * 100),
    )


def average_segments(segments: list[tuple[np.ndarray, np.ndarray]], threshold: float, *,
                     confidence_level: float) -> PostYieldMean | None:
    """Average at equal apparent tensile strains within every trace's retained range."""
    start = max(strain[0] for strain, _ in segments)
    end = min(strain[-1] for strain, _ in segments)
    if end <= start:
        return None
    grid = np.unique(np.concatenate([strain[(strain >= start) & (strain <= end)] for strain, _ in segments]))
    stress = np.stack([np.interp(grid, strain, values) for strain, values in segments])
    mean = stress.mean(axis=0)
    count = len(segments)
    if count > 1:
        sd = stress.std(axis=0, ddof=1)
        half_width = mean_ci_half_width(sd, count, confidence_level)
    else:
        sd = half_width = np.full_like(mean, np.nan)
    return PostYieldMean(threshold, grid, mean, sd, np.full(grid.shape, count, dtype=int),
                         mean - half_width, mean + half_width, confidence_level)


def post_yield_means(analyses: list[Analysis], cfg: dict, *,
                     traces: dict[tuple[str, float], list[PostYieldTrace]] | None = None) -> tuple[
    list[dict], list[dict], dict[tuple[str, float], PostYieldMean]
]:
    groups, specimens, means = [], [], {}
    confidence = cfg["statistics"]["confidence_level"]
    for material in MATERIALS:
        for temperature in sorted(cfg["plan"][material]):
            members = [a for a in analyses if a.metadata["role"] == "study" and a.metadata["material"] == material
                       and a.metadata["temperature_setpoint_c"] == temperature]
            proof = {a.run.uuid: a.yield_point.stress_mpa for a in members if a.eligible_modulus and a.yield_point is not None}
            proof_values = list(proof.values())
            threshold = float(np.mean(proof_values)) if proof_values else None
            proof_sd, proof_ci = None, None
            if len(proof_values) > 1:
                proof_sd = float(np.std(proof_values, ddof=1))
                half_width = mean_ci_half_width(proof_sd, len(proof_values), confidence)
                proof_ci = (threshold - half_width, threshold + half_width)
            condition = dict(material=material, temperature_setpoint_c=temperature, mean_yield_stress_mpa=threshold)
            segments = []
            for a in members:
                row = condition | dict(specimen_id=a.metadata["specimen_id"], run_uuid=a.run.uuid,
                                       yield_used_for_threshold=a.run.uuid in proof,
                                       specimen_yield_stress_mpa=proof.get(a.run.uuid))
                if not a.eligible_strength:
                    row["curve_status"] = "strength_not_approved"
                elif threshold is None:
                    row["curve_status"] = "no_group_threshold"
                else:
                    segment, audit = post_yield_segment(a, threshold, cfg)
                    row.update(audit)
                    if segment is not None:
                        segments.append(segment)
                        if traces is not None:
                            traces.setdefault((material, temperature), []).append(
                                PostYieldTrace(a, *segment, audit["segment_end"])
                            )
                specimens.append(row)
            group = condition | dict(yield_offset_pct=cfg["yield"]["offset_pct"], study_runs=len(members), n_offset_yield=len(proof),
                                     n_strength_approved=sum(a.eligible_strength for a in members), n_curves=len(segments),
                                     yield_stress_sd_mpa=proof_sd, confidence_level=confidence)
            if proof_ci is not None:
                group.update(yield_stress_ci_low_mpa=proof_ci[0], yield_stress_ci_high_mpa=proof_ci[1])
            if segments:
                ends = [float(strain[-1]) for strain, _ in segments]
                group.update(last_supported_strain_pct=max(ends), mean_post_yield_end_strain_pct=float(np.mean(ends)))
                curve = average_segments(segments, threshold, confidence_level=confidence)
                if curve is None:
                    group["status"] = "no_common_support"
                else:
                    means[material, temperature] = curve
                    group.update(common_support_start_strain_pct=float(curve.strain_pct[0]),
                                 common_support_end_strain_pct=float(curve.strain_pct[-1]),
                                 status="available" if len(segments) > 1 else "single_curve")
            elif not members:
                group["status"] = "no_study_runs"
            elif threshold is None:
                group["status"] = "no_group_threshold"
            else:
                group["status"] = "no_usable_curves"
            groups.append(group)
    return groups, specimens, means


def mean_rows(means: dict[tuple[str, float], PostYieldMean]):
    for (material, temperature), curve in means.items():
        for x, stress, sd, n, low, high in zip(curve.strain_pct, curve.stress_mpa, curve.sd_mpa,
                                               curve.n_specimens, curve.ci_low_mpa, curve.ci_high_mpa):
            yield dict(material=material, temperature_setpoint_c=temperature, mean_yield_stress_mpa=curve.threshold_mpa,
                       apparent_strain_pct=float(x), mean_stress_mpa=float(stress),
                       sd_stress_mpa=float(sd) if n > 1 else None, n_specimens=int(n),
                       ci_low_mpa=float(low) if n > 1 else None, ci_high_mpa=float(high) if n > 1 else None,
                       confidence_level=curve.confidence_level)
