import matplotlib.pyplot as plt
# the charting library, plt for short

# The look shared by the newer charts, kept in one file so each chart script only has to say what to draw.
# Each kind of rate keeps one colour in every chart, so a reader who learns that blue is existing easy access is never misled.

SURFACE = "#fcfcfb"
# the background of the chart, a very slightly warm white
INK = "#0b0b0b"
# the colour of titles and labels
SECONDARY = "#52514e"
# a softer dark grey, for subtitles and for the reference line
MUTED = "#898781"
# a lighter grey, for the numbers along the axes
GRID = "#e1e0d9"
# the colour of the thin horizontal guide lines
AXIS = "#c3c2b7"
# the colour of the line along the bottom
BLUE = "#2a78d6"
# existing easy access, the rate the project is about
ORANGE = "#eb6834"
# new easy access
AQUA = "#1baf7a"
# the new 1 year bond
# These three colours were checked with a colour blindness test: each pair stays apart for the common kinds of colour blindness.

plt.rcParams["font.family"] = "DejaVu Sans"
# the font that comes with the charting library. Naming it means every machine draws the text at the same width, so a title that fits here fits everywhere


def new_chart(title, subtitle, rows=1, height=5.2):
    # starts a figure with one or more charts stacked on top of each other, and gives back the figure and a list of its charts
    figure, axes = plt.subplots(rows, 1, figsize=(9.5, height * rows), facecolor=SURFACE)
    # subplots makes the figure and its charts. figsize is width and height in inches, facecolor paints the background
    axes_list = [axes] if rows == 1 else list(axes)
    # with one row subplots gives a single chart, with more it gives several, so this always makes a list
    figure.suptitle(title, x=0.06, y=0.98, ha="left", va="top", fontsize=14, fontweight="bold", color=INK)
    # the title, at the top left. ha and va say which corner of the text sits at the x and y given
    figure.text(0.06, 0.98 - 0.36 / (height * rows), subtitle, ha="left", va="top", fontsize=10, color=SECONDARY)
    # the subtitle, a fixed distance under the title whatever the height of the figure
    return figure, axes_list
    # hands both back to the chart script


def tidy(axis, y_label, grid_axis="y"):
    # gives one chart the shared look: no box, thin grey guide lines, quiet numbers. grid_axis is "y" for lines across, "x" for lines up and down
    axis.set_facecolor(SURFACE)
    # the same background inside the chart as around it
    for side in ("top", "right", "left"):
        # three of the four sides of the box around the chart
        axis.spines[side].set_visible(False)
        # hidden, only the bottom line stays
    axis.spines["bottom"].set_color(AXIS)
    # the bottom line in a quiet grey
    axis.grid(axis=grid_axis, color=GRID, linewidth=1)
    # thin solid guide lines, across the chart unless the chart script asks for up and down
    axis.set_axisbelow(True)
    # draws the guide lines behind the data, not over it
    axis.tick_params(colors=MUTED, length=0, labelsize=9)
    # the axis numbers in light grey, with no tick marks
    axis.set_ylabel(y_label, color=SECONDARY, fontsize=9)
    # says what the numbers up the side are


def label_line_ends(axis, ends, gap):
    # writes a label to the right of where each line ends, moving labels apart when two lines end close together
    label_y = None
    # the height of the label placed last, nothing yet
    for x, y, text in sorted(ends, key=lambda end: end[1]):
        # each end is a position and a text. They are taken lowest first
        label_y = y if label_y is None else max(y, label_y + gap)
        # the label sits level with its line end, unless that is too close to the label below, in which case it moves up
        axis.annotate(text, xy=(x, y), xytext=(16, label_y), textcoords=("offset points", "data"), va="center", fontsize=9, color=INK, arrowprops={"arrowstyle": "-", "color": AXIS, "linewidth": 0.8}, annotation_clip=False)
        # writes the label 16 points to the right of the line end, at the height worked out above, with a thin grey line back to the end of its own line. The chart script leaves room for it in the right hand margin
