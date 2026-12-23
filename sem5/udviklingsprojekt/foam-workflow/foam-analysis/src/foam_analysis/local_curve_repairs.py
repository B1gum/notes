"""Reviewed SAN_110_2 transient repair AND persistent post-recovery force offset.

Acquired arrays are preserved. No repair annotations are added to any graph.
Installed by apply_san_offset_patch.py; the original CLI and version are preserved.
"""
from __future__ import annotations

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from .models import Analysis, FoamError, Issue

RUN_UUID = "c57fcde4-3900-4c4f-948d-59aec0eaac70"
CURVE_SHA256 = "1ac7635d8e068576db8beffcb02db924474d673e20d41fdb10a2fa4c9f69f8c7"
LEFT_SCAN = 1917
PRE_STRAIN_PCT = (25., 30.8)
RECOVERED_STRAIN_PCT = (37., 42.)
AUDIT_FIELDS = ["run_uuid", "specimen_id", "sample_index", "time_s", "aligned_strain_pct",
                "recorded_force_n", "unrepaired_force_n", "repaired_force_n",
                "unrepaired_stress_mpa", "repaired_stress_mpa", "added_force_n",
                "persistent_offset_n", "phase", "method"]


def correct_force(strain_pct: np.ndarray, force: np.ndarray,
                  left: int = LEFT_SCAN) -> tuple[np.ndarray, dict]:
    """Estimate one residual vertical offset, preserve the later curve's shape.

    Fit F = a + b*strain_pct + c*I(post) on the selected steady windows.
    Delta F = -c aligns their parallel fitted trends. Add this same Delta F
    to EVERY sample from the recovered-window start onwards. Only the intervening
    drop/recovery is interpolated, with a cubic using the fitted slope at each end.
    """
    x, y = np.asarray(strain_pct, dtype=float), np.asarray(force, dtype=float)
    if x.shape != y.shape or x.ndim != 1 or not 1 <= left < len(x) - 1:
        raise FoamError("Invalid SAN repair arrays or pre-event anchor")
    pre = (x >= PRE_STRAIN_PCT[0]) & (x <= PRE_STRAIN_PCT[1])
    post = (x >= RECOVERED_STRAIN_PCT[0]) & (x <= RECOVERED_STRAIN_PCT[1])
    if np.count_nonzero(pre) < 20 or np.count_nonzero(post) < 20:
        raise FoamError("Insufficient data in reviewed steady fitting windows")
    if np.any(np.flatnonzero(pre) > left):
        raise FoamError("Pre-event fitting interval overlaps the transient")
    right = int(np.flatnonzero(post)[0])
    if right <= left or not np.isfinite(x[left:right+1]).all() or np.any(np.diff(x[left:right+1]) <= 0):
        raise FoamError("SAN transient requires finite, strictly advancing strain")
    selected = pre | post
    if not np.isfinite(y[selected]).all() or not np.isfinite(y[[left, right]]).all():
        raise FoamError("Nonfinite force in repair fitting data or anchors")
    design = np.column_stack((np.ones(np.count_nonzero(selected)),
                              x[selected], post[selected].astype(float)))
    coefficients, _, rank, _ = np.linalg.lstsq(design, y[selected], rcond=None)
    if rank != 3:
        raise FoamError("SAN parallel-trend fit is rank deficient")
    intercept, slope, post_step = coefficients
    offset = float(-post_step)
    if offset <= 0 or slope <= 0:
        raise FoamError("Reviewed positive force offset and loading slope were not found")
    repaired = y.copy()
    repaired[right:] = y[right:] + offset
    secant = (repaired[right] - repaired[left]) / (x[right] - x[left])
    if secant <= 0:
        raise FoamError("Expected positive force trend across the transient")
    endpoint_slope = min(float(slope), 3. * secant / np.sqrt(2.))
    bridge = CubicHermiteSpline(x[[left, right]], repaired[[left, right]],
                               [endpoint_slope, endpoint_slope])
    repaired[left+1:right] = bridge(x[left+1:right])
    if np.any(np.diff(repaired[left:right+1]) < -1e-10):
        raise FoamError("Repair bridge is not monotone")
    return repaired, dict(offset_n=offset, left_scan=left, right_scan=right,
        left_strain_pct=float(x[left]), right_strain_pct=float(x[right]),
        pre_window_pct=PRE_STRAIN_PCT, recovered_window_pct=RECOVERED_STRAIN_PCT,
        common_slope_n_per_pct=float(slope), intercept_n=float(intercept),
        fit_rmse_n=float(np.sqrt(np.mean((design @ coefficients - y[selected])**2))),
        pre_fit_samples=int(np.count_nonzero(pre)), post_fit_samples=int(np.count_nonzero(post)))


def apply_local_curve_repair(a: Analysis, cfg: dict) -> list[dict]:
    """Apply after analyze_run, before uncertainty, plotting, summaries and yield."""
    if a.run.uuid != RUN_UUID:
        return []
    if getattr(a, "_san_local_repair_applied", False):
        return []
    if a.run.variant is None or a.run.variant.digest != CURVE_SHA256:
        raise FoamError("SAN repair source changed: review the event and fitting windows again")
    if (a.metadata.get("specimen_id") != "SAN_110_2" or a.metadata.get("material") != "SAN"
            or a.metadata.get("temperature_setpoint_c") != 110.):
        raise FoamError("SAN repair metadata identity does not match the reviewed run")
    if a.session is None or a.corrected_force_n is None or a.force_reference is None:
        raise FoamError("SAN repair requires a usable force-referenced curve")
    if a.fit is None or int(np.max(a.fit.indices)) >= LEFT_SCAN:
        raise FoamError("SAN repair would affect the modulus fit")
    g = cfg["geometry"]
    area = g["width_mm"] * g["thickness_mm"]
    length = g["reference_length_mm"]
    strain = (a.session.displacement_mm - a.force_reference.displacement_mm) / length * 100
    original = a.corrected_force_n
    repaired, parameters = correct_force(strain, original)
    after_fit = np.flatnonzero((strain >= RECOVERED_STRAIN_PCT[0]) & (strain <= RECOVERED_STRAIN_PCT[1]))
    if a.peak_index is None or int(after_fit[-1]) >= a.peak_index:
        raise FoamError("Recovered fitting window must precede the specimen peak")
    right = parameters["right_scan"]
    a.unrepaired_force_n = original.copy()
    a.corrected_force_n = repaired
    peak = int(np.flatnonzero(np.isfinite(repaired))[np.argmax(repaired[np.isfinite(repaired)])])
    a.peak_index = peak
    a.peak_force_n = float(repaired[peak])
    a.strength_mpa = a.peak_force_n / area
    a.strain_at_peak = float(a.session.displacement_mm[peak] / length)
    a._san_local_repair_applied = True
    a.curve_repair_parameters = parameters
    a.issues.append(Issue("reviewed_local_curve_repair",
        "User-reviewed SAN_110_2 slip/offset interpretation: parallel-trend fit on "
        "25–30.8%% and 37–42%% aligned strain; added %.12g N to ALL samples from "
        "scan %d onwards, with a monotone cubic bridge from scan 1917 to %d. "
        "Processed peak force and strength recalculated; acquired arrays retained. "
        "Physical cause unverified. See curve_repair_audit.csv." %
        (parameters["offset_n"], right, right), "info"))
    return [dict(run_uuid=a.run.uuid, specimen_id="SAN_110_2", sample_index=int(j),
        time_s=float(a.session.time_s[j]), aligned_strain_pct=float(strain[j]),
        recorded_force_n=float(a.session.force_n[j]),
        unrepaired_force_n=float(original[j]), repaired_force_n=float(repaired[j]),
        unrepaired_stress_mpa=float(original[j] / area), repaired_stress_mpa=float(repaired[j] / area),
        added_force_n=float(repaired[j] - original[j]), persistent_offset_n=parameters["offset_n"],
        phase="post_recovery_force_offset" if j >= right else "transient_interpolation",
        method="parallel_trend_offset_and_cubic_recovery") for j in range(LEFT_SCAN+1, len(repaired))]
