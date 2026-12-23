"""Partial metrology budgets; deterministic sensitivities are kept distinct."""
from __future__ import annotations

from itertools import product
import math

import numpy as np

from .models import Analysis, Issue

BUDGET_FIELDS = ["run_uuid", "specimen_id", "role", "property", "component", "kind", "status",
                 "input_bound", "input_standard_uncertainty", "input_unit", "distribution", "shared_group",
                 "contribution_standard_uncertainty_mpa", "variance_contribution_mpa2",
                 "sensitivity_low_mpa", "sensitivity_high_mpa", "source", "note"]


def budget(a: Analysis, cfg: dict) -> list[dict]:
    u, g = cfg["uncertainty"], cfg["geometry"]
    dimensions = np.array([g["width_mm"], g["thickness_mm"], g["reference_length_mm"]])
    bounds = np.array([u["width_bound_mm"], u["thickness_bound_mm"], u["reference_length_bound_mm"]])
    standard = bounds/math.sqrt(3.)
    correlation = np.array(u["geometry_correlation"], dtype=float)
    rows = []
    for prop in ("modulus_mpa", "strength_mpa"):
        value = a.value(prop)
        if value is None:
            continue

        def add(component, kind="standard_uncertainty", status="specified_assumption", **kwargs):
            row = dict(run_uuid=a.run.uuid, specimen_id=a.metadata["specimen_id"], role=a.metadata["role"],
                       property=prop, component=component, kind=kind, status=status)
            row.update(kwargs); rows.append(row)
            return row

        coeff = np.array([-1/dimensions[0], -1/dimensions[1], 1/dimensions[2] if prop == "modulus_mpa" else 0.]) * value
        signed_contributions = coeff * standard
        geometry_variance = float(signed_contributions @ correlation @ signed_contributions)
        total_variance = max(geometry_variance, 0.)
        for j, name in enumerate(("width", "thickness", "reference_length")):
            if prop == "strength_mpa" and j == 2:
                continue
            add(name, input_bound=float(bounds[j]), input_standard_uncertainty=float(standard[j]), input_unit="mm",
                distribution="rectangular", shared_group="common_nominal_geometry",
                contribution_standard_uncertainty_mpa=abs(float(signed_contributions[j])),
                variance_contribution_mpa2=float(signed_contributions[j]**2), source="user dimensional bounds",
                note="Common nominal-geometry component; does not shrink with specimen count")
        covariance = geometry_variance - float(signed_contributions @ signed_contributions)
        add("geometry_covariance", kind="covariance_term", variance_contribution_mpa2=covariance,
            shared_group="common_nominal_geometry", source="configured geometry_correlation",
            note="Signed covariance term; included once in partial combined variance")
        if prop == "modulus_mpa" and a.fit:
            forces = a.range_check_force_n[a.fit.indices]
            force_ok = np.min(forces) >= u["force_min_n"] and np.max(forces) <= u["force_max_n"]
        else:
            force_ok = a.peak_index is not None and u["force_min_n"] <= a.range_check_force_n[a.peak_index] <= u["force_max_n"]
        fu = abs(value) * u["force_relative_bound"]/math.sqrt(3.) if force_ok else None
        add("force_scale", status=("calibration_verified" if u["force_specification_verified"] else "provisional_specification") if force_ok else "outside_stated_range",
            input_bound=u["force_relative_bound"], input_unit="relative", distribution="rectangular",
            input_standard_uncertainty=u["force_relative_bound"]/math.sqrt(3.) if force_ok else None,
            contribution_standard_uncertainty_mpa=fu, variance_contribution_mpa2=fu*fu if fu is not None else None,
            shared_group="common_force_scale", source="reported ±0.6% force specification / configured range",
            note="One shared scale effect, not independent noise at each scan; blank outside stated range")
        if fu is not None:
            total_variance += fu*fu
        if a.force_reference is not None:
            add("shared_origin_selection", kind="unquantified_limitation", status="unknown",
                source="chosen strain origin and adjacent acquired loading samples",
                note="Origin selection and interpolation uncertainty are unquantified. Force is a load increment; range checks retain the provisional first-sample load estimate, not the increment. A real load at the origin is removed.")
        if a.force_zero_method != "none":
            offset_u = a.metadata.get("force_offset_standard_uncertainty_n")
            if prop == "strength_mpa":
                contribution = offset_u / (g["width_mm"] * g["thickness_mm"]) if offset_u is not None else None
                add("force_zero_offset", kind="standard_uncertainty" if contribution is not None else "unquantified_limitation",
                    status="user_supplied_standard_uncertainty" if contribution is not None else "unknown",
                    input_standard_uncertainty=offset_u, input_unit="N",
                    contribution_standard_uncertainty_mpa=contribution,
                    variance_contribution_mpa2=contribution**2 if contribution is not None else None,
                    shared_group="per_run_force_reference", source=f"{a.force_zero_method}; subtracted offset {a.force_offset_n:g} N",
                    note="Applied correction is not proof of an unloaded state. Optional offset uncertainty is assumed independent of the other entered components; not inferred from one scan.")
                if contribution is not None:
                    total_variance += contribution**2
            else:
                add("force_zero_offset", kind="method_dependency", status="fixed_window_slope_invariant",
                    input_unit="N", source=f"{a.force_zero_method}; subtracted offset {a.force_offset_n:g} N",
                    note="A constant vertical offset cancels in a free-intercept slope for fixed points, but can change automatic force-fraction interval selection. Initial physical preload is unknown.")
        if prop == "modulus_mpa" and a.fit:
            if u["displacement_mode"] == "calibrated_gain":
                du = abs(value)*u["displacement_gain_standard_uncertainty_relative"]
                total_variance += du*du
                add("displacement_gain", status="calibration_verified",
                    input_standard_uncertainty=u["displacement_gain_standard_uncertainty_relative"], input_unit="relative",
                    distribution="calibration_standard_uncertainty", shared_group="common_displacement_gain",
                    contribution_standard_uncertainty_mpa=du, variance_contribution_mpa2=du*du,
                    source="user supplied verified gain calibration")
            else:
                xx = a.session.displacement_mm[a.fit.indices]
                span = float(np.max(xx)-np.min(xx))
                e0 = max(u["displacement_absolute_bound_mm"], u["displacement_relative_bound"]*abs(float(np.min(xx))))
                e1 = max(u["displacement_absolute_bound_mm"], u["displacement_relative_bound"]*abs(float(np.max(xx))))
                # Linear endpoint-error interpolation is a coherent affine error over the fit window.
                # It changes slope rather than averaging pointwise errors away.
                scales = [1+(b-a0)/span for a0, b in product((-e0, e0), (-e1, e1))] if span > 0 else [0.]
                if min(scales) <= 0:
                    low = high = None; status = "unbounded_at_this_span"
                    a.issues.append(Issue("displacement_bound_exceeds_fit_span", "Displacement error bounds can reverse/collapse this fit span; envelope is unbounded", "critical", "modulus"))
                else:
                    values = [value] + [value/s for s in scales]
                    low, high, status = min(values), max(values), "provisional_bound_envelope"
                a.uncertainty.update(displacement_low_mpa=low, displacement_high_mpa=high)
                add("displacement_endpoint_sensitivity", kind="sensitivity_envelope", status=status,
                    input_unit="mm", sensitivity_low_mpa=low, sensitivity_high_mpa=high,
                    shared_group="coherent_displacement_error", source="provisional Criterion displacement specification",
                    note="Endpoint limits max(absolute bound, relative bound × |recorded displacement|); not a confidence interval")
            add("fit_interval_sensitivity", kind="sensitivity_envelope", status="method_sensitivity",
                sensitivity_low_mpa=a.fit.interval_low_mpa, sensitivity_high_mpa=a.fit.interval_high_mpa,
                source="deterministic ±10% fit-bound perturbations / configured fraction",
                note="Method sensitivity, not a sampling CI or standard uncertainty")
            add("material_modulus_interpretation", kind="unquantified_limitation", status="unknown",
                source="crosshead measurement with 50 mm reference", note="Shoulders, fixtures, adhesive, alignment, and slip are unquantified; apparent modulus is not a validated intrinsic modulus")
        temp = a.metadata["temperature_setpoint_c"]
        tb = next((v for t, v in u["temperature_bounds_c"].items() if temp is not None and float(t) == temp), None)
        add("chamber_temperature", kind="temperature_sensitivity", status="specified_at_setpoint" if tb is not None else "unknown",
            input_bound=tb, input_standard_uncertainty=tb/math.sqrt(3.) if tb is not None else None,
            input_unit="degC", distribution="rectangular" if tb is not None else "unknown",
            shared_group=f"chamber_condition_{temp}", source="stated chamber accuracy points / explicit user bounds",
            note="No interpolation between accuracy points; local property sensitivity filled only if a temperature model exists")
        add("specimen_core_temperature", kind="unquantified_limitation", status="unknown",
            source="chamber measurement and heating duration", note="Chamber accuracy does not bound specimen lag or gradients")
        add("zero_preload_history", kind="unquantified_limitation", status="unknown",
            source="recorded signals and applied force-reference correction retained",
            note="A force reference can be subtracted; unknown physical preload and deformation before acquisition are not recovered. Crosshead displacement is not shifted.")
        partial = math.sqrt(total_variance)
        a.uncertainty[prop + "_partial_standard_uncertainty_mpa"] = partial
        add("partial_combined", status="partial", contribution_standard_uncertainty_mpa=partial,
            variance_contribution_mpa2=total_variance, source="known geometry/covariance, in-range force, and verified displacement gain if supplied",
            note="Partial measurement budget for the stated apparent quantity, including an explicitly supplied independent offset uncertainty if applicable. Does not include sensitivity envelopes, sampling scatter, or unknown effects; never a complete material-property interval")
    return rows


def add_temperature_sensitivity(rows: list[dict], analyses: list[Analysis], models: list[dict]) -> None:
    by_id = {a.run.uuid: a for a in analyses}
    slopes = {(m["material"], m["property"]): m["slope_mpa_per_c"] for m in models}
    for row in rows:
        if row["component"] != "chamber_temperature" or row.get("input_standard_uncertainty") is None:
            continue
        a = by_id[row["run_uuid"]]
        slope = slopes.get((a.metadata["material"], row["property"]))
        if slope is not None:
            row["contribution_standard_uncertainty_mpa"] = abs(slope) * row["input_standard_uncertainty"]
            row["note"] += "; |fitted slope| × u(T), kept outside the partial instrument/geometry total"
