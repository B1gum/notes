from __future__ import annotations

from itertools import combinations
import math

import numpy as np
from scipy import stats

from .models import Analysis
from .config import baseline_temperature

PROPERTIES = ("modulus_mpa", "strength_mpa")
MATERIALS = ("PET", "SAN", "PVC")


def mean_ci_half_width(sd: float | np.ndarray, n: int, confidence_level: float) -> float | np.ndarray:
    """Return the Student-t half-width for a mean with at least two observations."""
    return stats.t.ppf((1 + confidence_level) / 2, df=n - 1) * (sd / math.sqrt(n))


def group_values(aa: list[Analysis], mat: str, temperature: float, prop: str) -> list[Analysis]:
    return [a for a in aa if a.metadata["role"] == "study" and a.eligible(prop) and a.metadata["material"] == mat
            and a.metadata["temperature_setpoint_c"] == temperature]


def summaries(aa: list[Analysis], cfg: dict) -> list[dict]:
    rows = []
    for mat in MATERIALS:
        for temperature in sorted(cfg["plan"][mat]):
            study = [a for a in aa if a.metadata["role"] == "study" and a.metadata["material"] == mat
                     and a.metadata["temperature_setpoint_c"] == temperature]
            for prop in PROPERTIES:
                short = "modulus" if prop == "modulus_mpa" else "strength"
                chosen = group_values(aa, mat, temperature, prop)
                values = np.array([a.value(prop) for a in chosen], dtype=float)
                n = len(values)
                row = dict(material=mat, temperature_setpoint_c=temperature, property=prop, unit="MPa",
                           planned_n=cfg["plan"]["specimens_per_condition"], imported_study_n=len(study), valid_n=n,
                           pending_n=sum(a.metadata[short+"_status"] == "pending" for a in study),
                           excluded_n=sum(a.metadata[short+"_status"] == "exclude" for a in study),
                           blocked_n=sum(a.metadata[short+"_status"] == "include" and not a.eligible(prop) for a in study),
                           mean_mpa=float(values.mean()) if n else None, sd_mpa=None, sem_mpa=None,
                           ci_low_mpa=None, ci_high_mpa=None, degrees_of_freedom=n-1 if n >= 2 else None,
                           confidence_level=cfg["statistics"]["confidence_level"], interval_kind="specimen_sampling",
                           status="missing" if not n else "single_specimen" if n == 1 else "available")
                if n >= 2:
                    sd = float(values.std(ddof=1)); sem = sd/math.sqrt(n)
                    half = mean_ci_half_width(sd, n, cfg["statistics"]["confidence_level"])
                    row.update(sd_mpa=sd, sem_mpa=sem, ci_low_mpa=row["mean_mpa"]-half, ci_high_mpa=row["mean_mpa"]+half)
                rows.append(row)
    return rows


def holm(pvalues: list[float | None]) -> list[float | None]:
    """Keep the entire planned family, padding unavailable hypotheses with p=1."""
    ps = np.array([1. if p is None or not math.isfinite(p) else p for p in pvalues])
    order = np.argsort(ps, kind="stable")
    adjusted = np.empty(len(ps))
    adjusted[order] = np.minimum(1., np.maximum.accumulate(ps[order] * np.arange(len(ps), 0, -1)))
    return [float(adjusted[i]) if p is not None and math.isfinite(p) else None for i, p in enumerate(pvalues)]


def comparisons(aa: list[Analysis], cfg: dict) -> list[dict]:
    plan = []
    baseline = baseline_temperature(cfg)
    for mat in MATERIALS:
        for t in sorted(v for v in cfg["plan"][mat] if v != baseline):
            plan.append(("temperature_vs_baseline", mat, t, mat, baseline))
    for m1, m2 in combinations(MATERIALS, 2):
        for t in sorted(set(cfg["plan"][m1]) & set(cfg["plan"][m2])):
            plan.append(("matched_temperature_material", m1, t, m2, t))
    rows = []
    for prop in PROPERTIES:
        for kind, m1, t1, m2, t2 in plan:
            x = np.array([a.value(prop) for a in group_values(aa, m1, t1, prop)], dtype=float)
            y = np.array([a.value(prop) for a in group_values(aa, m2, t2, prop)], dtype=float)
            row = dict(property=prop, contrast_kind=kind, material_a=m1, temperature_a_c=t1,
                       material_b=m2, temperature_b_c=t2, n_a=len(x), n_b=len(y),
                       difference_a_minus_b_mpa=float(x.mean()-y.mean()) if len(x) and len(y) else None,
                       ci_low_mpa=None, ci_high_mpa=None, statistic=None, degrees_of_freedom=None,
                       p_unadjusted=None, p_holm=None, reject_holm=None,
                       family="all_planned_primary_pairwise", family_size=len(plan)*len(PROPERTIES),
                       confidence_level=cfg["statistics"]["confidence_level"], ci_adjustment="none",
                       status="insufficient_specimens", method="two-sided Welch t-test")
            if len(x) >= 2 and len(y) >= 2:
                vx, vy = x.var(ddof=1)/len(x), y.var(ddof=1)/len(y)
                if vx + vy == 0:
                    row["status"] = "zero_variance"
                else:
                    result = stats.ttest_ind(x, y, equal_var=False, alternative="two-sided")
                    df = (vx+vy)**2 / (vx*vx/(len(x)-1) + vy*vy/(len(y)-1))
                    half = stats.t.ppf((1+cfg["statistics"]["confidence_level"])/2, df) * math.sqrt(vx+vy)
                    d = row["difference_a_minus_b_mpa"]
                    row.update(ci_low_mpa=d-half, ci_high_mpa=d+half, statistic=float(result.statistic),
                               degrees_of_freedom=float(df), p_unadjusted=float(result.pvalue), status="available")
            rows.append(row)
    for row, adjusted in zip(rows, holm([r["p_unadjusted"] for r in rows])):
        row["p_holm"] = adjusted
        row["reject_holm"] = adjusted < cfg["statistics"]["alpha"] if adjusted is not None else None
    return rows


def temperature_models(aa: list[Analysis], cfg: dict) -> tuple[list[dict], dict]:
    rows, details = [], {}
    for mat in MATERIALS:
        for prop in PROPERTIES:
            chosen = [a for a in aa if a.metadata["role"] == "study" and a.eligible(prop) and a.metadata["material"] == mat]
            measured = bool(chosen) and all(a.metadata["temperature_measured_c"] is not None for a in chosen)
            key = "temperature_measured_c" if measured else "temperature_setpoint_c"
            x = np.array([a.metadata[key] for a in chosen], dtype=float)
            y = np.array([a.value(prop) for a in chosen], dtype=float)
            levels = len({a.metadata["temperature_setpoint_c"] for a in chosen})
            row = dict(material=mat, property=prop, n=len(x), nominal_temperature_levels=levels,
                       temperature_basis="measured_chamber" if measured else "nominal_consistent_fallback",
                       intercept_mpa=None, slope_mpa_per_c=None, r_squared=None, residual_sd_mpa=None,
                       intercept_se_mpa=None, slope_se_mpa_per_c=None, degrees_of_freedom=None,
                       temperature_min_c=float(x.min()) if len(x) else None,
                       temperature_max_c=float(x.max()) if len(x) else None,
                       confidence_level=cfg["statistics"]["confidence_level"],
                       interpretation="descriptive_linear_model; band conditional on entered temperatures",
                       status="insufficient_data", extrapolation="disabled")
            if len(x) >= 3 and levels >= 2 and np.ptp(x) > 0:
                xm = float(x.mean()); ssx = float(np.sum((x-xm)**2))
                slope = float(np.sum((x-xm)*(y-y.mean())) / ssx)
                intercept = float(y.mean()-slope*xm)
                residual = y - intercept - slope*x
                df = len(x)-2; s2 = float(np.sum(residual**2) / df)
                syy = float(np.sum((y-y.mean())**2))
                row.update(intercept_mpa=intercept, slope_mpa_per_c=slope,
                           r_squared=1-float(np.sum(residual**2))/syy if syy else None,
                           residual_sd_mpa=math.sqrt(s2), slope_se_mpa_per_c=math.sqrt(s2/ssx),
                           intercept_se_mpa=math.sqrt(s2*(1/len(x)+xm*xm/ssx)), degrees_of_freedom=df,
                           status="available" if levels == 3 else "partial_temperature_design")
                grid = np.linspace(x.min(), x.max(), 150)
                mean = intercept + slope*grid
                half = stats.t.ppf((1+cfg["statistics"]["confidence_level"])/2, df) * np.sqrt(s2*(1/len(x)+(grid-xm)**2/ssx))
                details[(mat, prop)] = dict(x=x, y=y, residual=residual, grid=grid, mean=mean,
                                           low=mean-half, high=mean+half, analyses=chosen)
            rows.append(row)
    return rows, details
