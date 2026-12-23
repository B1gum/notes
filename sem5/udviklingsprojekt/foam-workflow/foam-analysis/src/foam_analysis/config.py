from __future__ import annotations

import json
import math
import tomllib
import uuid
from pathlib import Path

import numpy as np

from .models import FoamError
from .palette import MATERIAL_COLORS


EXCLUDED_TEST_MODES = ("mark", "hide")
DEFAULT_YIELD_OFFSET_PCT = 0.2
LEGACY_MATERIAL_COLORS = {
    "PET": {"#167d8d"},
    "SAN": {"#bd8e00", "#004543"},
    "PVC": {"#805039", "#655a9f"},
}


DEFAULT_CONFIG = '''# All relative paths are resolved against this file's directory.
[paths]
inputs = {inputs}
output_dir = "results"

[geometry]
width_mm = 25.0
thickness_mm = 10.0
reference_length_mm = 50.0
overall_length_mm = 150.0
plate_length_mm = 25.0

[plan]
specimens_per_condition = 5
baseline_temperature_c = 25.0
PET = [25.0, 85.0, 150.0]
SAN = [25.0, 65.0, 110.0]
PVC = [25.0, 65.0, 110.0]

[force_zero]
# Make the chosen strain origin zero stress as well as zero strain.
method = "strain_origin"
large_offset_absolute_n = 5.0
large_offset_fraction = 0.05

[strain_alignment]
# Blank per-run plot_strain_shift_pct uses the fitted zero-stress intercept.
# A numeric metadata value replaces that shift: negative = left, positive = right.
method = "fit_intercept"
hide_negative_strain = true

[fit]
force_fraction_min = 0.05
force_fraction_max = 0.50
min_points = 20
min_span_pct = 0.20
min_r_squared = 0.995
sensitivity_fraction = 0.10

[yield]
# Uncomment to find the apparent offset yield point on every analysis.
# offset_pct = 0.2

[statistics]
confidence_level = 0.95
alpha = 0.05

[quality]
speed_relative_tolerance = 0.10
time_gap_factor = 3.0

[uncertainty]
# Bounds are not standard deviations: rectangular models use bound / sqrt(3).
width_bound_mm = 0.1
thickness_bound_mm = 0.1
reference_length_bound_mm = 0.1
# Correlation order: width, thickness, reference length. Identity is an assumption.
geometry_correlation = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
force_relative_bound = 0.006
force_min_n = 100.0
force_max_n = 10000.0
force_specification_verified = false
# "bounds" gives a coherent sensitivity envelope, not a confidence interval.
# "calibrated_gain" requires displacement_gain_standard_uncertainty_relative
# and displacement_calibration_verified = true, supported by calibration data.
displacement_mode = "bounds"
displacement_absolute_bound_mm = 0.008
displacement_relative_bound = 0.0005
displacement_calibration_verified = false

[uncertainty.temperature_bounds_c]
# Applicable at the stated setpoints only; no interpolation is assumed.
"65" = 0.5
"280" = 3.0

[plot]
# Keep excluded tests visible for review, or set to "hide".
excluded_tests = "mark"
{material_colors}

[source_overrides]
# Only needed for conflicting acquired data under one UUID.
# "run-uuid" = "full SHA256 of the chosen source archive"
'''


def default_text(inputs: list[str]) -> str:
    colors = "\n".join(f'{material} = "{color}"' for material, color in MATERIAL_COLORS.items())
    return DEFAULT_CONFIG.replace("{material_colors}", colors).replace("{inputs}", json.dumps(inputs, ensure_ascii=False))


def baseline_temperature(cfg: dict) -> float:
    plan = cfg["plan"]
    if "baseline_temperature_c" in plan:
        return plan["baseline_temperature_c"]
    # Preserve old, explicitly configured 20 C experiments. Never relabel metadata.
    common = set(plan["PET"]) & set(plan["SAN"]) & set(plan["PVC"])
    if 25.0 in common:
        return 25.0
    if 20.0 in common:
        return 20.0
    raise ValueError("Set plan.baseline_temperature_c to a temperature present for all materials")


def force_zero_settings(cfg: dict) -> dict:
    return {"method": "strain_origin", "large_offset_absolute_n": 5.0,
            "large_offset_fraction": 0.05} | cfg.get("force_zero", {})


def load_config(project: Path) -> dict:
    path = project / "project.toml"
    if not path.is_file():
        raise FoamError(f"No project.toml in {project}. Run 'foam init INPUT --project PROJECT' first.")
    try:
        cfg = tomllib.loads(path.read_text(encoding="utf-8-sig"))
        validate(cfg)
    except (ValueError, TypeError, KeyError, tomllib.TOMLDecodeError) as exc:
        raise FoamError(f"Invalid {path}: {exc}") from exc
    return cfg


def validate(c: dict) -> None:
    def number(value, label, positive=False):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{label} must be a finite number")
        if (positive and value <= 0) or (not positive and value < 0):
            raise ValueError(f"{label} must be {'positive' if positive else 'nonnegative'}")

    if not c["paths"]["inputs"] or not isinstance(c["paths"]["inputs"], list):
        raise ValueError("paths.inputs must be a nonempty array of paths")
    if not all(isinstance(p, str) and p.strip() for p in c["paths"]["inputs"]):
        raise ValueError("Each input path must be a nonempty string")
    if not isinstance(c["paths"]["output_dir"], str) or not c["paths"]["output_dir"].strip():
        raise ValueError("paths.output_dir must be a nonempty path")
    for k in ("width_mm", "thickness_mm", "reference_length_mm", "overall_length_mm", "plate_length_mm"):
        number(c["geometry"][k], f"geometry.{k}", True)
    n = c["plan"]["specimens_per_condition"]
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise ValueError("plan.specimens_per_condition must be a positive integer")
    baseline = baseline_temperature(c)
    number(baseline, "plan.baseline_temperature_c")
    c["plan"]["baseline_temperature_c"] = baseline
    for mat in ("PET", "SAN", "PVC"):
        ts = c["plan"][mat]
        if len(ts) != 3 or len(set(ts)) != 3 or baseline not in ts:
            raise ValueError(f"plan.{mat} must contain three distinct temperatures including baseline {baseline:g}")
        for t in ts:
            number(t, f"plan.{mat}")
    c["force_zero"] = force_zero_settings(c)
    z = c["force_zero"]
    if z["method"] not in ("first_sample", "none", "strain_origin"):
        raise ValueError("force_zero.method must be first_sample, strain_origin or none; manual offsets are per-run metadata")
    for k in ("large_offset_absolute_n", "large_offset_fraction"):
        number(z[k], f"force_zero.{k}")
    c["strain_alignment"] = {"method": "fit_intercept", "hide_negative_strain": True} | c.get("strain_alignment", {})
    alignment = c["strain_alignment"]
    if alignment["method"] not in ("fit_intercept", "none"):
        raise ValueError("strain_alignment.method must be fit_intercept or none; manual shifts are per-run metadata")
    if not isinstance(alignment["hide_negative_strain"], bool):
        raise ValueError("strain_alignment.hide_negative_strain must be true or false")
    plot = c.setdefault("plot", {})
    if not isinstance(plot, dict):
        raise ValueError("plot must be a table")
    if plot.setdefault("excluded_tests", "mark") not in EXCLUDED_TEST_MODES:
        raise ValueError("plot.excluded_tests must be mark or hide")
    for material, color in MATERIAL_COLORS.items():
        configured = plot.get(material, color)
        if not isinstance(configured, str):
            raise ValueError(f"plot.{material} must be a colour string")
        plot[material] = color if configured.lower() in LEGACY_MATERIAL_COLORS[material] else configured
    f = c["fit"]
    if not 0 <= f["force_fraction_min"] < f["force_fraction_max"] <= 1:
        raise ValueError("fit force fractions must satisfy 0 <= min < max <= 1")
    if isinstance(f["min_points"], bool) or not isinstance(f["min_points"], int) or f["min_points"] < 3:
        raise ValueError("fit.min_points must be an integer >= 3")
    number(f["min_span_pct"], "fit.min_span_pct", True)
    number(f["sensitivity_fraction"], "fit.sensitivity_fraction")
    if not 0 < f["min_r_squared"] <= 1:
        raise ValueError("fit.min_r_squared must be in (0, 1]")
    yield_config = c.setdefault("yield", {})
    if not isinstance(yield_config, dict):
        raise ValueError("yield must be a table")
    if "offset_pct" in yield_config:
        number(yield_config["offset_pct"], "yield.offset_pct", True)
    for k in ("confidence_level", "alpha"):
        if not 0 < c["statistics"][k] < 1:
            raise ValueError(f"statistics.{k} must be in (0, 1)")
    for k in ("speed_relative_tolerance", "time_gap_factor"):
        number(c["quality"][k], f"quality.{k}", True)
    u = c["uncertainty"]
    for k in ("width_bound_mm", "thickness_bound_mm", "reference_length_bound_mm",
              "force_relative_bound", "force_min_n", "displacement_absolute_bound_mm", "displacement_relative_bound"):
        number(u[k], f"uncertainty.{k}")
    number(u["force_max_n"], "uncertainty.force_max_n", True)
    if u["force_min_n"] >= u["force_max_n"]:
        raise ValueError("force_min_n must be less than force_max_n")
    r = np.asarray(u["geometry_correlation"], dtype=float)
    if (r.shape != (3, 3) or not np.isfinite(r).all() or not np.allclose(r, r.T)
            or not np.allclose(np.diag(r), 1) or np.min(np.linalg.eigvalsh(r)) < -1e-10):
        raise ValueError("geometry_correlation must be a symmetric positive-semidefinite 3x3 correlation matrix")
    for k in ("force_specification_verified", "displacement_calibration_verified"):
        if not isinstance(u[k], bool):
            raise ValueError(f"uncertainty.{k} must be true or false")
    if u["displacement_mode"] not in ("bounds", "calibrated_gain"):
        raise ValueError("displacement_mode must be bounds or calibrated_gain")
    if u["displacement_mode"] == "calibrated_gain":
        number(u["displacement_gain_standard_uncertainty_relative"], "displacement_gain_standard_uncertainty_relative")
        if not u["displacement_calibration_verified"]:
            raise ValueError("calibrated_gain requires displacement_calibration_verified = true")
    for t, a in u["temperature_bounds_c"].items():
        if not math.isfinite(float(t)):
            raise ValueError("temperature bound keys must be finite temperatures")
        number(a, f"temperature_bounds_c.{t}")
    if not isinstance(c.get("source_overrides", {}), dict):
        raise ValueError("source_overrides must be a UUID-to-archive-SHA256 table")
    overrides = {}
    for key, value in c.get("source_overrides", {}).items():
        canonical = str(uuid.UUID(key.strip().strip("{}")))
        if not isinstance(value, str) or len(value) != 64 or any(ch not in "0123456789abcdefABCDEF" for ch in value):
            raise ValueError("source_overrides values must be full 64-character archive SHA256 strings")
        overrides[canonical] = value.lower()
    c["source_overrides"] = overrides


def input_paths(cfg: dict, project: Path) -> list[Path]:
    return [(project / p).resolve() if not Path(p).is_absolute() else Path(p).resolve()
            for p in cfg["paths"]["inputs"]]
