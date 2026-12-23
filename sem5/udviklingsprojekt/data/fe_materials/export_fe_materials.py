#!/usr/bin/env python3
"""Export provisional, constant-elastic-modulus material tables for KW_FE."""

import argparse
import csv
import math
from bisect import bisect_left
from collections import defaultdict
from pathlib import Path
from statistics import mean


PA_PER_MPA = 1_000_000
POISSON_RATIO = 0.30  # Inherited from KW_FE's example material.
STRAIN_POINTS_PER_UNIT = 1_000  # 0.001 equivalent plastic strain spacing.
RAPID_DROP_FRACTION = 0.08
RAPID_DROP_WINDOW_S = 1.0


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        yield from csv.DictReader(handle)


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle, lineterminator="\n").writerows(rows)


def group_key(row):
    return row["material"], float(row["temperature_setpoint_c"])


def before_rapid_drop(samples, peak_stress_mpa):
    """Keep the loading branch ahead of the first abrupt drop, if present."""
    start = 0
    threshold = RAPID_DROP_FRACTION * peak_stress_mpa
    for end in range(1, len(samples)):
        time_s, _, stress_mpa = samples[end]
        while start < end - 1 and time_s - samples[start][0] > RAPID_DROP_WINDOW_S:
            start += 1
        local_peak = max(range(start, end), key=lambda index: samples[index][2])
        if samples[local_peak][2] - stress_mpa >= threshold:
            return samples[:local_peak + 1], True
    return samples, False


def plastic_curve(specimen, samples, elastic_mpa):
    if not samples or not math.isclose(samples[-1][2], float(specimen["strength_mpa"])):
        raise ValueError(f"Missing or inconsistent peak sample for {specimen['specimen_id']}")
    if any(left[0] >= right[0] for left, right in zip(samples, samples[1:])):
        raise ValueError(f"Ambiguous time sequence for {specimen['specimen_id']}")

    loading, clipped = before_rapid_drop(samples, samples[-1][2])
    proof_strain = float(specimen["yield_strain_pct"]) / 100
    proof_stress = float(specimen["yield_stress_mpa"])

    # Estimate true stress assuming homogeneous extension at constant volume.
    # Rebase the model's plastic-strain coordinate to zero at the proof point.
    proof_true_stress = proof_stress * (1 + proof_strain)
    plastic_at_proof = math.log1p(proof_strain) - proof_true_stress / elastic_mpa
    strains = [0.0]
    stresses_mpa = [proof_true_stress]
    for _, apparent_strain, nominal_stress in loading:
        true_stress = nominal_stress * (1 + apparent_strain)
        plastic_strain = math.log1p(apparent_strain) - true_stress / elastic_mpa - plastic_at_proof
        if plastic_strain > strains[-1]:
            strains.append(plastic_strain)
            stresses_mpa.append(true_stress)
    if len(strains) == 1:
        raise ValueError(f"No usable post-proof loading for {specimen['specimen_id']}")
    return strains, stresses_mpa, clipped


def interpolate(strain, strains, stresses):
    right = bisect_left(strains, strain)
    if right == 0:
        return stresses[0]
    left = right - 1
    weight = (strain - strains[left]) / (strains[right] - strains[left])
    return stresses[left] + weight * (stresses[right] - stresses[left])


def export(results_dir, output_dir):
    moduli = defaultdict(dict)
    for row in read_csv(results_dir / "group_summary.csv"):
        if row["property"] == "modulus_mpa" and row["status"] == "available":
            material, temperature = group_key(row)
            moduli[material][temperature] = float(row["mean_mpa"]), int(row["valid_n"])
    if not moduli:
        raise ValueError("No available modulus groups in group_summary.csv")

    specimens = {
        row["run_uuid"]: row for row in read_csv(results_dir / "specimen_results.csv")
        if row["role"] == "study" and row["study_included_modulus"] == "True"
        and row["study_included_strength"] == "True" and row["yield_status"] == "found"
    }
    bounds = {}
    for run_id, row in specimens.items():
        if int(row["session_count"]) != 1:
            raise ValueError(f"Review the multiple sessions in {row['specimen_id']}")
        bounds[run_id] = int(row["yield_right_scan"]), int(row["peak_scan_index"])

    samples = defaultdict(list)
    for row in read_csv(results_dir / "normalized_curves.csv"):
        run_id = row["run_uuid"]
        if run_id in bounds and row["point_kind"] == "acquired":
            start, end = bounds[run_id]
            if start <= int(row["sample_index"]) <= end:
                samples[run_id].append((float(row["time_since_origin_s"]),
                                       float(row["strain_fraction"]), float(row["stress_mpa"])))

    plastic_groups = defaultdict(list)
    for run_id, specimen in specimens.items():
        material, temperature = group_key(specimen)
        modulus_rows = moduli[material]
        elastic_mpa = modulus_rows[min(modulus_rows)][0]
        strains, stresses_mpa, clipped = plastic_curve(specimen, samples[run_id], elastic_mpa)
        plastic_groups[material, temperature].append((strains, stresses_mpa, specimen["specimen_id"], clipped))

    summary = [["material", "temperature_setpoint_c", "apparent_modulus_mpa", "n_modulus",
                "initial_estimated_true_yield_stress_mpa", "n_hardening_specimens",
                "last_supported_plastic_strain", "last_fitted_grid_strain", "rapid_drop_cutoff_specimens"]]
    tables = {}
    for material, modulus_rows in sorted(moduli.items()):
        elastic_rows, plastic_rows = [], []
        fits = {}
        for temperature, (measured_mpa, n_modulus) in sorted(modulus_rows.items()):
            elastic_rows.append((measured_mpa * PA_PER_MPA, POISSON_RATIO, temperature))
            branches = plastic_groups[material, temperature]
            if not branches:
                raise ValueError(f"No approved proof-to-peak curves for {material} at {temperature:g} C")
            support = min(strains[-1] for strains, _, _, _ in branches)
            last_step = math.floor(support * STRAIN_POINTS_PER_UNIT)
            if last_step < 1:
                raise ValueError(f"Insufficient shared plastic strain for {material} at {temperature:g} C")
            fits[temperature] = [mean(interpolate(step / STRAIN_POINTS_PER_UNIT, strains, stresses)
                                      for strains, stresses, _, _ in branches)
                                 for step in range(last_step + 1)]
            clipped_ids = ", ".join(specimen_id for _, _, specimen_id, clipped in branches if clipped)
            summary.append((material, temperature, measured_mpa, n_modulus, fits[temperature][0],
                            len(branches), support, last_step / STRAIN_POINTS_PER_UNIT, clipped_ids))

        # A regular strain grid at all temperatures avoids fine-interval regularization.
        # Above each group's fitted range, hold its final stress constant.
        grid_size = max(map(len, fits.values()))
        for temperature, stresses in fits.items():
            for step in range(grid_size):
                stress_pa = stresses[min(step, len(stresses) - 1)] * PA_PER_MPA
                plastic_rows.append((f"{stress_pa:.9g}", step / STRAIN_POINTS_PER_UNIT, temperature))
        tables[material] = (elastic_rows, plastic_rows)

    for material, (elastic_rows, plastic_rows) in tables.items():
        destination = output_dir / material
        destination.mkdir(parents=True, exist_ok=True)
        write_csv(destination / "elasticFoamEST.csv", elastic_rows)
        write_csv(destination / "plasticFoamEST.csv", plastic_rows)
    write_csv(output_dir / "material_summary.csv", summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results_dir", type=Path, help="One foam-workflow analysis results folder")
    parser.add_argument("output_dir", type=Path, help="Destination for the CSV pairs and summary")
    args = parser.parse_args()
    try:
        export(args.results_dir, args.output_dir)
    except (OSError, KeyError, ValueError) as error:
        parser.exit(1, f"Export failed: {error}\n")
    print(f"Exported material tables to {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
