"""Shared chart colours, font and helpers.

Each series keeps one colour across charts: blue existing easy access, orange new easy access,
aqua 1-year bond, grey for Bank Rate and reference lines. The palette is checked against the
common forms of colour blindness.
"""

import matplotlib.pyplot as plt

SURFACE = "#fcfcfb"  # chart background
INK = "#0b0b0b"  # titles and labels
SECONDARY = "#52514e"  # subtitles and reference lines
MUTED = "#898781"  # axis numbers and baseline series
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
BLUE = "#2a78d6"  # existing easy access
ORANGE = "#eb6834"  # new easy access
AQUA = "#1baf7a"  # new 1 year bond

# DejaVu Sans ships with matplotlib, so text widths match on every machine.
plt.rcParams["font.family"] = "DejaVu Sans"


def new_chart(title, subtitle, rows=1, height=5.2):
    """Returns (figure, axes) for `rows` stacked charts with a title and subtitle.

    height is per row, in inches.
    """
    figure, axes = plt.subplots(
        rows, 1, figsize=(9.5, height * rows), facecolor=SURFACE
    )
    axes_list = [axes] if rows == 1 else list(axes)
    figure.suptitle(
        title,
        x=0.06,
        y=0.98,
        ha="left",
        va="top",
        fontsize=14,
        fontweight="bold",
        color=INK,
    )
    # Fixed gap below the title at any figure height.
    figure.text(
        0.06,
        0.98 - 0.36 / (height * rows),
        subtitle,
        ha="left",
        va="top",
        fontsize=10,
        color=SECONDARY,
    )
    return figure, axes_list


def tidy(axis, y_label, grid_axis="y"):
    """Applies the shared look: no frame, light grid, quiet ticks. grid_axis is "y" or "x"."""
    axis.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        axis.spines[side].set_visible(False)
    axis.spines["bottom"].set_color(AXIS)
    axis.grid(axis=grid_axis, color=GRID, linewidth=1)
    axis.set_axisbelow(True)
    axis.tick_params(colors=MUTED, length=0, labelsize=9)
    axis.set_ylabel(y_label, color=SECONDARY, fontsize=9)


def label_line_ends(axis, ends, gap):
    """Labels each line at its right end; ends is a list of (x, y, text).

    Labels stay at least `gap` apart in data units. Leave a right margin for them.
    """
    label_y = None
    for x, y, text in sorted(ends, key=lambda end: end[1]):
        label_y = y if label_y is None else max(y, label_y + gap)
        axis.annotate(
            text,
            xy=(x, y),
            xytext=(16, label_y),
            textcoords=("offset points", "data"),
            va="center",
            fontsize=9,
            color=INK,
            arrowprops={"arrowstyle": "-", "color": AXIS, "linewidth": 0.8},
            annotation_clip=False,
        )
