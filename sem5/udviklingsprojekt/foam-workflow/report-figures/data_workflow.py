#!/usr/bin/env python3
"""Create the data-handling and quality-control workflow figure.

Outputs, written beside this script by default:
    figure10_data_workflow.pdf  Vector figure for LaTeX
    figure10_data_workflow.png  Raster preview/export

The diagram is intentionally schematic. It contains no specimen counts and does
not imply that physically rejected attempts were represented in the archive.
"""

from __future__ import annotations

import argparse
import textwrap
from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle


# Colours selected to sit close to the report's Aarhus-blue visual language.
AU_BLUE = "#003E6B"
AU_BLUE_DARK = "#002E50"
BLUE_FILL = "#EAF2F8"
BLUE_FILL_DARK = "#D7E7F2"
TEAL = "#008C95"
TEAL_FILL = "#E7F5F3"
ORANGE = "#E69F00"
ORANGE_FILL = "#FFF4D9"
GREY = "#5C6670"
TEXT = "#17212B"


def configure_fonts() -> None:
    """Use a clean sans-serif matching the diagrams already used in the report."""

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
            "savefig.facecolor": "white",
        }
    )


def add_box(
    ax,
    x: float,
    y: float,
    width: float,
    height: float,
    text: str,
    *,
    facecolor: str = BLUE_FILL,
    edgecolor: str = AU_BLUE,
    linewidth: float = 1.0,
    linestyle: str = "-",
    fontsize: float = 7.2,
    weight: str = "normal",
    radius: float = 0.018,
    textcolor: str = TEXT,
    zorder: int = 3,
):
    patch = FancyBboxPatch(
        (x, y),
        width,
        height,
        boxstyle=f"round,pad=0.006,rounding_size={radius}",
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=linewidth,
        linestyle=linestyle,
        transform=ax.transAxes,
        clip_on=False,
        zorder=zorder,
    )
    ax.add_patch(patch)
    ax.text(
        x + width / 2,
        y + height / 2,
        text,
        ha="center",
        va="center",
        color=textcolor,
        fontsize=fontsize,
        fontweight=weight,
        linespacing=1.12,
        transform=ax.transAxes,
        zorder=zorder + 1,
    )
    return patch


def add_arrow(ax, start, end, *, color=AU_BLUE, lw=1.0, style="-|>", mutation=10, zorder=2):
    arrow = FancyArrowPatch(
        start,
        end,
        arrowstyle=style,
        mutation_scale=mutation,
        linewidth=lw,
        color=color,
        transform=ax.transAxes,
        clip_on=False,
        zorder=zorder,
        connectionstyle="arc3,rad=0",
    )
    ax.add_patch(arrow)
    return arrow


def add_stage(ax, x: float, title: str, number: str, width: float = 0.17) -> None:
    ax.text(
        x,
        0.965,
        f"{number}  {title.upper()}",
        ha="left",
        va="top",
        color=AU_BLUE_DARK,
        fontsize=7.3,
        fontweight="bold",
        transform=ax.transAxes,
    )
    ax.plot(
        [x, x + width],
        [0.925, 0.925],
        color=AU_BLUE,
        linewidth=0.8,
        transform=ax.transAxes,
        clip_on=False,
    )


def make_figure(output_dir: Path) -> tuple[Path, Path]:
    configure_fonts()
    output_dir.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(7.25, 4.25), dpi=160)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    fig.subplots_adjust(left=0.015, right=0.985, top=0.985, bottom=0.035)

    # Five aligned stages keep the figure readable at report-column width.
    xs = [0.035, 0.228, 0.421, 0.614, 0.807]
    stage_w = 0.158
    add_stage(ax, xs[0], "Acquire", "1", stage_w)
    add_stage(ax, xs[1], "Identify", "2", stage_w)
    add_stage(ax, xs[2], "Process", "3", stage_w)
    add_stage(ax, xs[3], "Review", "4", stage_w)
    add_stage(ax, xs[4], "Export", "5", stage_w)

    # Main recorded-data path.
    main_y = 0.655
    main_h = 0.155
    main_text = [
        ".tsproj archives\nXML metadata +\nHDF5 signals",
        "UUID, archive hash,\nacquisition digest",
        "Apparent stress-strain\nfit + common origin",
        "Group review +\nproperty decisions",
        "CSV summaries,\nfigures + FE tables",
    ]
    for x, text in zip(xs, main_text):
        add_box(
            ax,
            x,
            main_y,
            stage_w,
            main_h,
            text,
            facecolor=BLUE_FILL,
            edgecolor=AU_BLUE,
            fontsize=7.0,
        )
    for i in range(len(xs) - 1):
        add_arrow(
            ax,
            (xs[i] + stage_w + 0.006, main_y + main_h / 2),
            (xs[i + 1] - 0.006, main_y + main_h / 2),
            color=AU_BLUE,
            lw=1.0,
            mutation=9,
        )

    # Stage 1/2: archive identity, duplicate grouping and conflicts.
    add_box(
        ax,
        xs[0],
        0.455,
        stage_w,
        0.115,
        "Read time, force and\ndisplacement channels",
        facecolor=BLUE_FILL_DARK,
        edgecolor=AU_BLUE,
        fontsize=6.9,
    )
    add_arrow(
        ax,
        (xs[0] + stage_w / 2, 0.655),
        (xs[0] + stage_w / 2, 0.575),
        color=AU_BLUE,
        lw=0.85,
        mutation=8,
    )

    add_box(
        ax,
        xs[1],
        0.455,
        stage_w,
        0.115,
        "Same UUID +\nsame data:\ngroup duplicate records",
        facecolor=TEAL_FILL,
        edgecolor=TEAL,
        fontsize=6.7,
    )
    add_box(
        ax,
        xs[1],
        0.325,
        stage_w,
        0.095,
        "Conflicting data:\nblock until\nsource selected",
        facecolor=ORANGE_FILL,
        edgecolor=ORANGE,
        fontsize=6.45,
    )
    add_arrow(
        ax,
        (xs[1] + stage_w / 2, main_y),
        (xs[1] + stage_w / 2, 0.575),
        color=AU_BLUE,
        lw=0.85,
        mutation=8,
    )
    add_arrow(
        ax,
        (xs[1] + stage_w / 2, 0.455),
        (xs[1] + stage_w / 2, 0.420),
        color=ORANGE,
        lw=0.75,
        mutation=7,
    )
    # Processing detail: automatic selection with explicit manual overrides.
    add_box(
        ax,
        xs[2],
        0.455,
        stage_w,
        0.115,
        "Automatic fit search\n5-50% of peak force\nR2 flag if needed",
        facecolor=BLUE_FILL_DARK,
        edgecolor=AU_BLUE,
        fontsize=6.55,
    )
    add_box(
        ax,
        xs[2],
        0.325,
        stage_w,
        0.095,
        "Manual fit bounds or\nstrain-origin shift",
        facecolor=ORANGE_FILL,
        edgecolor=ORANGE,
        fontsize=6.45,
    )
    add_arrow(
        ax,
        (xs[2] + stage_w / 2, main_y),
        (xs[2] + stage_w / 2, 0.575),
        color=AU_BLUE,
        lw=0.85,
        mutation=8,
    )
    add_arrow(
        ax,
        (xs[2] + stage_w / 2, 0.455),
        (xs[2] + stage_w / 2, 0.420),
        color=ORANGE,
        lw=0.75,
        mutation=7,
    )
    add_box(
        ax,
        xs[2],
        0.205,
        stage_w,
        0.082,
        "Qualified manual repairs:\nPET_87_2; SAN_110_2",
        facecolor=ORANGE_FILL,
        edgecolor=ORANGE,
        fontsize=6.35,
    )
    add_arrow(
        ax,
        (xs[2] + stage_w / 2, 0.325),
        (xs[2] + stage_w / 2, 0.287),
        color=ORANGE,
        lw=0.75,
        mutation=7,
    )

    # Review stage: two property-specific decisions rather than one generic keep/drop.
    add_box(
        ax,
        xs[3],
        0.455,
        stage_w,
        0.115,
        "Review curves, fit, origin,\nproof point and fracture",
        facecolor=BLUE_FILL_DARK,
        edgecolor=AU_BLUE,
        fontsize=6.55,
    )
    add_arrow(
        ax,
        (xs[3] + stage_w / 2, main_y),
        (xs[3] + stage_w / 2, 0.575),
        color=AU_BLUE,
        lw=0.85,
        mutation=8,
    )
    add_box(
        ax,
        xs[3],
        0.325,
        stage_w,
        0.095,
        "Retain / exclude\nmodulus result",
        facecolor=TEAL_FILL,
        edgecolor=TEAL,
        fontsize=6.65,
    )
    add_box(
        ax,
        xs[3],
        0.205,
        stage_w,
        0.095,
        "Retain / exclude\npeak-stress result",
        facecolor=TEAL_FILL,
        edgecolor=TEAL,
        fontsize=6.65,
    )
    add_arrow(
        ax,
        (xs[3] + stage_w / 2, 0.455),
        (xs[3] + stage_w / 2, 0.420),
        color=TEAL,
        lw=0.75,
        mutation=7,
    )
    add_arrow(
        ax,
        (xs[3] + stage_w / 2, 0.325),
        (xs[3] + stage_w / 2, 0.300),
        color=TEAL,
        lw=0.75,
        mutation=7,
    )

    # Export stage detail.
    add_box(
        ax,
        xs[4],
        0.455,
        stage_w,
        0.115,
        "Group means,\nrepresentative curves\nand uncertainty outputs",
        facecolor=TEAL_FILL,
        edgecolor=TEAL,
        fontsize=6.55,
    )
    add_arrow(
        ax,
        (xs[4] + stage_w / 2, main_y),
        (xs[4] + stage_w / 2, 0.575),
        color=TEAL,
        lw=0.85,
        mutation=8,
    )
    add_box(
        ax,
        xs[4],
        0.325,
        stage_w,
        0.095,
        "Material tables\nprepared for FE analysis",
        facecolor=TEAL_FILL,
        edgecolor=TEAL,
        fontsize=6.55,
    )
    add_arrow(
        ax,
        (xs[4] + stage_w / 2, 0.455),
        (xs[4] + stage_w / 2, 0.420),
        color=TEAL,
        lw=0.75,
        mutation=7,
    )
    ax.text(
        xs[4] + stage_w / 2,
        0.285,
        "curves.csv and\nspecimen_results.csv",
        ha="center",
        va="top",
        color=GREY,
        fontsize=6.1,
        transform=ax.transAxes,
    )

    # Legend for the three remaining workflow categories.
    legend_y = 0.075
    ax.add_patch(
        Rectangle(
            (0.035, legend_y - 0.014),
            0.70,
            0.082,
            facecolor="white",
            edgecolor="#D4DCE2",
            linewidth=0.55,
            transform=ax.transAxes,
            zorder=0,
        )
    )
    ax.text(
        0.052,
        legend_y + 0.046,
        "Recorded analysis path",
        color=AU_BLUE_DARK,
        fontsize=6.45,
        fontweight="bold",
        va="center",
        transform=ax.transAxes,
    )
    ax.text(
        0.295,
        legend_y + 0.046,
        "Human review / correction",
        color=ORANGE,
        fontsize=6.45,
        fontweight="bold",
        va="center",
        transform=ax.transAxes,
    )
    ax.text(
        0.565,
        legend_y + 0.046,
        "Retained output",
        color=TEAL,
        fontsize=6.45,
        fontweight="bold",
        va="center",
        transform=ax.transAxes,
    )
    ax.plot([0.052, 0.085], [legend_y + 0.018, legend_y + 0.018], color=AU_BLUE, lw=1.7, transform=ax.transAxes)
    ax.plot([0.295, 0.328], [legend_y + 0.018, legend_y + 0.018], color=ORANGE, lw=1.7, transform=ax.transAxes)
    ax.plot([0.565, 0.598], [legend_y + 0.018, legend_y + 0.018], color=TEAL, lw=1.7, transform=ax.transAxes)

    pdf_path = output_dir / "figure10_data_workflow.pdf"
    png_path = output_dir / "figure10_data_workflow.png"
    fig.savefig(pdf_path, bbox_inches="tight", pad_inches=0.04)
    fig.savefig(png_path, dpi=300, bbox_inches="tight", pad_inches=0.04)
    plt.close(fig)
    return pdf_path, png_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Directory for the PDF and PNG outputs (default: script directory).",
    )
    args = parser.parse_args()
    pdf_path, png_path = make_figure(args.output_dir)
    print(f"Wrote {pdf_path}")
    print(f"Wrote {png_path}")


if __name__ == "__main__":
    main()
