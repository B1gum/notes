from __future__ import annotations

from collections import defaultdict
import re
import textwrap
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import patheffects
from matplotlib.lines import Line2D
from matplotlib.patches import ConnectionPatch
from matplotlib.ticker import MaxNLocator
from matplotlib.transforms import offset_copy
import numpy as np

from . import __version__
from .force_zero import normalized_curve
from .models import Analysis
from .palette import AU_DARK_BLUE, AU_DARK_GRAY, AU_DARK_YELLOW, AU_GRAY, AU_YELLOW
from .post_yield import PostYieldMean, PostYieldTrace
from .statistics import MATERIALS, PROPERTIES, group_values, mean_ci_half_width
from .strain_alignment import StrainAlignment, strain_alignment


INK = AU_DARK_BLUE
MUTED = AU_DARK_GRAY
EXCLUDED = AU_GRAY
MATERIAL_MARKERS = {"PET": "o", "SAN": "s", "PVC": "D"}
CURVE_MARKERS = ("o", "s", "^", "D", "v", "P", "X", "<", ">", "*")
PLOT_STYLE = {
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "text.color": INK,
    "text.usetex": False,
    "axes.labelcolor": INK,
    "axes.labelpad": 7,
    "axes.titlesize": 11,
    "axes.titleweight": "semibold",
    "axes.titlepad": 10,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.edgecolor": AU_GRAY,
    "axes.linewidth": .65,
    "axes.axisbelow": True,
    "axes.grid": True,
    "axes.grid.axis": "y",
    "grid.color": AU_GRAY,
    "grid.alpha": .23,
    "grid.linewidth": .55,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "xtick.labelsize": 9,
    "ytick.labelsize": 9,
    "figure.titlesize": 13,
    "figure.titleweight": "semibold",
    "legend.fontsize": 9,
    "legend.frameon": False,
    "savefig.facecolor": "white",
    "pdf.fonttype": 42,
    "svg.hashsalt": f"foam-analysis-{__version__}",
}


def slug(value) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value)).strip("._")[:80] or "run"


def save(fig, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path.parent/f"{path.name}.pdf", bbox_inches="tight", metadata={"Creator": f"foam-analysis {__version__}", "CreationDate": None, "ModDate": None})
    fig.savefig(path.parent/f"{path.name}.svg", bbox_inches="tight", metadata={"Creator": f"foam-analysis {__version__}", "Date": None})
    plt.close(fig)


def contrasting_edge(color: str) -> str:
    return AU_DARK_YELLOW if color.upper() == AU_YELLOW else color


def trace_outline(color: str, width: float) -> list:
    edge = contrasting_edge(color)
    if edge == color:
        return []
    return [patheffects.Stroke(linewidth=width + .6, foreground=edge), patheffects.Normal()]


def property_name(prop: str, analyses: list[Analysis]) -> str:
    if prop == "modulus_mpa":
        return "Apparent tensile modulus"
    references = {a.force_reference is not None for a in analyses}
    if references == {True}:
        return "Peak stress increment"
    if len(references) == 2:
        return "Peak stress"
    return "Tensile strength"


def specimen_name(a: Analysis) -> str:
    return a.metadata["specimen_id"] or a.run.name or a.run.uuid[:8]


def review_status(a: Analysis, prop: str) -> str:
    decision = a.metadata[prop.removesuffix("_mpa") + "_status"]
    if a.eligible(prop):
        return "included"
    if decision == "exclude":
        return "excluded"
    if decision == "include":
        return "blocked" if a.metadata["role"] == "study" else "outside study"
    return "pending"


def review_label(a: Analysis) -> str:
    return f"Modulus {review_status(a, 'modulus_mpa')} · strength {review_status(a, 'strength_mpa')}"


def fully_excluded(a: Analysis) -> bool:
    return (not any(a.eligible(prop) for prop in PROPERTIES)
            and any(review_status(a, prop) == "excluded" for prop in PROPERTIES))


def strain_limits(ax, cfg: dict, aligned: bool) -> None:
    if aligned and cfg.get("strain_alignment", {}).get("hide_negative_strain", True):
        upper = ax.get_xlim()[1]
        ax.set_xlim(0., max(upper, .1))


def draw_offset_yield(ax, a: Analysis, offset_pct: float, shift: float) -> None:
    fit = a.fit
    offset_zero = offset_pct / 100 - fit.intercept_mpa / fit.modulus_mpa
    x_min, x_max = ax.get_xlim()
    x_max = min(x_max, (offset_zero + ax.get_ylim()[1] / fit.modulus_mpa + shift) * 100)
    x_min = max(x_min, (offset_zero + shift) * 100)
    if x_min < x_max:
        x = np.array([x_min, x_max])
        y = fit.modulus_mpa * (x / 100 - shift - offset_zero)
        ax.plot(x, y, color=MUTED, linestyle="--", lw=1., label=f"{offset_pct:g}% offset line",
                scalex=False, scaley=False)
    point = a.yield_point
    if point is not None:
        label = "Proof point" if a.eligible_modulus else "Proof candidate"
        ax.plot((point.strain_fraction + shift) * 100, point.stress_mpa, linestyle="none", marker="o", markersize=6,
                markeredgecolor=INK, markerfacecolor="white", markeredgewidth=1.3, zorder=5,
                label=f"{label} · {point.stress_mpa:.4g} MPa", scalex=False, scaley=False)


def run_plots(a: Analysis, cfg: dict, dest: Path, budget_rows: list[dict]) -> None:
    hide_excluded = cfg["plot"].get("excluded_tests") == "hide"
    if hide_excluded and fully_excluded(a):
        return
    geometry = cfg["geometry"]
    area = geometry["width_mm"] * geometry["thickness_mm"]
    length = geometry["reference_length_mm"]
    excluded = fully_excluded(a)
    fit_excluded = review_status(a, "modulus_mpa") == "excluded"
    color = EXCLUDED if excluded else cfg["plot"].get(a.metadata["material"], MUTED)
    name = specimen_name(a)
    prefix = slug(name) + "_" + a.run.uuid[:8]
    alignment = strain_alignment(a, cfg)
    variants = [a.run.variant] if a.run.variant else a.run.variants
    title = f"{name} · {a.metadata['material'] or 'Material unknown'}"
    if a.metadata["temperature_setpoint_c"] is not None:
        title += f" at {a.metadata['temperature_setpoint_c']:g} °C"
    review = f"{a.metadata['role'].capitalize()} · {review_label(a)}"
    for vi, variant in enumerate(variants):
        for si, s in enumerate(variant.sessions):
            fig, axes = plt.subplots(1, 2, figsize=(10.6, 4.7))
            display = alignment if (s is a.session or alignment.method in ("manual", "none")) else StrainAlignment(None, "unavailable")
            corrected = a.corrected_force_n if s is a.session and a.corrected_force_n is not None else None
            force = corrected if corrected is not None else s.force_n
            active_label = "Corrected force" if corrected is not None and a.force_zero_method != "none" else "Recorded force"
            if a.force_reference is not None:
                active_label = "Force increment from strain origin"
            if corrected is not None and a.force_offset_n:
                axes[0].plot(s.displacement_mm, s.force_n, color=AU_GRAY, lw=.9, linestyle="--", label="Recorded force")
            trace_style = {"color": color, "lw": 1.5, "linestyle": "--" if excluded else "-",
                           "path_effects": trace_outline(color, 1.5)}
            axes[0].plot(s.displacement_mm, force, label=active_label, **trace_style)
            if display.aligned:
                zero_mm = -display.shift_fraction * length
                finite_displacement = s.displacement_mm[np.isfinite(s.displacement_mm)]
                if len(finite_displacement) and np.min(finite_displacement) <= zero_mm <= np.max(finite_displacement):
                    axes[0].axvline(zero_mm, color=MUTED, lw=.8, linestyle=":", label="Aligned strain zero")
            axes[0].legend(fontsize=8)
            axes[0].set_title("Force–displacement", loc="left")
            axes[0].set(xlabel="Recorded crosshead displacement (mm)", ylabel="Force (N)")
            strain, stress = s.displacement_mm/length, force/area
            plotted_strain_pct = strain*100 + display.shift_fraction*100
            curve_label = "Force-zeroed curve" if corrected is not None and a.force_zero_method != "none" else "Recorded curve"
            if a.force_reference is not None:
                curve_label = "Shared-origin curve"
            if corrected is None:
                curve_label += " (no valid force correction)"
            plot_x, plot_y = plotted_strain_pct, stress
            if corrected is not None and a.force_reference is not None and cfg["strain_alignment"]["hide_negative_strain"]:
                normalized_x, plot_y, _ = normalized_curve(a, length, area)
                plot_x = normalized_x * 100
            axes[1].plot(plot_x, plot_y, label=curve_label, **trace_style)
            fit = a.fit if len(variants) == 1 and len(variant.sessions) == 1 else None
            if hide_excluded and fit_excluded:
                fit = None
            if fit:
                idx = fit.indices
                fit_color = EXCLUDED if fit_excluded else AU_DARK_GRAY
                axes[1].scatter(plotted_strain_pct[idx], stress[idx], s=9, color=fit_color,
                                zorder=3, label=f"{fit.origin.capitalize()} fit points")
                xx = np.array([fit.strain_min, fit.strain_max])
                fit_label = f"$E_{{\\mathrm{{app}}}}$ = {fit.modulus_mpa:.4g} MPa, $R^2$ = {fit.r_squared:.5f}"
                if fit_excluded:
                    fit_label = "Excluded fit\n" + fit_label
                axes[1].plot(xx*100+display.shift_fraction*100, fit.intercept_mpa+fit.modulus_mpa*xx,
                             color=fit_color, lw=1.7, linestyle="--" if fit_excluded else "-", label=fit_label)
                if a.yield_status:
                    draw_offset_yield(axes[1], a, cfg["yield"]["offset_pct"], display.shift_fraction)
            axes[1].legend(fontsize=8)
            kind = "Aligned" if display.aligned else "Recorded"
            axes[1].set_title("Stress–strain", loc="left")
            axes[1].set(xlabel=f"{kind} apparent strain (%)",
                        ylabel="Stress increment (MPa)" if a.force_reference is not None else "Engineering stress (MPa)")
            strain_limits(axes[1], cfg, display.aligned)
            if display.aligned and not np.any(np.isfinite(plotted_strain_pct) & (plotted_strain_pct >= 0)):
                axes[1].text(.5, .5, "All points are left of zero; review the manual shift", ha="center", wrap=True, transform=axes[1].transAxes)
            fig.suptitle(title, x=.02, ha="left")
            fig.text(.02, .895, review, fontsize=9, color=MUTED)
            codes = list(dict.fromkeys(i.code for i in a.issues))
            notes = [f"Crosshead strain uses a {length:g} mm reference", display.description]
            if corrected is not None:
                notes.append(f"Force reference {a.force_zero_method}, offset {a.force_offset_n:.5g} N")
            if fit:
                notes.append(f"Fit bounds in recorded strain {fit.strain_min*100:.4g}–{fit.strain_max*100:.4g}%")
            if a.yield_status and a.yield_point is None and (fit is not None or not (hide_excluded and fit_excluded)):
                notes.append(f"Offset yield {a.yield_status.replace('_', ' ')}")
            flags = ", ".join(codes[:7]) or "No quality flags"
            if len(codes) > 7:
                flags += f" (+{len(codes)-7} more in quality_flags.csv)"
            footer = textwrap.fill(" · ".join(notes), 135) + "\n" + textwrap.fill(flags, 135)
            fig.text(.02, .018, footer, fontsize=8, color=MUTED, va="bottom")
            fig.tight_layout(rect=(0, .15, 1, .93))
            suffix = f"_variant{vi+1}_session{si+1}" if len(variants)>1 or len(variant.sessions)>1 else ""
            save(fig, dest/"runs"/(prefix+suffix))
    own = [r for r in budget_rows if r["run_uuid"] == a.run.uuid]
    if own:
        props = [prop for prop in PROPERTIES if not hide_excluded or review_status(a, prop) != "excluded"]
        fig, axes = plt.subplots(1, len(props), figsize=(5.2*len(props), 3.7), squeeze=False)
        for ax, prop in zip(axes[0], props):
            status = review_status(a, prop)
            selected = [r for r in own if r["property"] == prop and r["kind"] == "standard_uncertainty"
                        and r.get("contribution_standard_uncertainty_mpa") is not None]
            if selected:
                bar_color = EXCLUDED if status == "excluded" else color
                ax.barh([r["component"].replace("_", " ") for r in selected],
                        [r["contribution_standard_uncertainty_mpa"] for r in selected],
                        color=bar_color, edgecolor=contrasting_edge(bar_color), linewidth=.6, height=.52)
                ax.invert_yaxis()
                ax.set_xlabel("Standard uncertainty contribution (MPa)")
                ax.xaxis.set_major_locator(MaxNLocator(5))
                ax.yaxis.grid(False)
                ax.xaxis.grid(True)
            else:
                ax.set_axis_off()
                ax.text(.5, .5, "No numeric budget", ha="center", va="center", transform=ax.transAxes)
            label = property_name(prop, [a])
            ax.set_title(f"{label} · {status}", loc="left", fontsize=10)
        fig.suptitle(f"{name} · Partial measurement budget", x=.02, ha="left")
        fig.text(.02, .018, "Bars show the quantified measurement contributions.", fontsize=8, color=MUTED)
        fig.tight_layout(rect=(0, .09, 1, .9))
        save(fig, dest/"uncertainty"/prefix)


def condition_plots(analyses: list[Analysis], cfg: dict, dest: Path) -> None:
    hide_excluded = cfg["plot"].get("excluded_tests") == "hide"
    conditions = [a for a in analyses if a.metadata["role"] == "study" and a.session is not None
                  and a.corrected_force_n is not None]
    geometry = cfg["geometry"]
    area = geometry["width_mm"] * geometry["thickness_mm"]
    length = geometry["reference_length_mm"]
    for mat in MATERIALS:
        for t in cfg["plan"][mat]:
            group = sorted((a for a in conditions if a.metadata["material"] == mat
                            and a.metadata["temperature_setpoint_c"] == t), key=specimen_name)
            visible = [(i, a) for i, a in enumerate(group) if not hide_excluded or not fully_excluded(a)]
            if not visible:
                continue
            legend_rows = (len(visible) + 1) // 2
            fig, ax = plt.subplots(figsize=(7, 3.65 + .28 * legend_rows))
            aligned_count = 0
            references = {a.force_reference is not None for _, a in visible}
            for i, a in visible:
                fully_included = a.eligible_modulus and a.eligible_strength
                accepted = a.eligible_modulus or a.eligible_strength
                color = cfg["plot"][mat] if accepted else EXCLUDED
                marker = CURVE_MARKERS[i % len(CURVE_MARKERS)] if accepted and len(group) > 1 else None
                linestyle = "-" if fully_included else "--" if accepted or fully_excluded(a) else ":"
                alignment = strain_alignment(a, cfg)
                aligned_count += alignment.aligned
                label = specimen_name(a)
                if not fully_included:
                    modulus = review_status(a, "modulus_mpa")
                    strength = review_status(a, "strength_mpa")
                    if modulus == strength:
                        status = f"both properties {modulus}"
                    else:
                        status = ", ".join(f"{prop} {decision}" for prop, decision in (
                            ("modulus", modulus), ("strength", strength)) if decision != "included")
                    label += " · " + status
                if a.force_reference is not None and cfg["strain_alignment"]["hide_negative_strain"]:
                    strain, stress, _ = normalized_curve(a, length, area)
                else:
                    strain = a.session.displacement_mm / length + alignment.shift_fraction
                    stress = a.corrected_force_n / area
                ax.plot(strain * 100, stress, color=color, lw=1.4, linestyle=linestyle,
                        marker=marker, markevery=(.06 + .025*(i % 6), .20), markerfacecolor="white", markersize=3.6,
                        markeredgecolor=contrasting_edge(color), markeredgewidth=.8, path_effects=trace_outline(color, 1.4),
                        label=label, zorder=3 if accepted else 2)
            ylabel = "Engineering stress (MPa)"
            if references == {True}:
                ylabel = "Stress increment (MPa)"
            elif len(references) == 2:
                ylabel = "Stress (MPa)"
            ax.set_title(f"{mat} at {t:g} °C", loc="left")
            xlabel = "Aligned apparent crosshead strain (%)" if aligned_count == len(visible) else "Apparent crosshead strain (%)"
            ax.set(xlabel=xlabel, ylabel=ylabel)
            strain_limits(ax, cfg, bool(aligned_count))
            notes = []
            if 0 < aligned_count < len(visible):
                notes.append("Strain is aligned where an origin is available.")
            if len(references) == 2:
                notes.append("Force references vary by specimen.")
            footer = textwrap.fill(" ".join(notes), 115)
            ax.legend(loc="upper left", bbox_to_anchor=(0, -.20), borderaxespad=0, ncols=2,
                      handlelength=2.4, columnspacing=2.3, labelspacing=.55, fontsize=8.5)
            fig.tight_layout(rect=(0, .065 if footer else 0, 1, 1))
            if footer:
                fig.text(ax.get_position().x0, .018, footer, fontsize=8, color=MUTED, va="bottom")
            save(fig, dest/f"{mat}_{t:g}C")


def draw_setpoint_means(ax, rows: list[dict], material: str, color: str) -> None:
    edge = contrasting_edge(color)
    ax.plot([row["temperature_setpoint_c"] for row in rows], [row["mean_mpa"] for row in rows],
            color=color, label=material, lw=1.15, marker=MATERIAL_MARKERS[material], markersize=6.5,
            markeredgecolor=edge if edge != color else "white", path_effects=trace_outline(color, 1.15), zorder=4)
    for row in rows:
        if row["ci_low_mpa"] is not None:
            mean = row["mean_mpa"]
            ax.errorbar(row["temperature_setpoint_c"], mean,
                        yerr=[[mean - row["ci_low_mpa"]], [row["ci_high_mpa"] - mean]],
                        color=edge, capsize=3, fmt="none", lw=1.1, zorder=3)


def modulus_interpolation_plot(aa: list[Analysis], rows: list[dict], material: str, cfg: dict, path: Path) -> None:
    color = cfg["plot"][material]
    fig, ax = plt.subplots(figsize=(6.8, 4.2))
    marker_style = dict(marker=MATERIAL_MARKERS[material], facecolors="none",
                        edgecolors=contrasting_edge(color), s=27, zorder=3)
    for row in rows:
        t = row["temperature_setpoint_c"]
        specimens = group_values(aa, material, t, "modulus_mpa")
        ax.scatter(np.full(len(specimens), t), [a.value("modulus_mpa") for a in specimens], **marker_style)

    draw_setpoint_means(ax, rows, material, color)
    ax.set_title("Linear interpolation of means" if len(rows) > 1 else "Setpoint mean", loc="left")
    ax.set(xlabel="Target chamber temperature (°C)", ylabel="Apparent tensile modulus (MPa)")
    setpoints = [row["temperature_setpoint_c"] for row in rows]
    ax.set_xticks(setpoints, [f"{t:g}" for t in setpoints])

    n = sum(row["valid_n"] for row in rows)
    fig.suptitle(f"{material} · Apparent tensile modulus · n = {n}", x=.02, ha="left")
    footer = "Open markers show specimens. Filled markers show means."
    if any(row["ci_low_mpa"] is not None for row in rows):
        footer += f" Bars show {cfg['statistics']['confidence_level'] * 100:g}% confidence intervals for the means."
    fig.text(.02, .018, footer, fontsize=8, color=MUTED, va="bottom")
    fig.tight_layout(rect=(0, .085, 1, .96))
    save(fig, path)


def study_plots(aa: list[Analysis], summaries: list[dict], models: list[dict], details: dict, cfg: dict, dest: Path) -> None:
    condition_plots(aa, cfg, dest/"conditions")
    for prop in PROPERTIES:
        fig, ax = plt.subplots(figsize=(7, 4.4))
        plotted = []
        for mat in MATERIALS:
            color = cfg["plot"][mat]
            edge = contrasting_edge(color)
            marker = MATERIAL_MARKERS[mat]
            for t in cfg["plan"][mat]:
                chosen = group_values(aa, mat, t, prop)
                if chosen:
                    plotted.extend(chosen)
                    ax.scatter([t]*len(chosen), [a.value(prop) for a in chosen], marker=marker,
                               facecolors="none", edgecolors=edge, s=28, linewidths=1, alpha=.8)
            rows = [r for r in summaries if r["material"] == mat and r["property"] == prop and r["valid_n"]]
            if not rows:
                continue
            rows.sort(key=lambda row: row["temperature_setpoint_c"])
            draw_setpoint_means(ax, rows, mat, color)
            if prop == "modulus_mpa":
                modulus_interpolation_plot(aa, rows, mat, cfg, dest/"models"/f"{mat}_{prop}")
        name = property_name(prop, plotted)
        footer = ""
        if plotted:
            ax.legend(loc="upper left", bbox_to_anchor=(0, -.19), borderaxespad=0, ncols=len(MATERIALS),
                      handlelength=2, columnspacing=2)
            setpoints = sorted({a.metadata["temperature_setpoint_c"] for a in plotted})
            span = setpoints[-1] - setpoints[0]
            if all(right - left >= .09 * span for left, right in zip(setpoints, setpoints[1:])):
                ax.set_xticks(setpoints)
            confidence = cfg["statistics"]["confidence_level"] * 100
            footer = f"Open markers show specimens, filled markers show means, and bars show {confidence:g}% confidence intervals."
            if name == "Peak stress":
                footer += "\nForce references vary by specimen."
        else:
            ax.set(xticks=[], yticks=[])
            ax.text(.5, .5, "No approved study values", color=MUTED, ha="center", va="center", transform=ax.transAxes)
        ax.set_title(f"{name} by temperature", loc="left")
        ax.set(xlabel="Target chamber temperature (°C)", ylabel=f"{name} (MPa)")
        fig.tight_layout(rect=(0, .024*(footer.count("\n")+2) if footer else 0, 1, 1))
        if footer:
            fig.text(ax.get_position().x0, .018, footer, fontsize=8, color=MUTED, va="bottom")
        save(fig, dest/(prop+"_vs_temperature"))

    for m in models:
        key = (m["material"], m["property"])
        if m["property"] == "modulus_mpa" or key not in details:
            continue
        d = details[key]
        color = cfg["plot"][m["material"]]
        edge = contrasting_edge(color)
        fig, ax = plt.subplots(figsize=(6.8, 4.2))
        ax.scatter(d["x"], d["y"], edgecolors=edge, facecolors="none", s=27, zorder=3)
        ax.plot(d["grid"], d["mean"], color=color, lw=1.5, path_effects=trace_outline(color, 1.5))
        ax.fill_between(d["grid"], d["low"], d["high"], color=color, linewidth=0, alpha=.18)
        temperature_label = "Measured chamber temperature (°C)" if m["temperature_basis"] == "measured_chamber" else "Nominal chamber temperature (°C)"
        name = property_name(m["property"], d["analyses"])
        ax.set_title("Linear fit", loc="left")
        ax.set(xlabel=temperature_label, ylabel=f"{name} (MPa)")
        fig.suptitle(f"{m['material']} · {name.capitalize()} · n = {m['n']}", x=.02, ha="left")
        footer = (f"Shading shows the {m['confidence_level']*100:g}% confidence interval for the fitted mean "
                  "conditional on the entered temperatures.")
        if name == "Peak stress":
            footer += "\nForce references vary by specimen."
        fig.text(.02, .018, footer, fontsize=8, color=MUTED, va="bottom")
        fig.tight_layout(rect=(0, .085, 1, .96))
        save(fig, dest/"models"/(m["material"]+"_"+m["property"]))


def sensitivity_plot(aa: list[Analysis], cfg: dict, dest: Path) -> None:
    hide_excluded = cfg["plot"].get("excluded_tests") == "hide"
    fitted = [a for a in aa if a.fit and (not hide_excluded or review_status(a, "modulus_mpa") != "excluded")]
    if not fitted:
        return
    fig, axes = plt.subplots(1, 2, figsize=(10, max(3.7, .29*len(fitted)+1.5)), sharey=True)
    labels = []
    for i, a in enumerate(fitted):
        status = review_status(a, "modulus_mpa")
        role = a.metadata["role"]
        qualifier = f"modulus {status}" if role == "study" else f"{role} · modulus {status}"
        labels.append(f"{specimen_name(a)} · {qualifier}")
        excluded = status == "excluded"
        material = a.metadata["material"]
        color = EXCLUDED if excluded else cfg["plot"].get(material, MUTED)
        marker = "x" if excluded else MATERIAL_MARKERS.get(material, "o")
        ranges = ((a.fit.interval_low_mpa, a.fit.interval_high_mpa),
                  (a.uncertainty.get("displacement_low_mpa"), a.uncertainty.get("displacement_high_mpa")))
        for ax, (lo, hi) in zip(axes, ranges):
            if lo is not None and hi is not None:
                ax.hlines(i, lo, hi, color=color, lw=1.8, linestyle="--" if excluded else "-",
                          path_effects=trace_outline(color, 1.8))
            ax.plot(a.fit.modulus_mpa, i, marker=marker, color=color, markersize=4,
                    markeredgecolor=contrasting_edge(color), zorder=3)
    axes[0].set_yticks(range(len(labels)), labels, fontsize=8)
    axes[0].set_ylim(len(fitted)-.4, -.6)
    for ax, title in zip(axes, ("Fit interval", "Displacement bounds")):
        ax.set_title(title, loc="left")
        ax.set_xlabel("Apparent modulus (MPa)")
    fig.suptitle("Apparent modulus sensitivity", x=.02, ha="left")
    fig.tight_layout()
    save(fig, dest/"modulus_sensitivities")


def draw_post_yield_mean(ax, curve: PostYieldMean, color: str) -> None:
    several = curve.n_specimens[0] > 1
    if several:
        ax.fill_between(curve.strain_pct, curve.ci_low_mpa, curve.ci_high_mpa, color=color, alpha=.18,
                        label=f"{curve.confidence_level * 100:g}% pointwise CI for mean stress")
    ax.plot(curve.strain_pct, curve.stress_mpa, color=color, lw=1.7, path_effects=trace_outline(color, 1.7),
            label="Mean stress" if several else "Specimen stress", zorder=4)


def post_yield_plots(means: dict[tuple[str, float], PostYieldMean], cfg: dict, dest: Path) -> None:
    for (material, temperature), curve in means.items():
        fig, ax = plt.subplots(figsize=(7.2, 4.4))
        draw_post_yield_mean(ax, curve, cfg["plot"][material])
        ax.set_title(f"{material} at {temperature:g} °C · Mean post-yield response", loc="left")
        x = curve.strain_pct
        margin = .02 * (x[-1] - x[0])
        ax.set(xlabel="Apparent tensile strain (%)", ylabel="Stress increment (MPa)",
               xlim=(max(0., x[0] - margin), x[-1] + margin))
        ax.legend(loc="best", fontsize=8.5)
        fig.tight_layout()
        save(fig, dest/f"{material}_{temperature:g}C")


def post_yield_overlays(traces: dict[tuple[str, float], list[PostYieldTrace]],
                        means: dict[tuple[str, float], PostYieldMean], cfg: dict, dest: Path) -> None:
    for (material, temperature), group in traces.items():
        color = cfg["plot"][material]
        edge = contrasting_edge(color)
        fig, ax = plt.subplots(figsize=(7.5, 4.6 + .09 * len(group)))
        curve = means.get((material, temperature))
        if curve is not None and len(group) > 1:
            draw_post_yield_mean(ax, curve, color)
        endpoint_labels = {}
        for i, trace in enumerate(sorted(group, key=lambda item: specimen_name(item.specimen))):
            x, stress = trace.strain_pct, trace.stress_mpa
            ax.plot(x, stress, color=edge, lw=1., alpha=.62, linestyle=("-", "--", "-.", ":")[i % 4],
                    marker=CURVE_MARKERS[i % len(CURVE_MARKERS)], markersize=3.5,
                    markerfacecolor="white", markevery=(.06 + .025 * (i % 6), .25),
                    label=specimen_name(trace.specimen), zorder=2)
            endpoint_marker, endpoint_label = (
                ("x", "Pre-fracture cutoff") if trace.end_reason == "fracture_drop" else ("+", "Last usable scan")
            )
            endpoint_labels[endpoint_marker] = endpoint_label
            ax.plot(x[0], stress[0], linestyle="none", marker="o", color=edge, markerfacecolor="white",
                    markersize=5, markeredgewidth=1.15, zorder=5)
            ax.plot(x[-1], stress[-1], linestyle="none", marker=endpoint_marker, color=edge,
                    markersize=6, markeredgewidth=1.2, zorder=5)
        ax.set_title(f"{material} at {temperature:g} °C · Post-yield specimen traces", loc="left")
        ax.set(xlabel="Apparent tensile strain (%)", ylabel="Stress increment (MPa)")
        handles, _ = ax.get_legend_handles_labels()
        handles.extend(Line2D([], [], color=edge, linestyle="none", marker=marker, markerfacecolor="white",
                              markersize=5, label=label)
                       for marker, label in (("o", "Proof-stress threshold crossing"), *endpoint_labels.items()))
        ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(0, -.16), borderaxespad=0,
                  ncols=3, fontsize=8, columnspacing=1.3)
        fig.tight_layout()
        save(fig, dest/f"{material}_{temperature:g}C")


def force_reference_plot(specimens, cfg: dict, dest: Path) -> None:
    groups = defaultdict(list)
    for row in specimens:
        first = row.get("first_sample_strength_mpa")
        if row["study_included_strength"] and first is not None and np.isfinite(first):
            groups[row["material"], row["temperature_setpoint_c"]].append(row)
    if not groups:
        return
    conditions = sorted(groups, key=lambda condition: (MATERIALS.index(condition[0]), condition[1]))
    ncols = min(2, len(conditions))
    heights = [.62 + .24 * max(len(groups[key]) for key in conditions[i:i + ncols])
               for i in range(0, len(conditions), ncols)]
    fig, axes = plt.subplots(len(heights), ncols, figsize=(7.8 if ncols == 2 else 5.6, .95 + sum(heights)),
                             height_ratios=heights, layout="constrained", squeeze=False)
    for ax, (material, temperature) in zip(axes.flat, conditions):
        color = cfg["plot"][material]
        edge = contrasting_edge(color)
        rows = sorted(groups[material, temperature], key=lambda row: row["specimen_id"])
        labels = [row["specimen_id"] for row in rows]
        y = np.arange(len(rows))
        first = np.array([row["first_sample_strength_mpa"] for row in rows])
        origin = np.array([row["strength_mpa"] for row in rows])
        ax.hlines(y, np.minimum(origin, first), np.maximum(origin, first), color=edge, alpha=.65, lw=1.2, zorder=2)
        ax.scatter(first, y, marker="s", facecolors="white", edgecolors=edge, s=35, linewidths=1, zorder=3)
        ax.scatter(origin, y, marker="o", facecolors=color, edgecolors=edge, s=18, linewidths=.85, zorder=4)
        ax.set_yticks(y, labels)
        ax.set_ylim(len(y) - .5, -.5)
        ax.set_title(f"{material} · {temperature:g} °C", loc="left")
        ax.yaxis.grid(False)
        ax.xaxis.grid(True)
        ax.xaxis.set_major_locator(MaxNLocator(4))
        ax.ticklabel_format(axis="x", useOffset=False)
    for ax in axes.flat[len(conditions):]:
        ax.set_visible(False)
    handles = [
        Line2D([], [], linestyle="none", color=INK, marker="o", markersize=4.5, label="Strain-origin reference"),
        Line2D([], [], linestyle="none", color=INK, marker="s", markerfacecolor="white", markersize=5.5,
               label="First-sample reference"),
    ]
    fig.suptitle("Peak stress by force reference (MPa)", x=.015, ha="left")
    fig.legend(handles=handles, loc="outside lower center", ncols=2)
    save(fig, dest/"force_reference_sensitivity")


def specimen_temperature_plot(groups, cfg: dict, path: Path, title: str, ylabel: str,
                              *, separate_shared_setpoints: bool = False, connect_means: bool = False) -> None:
    if not groups:
        return
    fig, ax = plt.subplots(figsize=(7., 4.4))
    confidence = cfg["statistics"]["confidence_level"]
    setpoints = sorted({temperature for _, temperature in groups})
    separate_materials = separate_shared_setpoints and len(groups) > len(setpoints)
    handles = []
    for material in MATERIALS:
        color = cfg["plot"][material]
        edge = contrasting_edge(color)
        marker = MATERIAL_MARKERS[material]
        temperatures = sorted(t for mat, t in groups if mat == material)
        if not temperatures:
            continue
        line_style = "-" if connect_means and len(temperatures) > 1 else "none"
        handles.append(Line2D([], [], linestyle=line_style, lw=1.15, marker=marker, markersize=6,
                              color=color, markeredgecolor=edge, label=material))
        mean_markers = []
        for temperature in temperatures:
            values = np.array(groups[material, temperature])
            mean = float(values.mean())
            points = ax.scatter(np.full(values.size, temperature), values, marker=marker, facecolors="none",
                                edgecolors=edge, s=28, linewidths=1, alpha=.8, zorder=2)
            caps = bars = ()
            if values.size > 1:
                half_width = mean_ci_half_width(float(values.std(ddof=1)), values.size, confidence)
                _, caps, bars = ax.errorbar(temperature, mean, yerr=half_width, fmt="none", color=edge,
                                            capsize=3, lw=1.1, zorder=3)
            mean_marker, = ax.plot(temperature, mean, linestyle="none", marker=marker, color=color,
                                   markeredgecolor=edge, markersize=6.5, zorder=4)
            if separate_materials:
                # Apply the visual offset after Matplotlib has included the measurements in the axis limits.
                peers = [m for m in MATERIALS if (m, temperature) in groups]
                offset_pt = 8 * (peers.index(material) - (len(peers) - 1) / 2)
                transform = offset_copy(ax.transData, fig=fig, x=offset_pt, units="points")
                points.set_offset_transform(transform)
                for artist in (mean_marker, *caps, *bars):
                    artist.set_transform(transform)
            mean_markers.append(mean_marker)
        if connect_means:
            for left, right in zip(mean_markers, mean_markers[1:]):
                # Anchor the segment to both markers so it tracks each setpoint's display offset.
                segment = ConnectionPatch(
                    xyA=left.get_xydata()[0], coordsA=left.get_transform(),
                    xyB=right.get_xydata()[0], coordsB=right.get_transform(),
                    color=color, lw=1.15, path_effects=trace_outline(color, 1.15), clip_on=True, zorder=1.8,
                )
                ax.add_artist(segment)
    ax.set_title(title, loc="left")
    ax.set(xlabel="Target chamber temperature (°C)", ylabel=ylabel)
    if all(right - left >= .09 * (setpoints[-1] - setpoints[0]) for left, right in zip(setpoints, setpoints[1:])):
        ax.set_xticks(setpoints)
    ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(0, -.17), borderaxespad=0, ncols=len(handles))
    fig.tight_layout(rect=(0, .085 if separate_materials else .055, 1, 1))
    footer = "Open markers show specimens. Filled markers show means."
    if any(handle.get_linestyle() == "-" for handle in handles):
        footer = "Open markers show specimens. Lines join the means (filled markers)."
    if any(len(values) > 1 for values in groups.values()):
        footer += f" Bars show {confidence * 100:g}% confidence intervals."
    if separate_materials:
        footer += "\nMaterials are offset horizontally at shared temperature setpoints."
    fig.text(ax.get_position().x0, .018, footer, fontsize=8, color=MUTED)
    save(fig, path)


def proof_and_peak_strain_plots(specimens, cfg: dict, dest: Path) -> None:
    proof_stresses = defaultdict(list)
    proof_strains = defaultdict(list)
    peak_strain = defaultdict(list)
    for row in specimens:
        key = row["material"], row["temperature_setpoint_c"]
        proof_stress = row.get("yield_stress_mpa")
        if row["study_included_modulus"] and proof_stress is not None and np.isfinite(proof_stress):
            proof_stresses[key].append(proof_stress)
            proof_strain_pct = row.get("yield_strain_pct")
            if proof_strain_pct is not None and np.isfinite(proof_strain_pct):
                proof_strains[key].append(proof_strain_pct)
        strain = row["plot_strain_at_peak_fraction"]
        if row["study_included_strength"] and strain is not None and np.isfinite(strain):
            peak_strain[key].append(strain * 100)
    if proof_stresses:
        offset = cfg["yield"]["offset_pct"]
        specimen_temperature_plot(proof_stresses, cfg, dest/"proof_stress_vs_temperature",
                                  f"{offset:g}% offset proof stress", "Proof stress increment (MPa)", connect_means=True)
        specimen_temperature_plot(proof_strains, cfg, dest/"proof_strain_vs_temperature",
                                  f"Strain at the {offset:g}% offset proof point", "Apparent tensile strain (%)",
                                  separate_shared_setpoints=True, connect_means=True)
    specimen_temperature_plot(peak_strain, cfg, dest/"strain_at_peak_vs_temperature",
                              "Apparent strain at peak load", "Apparent strain at peak (%)")


def temperature_contrast_plot(contrasts, analyses: list[Analysis], cfg: dict, dest: Path) -> None:
    groups = defaultdict(dict)
    for row in contrasts:
        if row["contrast_kind"] == "temperature_vs_baseline" and row["difference_a_minus_b_mpa"] is not None:
            groups[row["material_a"], row["temperature_a_c"], row["temperature_b_c"]][row["property"]] = row
    if not groups:
        return
    conditions = sorted(groups, key=lambda condition: (MATERIALS.index(condition[0]), condition[1]))
    properties = [prop for prop in PROPERTIES if any(prop in rows for rows in groups.values())]
    fig, axes = plt.subplots(1, len(properties), figsize=(8.6 if len(properties) > 1 else 6., 2.7 + .27 * len(conditions)),
                             sharey=True, squeeze=False)
    for prop, ax in zip(properties, axes.flat):
        ax.axvline(0, color=MUTED, lw=.8, linestyle="--")
        for y, key in enumerate(conditions):
            row = groups[key].get(prop)
            if row is None:
                continue
            material = key[0]
            color = cfg["plot"][material]
            edge = contrasting_edge(color)
            diff = row["difference_a_minus_b_mpa"]
            interval = None if row["ci_low_mpa"] is None else [[diff - row["ci_low_mpa"]], [row["ci_high_mpa"] - diff]]
            ax.errorbar(diff, y, xerr=interval, fmt=MATERIAL_MARKERS[material], markersize=6, markeredgecolor=edge,
                        markerfacecolor=color, ecolor=edge, capsize=3, lw=1.15, zorder=3)
        chosen = [a for a in analyses if a.eligible(prop)]
        ax.set_title(property_name(prop, chosen), loc="left")
        ax.set_xlabel("Mean difference (MPa)")
        ax.xaxis.set_major_locator(MaxNLocator(5))
    axes[0, 0].set_yticks(range(len(conditions)), [f"{mat} · {hot:g} − {baseline:g} °C" for mat, hot, baseline in conditions])
    axes[0, 0].set_ylim(len(conditions) - .5, -.5)
    fig.suptitle("Hot-minus-baseline differences", x=.015, ha="left")
    fig.tight_layout(rect=(0, .06, 1, 1))
    fig.text(axes[0, 0].get_position().x0, .018,
             f"Horizontal bars show unadjusted {cfg['statistics']['confidence_level'] * 100:g}% Welch confidence intervals.",
             fontsize=8, color=MUTED)
    save(fig, dest/"temperature_contrasts")


def generate(aa, summary, models, details, budgets, cfg, dest: Path, *, specimens=(), contrasts=(),
             post_yield=None, post_yield_traces=None):
    with plt.rc_context(PLOT_STYLE):
        for a in aa:
            run_plots(a, cfg, dest, budgets)
        study_plots(aa, summary, models, details, cfg, dest)
        sensitivity_plot(aa, cfg, dest)
        force_reference_plot(specimens, cfg, dest)
        proof_and_peak_strain_plots(specimens, cfg, dest)
        temperature_contrast_plot(contrasts, aa, cfg, dest)
        if post_yield:
            post_yield_plots(post_yield, cfg, dest/"post_yield")
        if post_yield_traces:
            post_yield_overlays(post_yield_traces, post_yield or {}, cfg, dest/"post_yield_overlays")
