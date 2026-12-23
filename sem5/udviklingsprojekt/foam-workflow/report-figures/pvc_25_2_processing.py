#!/usr/bin/env python3
"""Create the improved PVC_25_2 raw-to-aligned processing figure.

The script uses the frozen v0.2.18 workflow exports and writes three standalone
vector PDFs, with matching PNG previews:
  (a) recorded force and force referenced to the selected common origin;
  (b) the aligned apparent stress-strain curve with the elastic fit,
      0.2 percent offset line and proof point;
  (c) the enlarged low-strain construction.

Example:
    python figure11_pvc252_processing.py \
        --curves /path/to/curves.csv \
        --results /path/to/specimen_results.csv \
        --output-dir output/figure11
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


AU_BLUE = "#003E6B"
AU_BLUE_DARK = "#002E50"
AU_BLUE_LIGHT = "#6E9AB8"
CURVE = "#6E3F1E"
GREY = "#6B737A"
GRID = "#D9DEE2"
WHITE = "#FFFFFF"


def configure_fonts() -> None:
    mpl.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": [
                "Libertinus Sans",
                "Aptos",
                "Arial",
                "DejaVu Sans",
            ],
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "axes.labelcolor": AU_BLUE,
            "xtick.color": AU_BLUE,
            "ytick.color": AU_BLUE,
            "axes.edgecolor": "#9AA4AA",
            "axes.linewidth": 0.8,
            "savefig.facecolor": WHITE,
        }
    )


def find_default(path: str | None, names: list[str]) -> Path:
    if path:
        candidate = Path(path).expanduser().resolve()
        if not candidate.exists():
            raise FileNotFoundError(candidate)
        return candidate
    for name in names:
        candidate = Path(name)
        if candidate.exists():
            return candidate.resolve()
    raise FileNotFoundError(
        "Could not locate the required CSV. Pass its path explicitly with the "
        "corresponding command-line option."
    )


def load_data(curves_path: Path, results_path: Path) -> tuple[pd.DataFrame, pd.Series]:
    curves = pd.read_csv(curves_path)
    results = pd.read_csv(results_path)
    curves = curves[curves["specimen_id"].eq("PVC_25_2")].copy()
    matches = results[results["specimen_id"].eq("PVC_25_2")]
    if curves.empty or matches.empty:
        raise ValueError("PVC_25_2 was not found in the supplied workflow exports.")
    if len(matches) != 1:
        raise ValueError(f"Expected one PVC_25_2 result row, found {len(matches)}.")
    result = matches.iloc[0]
    curves = curves.sort_values("sample_index").reset_index(drop=True)
    return curves, result


def style_axes(ax):
    ax.grid(True, color=GRID, linewidth=0.55, alpha=0.85)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(labelsize=7.1, length=3, width=0.7)
    ax.xaxis.label.set_size(7.7)
    ax.yaxis.label.set_size(7.7)


def make_figure(curves_path: Path, results_path: Path, output_dir: Path) -> list[tuple[Path, Path]]:
    configure_fonts()
    curves, result = load_data(curves_path, results_path)
    output_dir.mkdir(parents=True, exist_ok=True)

    displacement = curves["displacement_mm"].to_numpy()
    recorded_force = curves["recorded_force_n"].to_numpy()
    referenced_force = curves["force_n"].to_numpy()
    strain_pct = curves["plot_strain_fraction"].to_numpy() * 100.0
    stress = curves["stress_mpa"].to_numpy()
    fit_mask = curves["fit_member"].astype(bool).to_numpy()

    fit_x = strain_pct[fit_mask]
    fit_y = stress[fit_mask]
    fit_slope, fit_intercept = np.polyfit(fit_x, fit_y, 1)

    proof_strain = float(result["yield_strain_pct"])
    proof_stress = float(result["yield_stress_mpa"])
    offset_pct = float(result["yield_offset_pct"])
    origin_displacement = float(result["force_reference_displacement_mm"])
    origin_force = float(result["force_offset_n"])
    modulus = float(result["modulus_mpa"])
    r_squared = float(result["fit_r_squared"])

    def finish(fig, stem: str) -> tuple[Path, Path]:
        pdf_path = output_dir / f"{stem}.pdf"
        png_path = output_dir / f"{stem}.png"
        fig.savefig(pdf_path, bbox_inches="tight", pad_inches=0.045)
        fig.savefig(png_path, dpi=300, bbox_inches="tight", pad_inches=0.045)
        plt.close(fig)
        return pdf_path, png_path

    outputs: list[tuple[Path, Path]] = []

    # (a) Raw machine coordinates and the common origin.
    fig, ax_raw = plt.subplots(figsize=(3.55, 3.05), dpi=160)
    fig.subplots_adjust(left=0.18, right=0.98, top=0.79, bottom=0.19)
    fig.text(0.18, 0.965, "PVC_25_2 · PVC at 25 °C", ha="left", va="top", color=AU_BLUE, fontsize=9.0, fontweight="bold")
    ax_raw.set_title("(a) Recorded force and origin", loc="left", color=AU_BLUE, fontsize=8.1, fontweight="bold", pad=8)
    ax_raw.plot(displacement, recorded_force, color=GREY, linewidth=1.15, linestyle="--", label="Recorded force")
    ax_raw.plot(displacement, referenced_force, color=CURVE, linewidth=1.65, label="Force increment from origin")
    ax_raw.axvline(origin_displacement, color=AU_BLUE_LIGHT, linewidth=0.9, linestyle=":")
    ax_raw.axhline(0, color="#8E969C", linewidth=0.65)
    ax_raw.scatter([origin_displacement], [0], s=22, facecolor=WHITE, edgecolor=AU_BLUE, linewidth=1.0, zorder=5)
    ax_raw.text(
        0.57,
        0.16,
        "common origin:\n$u_0$ = %.3f mm; $F_0$ = %.3f N" % (origin_displacement, origin_force),
        transform=ax_raw.transAxes,
        color=AU_BLUE,
        fontsize=6.25,
        ha="left",
        va="bottom",
        bbox={"boxstyle": "round,pad=0.22", "facecolor": WHITE, "edgecolor": "#D4DCE2", "alpha": 0.95},
    )
    ax_raw.set_xlabel("Recorded crosshead displacement (mm)")
    ax_raw.set_ylabel("Force (N)")
    ax_raw.set_xlim(-0.15, 6.25)
    ax_raw.set_ylim(-35, 340)
    ax_raw.legend(
        loc="upper left",
        bbox_to_anchor=(0.0, 0.99),
        frameon=False,
        fontsize=6.0,
        handlelength=2.1,
        labelspacing=0.3,
    )
    style_axes(ax_raw)
    outputs.append(finish(fig, "figure11a_pvc252_recorded_origin"))

    # (b) Aligned apparent stress-strain curve and extraction construction.
    fig, ax_aligned = plt.subplots(figsize=(3.75, 3.05), dpi=160)
    fig.subplots_adjust(left=0.18, right=0.98, top=0.79, bottom=0.19)
    fig.text(0.18, 0.965, "PVC_25_2 · PVC at 25 °C", ha="left", va="top", color=AU_BLUE, fontsize=9.0, fontweight="bold")
    ax_aligned.set_title("(b) Aligned apparent stress-strain", loc="left", color=AU_BLUE, fontsize=8.1, fontweight="bold", pad=8)
    ax_aligned.plot(strain_pct, stress, color=CURVE, linewidth=1.7, label="Aligned curve")
    ax_aligned.scatter(fit_x, fit_y, s=4, color=AU_BLUE, alpha=0.58, zorder=4, label="Selected fit points")

    fit_line_x = np.linspace(fit_x.min() - 0.05, fit_x.max() + 0.15, 80)
    offset_x = np.linspace(offset_pct, 7.3, 160)
    ax_aligned.plot(
        fit_line_x,
        fit_slope * fit_line_x + fit_intercept,
        color=AU_BLUE,
        linewidth=1.15,
        linestyle="-.",
        label=f"Elastic fit ($E_{{app}}$ = {modulus:.2f} MPa)",
    )
    ax_aligned.plot(
        offset_x,
        fit_slope * (offset_x - offset_pct) + fit_intercept,
        color=GREY,
        linewidth=1.05,
        linestyle="--",
        label=f"{offset_pct:.1f}% offset line",
    )
    ax_aligned.scatter([proof_strain], [proof_stress], s=28, facecolor=WHITE, edgecolor=AU_BLUE, linewidth=1.1, zorder=6, label=f"Proof point = {proof_stress:.3f} MPa")
    ax_aligned.axvline(0, color=AU_BLUE_LIGHT, linewidth=0.75, linestyle=":")
    ax_aligned.axhline(0, color="#8E969C", linewidth=0.65)
    ax_aligned.annotate(
        f"proof point: {proof_strain:.2f}%, {proof_stress:.3f} MPa",
        xy=(proof_strain, proof_stress),
        xytext=(6.3, 0.25),
        color=AU_BLUE,
        fontsize=6.25,
        ha="left",
        va="bottom",
        bbox={"boxstyle": "round,pad=0.22", "facecolor": WHITE, "edgecolor": "none", "alpha": 0.9},
        arrowprops={"arrowstyle": "-", "color": AU_BLUE, "linewidth": 0.7},
    )
    ax_aligned.text(
        0.98,
        0.97,
        f"$E_{{app}}$ = {modulus:.2f} MPa; $R^2$ = {r_squared:.5f}",
        transform=ax_aligned.transAxes,
        ha="right",
        va="top",
        fontsize=6.1,
        color=AU_BLUE,
        bbox={"boxstyle": "round,pad=0.22", "facecolor": WHITE, "edgecolor": "none", "alpha": 0.85},
    )
    ax_aligned.set_xlabel("Aligned apparent strain (%)")
    ax_aligned.set_ylabel("Stress increment (MPa)")
    ax_aligned.set_xlim(-0.25, 11.2)
    ax_aligned.set_ylim(-0.17, 1.36)
    style_axes(ax_aligned)
    outputs.append(finish(fig, "figure11b_pvc252_aligned_stress_strain"))

    # (c) Dedicated low-strain panel.
    fig, ax_zoom = plt.subplots(figsize=(7.2, 2.85), dpi=160)
    fig.subplots_adjust(left=0.11, right=0.99, top=0.78, bottom=0.23)
    fig.text(0.11, 0.965, "PVC_25_2 · PVC at 25 °C", ha="left", va="top", color=AU_BLUE, fontsize=9.0, fontweight="bold")
    ax_zoom.set_title("(c) Low-strain construction", loc="left", color=AU_BLUE, fontsize=8.1, fontweight="bold", pad=8)
    ax_zoom.plot(strain_pct, stress, color=CURVE, linewidth=1.65, label="Aligned curve")
    ax_zoom.scatter(fit_x, fit_y, s=7, color=AU_BLUE, alpha=0.68, zorder=4, label="Selected fit points")
    ax_zoom.plot(fit_line_x, fit_slope * fit_line_x + fit_intercept, color=AU_BLUE, linewidth=1.15, linestyle="-.", label="Elastic fit")
    ax_zoom.plot(offset_x, fit_slope * (offset_x - offset_pct) + fit_intercept, color=GREY, linewidth=1.05, linestyle="--", label=f"{offset_pct:.1f}% offset line")
    ax_zoom.axvline(0, color=AU_BLUE_LIGHT, linewidth=0.75, linestyle=":")
    ax_zoom.axhline(0, color="#8E969C", linewidth=0.65)
    ax_zoom.set_xlim(-0.15, 3.45)
    ax_zoom.set_ylim(-0.045, 0.66)
    ax_zoom.set_xlabel("Aligned apparent strain (%)")
    ax_zoom.set_ylabel("Stress increment (MPa)")
    ax_zoom.legend(
        loc="upper left",
        bbox_to_anchor=(0.01, 0.98),
        frameon=False,
        fontsize=6.1,
        ncol=3,
        handlelength=2.0,
        columnspacing=1.4,
    )
    style_axes(ax_zoom)
    outputs.append(finish(fig, "figure11c_pvc252_low_strain"))
    return outputs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--curves", help="Path to the workflow curves.csv export")
    parser.add_argument("--results", help="Path to the workflow specimen_results.csv export")
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()

    curves = find_default(args.curves, ["curves.csv"])
    results = find_default(args.results, ["specimen_results.csv"])
    outputs = make_figure(curves, results, args.output_dir)
    for pdf_path, png_path in outputs:
        print(f"Wrote {pdf_path}")
        print(f"Wrote {png_path}")


if __name__ == "__main__":
    main()
