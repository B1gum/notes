#!/usr/bin/env python3
"""Create Figure 8: tensile-test procedure timeline.

The diagram is intentionally schematic. It records the documented sequence and
the material-specific heating periods without inventing a measured temperature
history for the foam specimens.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Circle, FancyBboxPatch, FancyArrowPatch


OUT = Path(__file__).resolve().parent

# Colours chosen to match the report's dark AU-blue headings and the material
# identification colours used in Table 3.1.
BLUE = "#003E6B"
BLUE_DARK = "#002B4A"
BLUE_LIGHT = "#EAF2F7"
INK = "#1F2933"
MUTED = "#52606D"
GRID = "#D7E1E8"
PAPER = "#FFFFFF"
SAN = "#E6B84A"
PET = "#2A9D8F"
PVC = "#9A6A4F"
BODY_FS = 7.8
LINE_SPACING = 1.10


def box(ax, x, y, w, h, text, *, fc=PAPER, ec=BLUE, lw=1.35,
        text_color=INK, fontsize=BODY_FS, weight="normal", radius=0.08,
        z=3, linespacing=LINE_SPACING):
    patch = FancyBboxPatch(
        (x, y), w, h,
        boxstyle=f"round,pad=0.045,rounding_size={radius}",
        facecolor=fc, edgecolor=ec, linewidth=lw, zorder=z,
    )
    ax.add_patch(patch)
    ax.text(
        x + w / 2, y + h / 2, text,
        ha="center", va="center", color=text_color,
        fontsize=fontsize, fontweight=weight,
        linespacing=linespacing, zorder=z + 1,
    )
    return patch


def arrow(ax, start, end, *, color=BLUE, lw=1.35, rad=0.0, style="-|>", z=2,
          linestyle="-"):
    ax.add_patch(FancyArrowPatch(
        start, end, arrowstyle=style, mutation_scale=11,
        linewidth=lw, color=color, connectionstyle=f"arc3,rad={rad}",
        linestyle=linestyle, zorder=z,
    ))


def label(ax, x, y, text, *, color=BLUE, fontsize=8.2, weight="bold", ha="left"):
    ax.text(x, y, text, ha=ha, va="center", color=color,
            fontsize=fontsize, fontweight=weight, zorder=5)


def create_figure(output_pdf: Path, output_png: Path) -> None:
    fig, ax = plt.subplots(figsize=(10.6, 4.55), dpi=220)
    fig.patch.set_facecolor(PAPER)
    ax.set_facecolor(PAPER)
    ax.set_xlim(0, 10.6)
    ax.set_ylim(0, 4.55)
    ax.axis("off")

    # Section labels and dashed separators between the three overarching
    # stages.  The separators are behind all process elements.
    label(ax, 0.25, 4.22, "1  CONDITIONING", fontsize=8.5)
    ax.plot([0.25, 2.02], [4.08, 4.08], color=GRID, lw=1.0, zorder=1)
    label(ax, 2.32, 4.22, "2  HEATING", fontsize=8.5)
    ax.plot([2.32, 5.30], [4.08, 4.08], color=GRID, lw=1.0, zorder=1)
    label(ax, 5.72, 4.22, "3  MOUNTING AND LOADING", fontsize=8.5)
    ax.plot([5.72, 10.35], [4.08, 4.08], color=GRID, lw=1.0, zorder=1)
    for x in (2.15, 5.50):
        ax.plot([x, x], [0.18, 4.00], color=GRID, lw=1.1,
                linestyle=(0, (4, 3)), zorder=1)

    # Main sequence, arranged as a compact two-row process so that labels stay
    # readable when the PDF is included at approximately text width.
    box(ax, 0.25, 2.83, 1.76, 0.88,
        "Condition specimens\n20 °C; 40–60 % RH\n> 48 h",
        fc=BLUE_LIGHT, weight="bold")
    box(ax, 2.25, 2.83, 1.76, 0.88,
        "Place flat in chamber\nunattached and away\nfrom the heat source",
        fc=BLUE_LIGHT)
    arrow(ax, (2.01, 3.27), (2.23, 3.27))

    # Temperature branch. This is a process choice, not a measured thermal
    # trace. The filled dot makes the origin of both branch lines explicit.
    box(ax, 4.25, 3.06, 1.05, 0.55,
        "25 °C\nreference",
        fc="#F5F7F9", ec=MUTED, lw=1.1)
    box(ax, 4.25, 2.28, 1.05, 0.55,
        "Elevated\ntest",
        fc="#FFF8E8", ec=SAN, lw=1.1, weight="bold")
    ax.text(4.78, 3.88, "Temperature selection", ha="center", va="bottom",
            fontsize=7.8, color=BLUE, fontweight="bold")
    ax.add_patch(Circle((4.10, 3.27), 0.075, facecolor=BLUE,
                        edgecolor=BLUE, zorder=5))
    arrow(ax, (4.01, 3.27), (4.03, 3.27), color=BLUE, lw=1.35)
    arrow(ax, (4.17, 3.27), (4.23, 3.36), color=BLUE, lw=1.25, rad=0.05)
    arrow(ax, (4.17, 3.27), (4.23, 2.53), color=BLUE, lw=1.25, rad=-0.05)
    dwell_note = ax.text(5.72, 3.08,
            "Minimum unrestrained dwell\n"
            "SAN 4 min   ·   PET 8 min   ·   PVC 11 min\n"
            "repeat after chamber recovery for each specimen",
            ha="left", va="center", fontsize=BODY_FS, color=INK,
            bbox=dict(boxstyle="round,pad=0.26", facecolor="#FFF8E8",
                      edgecolor=GRID, linewidth=0.9), zorder=4)
    arrow(ax, (5.30, 2.55), (5.62, 3.00), color=SAN, lw=1.2, rad=-0.08)

    # Lower row: mounting and loading. The dotted recovery note is intentionally
    # qualitative because no fixed recovery time was reported.
    box(ax, 5.62, 1.48, 1.43, 0.88,
        "Mount the reinforced ends\nand align the specimen\nwith the loading axis",
        fc=BLUE_LIGHT, weight="bold", fontsize=7.45)
    box(ax, 7.25, 1.48, 1.43, 0.88,
        "Wait for chamber\nrecovery before the\nsetpoint check",
        fc="#F5F7F9", ec=MUTED, lw=1.1)
    box(ax, 8.88, 1.48, 1.43, 0.88,
        "Check chamber:\nwithin ±2 °C\nbefore preload",
        fc=BLUE_LIGHT, weight="bold")

    # The post-check actions are deliberately shown as ordered substeps.
    box(ax, 5.62, 0.27, 1.43, 0.72,
        "Manual zeroing\nforce + displacement\n(some runs only)",
        fc="#F5F7F9", ec=MUTED, lw=1.1)
    box(ax, 7.25, 0.27, 1.43, 0.72,
        "Apply\n0.5 N preload",
        fc="#F1F7F5", ec=PET, lw=1.1, weight="bold")
    box(ax, 8.88, 0.27, 1.43, 0.72,
        "Load at 5 mm/min\nuntil fracture or\ntest failure",
        fc="#F7F1ED", ec=PVC, lw=1.1, weight="bold")

    # Correctly positioned arrows for the lower row.
    # Both temperature branches converge at the mounting step. These arrows
    # have visible endpoints at the branch boxes and the mounting box.
    arrow(ax, (5.30, 3.33), (5.52, 2.55), color=BLUE, lw=1.15, rad=-0.12)
    arrow(ax, (5.30, 2.55), (5.52, 2.55), color=BLUE, lw=1.15)
    arrow(ax, (5.56, 2.55), (5.62, 2.20), color=BLUE, lw=1.15, rad=-0.06)
    arrow(ax, (7.07, 1.92), (7.23, 1.92))
    arrow(ax, (8.70, 1.92), (8.86, 1.92))
    arrow(ax, (7.07, 0.63), (7.23, 0.63))
    arrow(ax, (8.70, 0.63), (8.86, 0.63))

    # Connect the temperature check to the ordered zeroing/preload/loading
    # substeps.
    arrow(ax, (6.34, 1.46), (6.34, 1.03), color=MUTED, lw=1.1)
    arrow(ax, (7.97, 1.46), (7.97, 1.03), color=MUTED, lw=1.1)
    arrow(ax, (9.60, 1.46), (9.60, 1.03), color=MUTED, lw=1.1)

    ax.set_position([0.015, 0.015, 0.97, 0.96])
    fig.savefig(output_pdf, bbox_inches="tight", pad_inches=0.04)
    fig.savefig(output_png, dpi=300, bbox_inches="tight", pad_inches=0.04)
    plt.close(fig)


if __name__ == "__main__":
    create_figure(OUT / "figure8_tensile_test_procedure.pdf",
                  OUT / "figure8_tensile_test_procedure.png")

