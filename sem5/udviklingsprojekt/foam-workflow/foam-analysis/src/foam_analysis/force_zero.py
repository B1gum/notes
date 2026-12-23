"""Apply an auditable constant force reference without modifying acquired arrays."""
from __future__ import annotations

import math
import numpy as np

from .config import force_zero_settings
from .models import Analysis, ForceReference, Issue, Session


def sample_force_reference(s: Session, origin_mm: float, peak: int, shift_pct: float,
                           strain_method: str) -> ForceReference:
    """Use the first observed pre-peak loading crossing; never reorder or extrapolate."""
    if peak is None or not math.isfinite(origin_mm):
        raise ValueError("A finite recorded strain origin and a valid loading branch are required")
    for j in range(peak + 1):
        x = float(s.displacement_mm[j])
        if math.isfinite(x) and math.isclose(x, origin_mm, rel_tol=0., abs_tol=1e-10):
            if not np.isfinite([s.force_n[j], s.time_s[j]]).all():
                raise ValueError("The force/time at the strain-origin sample is not finite")
            return ForceReference(origin_mm, float(s.force_n[j]), float(s.time_s[j]), j, j, 0.,
                                  shift_pct, strain_method, float(s.force_n[0]))
        if j and math.isfinite(x):
            before = float(s.displacement_mm[j-1])
            if math.isfinite(before) and before < origin_mm < x:
                if not np.isfinite([s.force_n[j-1], s.force_n[j], s.time_s[j-1], s.time_s[j]]).all():
                    raise ValueError("The samples bracketing the strain origin contain missing force/time values")
                fraction = (origin_mm-before)/(x-before)
                force = float(s.force_n[j-1] + fraction*(s.force_n[j]-s.force_n[j-1]))
                time = float(s.time_s[j-1] + fraction*(s.time_s[j]-s.time_s[j-1]))
                return ForceReference(origin_mm, force, time, j-1, j, fraction, shift_pct,
                                      strain_method, float(s.force_n[0]))
    raise ValueError(f"Strain origin {origin_mm:g} mm has no bracketing recorded pre-peak loading samples; choose an origin inside the acquisition")


def normalized_curve(a: Analysis, length_mm: float, area_mm2: float) -> tuple[np.ndarray, np.ndarray, int]:
    """Return the shared zero and ensuing scans, with the first ensuing scan index."""
    reference = a.force_reference
    session = a.session
    if reference is None or session is None or a.corrected_force_n is None:
        raise ValueError("A referenced session is required for a normalized curve")
    first = reference.right_scan + int(reference.left_scan == reference.right_scan)
    strain = (session.displacement_mm[first:] - reference.displacement_mm) / length_mm
    stress = a.corrected_force_n[first:] / area_mm2
    return np.r_[0., strain], np.r_[0., stress], first


def apply_force_zero(a: Analysis, cfg: dict) -> bool:
    s = a.session
    if s is None:
        return False
    # An invalid force setting must block the run rather than silently use defaults.
    if any(i.severity == "error" and i.property == "run" for i in a.issues):
        return False
    settings = force_zero_settings(cfg)
    requested = a.metadata["force_zero_method"]
    supplied = a.metadata["force_offset_n"]
    method = requested or ("manual" if supplied is not None else settings["method"])
    a.force_zero_method = method
    if method == "strain_origin":
        if supplied is not None or a.force_reference is None:
            a.issues.append(Issue("invalid_force_zero", "Shared-origin zeroing needs a recorded strain reference and a blank force_offset_n", "error"))
            return False
        offset = a.force_reference.force_n
    elif method == "manual":
        if supplied is None:
            a.issues.append(Issue("invalid_force_zero", "Manual force zeroing requires force_offset_n in newtons", "error"))
            return False
        offset = supplied
    elif method in ("first_sample", "none"):
        if supplied is not None:
            a.issues.append(Issue("invalid_force_zero", "force_offset_n requires a blank or manual force_zero_method; clear it for first_sample/none", "error"))
            return False
        if method == "first_sample" and (not len(s.force_n) or not math.isfinite(float(s.force_n[0]))):
            a.issues.append(Issue("invalid_force_zero", "First recorded force is not finite; supply a justified manual offset or explicitly disable zeroing", "error"))
            return False
        offset = float(s.force_n[0]) if method == "first_sample" else 0.0
    else:
        a.issues.append(Issue("invalid_force_zero", f"Unknown force zeroing method: {method!r}", "error"))
        return False
    a.force_offset_n = float(offset)
    with np.errstate(over="ignore", invalid="ignore"):
        a.corrected_force_n = s.force_n - offset
    if np.any(np.isfinite(s.force_n) & ~np.isfinite(a.corrected_force_n)):
        a.corrected_force_n = None
        a.issues.append(Issue("invalid_force_zero", "Force subtraction overflowed; check the supplied offset", "error"))
        return False
    if method == "none":
        a.issues.append(Issue("force_zero_disabled", "Recorded force is used unchanged by explicit configuration/metadata", "warning"))
        return True
    a.issues.append(Issue("force_zero_applied", f"{method}: corrected force = recorded force - ({offset:.12g} N); acquired values preserved", "info"))
    if method == "strain_origin":
        r = a.force_reference
        a.issues.append(Issue("force_zero_at_strain_origin",
                             f"Force and strain share recorded displacement {r.displacement_mm:.12g} mm; offset {offset:.12g} N; scans {r.left_scan}/{r.right_scan}, interpolation fraction {r.fraction:.12g}", "info"))
        a.issues.append(Issue("relative_force_reference",
                             "Force/peak stress are increments above the load at the chosen strain origin; any real load there is subtracted. First-sample comparison is exported.", "warning"))
        return True
    if method == "first_sample":
        a.issues.append(Issue("force_zero_reference_assumed", "First recorded force is treated as the zero reference; an unloaded state or original preload cannot be recovered from this assumption"))
    finite = a.corrected_force_n[np.isfinite(a.corrected_force_n)]
    scale = float(np.ptp(finite)) if len(finite) else 0.0
    limit = max(settings["large_offset_absolute_n"], settings["large_offset_fraction"] * scale)
    if abs(offset) > limit:
        a.issues.append(Issue("large_force_zero_offset", f"Applied offset {offset:.6g} N exceeds review threshold {limit:.6g} N; check whether acquisition began loaded", "critical"))
    return True
