#!/usr/bin/env python3
"""Plot post-yield mean curves from the frozen foam-analysis CSV."""

import argparse
import csv
from collections import defaultdict
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    groups = defaultdict(list)
    with args.csv.open(newline="") as handle:
        for row in csv.DictReader(handle):
            key = row["material"], float(row["temperature_setpoint_c"])
            groups[key].append((float(row["apparent_strain_pct"]),
                                float(row["mean_stress_mpa"]),
                                int(row["n_specimens"])))

    if len(groups) != 9:
        raise ValueError(f"Expected nine material–temperature groups, found {len(groups)}")

    colors = ("#245899", "#e19a20", "#ac3a52")
    fig, axes = plt.subplots(3, 1, figsize=(7.1, 7.1), sharex=True, constrained_layout=True)
    limits = {"PET": (0, 0.88), "SAN": (0, 1.91), "PVC": (0, 1.28)}
    labels = {"PET": "PET80", "SAN": "SAN M80", "PVC": "PVC200"}

    for ax, material in zip(axes, ("PET", "SAN", "PVC")):
        temperatures = sorted(t for m, t in groups if m == material)
        for index, temperature in enumerate(temperatures):
            points = np.asarray(groups[(material, temperature)])
            if len(set(points[:, 2])) != 1:
                raise ValueError(f"Contributor count changes within {material} {temperature} °C")
            n = int(points[0, 2])
            x = np.linspace(points[0, 0], points[-1, 0], 1200)
            y = np.interp(x, points[:, 0], points[:, 1])
            ax.plot(x, y, color=colors[index], linewidth=1.9,
                    label=f"{temperature:g} °C (n={n})")
            ax.plot([x[0], x[-1]], [y[0], y[-1]], linestyle="none", marker="o",
                    markersize=3.0, color=colors[index])

        ax.set_ylim(*limits[material])
        ax.set_xlim(0, 95)
        ax.grid(axis="both", color="#e4e6e9", linewidth=0.6)
        ax.set_axisbelow(True)
        ax.set_title(labels[material], loc="left", fontsize=10, weight="bold", pad=4)
        ax.legend(loc="lower right", fontsize=8.2, frameon=True, facecolor="white",
                  edgecolor="#dddddd", framealpha=0.95)
        ax.spines[["top", "right"]].set_visible(False)

    fig.supylabel("Mean stress increment (MPa)", fontsize=10)
    axes[-1].set_xlabel("Aligned apparent crosshead strain (%)", fontsize=10)
    axes[-1].set_xticks(np.arange(0, 96, 10))
    fig.savefig(args.output, metadata={"Title": "Representative post-yield mean curves"})


if __name__ == "__main__":
    main()
