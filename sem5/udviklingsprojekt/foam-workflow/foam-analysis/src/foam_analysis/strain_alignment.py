"""Display coordinates for slack correction; acquired and fitted coordinates stay intact."""
from __future__ import annotations

from dataclasses import dataclass
import math

from .models import Analysis


@dataclass(frozen=True)
class StrainAlignment:
    shift_pct: float | None
    method: str
    provisional: bool = False

    @property
    def aligned(self) -> bool:
        return self.shift_pct is not None and self.method in ("manual", "fit_intercept", "first_recorded")

    @property
    def shift_fraction(self) -> float:
        return self.shift_pct / 100. if self.shift_pct is not None else 0.

    @property
    def description(self) -> str:
        if self.method == "invalid_override":
            return "Unaligned: invalid plot_strain_shift_pct"
        if self.method == "unavailable":
            return "Unaligned: no usable fit or manual strain shift"
        if self.method == "none":
            return "Recorded strain (alignment disabled)"
        source = {"manual": "manual", "first_recorded": "first recorded; fitted origin unavailable"}.get(self.method, "fit intercept")
        if self.provisional:
            source += "; fit under review"
        return f"Strain shift: {self.shift_pct:+.4g}% ({source})"


def strain_alignment(a: Analysis, cfg: dict) -> StrainAlignment:
    """Positive shifts move right; manual values replace the automatic shift.

    For stress = E * recorded_strain + b, the zero-stress intercept is -b/E.
    Subtracting that origin means adding b/E to the recorded strain. The fixed
    reference length is not changed, nor are fit membership, slope, force or peaks.
    """
    if a.force_reference is not None:
        r = a.force_reference
        return StrainAlignment(r.strain_shift_pct, r.strain_method,
                               r.strain_method == "fit_intercept" and not a.eligible_modulus)
    if any(i.code == "invalid_metadata" and i.property == "plot" for i in a.issues):
        return StrainAlignment(None, "invalid_override")
    manual = a.metadata.get("plot_strain_shift_pct")
    if manual is not None and manual != "":
        try:
            shift = float(manual)
        except (TypeError, ValueError):
            return StrainAlignment(None, "invalid_override")
        return StrainAlignment(shift, "manual") if math.isfinite(shift) else StrainAlignment(None, "invalid_override")
    if cfg.get("strain_alignment", {}).get("method", "fit_intercept") == "none":
        return StrainAlignment(0., "none")
    fit = a.fit
    if fit and math.isfinite(fit.modulus_mpa) and fit.modulus_mpa > 0 and math.isfinite(fit.intercept_mpa):
        shift = 100. * fit.intercept_mpa / fit.modulus_mpa
        if math.isfinite(shift):
            return StrainAlignment(shift, "fit_intercept", not a.eligible_modulus)
    return StrainAlignment(None, "unavailable")
