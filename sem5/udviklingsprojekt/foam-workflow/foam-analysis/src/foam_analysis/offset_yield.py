from __future__ import annotations

import numpy as np

from .models import Analysis, OffsetYieldPoint


def find_offset_yield(a: Analysis, cfg: dict, offset_pct: float) -> tuple[OffsetYieldPoint | None, str]:
    """Find the first bracketed crossing on the loading branch after the fit."""
    fit, session = a.fit, a.session
    if fit is None or session is None or a.peak_index is None or a.corrected_force_n is None:
        return None, "no_modulus_fit"

    geometry = cfg["geometry"]
    length = geometry["reference_length_mm"]
    area = geometry["width_mm"] * geometry["thickness_mm"]
    strain = session.displacement_mm / length
    stress = a.corrected_force_n / area
    start = int(fit.indices[-1])
    end = a.peak_index
    # Include the contiguous maximum-load plateau so the first maximum does
    # not truncate a perfectly plastic loading curve before its proof point.
    while end + 1 < len(stress) and stress[end + 1] == stress[a.peak_index]:
        end += 1

    offset = offset_pct / 100
    with np.errstate(over="ignore", invalid="ignore"):
        difference = stress - (fit.modulus_mpa * (strain - offset) + fit.intercept_mpa)
    if not np.isfinite(difference[start]):
        return None, "invalid_offset_line"
    if difference[start] <= 0:
        return None, "at_or_below_offset_line_at_fit_end"

    steps = np.diff(session.time_s)
    positive_steps = steps[np.isfinite(steps) & (steps > 0)]
    gap_limit = cfg["quality"]["time_gap_factor"] * np.median(positive_steps) if len(positive_steps) else 0.
    for left in range(start, end):
        right = left + 1
        dt = steps[left]
        dx = strain[right] - strain[left]
        if not (np.isfinite(difference[right]) and 0 < dt <= gap_limit and dx >= -1e-9 / length):
            return None, "loading_interrupted"
        if difference[right] > 0:
            continue
        if dx <= 0:
            return None, "loading_interrupted"
        fraction = float(difference[left] / (difference[left] - difference[right]))
        reference = a.force_reference
        if reference is not None:
            origin_scan = reference.left_scan + reference.fraction
            if left + fraction < origin_scan:
                return None, "crossing_precedes_strain_origin"
        proof_strain = float(strain[left] + fraction * dx)
        proof_stress = float(stress[left] + fraction * (stress[right] - stress[left]))
        if proof_stress <= 0:
            return None, "nonpositive_proof_stress"
        return OffsetYieldPoint(proof_strain, proof_stress, left, right, fraction), "found"

    return None, "no_crossing_on_loading_branch"
