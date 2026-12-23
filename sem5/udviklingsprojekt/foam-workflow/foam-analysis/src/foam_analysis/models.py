from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np


class FoamError(Exception):
    """An actionable input, configuration, or analysis error."""


@dataclass
class Issue:
    code: str
    message: str
    severity: str = "warning"
    property: str = "run"
    session: str = ""
    sample_index: int | None = None


@dataclass
class Session:
    key: str
    time_s: np.ndarray
    displacement_mm: np.ndarray
    force_n: np.ndarray
    raw: np.ndarray
    signals: list[dict[str, str]]
    columns: dict[str, int]


@dataclass
class Source:
    archive: str
    archive_sha256: str
    internal_path: str
    schema_version: str
    curve_sha256: str
    settings: dict[str, Any] = field(default_factory=dict)
    reference: dict[str, float] = field(default_factory=dict)


@dataclass
class Variant:
    digest: str
    sessions: list[Session]
    issues: list[Issue]
    sources: list[Source]


@dataclass
class Run:
    uuid: str
    name: str
    date: str
    variants: list[Variant]
    selected: int | None = 0
    selection_message: str = ""

    @property
    def variant(self) -> Variant | None:
        return self.variants[self.selected] if self.selected is not None else None

    @property
    def sources(self) -> list[Source]:
        return [s for v in self.variants for s in v.sources]


@dataclass
class Catalog:
    runs: dict[str, Run] = field(default_factory=dict)
    issues: list[tuple[str, Issue]] = field(default_factory=list)
    archives: dict[str, str] = field(default_factory=dict)


@dataclass
class Fit:
    indices: np.ndarray
    origin: str
    modulus_mpa: float
    stiffness_n_per_mm: float
    intercept_mpa: float
    r_squared: float
    residual_rmse_mpa: float
    slope_se_diagnostic_mpa: float
    strain_min: float
    strain_max: float
    interval_low_mpa: float | None = None
    interval_high_mpa: float | None = None


@dataclass
class ForceReference:
    displacement_mm: float
    force_n: float
    time_s: float
    left_scan: int
    right_scan: int
    fraction: float
    strain_shift_pct: float
    strain_method: str
    first_sample_force_n: float


@dataclass(frozen=True)
class OffsetYieldPoint:
    strain_fraction: float
    stress_mpa: float
    left_scan: int
    right_scan: int
    interpolation_fraction: float


@dataclass
class Analysis:
    run: Run
    metadata: dict[str, Any]
    issues: list[Issue]
    fit: Fit | None = None
    peak_index: int | None = None
    peak_force_n: float | None = None
    strength_mpa: float | None = None
    strain_at_peak: float | None = None
    observed_speed_mm_min: float | None = None
    eligible_modulus: bool = False
    eligible_strength: bool = False
    uncertainty: dict[str, Any] = field(default_factory=dict)
    corrected_force_n: np.ndarray | None = None
    force_zero_method: str = ""
    force_offset_n: float | None = None
    force_reference: ForceReference | None = None
    yield_point: OffsetYieldPoint | None = None
    yield_status: str = ""

    @property
    def session(self) -> Session | None:
        v = self.run.variant
        return v.sessions[0] if v and len(v.sessions) == 1 else None

    @property
    def range_check_force_n(self) -> np.ndarray | None:
        # A plotted load increment is not the physical load used for instrument
        # range checks. Retain the existing first-sample estimate in shared mode.
        if self.force_reference is not None and self.session is not None:
            return self.session.force_n - self.force_reference.first_sample_force_n
        return self.corrected_force_n

    def value(self, prop: str) -> float | None:
        if prop == "modulus_mpa":
            return self.fit.modulus_mpa if self.fit else None
        return self.strength_mpa

    def eligible(self, prop: str) -> bool:
        return self.eligible_modulus if prop == "modulus_mpa" else self.eligible_strength
