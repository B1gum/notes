import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from matplotlib.font_manager import FontProperties
from matplotlib.textpath import TextPath

AU_NAVY = "#003B5C"
AU_BLUE = "#0077A8"
AU_LIGHT = "#DCEFF7"
AU_PALE = "#F3F8FA"
AU_GREY = "#5B6870"
AU_ORANGE = "#E57200"

fig, ax = plt.subplots(figsize=(10.4, 6.6))
fig.patch.set_facecolor("white")
ax.set_xlim(0, 10.4)
ax.set_ylim(0, 6.6)
ax.axis("off")

def _text_width_pt(text, fontsize, weight="normal"):
    """Return the rendered width of a string in points."""
    prop = FontProperties(family="DejaVu Sans", size=fontsize, weight=weight)
    return TextPath((0, 0), text, prop=prop).get_extents().width


def _wrap_and_fit(text, max_width_pt, max_height_pt, fontsize,
                  weight="normal", line_spacing=1.20):
    """Wrap text and reduce its font size until it fits its allotted area."""
    words_by_paragraph = [paragraph.split() for paragraph in text.split("\n")]
    size = fontsize
    while size >= 5.5:
        lines = []
        for words in words_by_paragraph:
            if not words:
                lines.append("")
                continue
            line = words[0]
            for word in words[1:]:
                candidate = f"{line} {word}"
                if _text_width_pt(candidate, size, weight) <= max_width_pt:
                    line = candidate
                else:
                    lines.append(line)
                    line = word
            lines.append(line)
        widest = max((_text_width_pt(line, size, weight) for line in lines), default=0)
        line_height = size * line_spacing
        if widest <= max_width_pt and len(lines) * line_height <= max_height_pt:
            return "\n".join(lines), size
        size -= 0.25
    return "\n".join(lines), size


def _data_to_points(dx, dy):
    """Convert data-coordinate dimensions to typographical points."""
    p0 = ax.transData.transform((0, 0))
    px = ax.transData.transform((dx, 0))
    py = ax.transData.transform((0, dy))
    return ((px[0] - p0[0]) * 72 / fig.dpi,
            (py[1] - p0[1]) * 72 / fig.dpi)


def fitted_text(x, y, w, h, text, *, fontsize, weight="normal", color="#263238",
                max_width_fraction=0.88, max_height_fraction=0.82,
                va="center"):
    width_pt, height_pt = _data_to_points(w, h)
    wrapped, fitted_size = _wrap_and_fit(
        text,
        width_pt * max_width_fraction,
        height_pt * max_height_fraction,
        fontsize,
        weight=weight,
    )
    return ax.text(
        x + w / 2,
        y + h / 2,
        wrapped,
        ha="center",
        va=va,
        fontsize=fitted_size,
        fontweight=weight,
        color=color,
        linespacing=1.20,
        clip_on=True,
    )


def box(x, y, w, h, title, body, *, face=AU_PALE, edge=AU_NAVY,
        title_color=AU_NAVY, dashed=False, number=None, compact=False):
    patch = FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.035,rounding_size=0.12",
        linewidth=1.5, edgecolor=edge, facecolor=face,
        linestyle=(0, (4, 2)) if dashed else "-",
    )
    ax.add_patch(patch)
    if number:
        ax.text(x + 0.18, y + h - 0.27, number, color=AU_BLUE,
                fontsize=10, fontweight="bold", va="top")
    # Reserve separate vertical regions for title and body.  Both texts are
    # wrapped and font-fitted against the actual box dimensions.
    if compact:
        title_region = (y + 0.50, h * 0.34)
        body_region = (y + 0.08, h * 0.38)
    else:
        title_region = (y + h * 0.63, h * 0.25)
        body_region = (y + h * 0.13, h * 0.43)

    fitted_text(x, title_region[0], w, title_region[1], title,
                fontsize=10.4, weight="bold", color=title_color,
                max_width_fraction=0.90, max_height_fraction=0.95)
    fitted_text(x, body_region[0], w, body_region[1], body,
                fontsize=8.5, color="#263238",
                max_width_fraction=0.90, max_height_fraction=0.95)

def arrow(x1, y1, x2, y2, *, color=AU_BLUE, dashed=False):
    ax.add_patch(FancyArrowPatch(
        (x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=13,
        linewidth=1.6, color=color,
        linestyle=(0, (4, 2)) if dashed else "-",
        shrinkA=4, shrinkB=4,
    ))

# Header
ax.text(0.28, 6.25, "Project workflow and scope", fontsize=15,
        fontweight="bold", color=AU_NAVY, va="center")
ax.text(0.28, 5.91,
        "Experimental characterisation provides the material basis for a numerical assessment of thermoforming.",
        fontsize=9.4, color=AU_GREY, va="center")

# Main completed workflow: three boxes on the first row and two on the second.
w, h = 2.84, 1.48
xs = [0.28, 3.78, 7.28]
top_y, bottom_y = 3.60, 1.82
box(xs[0], top_y, w, h, "1  Tensile tests",
    "PET80, SAN M80\nand PVC200\nat selected temperatures",
    face=AU_LIGHT, number=None)
box(xs[1], top_y, w, h, "2  Data reduction",
    "Quality control and\ncommon-origin alignment\nof retained stress–strain curves",
    face=AU_LIGHT)
box(xs[2], top_y, w, h, "3  Reviewed properties",
    "Room-temperature modulus\n0.2 % proof stress\npeak stress and mean curves",
    face=AU_LIGHT)
box(1.05, bottom_y, w, h, "4  FE material tables",
    "Constant room-temperature\nelastic modulus with\ntemperature-dependent plasticity",
    face=AU_LIGHT)
box(5.05, bottom_y, w, h, "5  PET80 FE case",
    "Thermoforming, cooling,\nrelease and demoulding;\n springback, temperature and mesh checks",
    face=AU_LIGHT)

arrow(xs[0] + w, top_y + h/2, xs[1], top_y + h/2)
arrow(xs[1] + w, top_y + h/2, xs[2], top_y + h/2)
arrow(xs[2] + w/2, top_y, 6.47, bottom_y + h, color=AU_BLUE)
arrow(3.89, bottom_y + h/2, 5.05, bottom_y + h/2, color=AU_BLUE)

# Scope labels
ax.text(0.28, 5.43, "COMPLETED IN THIS STUDY", fontsize=9.2,
        fontweight="bold", color=AU_BLUE, va="center")
ax.plot([0.28, 10.12], [5.27, 5.27], color=AU_BLUE, linewidth=1.0, alpha=0.55)

# Future continuation, separated visually
ax.text(0.28, 1.20, "FUTURE EXTENSION", fontsize=9.2,
        fontweight="bold", color=AU_GREY, va="center")
box(0.28, 0.03, 3.0, 1.02, "Physical validation",
    "Compare predicted forming and\nspringback with a thermoformed part",
    face="white", edge=AU_GREY, title_color=AU_GREY, dashed=True, compact=True)
box(3.70, 0.03, 3.0, 1.02, "Surrogate development",
    "Generate and reduce a broader\nFE design-space data set",
    face="white", edge=AU_GREY, title_color=AU_GREY, dashed=True, compact=True)
box(7.12, 0.03, 3.0, 1.02, "Tooling compensation",
    "Use the validated surrogate for\nforward or inverse design studies",
    face="white", edge=AU_GREY, title_color=AU_GREY, dashed=True, compact=True)
arrow(3.28, 0.54, 3.70, 0.54, color=AU_GREY, dashed=True)
arrow(6.70, 0.54, 7.12, 0.54, color=AU_GREY, dashed=True)
arrow(6.47, bottom_y, 6.47, 0.92, color=AU_GREY, dashed=True)

fig.savefig("figure4_project_overview.pdf", bbox_inches="tight", pad_inches=0.08)
fig.savefig("figure4_project_overview.png", dpi=300, bbox_inches="tight", pad_inches=0.08)
plt.close(fig)
