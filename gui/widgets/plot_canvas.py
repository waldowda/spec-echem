"""
Embedded matplotlib canvas, shared by the Instrument preview, the Run cockpit,
and the Results review tab. Static plots only (drawn on demand / post-segment).
"""
import functools
import inspect
import logging
import textwrap
from contextlib import contextmanager

import matplotlib
matplotlib.use("QtAgg")
import numpy as np
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.cm import ScalarMappable
from matplotlib.collections import LineCollection
from matplotlib.colors import Normalize
from matplotlib.ticker import EngFormatter

from spec_echem.gamry_data import POTENTIAL_COL, CURRENT_COL
from gui.styles import RING

logger = logging.getLogger(__name__)

# Below this a plot is not readable: the axis labels and the colorbar
# take a fixed number of pixels whatever the data does.
MIN_CANVAS_HEIGHT = 300

# Items per row of the live plot's status readout ("Step 2 of 3", "t = ...", "E = ...",
# "I = ..." fill one row; a PITT impedance sweep's three go on a second).
LIVE_STATUS_PER_ROW = 4


class _HandlerPairWithComma:
    """Legend handle for the data/fit pair: "● , - -".

    Requested: the dot and the dash sat against each other and read as one symbol.
    matplotlib's HandlerTuple can only space them, so this draws the marker, a
    comma, then a short dashed segment, echoing the label "data, fit".
    """

    def legend_artist(self, legend, orig_handle, fontsize, handlebox):
        from matplotlib.lines import Line2D
        from matplotlib.text import Text
        data_h, fit_h = orig_handle
        w, h = handlebox.width, handlebox.height
        y = h / 2.0
        # Spaced for the Win11 canvas, where at 0.30 the comma sat under the dot.
        dot = Line2D([w * 0.12], [y], linestyle="none", marker=data_h.get_marker(),
                     markersize=data_h.get_markersize(),
                     color=data_h.get_markerfacecolor())
        comma = Text(w * 0.44, y * 0.35, ",", fontsize=fontsize * 1.2, color="black",
                     ha="center", va="baseline")
        dash = Line2D([w * 0.62, w * 1.0], [y, y], linestyle=fit_h.get_linestyle(),
                      linewidth=fit_h.get_linewidth(), color=fit_h.get_color())
        for artist in (dot, comma, dash):
            handlebox.add_artist(artist)
        return dash


class DirectionKey:
    """Legend handle for the sweep-direction key: "── E ↑  - - E ↓" on ONE row.

    Requested 2026-12-14: which sweep was solid and which dashed could only be read
    from the footnote. One row, first in the legend, keeps a 3-cycle legend at four
    rows. The handle draws the solid sample, "E ↑" and the dashed sample, and widens
    its own box so the entry's label ("E ↓") lands after them.
    """

    def legend_artist(self, legend, orig_handle, fontsize, handlebox):
        from matplotlib.lines import Line2D
        from matplotlib.text import Text
        w, y = handlebox.width, handlebox.height / 2.0
        kw = {"color": "0.35", "linewidth": 1.2}
        solid = Line2D([0, w], [y, y], linestyle="-", **kw)
        up = Text(w + 0.4 * fontsize, y, "E ↑", fontsize=fontsize, color="black",
                  ha="left", va="center")
        x0 = w + 3.4 * fontsize
        dashed = Line2D([x0, x0 + w], [y, y], linestyle="--", **kw)
        for artist in (solid, up, dashed):
            handlebox.add_artist(artist)
        handlebox.width = x0 + w
        return dashed


def _emptiest_corner(curves, width=0.3, height=0.3):
    """The axes corner holding the fewest data points, for a legend.

    Requested 2026-12-14 for absorbance against E: a polaron rises with E and leaves
    the upper left empty, a bleach falls and fills it, so no fixed corner suits
    both. Ties go in reading order, upper left first.
    """
    xs = np.concatenate([np.ravel(x) for x, _ in curves]) if curves else np.array([])
    ys = np.concatenate([np.ravel(y) for _, y in curves]) if curves else np.array([])
    ok = np.isfinite(xs) & np.isfinite(ys)
    xs, ys = xs[ok], ys[ok]
    if xs.size == 0:
        return "upper left"
    fx = (xs - xs.min()) / ((np.ptp(xs)) or 1.0)
    fy = (ys - ys.min()) / ((np.ptp(ys)) or 1.0)
    left, right = fx <= width, fx >= 1 - width
    top, bottom = fy >= 1 - height, fy <= height
    counts = [("upper left", left & top), ("upper right", right & top),
              ("lower left", left & bottom), ("lower right", right & bottom)]
    return min(counts, key=lambda kv: int(kv[1].sum()))[0]


def _legend_corner(y):
    """Whichever RIGHT-hand corner the data is not in.

    The transient is always at t = 0, so the right half is always the emptier half
    and only the vertical choice is open. It is decided by counting where the
    right-hand data actually SITS, not by comparing the start and end levels.

    That comparison was the first attempt and it fails on the commonest shape here:
    a trace that overshoots and settles starts low, peaks, and comes back down, so
    end < start reads as "a decay" and sends the legend to the top -- where the data
    has been sitting the whole time. Reported 2026-10-02 on a +0.80 V doping step,
    which rises to 0.267 in a second and settles at 0.246, filling the top of the
    axes from end to end.

    Counting handles all three shapes with one rule: a decay leaves the top free, a
    growth leaves the bottom free, and an overshoot leaves the bottom free too.
    """
    y = np.asarray(y, dtype=float)
    finite = y[np.isfinite(y)]
    if finite.size < 4:
        return "upper right"
    lo, hi = float(np.nanmin(finite)), float(np.nanmax(finite))
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        return "upper right"
    mid = (lo + hi) / 2.0

    right = y[len(y) // 2:]
    right = right[np.isfinite(right)]
    if right.size == 0:
        return "upper right"
    above = int(np.count_nonzero(right > mid))
    # Ties go upward, which is the conventional corner.
    return "lower right" if above > right.size - above else "upper right"


# Characters per line in the fit legend. The parameter block's longest line,
# "y(0) = ... (A + sum of prefactors)  vs data ...", is ~55.
LEGEND_COLS = 60


def _records(method):
    """Remember the call, so the same plot can be re-drawn at a different size.

    Figure export needs to render what is on screen into a figure of its own, which
    means re-invoking the draw method with the same arguments. Recording it here
    rather than in each tab keeps the five save buttons from needing five pieces of
    bookkeeping that could each fall out of step with what was actually drawn.

    Calls made while rendering offscreen are NOT recorded: the export itself must not
    become the thing the canvas remembers.
    """
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        if not self._rendering:
            self._last_draw = (method, args, kwargs)
            self._custom_draw = None
        return method(self, *args, **kwargs)
    return wrapper


def _err_array(err):
    """Error bars as floats, None -> NaN (no bar); None when there are none."""
    if err is None:
        return None
    arr = np.array([np.nan if e is None else e for e in err], dtype=float)
    return None if not np.isfinite(arr).any() else arr


class MplCanvas(FigureCanvasQTAgg):
    def __init__(self, parent=None, xlabel="Wavelength (nm)", ylabel="Intensity (counts)"):
        self.fig = Figure(figsize=(5, 3), tight_layout=True)
        super().__init__(self.fig)
        self.setParent(parent)
        self._xlabel = xlabel
        self._ylabel = ylabel
        self._live_line = None   # persistent Line2D for the incremental live trace
        self._live_head = None   # the dot on its newest point
        self._live_text = None   # the status readout in its corner
        self._live_labels = None  # (xlabel, ylabel) the live plot was built with
        # (artist, raw text, warn) for the footnote, so a resize can rewrap it. The
        # wrap depends on the canvas width, and one computed at draw time ran off
        # both edges once the window was narrowed.
        self._footnote = None
        self._frozen_axes = None   # matplotlib < 3.6: axes _layout_footnote has frozen
        # True only while render_to_figure() has this canvas pointed at an offscreen
        # figure, which suppresses the widget repaint at the end of every draw method.
        self._rendering = False
        # (method, args, kwargs) of the last plot drawn on screen; see _records.
        self._last_draw = None
        # (draw, data) for a plot a TAB composed on the axes itself rather than
        # through one draw method -- see record_draw.
        self._custom_draw = None
        self.ax = self.fig.add_subplot(111)
        # A FigureCanvas reports a minimumSizeHint of 10 px, so a layout that is
        # short of room squeezes the plot to nothing rather than squeezing anything
        # else -- two stacked canvases on the Results tab came out ~150 px each with
        # the axes unreadable (2026-10-01). This is the height below which a
        # spectrum stops being worth looking at; the tab scrolls instead.
        self.setMinimumHeight(MIN_CANVAS_HEIGHT)
        self._decorate()
        self.mpl_connect("resize_event", self._on_resize)

    # --- offscreen rendering -------------------------------------------------
    #
    # A saved figure must NOT inherit the window it happened to be drawn in. Three
    # attempts at the linearity-plot legend in September 2026 failed because they
    # were developed against a wide Mac canvas and broke at the rig's ~6.4x3.8 in,
    # and the same cause makes a figure saved on one machine differ from the same
    # figure saved on the other.
    #
    # The seam is the FIGURE this canvas points at, not the axes passed to each
    # draw method. Every draw method here already clears and rebuilds the figure it
    # is given (_new_axes, or plot_fit's own gridspec), so pointing the canvas
    # somewhere else for the duration is enough -- where threading an `ax=` argument
    # through eight public methods and four private helpers would touch every one of
    # them and still leave the footnote layout, which needs the FIGURE's width.

    # Everything a draw method may rebind. resid_ax exists only after plot_fit, and
    # plot_fit also overwrites _xlabel/_ylabel -- rendering offscreen must not leave
    # the widget relabeled.
    _RETARGET_ATTRS = ("fig", "ax", "resid_ax", "_live_line", "_live_head", "_live_text", "_live_labels", "_footnote",
                       "_frozen_axes",
                       "_xlabel", "_ylabel")

    @contextmanager
    def _retarget(self, fig):
        """Point this canvas's draw methods at `fig` for the duration.

        Restores every attribute afterwards, including ones that did not exist
        before, so the on-screen plot is bit-for-bit what it was.
        """
        missing = object()
        saved = {name: getattr(self, name, missing) for name in self._RETARGET_ATTRS}
        self.fig = fig
        self._live_line = None
        self._footnote = None
        self._rendering = True
        try:
            yield fig
        finally:
            self._rendering = False
            for name, value in saved.items():
                if value is missing:
                    if hasattr(self, name):
                        delattr(self, name)
                else:
                    setattr(self, name, value)

    def render_to_figure(self, draw, figsize=(6.5, 4.5), dpi=300, footnote=None):
        """Draw a plot into a FRESH figure of exactly `figsize`, and return it.

        `draw` is a zero-argument callable that invokes one of this canvas's draw
        methods, e.g. `lambda: canvas.show_absorbance(df, title=t)`. It renders at
        the given size rather than the widget's, so the result does not depend on
        the window -- which is the whole point.

        `footnote` is APPENDED to whatever the plot drew for itself rather than
        replacing it: the ladder already uses its footnote to say what it excluded,
        and provenance must not silently delete that.
        """
        fig = Figure(figsize=figsize, dpi=dpi, tight_layout=True)
        with self._retarget(fig):
            draw()
            if footnote:
                existing = self._footnote
                warn, color = False, None
                if existing is not None:
                    # One artist, not two overprinted: take the text, drop the old.
                    # Keep its style: redrawn plain, a red warning turned grey and
                    # smaller when the stamp was ticked (seen 2026-12-11).
                    footnote = f"{existing[1]}\n{footnote}"
                    warn = existing[0].get_fontweight() == "bold"
                    color = existing[0].get_color()
                    existing[0].remove()
                    self._footnote = None
                self._draw_footnote(footnote, warn, color)
        return fig

    def record_draw(self, draw, data=None):
        """Register a plot a tab composed on the axes ITSELF, so it can be re-drawn.

        @_records covers the draw methods here, but a tab that builds its own
        subplots or adds a twin axis afterwards is not one call, so what it drew was
        invisible to the exporter -- and Save figure then wrote whatever plot came
        BEFORE it, silently and under the new plot's name. `draw` is zero-argument;
        `data` is zero-argument returning a DataFrame, or None where the plot has no
        tabular form.
        """
        if not self._rendering:
            self._last_draw = None
            self._custom_draw = (draw, data)

    def last_draw_unmarked(self):
        """last_draw() with the red wavelength line left out, or None when the last
        plot has no such line. Lets the Export window offer the line as a choice."""
        if self._custom_draw is not None or self._last_draw is None:
            return None
        method, args, kwargs = self._last_draw
        if kwargs.get("mark_wl") is None:
            return None
        kwargs = dict(kwargs, mark_wl=None)
        return lambda: method(self, *args, **kwargs)

    def last_draw_legends(self):
        """For a fit plot with a short legend: a callable taking "short", "full" or
        "none" and returning a zero-argument re-draw with that legend; else None.
        Lets the Export window offer the choice (2026-12-09)."""
        if self._custom_draw is not None or self._last_draw is None:
            return None
        method, args, kwargs = self._last_draw
        if method.__name__ != "plot_fit" or kwargs.get("note_short") is None:
            return None

        def with_legend(mode):
            kw = dict(kwargs, legend=mode)
            return lambda: method(self, *args, **kw)
        return with_legend

    def last_legend(self):
        """The legend the last fit plot was drawn with, or None."""
        if self._custom_draw is not None or self._last_draw is None:
            return None
        method, _args, kwargs = self._last_draw
        return kwargs.get("legend", "full") if method.__name__ == "plot_fit" else None

    def last_draw(self):
        """A zero-argument callable that re-draws the last plot, or None."""
        if self._custom_draw is not None:
            return self._custom_draw[0]
        if self._last_draw is None:
            return None
        method, args, kwargs = self._last_draw
        return lambda: method(self, *args, **kwargs)

    def last_data(self):
        """The last plot's data as a tidy DataFrame, or None where there is none.

        Derived from the recorded call, so a plot gets a CSV without its tab having
        to describe its own contents a second time -- a second description is a
        second thing that can disagree with the figure.

        None is the right answer for the 2-D views (absorbance against wavelength
        AND time): that is a matrix already archived as .h5 and .txt, so a CSV of it
        would be a worse copy of something on disk.
        """
        if self._custom_draw is not None:
            data = self._custom_draw[1]
            return data() if callable(data) else None
        if self._last_draw is None:
            return None
        import pandas as pd

        method, args, kwargs = self._last_draw
        name = method.__name__
        try:
            if name in ("show_cv", "show_chrono"):
                return args[0].copy()
            if name == "show_spectrum":
                return pd.DataFrame({self._xlabel: np.asarray(args[0], dtype=float),
                                     self._ylabel: np.asarray(args[1], dtype=float)})
            if name == "plot_fit":
                t, y, fit_y = args[0], args[1], args[2]
                frame = pd.DataFrame({"x": np.asarray(t, dtype=float),
                                      "y": np.asarray(y, dtype=float)})
                if fit_y is not None and len(np.asarray(fit_y)) == len(frame):
                    frame["fit"] = np.asarray(fit_y, dtype=float)
                    frame["residual"] = frame["y"] - frame["fit"]
                return frame
            if name == "plot_series":
                x, series = args[0], args[1]
                if isinstance(x, dict):
                    # One x per series: a row per x any series has, NaN where a
                    # series has no point there.
                    xs = sorted({float(v) for key in series for v in x[key]})
                    frame = pd.DataFrame({"x": np.asarray(xs, dtype=float)})
                    for key, values in series.items():
                        col = pd.Series(np.asarray(values, dtype=float),
                                        index=np.asarray(x[key], dtype=float))
                        frame[str(key)] = col.reindex(frame["x"]).to_numpy()
                    return frame
                frame = pd.DataFrame({"x": np.asarray(x, dtype=float)})
                for key, values in series.items():
                    frame[str(key)] = np.asarray(values, dtype=float)
                return frame
            if name == "plot_multi_xy":
                # Long format: these curves do NOT share an x, so one column each
                # would be a lie about which y belongs to which x.
                rows = []
                for curve in args[0]:
                    cx, cy, label = curve[0], curve[1], curve[2]
                    style = curve[3] if len(curve) > 3 else {}
                    errs = {key: _err_array(style.get(key)) for key in ("xerr", "yerr")}
                    span = _err_array(style.get("xspan"))
                    for k, (xi, yi) in enumerate(zip(np.asarray(cx, dtype=float),
                                                     np.asarray(cy, dtype=float))):
                        row = {"series": str(label).lstrip("_"), "x": xi, "y": yi}
                        for key, err in errs.items():
                            if err is not None:
                                row[key[0] + "_err"] = err[k]
                        if span is not None:
                            row["x_half_interval"] = span[k]
                        rows.append(row)
                return pd.DataFrame(rows)
        except Exception:  # noqa: BLE001 — a CSV that cannot be built is not an error
            logger.debug("no tabular form for %s", name, exc_info=True)
        return None

    def last_matrix(self):
        """The 2-D block the last plot SHOWS, or None.

        last_data() returns None for these because a block has no per-trace form;
        the figure dialog widens this one into a CSV and writes it to Igor as a 2-D
        wave instead.

        Cut to the plot's wavelength window, exactly as show_absorbance applies it
        (only when both ends are given). The whole frame was returned until
        2026-10-03, so a plot windowed to 600-1000 nm exported every pixel from
        ~144 to ~1308 nm -- data the figure saved beside it did not show.
        """
        if self._last_draw is None:
            return None
        method, args, kwargs = self._last_draw
        if method.__name__ != "show_absorbance" or not args:
            return None
        call = inspect.signature(method).bind(self, *args, **kwargs).arguments
        frame = call.get("absorb_df")
        if getattr(frame, "ndim", 0) != 2:
            return None
        lo, hi = call.get("wl_min"), call.get("wl_max")
        if lo is not None and hi is not None:
            wl = np.asarray(frame.index.values, dtype=float)
            frame = frame[(wl >= lo) & (wl <= hi)]
        return frame

    # --- data cursor --------------------------------------------------------
    #
    # Requested 2026-11-06 for the Analysis tab's traces vs time: toggle a cursor
    # that reads off x and y as the mouse moves. It SNAPS to the nearest plotted
    # point, so the numbers are data rather than the mouse's position. Drawn only on
    # this widget: an export re-runs the recorded draw into a fresh figure, so the
    # cursor can never end up in a saved figure or its CSV.

    DATA_PREFERENCE_PX = 12.0

    def set_readout(self, on):
        """Turn the data cursor on or off."""
        on = bool(on)
        if on and getattr(self, "_readout_cids", None) is None:
            self._readout_cids = (
                self.mpl_connect("motion_notify_event", self._on_readout_motion),
                self.mpl_connect("figure_leave_event", lambda _e: self._clear_readout()),
            )
        elif not on and getattr(self, "_readout_cids", None) is not None:
            for cid in self._readout_cids:
                self.mpl_disconnect(cid)
            self._readout_cids = None
            self._clear_readout()

    def readout_on(self):
        return getattr(self, "_readout_cids", None) is not None

    def _clear_readout(self):
        """Remove the cursor's dot and label, if they are still on this figure."""
        removed = False
        for name in ("_readout_dot", "_readout_text"):
            artist = getattr(self, name, None)
            setattr(self, name, None)
            if artist is not None and artist.figure is self.fig:
                artist.remove()
                removed = True
        self._readout_key = None
        if removed:
            self.draw_idle()

    def nearest_point(self, ax, px, py):
        """(x, y) of the plotted point under the pixel (px, py) on `ax`, or None.

        Follows the mouse's x, as a cursor on a trace vs time should: on each line,
        the point nearest in x; of those, the one nearest the mouse vertically.
        Nearest in a straight line was tried first and jumped back to an earlier
        time whenever the mouse sat below a steep rise. Measured in pixels; only
        lines in data coordinates count, so an axhline at zero is not data.

        Measured points beat a drawn curve: a line with no markers (a fit) only
        wins when it is clearly closer, by DATA_PREFERENCE_PX. Otherwise a fit drawn
        through the data read out the model, not the measurement.
        """
        best = None
        for line in ax.get_lines():
            if line is getattr(self, "_readout_dot", None):
                continue
            if line.get_transform() is not ax.transData:
                continue
            if line.get_marker() in ("_", "|"):
                continue    # an error bar's cap: the end of a CI, not a point
            x = np.asarray(line.get_xdata(), dtype=float)
            y = np.asarray(line.get_ydata(), dtype=float)
            ok = np.isfinite(x) & np.isfinite(y)
            if not ok.any():
                continue
            x, y = x[ok], y[ok]
            pts = ax.transData.transform(np.column_stack([x, y]))
            k = int(np.argmin(np.abs(pts[:, 0] - px)))
            dy = abs(float(pts[k, 1]) - py)
            if line.get_marker() in (None, "None", "none", ""):
                dy += self.DATA_PREFERENCE_PX
            if best is None or dy < best[0]:
                best = (dy, float(x[k]), float(y[k]))
        return None if best is None else (best[1], best[2])

    def _on_readout_motion(self, event):
        ax = event.inaxes
        if self._rendering or ax is None or ax.figure is not self.fig:
            self._clear_readout()
            return
        hit = self.nearest_point(ax, event.x, event.y)
        if hit is None:
            self._clear_readout()
            return
        x, y = hit
        if getattr(self, "_readout_key", None) == (id(ax), x, y):
            return          # same point: skip the redraw
        dot, text = getattr(self, "_readout_dot", None), getattr(self, "_readout_text", None)
        if dot is None or dot.axes is not ax or dot.figure is not self.fig:
            self._clear_readout()
            (dot,) = ax.plot([x], [y], "o", ms=7, mfc="none", mec="#d62728",
                             mew=1.5, zorder=10)
            text = ax.annotate("", xy=(x, y), xytext=(8, 8),
                               textcoords="offset points", fontsize=8, zorder=11,
                               bbox=dict(boxstyle="round,pad=0.25", fc="white",
                                         ec="#d62728", alpha=0.9))
            self._readout_dot, self._readout_text = dot, text
        dot.set_data([x], [y])
        # Shared x: the residual panel has no x-label of its own.
        xlabel = ax.get_xlabel() or self.ax.get_xlabel() or "x"
        ylabel = ax.get_ylabel() or "y"
        label = f"{xlabel}: {x:.6g}\n{ylabel}: {y:.6g}"
        notes_ax, notes = getattr(self, "_point_notes", (None, {}))
        if notes_ax is ax and (x, y) in notes:
            label += "\n" + notes[(x, y)]
        text.set_text(label)
        text.xy = (x, y)
        # Label on the side away from the nearer edge,
        # and below the point in the upper half, so it stays inside the axes.
        # In axes fractions, so a log axis is judged as it is drawn.
        fx, fy = ax.transAxes.inverted().transform(ax.transData.transform((x, y)))
        right, upper = fx > 0.6, fy > 0.5
        text.set_position((-8 if right else 8, -8 if upper else 8))
        text.set_ha("right" if right else "left")
        text.set_va("top" if upper else "bottom")
        self._readout_key = (id(ax), x, y)
        self.draw_idle()

    def draw_idle(self, *args, **kwargs):
        # Nothing to repaint while pointed at an offscreen figure: the widget is not
        # what is being drawn. Every draw method ends with this call.
        if getattr(self, "_rendering", False):
            return
        return super().draw_idle(*args, **kwargs)

    def _set_layout(self, mode):
        """Select tight or constrained layout across matplotlib versions.

        set_layout_engine() arrived in matplotlib 3.6. The 32-bit SpecEchem32 env is
        Python 3.7 with an older matplotlib that has only the boolean setters, and
        calling the new API there raised AttributeError from _new_axes -- which every
        plot goes through, so the GUI died at startup on the Gamry rig.
        """
        try:
            if hasattr(self.fig, "set_layout_engine"):
                self.fig.set_layout_engine(mode)
            elif mode == "constrained":
                # Mutually exclusive on the old API, so clear one before the other.
                self.fig.set_tight_layout(False)
                self.fig.set_constrained_layout(True)
            elif mode == "none":
                # No engine at all: the caller is about to place the axes itself
                # with tight_layout(rect=...), which an engine would then override.
                self.fig.set_constrained_layout(False)
                self.fig.set_tight_layout(False)
            else:
                self.fig.set_constrained_layout(False)
                self.fig.set_tight_layout(True)
        except Exception:  # noqa: BLE001
            # Deliberately broad. Layout is COSMETIC, and this call sits in
            # _new_axes, which every plot goes through -- so an unsupported spelling
            # on some matplotlib version takes the whole GUI down at startup, which
            # is exactly what happened on SpecEchem32. A slightly misaligned label
            # beats an application that will not launch. The fallback branch cannot
            # be tested from the dev machine: on matplotlib >= 3.6 the old setters
            # delegate to the new API, so removing it to simulate an old version
            # breaks the very path being tested.
            logger.debug("layout engine %r unsupported by this matplotlib", mode)

    def _new_axes(self):
        """Fresh axes on a cleared figure — also removes any prior colorbar. Drops
        the live line so update_live_line() rebuilds it (e.g. on a new segment)."""
        self.fig.clear()
        self._live_line = None
        # plot_fit() switches the engine to constrained for its shared-x layout;
        # every other plot wants tight, so restore it here.
        self._set_layout("tight")
        self.ax = self.fig.add_subplot(111)

    def _decorate(self, title=None):
        self.ax.set_xlabel(self._xlabel)
        self.ax.set_ylabel(self._ylabel)
        if title:
            self.ax.set_title(title)
        self.ax.grid(True, alpha=0.3)

    def clear(self):
        self._new_axes()
        self._decorate()
        self.draw_idle()

    @_records
    def show_spectrum(self, wavelengths, values, title=None, ylabel="Intensity (counts)",
                      mark_max=False):
        """Single intensity/absorbance trace vs wavelength. mark_max annotates the
        peak with its value — used by the raw-counts test to show the detector level."""
        self._ylabel = ylabel
        self._new_axes()
        self.ax.plot(wavelengths, values, lw=1.0, color="#1f77b4")
        if mark_max and len(values):
            i = int(np.argmax(values))
            xmax, ymax = wavelengths[i], values[i]
            self.ax.plot([xmax], [ymax], "o", color="#d62728", ms=5)
            self.ax.annotate(f"max {ymax:.0f} counts @ {xmax:.0f} nm",
                             xy=(xmax, ymax), xytext=(0.98, 0.96),
                             textcoords="axes fraction", ha="right", va="top",
                             fontsize=8, color="#d62728")
        self._decorate(title)
        self.draw_idle()

    @_records
    def show_cv(self, df, title=None):
        """Cyclic voltammogram: current vs potential (I vs E). Each cycle has its fixed
        color (gui.styles.cycle_color, the same cycle number the same color in every
        run) and each sweep its line style, oxidizing solid, reducing dashed
        (requested 2026-12-16), as on Analysis > CV."""
        from spec_echem.cv_optics import cv_cycles, cv_rising
        from gui.styles import CV_LINESTYLE, cycle_color
        self._xlabel, self._ylabel = "Potential (V)", "Current (A)"
        self._new_axes()
        v = df[POTENTIAL_COL].values
        i = df[CURRENT_COL].values
        cycles = cv_cycles(v)
        rising = cv_rising(v)
        n = int(cycles.max()) if cycles.size else 1
        # Runs of one (cycle, direction), each joined to the sample before it.
        key = cycles * 2 + rising.astype(int)
        starts = np.r_[0, np.nonzero(np.diff(key))[0] + 1]
        stops = np.r_[starts[1:], key.size]
        labelled = set()
        for a, b in zip(starts, stops):
            c = int(cycles[a])
            up = bool(rising[a])
            # One legend entry per cycle, on a solid sweep where the cycle has one,
            # so the legend shows color and the line style keeps meaning direction.
            has_up = bool(np.any(rising[cycles == c]))
            label = "_nolegend_"
            if n > 1 and c not in labelled and (up or not has_up):
                label = f"cycle {c}"
                labelled.add(c)
            lo = max(int(a) - 1, 0)
            self.ax.plot(v[lo:b], i[lo:b], lw=1.0, color=cycle_color(c),
                         linestyle=CV_LINESTYLE["oxidizing" if up else "reducing"],
                         label=label)
        if n > 1:
            # Upper left (requested 2026-12-14): on a CV that corner is the
            # quiet one -- little current at low E -- and a fixed place reads faster
            # than one that moves between runs.
            self.ax.legend(fontsize=7, loc="upper left", framealpha=0.9)
        self._decorate(title)
        self.draw_idle()

    @_records
    def show_chrono(self, df, title=None):
        """Chronoamperometry: current vs corrected time (I vs t)."""
        self._xlabel, self._ylabel = "Time (s)", "Current (A)"
        self._new_axes()
        self.ax.plot(df["Corrected time (s)"].values, df[CURRENT_COL].values,
                     lw=1.0, color="#1f77b4")
        self._decorate(title)
        self.draw_idle()

    def show_potential_vs_time(self, df, title=None):
        """A GITT step: potential vs time (E vs t). The current is the setting in a
        galvanostat; the potential is what was measured."""
        self._xlabel, self._ylabel = "Time in step (s)", "Potential (V)"
        self._new_axes()
        self.ax.plot(df["Corrected time (s)"].values, df[POTENTIAL_COL].values,
                     lw=1.0, color="#1f77b4")
        self._decorate(title)
        self.draw_idle()

    @_records
    def show_nyquist(self, df, title=None):
        """A step swept for impedance: -Z'' vs Z' (Nyquist), each axis fitted to its
        own data (not equal ohm scales; see update_live_line). Points the instrument
        returned no value for (ok = 0) are left out."""
        self._xlabel, self._ylabel = "Z\u2032 (\u03a9)", "\u2212Z\u2033 (\u03a9)"
        self._new_axes()
        ok = df["ok"].values.astype(bool) if "ok" in df else np.ones(len(df), bool)
        if "zreal" in df and "zimag" in df:
            self.ax.plot(df["zreal"].values[ok], -df["zimag"].values[ok], "o-",
                         ms=3, lw=0.8, color="#1f77b4")
        self._decorate(title)
        self.draw_idle()

    def update_live_line(self, x, y, xlabel, ylabel, title=None, y_unit=None,
                         status=None, x_unit=None, equal_aspect=False):
        """Incremental live echem trace mid-run (red = running). Reuses ONE Line2D
        and just updates its data + rescales, instead of clearing and rebuilding the
        whole figure each tick — a much lighter redraw, so it holds the GIL only
        briefly and doesn't jitter the spectra cadence on the worker thread. The
        line resets whenever the axes are cleared (_new_axes → _live_line=None),
        e.g. show_message() at the start of each segment. Generic x/y so the caller
        picks I-vs-E (CV) or I-vs-t (chrono) from the EchemData arrays.

        `y_unit` labels the y ticks in engineering units ("20.19 µA", "8 nA"). The
        axis always autoscales to the data, which on a steady hold means zooming into
        nA of noise, and the default formatter then wrote an offset such as
        "1e-9+3.027e-5" (2026-09-25, a 30 uA hold on a resistor). An engineering
        formatter writes full values instead, so the ticks stay readable at any zoom.
        A minimum span was tried first and rejected at the rig: it made a hold look
        flat when it was not, which is the plot deciding what the user sees.

        The newest point carries a blue dot, and `status` (e.g. "Cycle 2 of 3 ...")
        is written on one line between the title and the axes, both updated every
        tick. Outside the axes so it can never cover data: in the top-left corner it
        hid the start of every doping transient. Requested
        2026-10-07: at 1 mV/s a point arrives every 20 s, and a slowly growing line
        did not show that the run was moving, where it was, or which cycle it was on.

        A change of axis labels starts a fresh plot, so one canvas can go from a
        PITT step's current to its impedance sweep and back (2026-11-12).
        `equal_aspect` (the name is historical) marks every point, one dot per
        frequency, for a Nyquist plot. Each axis fits its own data, as on every
        other plot, so the plot keeps the canvas's shape. Equal ohm scales were
        tried and rejected at the rig (2026-12-04): they made a sweep whose Z'
        barely moves either a thin strip or a plot mostly empty."""
        if self._live_line is None or self._live_labels != (xlabel, ylabel):
            self._xlabel, self._ylabel = xlabel, ylabel
            self._new_axes()
            self._live_labels = (xlabel, ylabel)
            (self._live_line,) = self.ax.plot(
                [], [], "o-" if equal_aspect else "-", ms=3, lw=1.0, color="#d62728")
            (self._live_head,) = self.ax.plot([], [], "o", ms=4, color="#1f77b4",
                                              zorder=3)
            self._live_text = self.ax.text(
                0.5, 1.015, "", transform=self.ax.transAxes, va="bottom",
                ha="center", fontsize=9, family="monospace", color="#1f77b4")
            # Kept OUT of tight_layout. In it, a readout wider than the axes made
            # the layout narrow the axes to fit the text, so the plot shrank each
            # time the readout grew -- the PITT impedance readout did this
            # (2026-11-12). Wrapped into rows of LIVE_STATUS_PER_ROW items instead.
            self._live_text.set_in_layout(False)
            self._live_title = title
            self._live_rows = 1
            if y_unit:
                self.ax.yaxis.set_major_formatter(EngFormatter(unit=y_unit))
            if x_unit:
                self.ax.xaxis.set_major_formatter(EngFormatter(unit=x_unit))
            self._decorate(title)
            if title:
                self.ax.set_title(title, pad=16)     # room for the status line
        self._live_line.set_data(x, y)
        if len(x):
            self._live_head.set_data([x[-1]], [y[-1]])
        items = (status or "").splitlines()
        rows = ["   ".join(items[n:n + LIVE_STATUS_PER_ROW])
                for n in range(0, len(items), LIVE_STATUS_PER_ROW)] or [""]
        self._live_text.set_text("\n".join(rows))
        self._live_text.set_visible(bool(status))
        if len(rows) != self._live_rows and self._live_title:
            # The title rises by one text line per extra row, so the two never overlap.
            self._live_rows = len(rows)
            # 14 pt a row, not 12: on a rig PC (2026-12-18) the monospace rows drew
            # 18% taller than on the Mac and the title sat 0.7 px into them.
            self.ax.set_title(self._live_title, pad=16 + 14 * (len(rows) - 1))
        self.ax.relim()
        self.ax.autoscale_view()
        self.draw_idle()

    @_records
    def show_linearity(self, times, counts, result, full_scale=65535, title=None):
        """
        Detector response vs integration time: measured points, the fitted linear
        region, the ADC ceiling, and the linearity limit / recommended time.
        `result` is a dict from spec_echem.linearity.analyze_linearity.
        """
        self._xlabel, self._ylabel = "Integration time (ms)", "Counts (peak pixel)"
        self._new_axes()

        times = np.asarray(times, float)
        self.ax.plot(times, counts, "o", ms=4, color="#1f77b4", label="measured", zorder=3)

        # The fitted linear region, extrapolated across the full ramp so the
        # departure from linearity is visible as the gap between line and points.
        fit = result["offset"] + result["slope"] * times
        self.ax.plot(times, fit, "--", lw=1.0, color="#2ca02c", label="linear fit", zorder=2)

        # How high the DATA actually goes. The source is not fixed -- an ND filter or
        # a diffuser in the path changes it by orders of magnitude -- so a y-axis pinned
        # to the ADC ceiling leaves a well-attenuated ramp squashed onto the bottom
        # axis, which is what it used to do.
        counts_rec = result.get("counts_recommended")
        data_top = max(float(np.max(counts)), float(np.max(fit)))
        if counts_rec is not None and result.get("bound_by") == "fill":
            data_top = max(data_top, float(counts_rec))
        # Keep the ceiling in view when the ramp gets anywhere near it -- that is the
        # whole point of the plot when the source is bright. Drop it when the data is
        # nowhere close, but SAY so rather than silently omitting a reference line.
        show_full_scale = data_top >= 0.5 * full_scale

        # Every reference line is named in the LEGEND, not by free text on the axes.
        # Free labels collided at one canvas size or another -- the limit ran off the
        # right edge, the ADC line struck through "recommended", then the stacked
        # corner labels covered "ADC full scale" on the Win11 rig's narrower canvas.
        # The legend lays itself out, lower-right.
        if show_full_scale:
            self.ax.axhline(full_scale, ls=":", lw=1.0, color="#888",
                            label=f"ADC full scale ({full_scale:g})")

        # The fill cap usually decides the working point (the detector stays linear
        # nearly to the clip), so show it -- otherwise the recommendation looks arbitrary.
        if counts_rec is not None and result.get("bound_by") == "fill":
            self.ax.axhline(counts_rec, ls=":", lw=1.0, color="#ff7f0e",
                            label=f"max fill ({counts_rec / full_scale * 100:.0f}% FS)")

        if result.get("t_limit") is not None:
            self.ax.axvline(result["t_limit"], ls="-", lw=1.0, color="#d62728",
                            alpha=0.7, label=f"linear limit {result['t_limit']:.4g} ms")
        t_rec = result.get("t_recommended")
        if t_rec is not None:
            self.ax.axvline(t_rec, ls="-", lw=1.4, color="#ff7f0e", alpha=0.9,
                            label=f"suggested {t_rec:.4g} ms")

        if show_full_scale:
            self.ax.set_ylim(0, full_scale * 1.08)
        else:
            self.ax.set_ylim(0, data_top * 1.15)
            self.ax.annotate(
                f"ADC full scale {full_scale:g}, off scale "
                f"(peak reaches {data_top / full_scale * 100:.1f}% of it)",
                xy=(0.03, 0.03), xycoords="axes fraction",
                fontsize=7, color="#888", ha="left", va="bottom", clip_on=True)
        # Lower right: upper-left collides with the ADC full-scale label.
        # Lower-right, inside the axes -- the user preferred it to a legend outside,
        # which cost the plot a third of its width. To keep it short, the data and
        # its fit share ONE line (both symbols, one label); each reference line then
        # gets its own. One row fewer is what keeps it off the ramp.
        handles, labels = self.ax.get_legend_handles_labels()
        by_label = dict(zip(labels, handles))
        pair = [by_label.pop(k) for k in ("measured", "linear fit") if k in by_label]
        if len(pair) == 2:
            handles = [tuple(pair)] + list(by_label.values())
            # Short on purpose (requested): the legend is as wide as its longest
            # label, and narrower means less of the ramp behind it.
            labels = ["data, fit"] + list(by_label.keys())
        self.ax.legend(handles, labels, fontsize=7, loc="lower right",
                       handlelength=3.0,
                       handler_map={tuple: _HandlerPairWithComma()})
        self._decorate(title)
        self.draw_idle()

    @_records
    def plot_series(self, x, series, xlabel, ylabel, title=None, styles=None,
                    yerr=None, flags=None, logy=False, footnote="", notes=None):
        """Several named y-series against one x, as markers joined by lines. `x` may
        instead be {name: x}, one x per series, when the series sit at different x.

        NaN is left as NaN on purpose: the analysis tab uses it where a fit failed, so
        the line shows a visible gap rather than joining across a potential that was
        never measured. Silently dropping those points would hide which ones failed.

        `styles` overrides plot kwargs per series name -- the ladder uses it to draw
        dedoping dashed against the same color as its doping counterpart. `yerr` adds
        error bars per series; NaN entries there simply draw no bar on that point.
        `flags` marks individual points with a hollow ring: the ladder uses it for a
        fit that converged but failed a check, which is PLOTTED rather than dropped so
        the value can be judged, with the ring saying not to trust it blindly.
        `notes` adds a line per point to the data cursor's label ({name: [str]};
        "" for none): the Kinetics plot uses it for a component's share of the
        amplitude.
        """
        import numpy as _np

        self._xlabel, self._ylabel = xlabel, ylabel
        self._new_axes()
        x_of = x if isinstance(x, dict) else None
        shared = None if x_of is not None else _np.asarray(x, dtype=float)
        point_notes = {}
        self._point_notes = (self.ax, point_notes)
        for name, y in series.items():
            x = _np.asarray(x_of[name], dtype=float) if x_of is not None else shared
            kw = dict(marker="o", ms=4, lw=1.0)
            kw.update((styles or {}).get(name, {}))
            marked = (flags or {}).get(name)
            err = (yerr or {}).get(name)
            for xi, yi, note in zip(x, _np.asarray(y, dtype=float),
                                    (notes or {}).get(name) or ()):
                if note and _np.isfinite(xi) and _np.isfinite(yi):
                    point_notes[(float(xi), float(yi))] = note
            if err is None:
                self.ax.plot(x, _np.asarray(y, dtype=float), label=str(name), **kw)
            else:
                # capsize so a point whose interval is smaller than the marker still
                # reads as "measured precisely" rather than "no error bar drawn".
                self.ax.errorbar(x, _np.asarray(y, dtype=float),
                                 yerr=_np.asarray(err, dtype=float),
                                 label=str(name), capsize=3, elinewidth=1.0, **kw)
            if marked is not None and any(marked):
                m = _np.asarray(marked, dtype=bool)
                yy = _np.asarray(y, dtype=float)
                self.ax.plot(_np.asarray(x, dtype=float)[m], yy[m], zorder=6,
                             label="_nolegend_", **RING)
        if logy:
            # symlog, not log: the ratio view can legitimately be near zero, and a
            # hard log axis would drop those points silently.
            self.ax.set_yscale("symlog", linthresh=1e-3)
        if len(series) > 1:
            self.ax.legend(fontsize="small")
        self._decorate(title)
        if footnote:
            # The ladder states here what its filters removed -- an exclusion the
            # reader cannot see is worse than no filter at all.
            self._draw_footnote(footnote)
        self.draw_idle()

    @_records
    def plot_fit(self, t, y, fit_y, xlabel, ylabel, title=None, window=None,
                 note=None, fit_ok=True, caution=None, note_short=None,
                 legend="full", review=None):
        """Data with the fitted curve over it, plus a residual strip.

        The residual panel is the point: an exponential and a stretched exponential
        drawn over the same decay look nearly identical at this size, and the way you
        tell them apart is structure in the residuals. Overlap alone would let a
        visibly wrong model pass.

        `window` shades the excluded region so it is obvious which points the fit
        actually used. fit_y may be None (a failed fit) — the data still plots, which
        is what you need in order to choose a better window.
        """
        self._xlabel, self._ylabel = xlabel, ylabel
        self.fig.clear()
        self._live_line = None
        # tight_layout cannot handle the shared-x gridspec below and silently clips
        # the y-label and the x-label off the canvas; constrained layout handles it.
        self._set_layout("constrained")
        # Residuals go ABOVE the data: that is the convention in the spectroscopy
        # fitting this sits next to (XPS, NMR, IR). Reflectivity and astronomy put
        # them below, which is the other common choice -- not a neutral default.
        gs = self.fig.add_gridspec(2, 1, height_ratios=[1, 3], hspace=0.05)
        self.ax = self.fig.add_subplot(gs[1])
        self.resid_ax = self.fig.add_subplot(gs[0], sharex=self.ax)

        t = np.asarray(t, dtype=float)
        y = np.asarray(y, dtype=float)
        self.ax.plot(t, y, "o", ms=2.5, color="#1f77b4", alpha=0.55, label="data",
                     zorder=2)

        if fit_y is not None:
            fit_y = np.asarray(fit_y, dtype=float)
            # A fit under review is still drawn, dashed and amber so it reads as a
            # caution rather than an endorsement.
            color = "#d62728" if fit_ok else "#e07b00"
            # The concern goes INTO the legend entry, in amber, with an amber frame
            # round the box. Requested: "I would remove the box and put the NEEDS REVIEW
            # section in the legend in amber... so you would not need that big in
            # your face box." The banner was covering the parameters it sat next to.
            # legend: "full" (note), "short" (note_short, with the whole review
            # reason under the plot) or "none" (an export whose caption carries the
            # numbers). docs/fit-legend-plan.md, 2026-12-09.
            short = legend == "short" and note_short is not None
            label = ((note_short if short else note)
                     or ("fit" if fit_ok else "fit — needs review"))
            if caution:
                label = f"{label}\n{caution}"
            # Wrapped: one long line sets the legend's width, and a review reason
            # (~150 characters) made it ~1100 px wide, so it went outside the axes
            # and squeezed the plot into a quarter of the figure (2026-12-09).
            label = "\n".join(
                textwrap.fill(line, LEGEND_COLS, subsequent_indent="    ")
                for line in label.splitlines() or [""])
            self.ax.plot(t, fit_y, "-" if fit_ok else "--", lw=1.4, color=color,
                         label=label, zorder=3)
            resid = y - fit_y
            self.resid_ax.plot(t, resid, "o", ms=2.0, color="#1f77b4", alpha=0.6)
            self.resid_ax.axhline(0.0, ls="-", lw=0.8, color=color, alpha=0.8)

            # NOT loc="best". This legend carries the whole parameter block, so it
            # is large enough that "best" has no good option -- and it then resolves
            # DIFFERENTLY on different machines and window sizes, which is how it
            # came to sit on top of the transient on the Win11 rig while landing
            # upper-right on the Mac for the same data (2026-10-01).
            #
            # The transient is always at t = 0, so the right half is always the
            # emptier one. A decay leaves the top-right free; a growth leaves the
            # bottom-right free. That is a property of the measurement, not of the
            # window, so the same fit is laid out the same way everywhere.
            if legend != "none":
                box = self.ax.legend(fontsize=7, loc=_legend_corner(y),
                                     framealpha=0.9)
                box = self._keep_legend_clear(box, _legend_corner(y))
                if not fit_ok:
                    box.get_frame().set_edgecolor("#e07b00")
                    box.get_frame().set_linewidth(1.4)
                    for text in box.get_texts():
                        text.set_color("#7a4a00")
        else:
            self.resid_ax.text(0.5, 0.5, "no fit", ha="center", va="center",
                               transform=self.resid_ax.transAxes,
                               color="#888", fontsize=8)
            self.resid_ax.set_yticks([])   # no residuals; 0-1 ticks describe nothing
            # No curve, so nothing to hang a legend entry on: a plain centered note.
            message = caution or note or ""
            if message:
                self.ax.annotate(
                    "\n".join(textwrap.fill(line, 44)
                               for line in message.splitlines() or [""]),
                    xy=(0.5, 0.5), xycoords="axes fraction",
                    ha="center", va="center", fontsize=9, clip_on=True,
                    color="#7a4a00" if caution else "#888")

        # Gray out what the fit did not see, so a window that excludes the decay
        # itself is visible at a glance rather than inferred from a bad tau.
        if window is not None and len(t):
            lo, hi = window
            for a in (self.ax, self.resid_ax):
                if lo is not None and lo > t[0]:
                    a.axvspan(t[0], lo, color="#999", alpha=0.13, lw=0, zorder=1)
                if hi is not None and hi < t[-1]:
                    a.axvspan(hi, t[-1], color="#999", alpha=0.13, lw=0, zorder=1)

        self.ax.set_ylabel(ylabel)
        self.ax.set_xlabel(xlabel)
        self.ax.grid(True, alpha=0.3)
        self.resid_ax.set_ylabel("resid.", fontsize=8)
        self.resid_ax.grid(True, alpha=0.3)
        self.resid_ax.tick_params(labelsize=7, labelbottom=False)  # shared x, below
        # suptitle, not a title on either panel: the top panel is the residual
        # strip now, and a title on the main axes would land between the two.
        if title:
            self.fig.suptitle(title, fontsize="medium")
        if fit_y is not None and legend == "short" and review and not fit_ok:
            # The short legend names the concern in a few words; the whole
            # sentence is here, in the legend's amber, so nothing is withheld.
            self._draw_footnote(f"NEEDS REVIEW: {review}", color="#7a4a00")
        self.draw_idle()

    @_records
    def plot_multi_xy(self, curves, xlabel, ylabel, title=None, logy=False,
                      swap_axes=False, footnote="", footnote_warn=False, symlog=None,
                      direction_key=False, legend_loc="best", logx=False,
                      zero_line=False, mark_x=None):
        """Several (x, y, label) curves that do NOT share an x axis.

        logx, zero_line (y = 0) and mark_x ((x, text), a dotted vertical) are
        arguments so an export draws them: added to the axes after this call, they
        were on the screen and not in the saved figure (2026-12-22).

        direction_key puts "── E ↑  - - E ↓" first in the legend, for plots whose
        line style means sweep direction (solid oxidizing, dashed reducing).
        legend_loc is passed to matplotlib, or "emptiest" for the corner holding the
        fewest points (ties to the upper left).

        plot_series takes one x for every series, which is right for a ladder. A CV's
        forward and reverse sweeps sample different potentials, so each needs its own.
        """
        # swap_axes transposes the plot, nothing else: a DOS is conventionally drawn
        # with energy VERTICAL when it sits beside a band or energy-level diagram, so
        # the two share the energy axis, and horizontal when it stands alone.
        if swap_axes:
            xlabel, ylabel = ylabel, xlabel
        self._xlabel, self._ylabel = xlabel, ylabel
        self._new_axes()
        for curve in curves:
            # (x, y, label) or (x, y, label, style): the optional fourth element is
            # kwargs merged into plot(), so a caller can draw one series as hollow
            # markers without every caller learning a new signature. Added for the
            # band fit, which must show rejected wavelengths DIFFERENTLY rather than
            # hiding them.
            x, y, label = curve[0], curve[1], curve[2]
            style = dict(curve[3]) if len(curve) > 3 else {}
            # "xerr"/"yerr" in the style draw error bars (None entries = no bar).
            errs = [_err_array(style.pop(key, None)) for key in ("xerr", "yerr")]
            # "xspan": the half-width of an x INTERVAL a point stands for (a PITT
            # step's dQ/dE averages over its step). Not an uncertainty, so it is not
            # drawn as one: a faint line in the series' color, no caps (2026-12-07:
            # with caps it was read as an x error).
            span = _err_array(style.pop("xspan", None))
            x_arr = np.asarray(x, dtype=float)
            y_arr = np.asarray(y, dtype=float)
            if span is not None:
                lo, hi = x_arr - span, x_arr + span
            if swap_axes:
                x_arr, y_arr = y_arr, x_arr
                errs.reverse()
            if errs[0] is None and errs[1] is None:
                _line = self.ax.plot(x_arr, y_arr, label=str(label),
                                     **{"lw": 1.2, **style})[0]
            else:
                # Dark and drawn OVER the markers: most bars are shorter than a
                # symbol, and in the series' own color they vanished inside it.
                _line, caps, bars = self.ax.errorbar(
                    x_arr, y_arr, xerr=errs[0], yerr=errs[1], label=str(label),
                    capsize=2, elinewidth=0.9, ecolor="0.15",
                    **{"lw": 1.2, **style})
                for artist in tuple(caps) + tuple(bars):
                    artist.set_zorder(_line.get_zorder() + 0.5)
            if span is not None:
                draw = self.ax.vlines if swap_axes else self.ax.hlines
                draw(x_arr if swap_axes else y_arr, lo, hi, colors=_line.get_color(),
                     alpha=0.45, lw=1.0, zorder=_line.get_zorder() - 0.5)
        if logy:
            # Non-positive points cannot be drawn on a log axis; matplotlib drops
            # them. The caller states how many, so they are not silently lost.
            # The log belongs to the DOS, so it follows it across a transpose.
            (self.ax.set_xscale if swap_axes else self.ax.set_yscale)("log")
        elif symlog:
            # A signed quantity over decades (a PITT current, 2026-12-09): log
            # magnitude either side of zero, linear within +-symlog of it, so the
            # sign and a zero crossing show beside the peaks.
            (self.ax.set_xscale if swap_axes else self.ax.set_yscale)(
                "symlog", linthresh=symlog)
            (self.ax.axvline if swap_axes else self.ax.axhline)(
                0.0, color="0.3", lw=0.8, zorder=1)
        if logx:
            self.ax.set_xscale("log")
        if zero_line:
            self.ax.axhline(0, color="0.6", lw=0.6)
        if mark_x is not None:
            self.ax.axvline(mark_x[0], color="0.5", ls=":", lw=1.0)
            self.ax.text(mark_x[0], 1.0, mark_x[1], fontsize=8, color="0.4", va="top",
                         transform=self.ax.get_xaxis_transform())
        if len(curves) > 1:
            # 7pt and inside the axes: a "small" legend carrying wrapped notes was
            # wider than the canvas.
            handles, labels = self.ax.get_legend_handles_labels()
            handler_map = None
            if direction_key:
                key = DirectionKey()
                handles, labels = [key] + handles, ["E ↓"] + labels
                handler_map = {DirectionKey: key}
            if legend_loc == "emptiest":
                legend_loc = _emptiest_corner(
                    [(np.asarray(c[1] if swap_axes else c[0], float),
                      np.asarray(c[0] if swap_axes else c[1], float)) for c in curves])
            self.ax.legend(handles, labels, fontsize=7, loc=legend_loc, framealpha=0.9,
                           handler_map=handler_map)
        self._decorate(title)
        if footnote:
            # Always under the plot, never on an axis label: a transpose would put a
            # long provenance line on the VERTICAL axis, where it is clipped.
            self._draw_footnote(footnote, footnote_warn)
        self.draw_idle()

    def _keep_legend_clear(self, legend, corner):
        """Move the parameter legend OUTSIDE the axes when it cannot fit inside.

        The block runs to eleven lines, and on a laptop-sized panel it is simply
        wider than half the axes -- no corner helps, and shrinking the font only
        reaches 5 pt, which is unreadable. Reported 2026-10-01: fine on an external
        monitor, covering the data on the laptop, which is exactly this.

        Inside stays the default while it fits, so nothing changes on a large
        window. Below ~6 in there is no room outside either -- the axes would be
        crushed to a quarter of the figure -- so it stays inside and overlapping,
        which is the least bad of three bad options at that size.
        """
        renderer = getattr(self.fig.canvas, "get_renderer", lambda: None)()
        if renderer is None:
            return legend
        try:
            legend_w = legend.get_window_extent(renderer).width
            axes_w = self.ax.get_window_extent(renderer).width
            # 0.65 of the width, i.e. the legend reaching left of x = 0.35, is
            # the point at which it starts covering the TRANSIENT -- the first few
            # seconds, which is the whole reason the plot is being looked at. A
            # legend occupying the right half is not a problem; one reaching the
            # rise is.
            if not axes_w or legend_w / axes_w <= 0.65:
                return legend
            # Below this there is no room outside either: the axes would end up
            # narrower than the legend beside it, which helps nobody.
            if self.fig.get_size_inches()[0] < 4.5:
                return legend
            handles, labels = self.ax.get_legend_handles_labels()
            legend.remove()
            return self.ax.legend(handles, labels, fontsize=7, loc="upper left",
                                  bbox_to_anchor=(1.01, 1.0), framealpha=0.9)
        except Exception:  # noqa: BLE001 — placement is cosmetic, never fatal
            logger.debug("could not reposition the fit legend", exc_info=True)
            return legend

    def _draw_footnote(self, footnote, warn=False, color=None):
        """Provenance under the axes, wrapped to the canvas and given its own band.

        The caller cannot wrap this: only the canvas knows how wide it is, and a
        fixed column count ran the text off both edges of the figure. Nor is it
        enough to drop the text at the bottom -- without reserving the band first it
        overprints the x-axis label.
        """
        # Scaled from the ambient font rather than fixed at 7/8 pt: a figure
        # rendered for a 3.25 in column sets 7 pt labels, and a fixed 7 pt footnote
        # then becomes the LARGEST text on the plot. The factors reproduce today's
        # on-screen 7 and 8 exactly at matplotlib's default 10 pt, so nothing in the
        # GUI changes; the floor keeps it legible on the smallest preset.
        base = matplotlib.rcParams["font.size"]
        size = max(6, round(base * 0.8)) if warn else max(5, round(base * 0.7))
        # "bold", not "semibold": Windows' default DejaVu has no semibold face, and
        # matplotlib logged a findfont warning at every launch on the Win11 rig.
        artist = self.fig.text(0.5, 0.0, "", ha="center", va="center",
                               fontsize=size,
                               color=color or ("#8a0016" if warn else "#555"),
                               fontweight="bold" if warn else "normal")
        self._footnote = (artist, str(footnote), size)
        self._layout_footnote()

    def _layout_footnote(self):
        """Wrap the footnote to the CURRENT width and reserve its band."""
        artist, footnote, size = self._footnote
        width_in, height_in = self.fig.get_size_inches()
        # ~0.55 em per character for the default sans face; 0.96 leaves a margin.
        cols = max(30, int(width_in * 0.96 * 72 / (0.55 * size)))
        lines = self._wrap_footnote(artist, footnote, cols)
        # That guess is too narrow for BOLD text: the concern line ran off both
        # edges of an exported 6.5 in figure (2026-11-21). So measure the text as
        # drawn and narrow the wrap until it fits.
        try:
            from matplotlib.backends.backend_agg import RendererAgg
            renderer = RendererAgg(int(self.fig.bbox.width),
                                   int(self.fig.bbox.height), self.fig.dpi)
            room = 0.96 * self.fig.bbox.width
            for _ in range(10):
                drawn = artist.get_window_extent(renderer).width
                if drawn <= room or cols <= 30:
                    break
                cols = max(30, min(cols - 1, int(cols * room / drawn)))
                lines = self._wrap_footnote(artist, footnote, cols)
        except Exception:  # noqa: BLE001 — cosmetic; keep the estimate
            logger.debug("could not measure the footnote", exc_info=True)
        band = min(0.45, (len(lines) * size * 1.6 / 72) / height_in + 0.015)
        artist.set_position((0.5, band / 2.0))

        # plot_fit builds a shared-x gridspec under CONSTRAINED layout, which
        # tight_layout cannot handle -- it warns and does nothing, so the band is
        # never reserved and the footnote lands on top of the x-axis label. Seen as
        # soon as provenance was stamped on a fit figure (2026-10-01); it had never
        # shown up before because plot_fit draws no footnote of its own on screen.
        # A constrained engine reserves the band through its own rect instead.
        engine = (self.fig.get_layout_engine()
                  if hasattr(self.fig, "get_layout_engine") else None)
        if engine is not None and "constrained" in type(engine).__name__.lower():
            try:
                # The rect must reserve the SUPTITLE's band too. Left at 1.0 the
                # engine lays the axes right up to the top of the figure and the
                # panel climbs over the title -- it does not treat a suptitle as
                # part of the rect it was handed.
                # (left, bottom, width, HEIGHT): the height was given as the top edge,
                # which pushed the panels off the figure by the footnote's own height
                # -- an impedance fit lost its title and most of its residuals
                # (2026-12-22).
                engine.set(rect=(0.0, band, 1.0,
                                 1.0 - band - self._suptitle_band(artist)))
                return
            except Exception:  # noqa: BLE001 — cosmetic, and version-dependent
                logger.debug("constrained engine rect= unsupported")
        elif (engine is None and hasattr(self.fig, "get_constrained_layout")
              and (self.fig.get_constrained_layout()
                   or self._frozen_axes == self.fig.axes)):
            # matplotlib < 3.6 (SpecEchem32 has 3.5.3) has no engine to hand a rect,
            # and the tight_layout fallback below does nothing on this gridspec: the
            # footnote landed on the x label and the residual panel covered the main
            # panel's offset text ("1e-5"), seen on the rig 2026-12-17. So run
            # constrained layout once, freeze it, and lift the axes above the band.
            # A resize comes back here with the layout already frozen: thaw it first,
            # or the panels keep the band of the smaller window and leave a gap above
            # the footnote (seen on the rig 2026-12-22).
            try:
                self.fig.set_constrained_layout(True)
                self.fig.execute_constrained_layout()
                self.fig.set_constrained_layout(False)
                for ax in self.fig.axes:
                    p = ax.get_position()
                    ax.set_position([p.x0, band + p.y0 * (1.0 - band),
                                     p.width, p.height * (1.0 - band)])
                    ax.set_in_layout(True)       # set_position takes it out
                self._frozen_axes = list(self.fig.axes)
                return
            except Exception:  # noqa: BLE001 — cosmetic, and version-dependent
                logger.debug("could not freeze constrained layout", exc_info=True)

        self._set_layout("none")
        try:
            self.fig.tight_layout(rect=(0.0, band, 1.0, 1.0))
        except Exception:  # noqa: BLE001 — cosmetic, and version-dependent
            logger.debug("tight_layout(rect=) unsupported by this matplotlib")

    @staticmethod
    def _wrap_footnote(artist, footnote, cols):
        lines = []
        for para in footnote.splitlines():
            lines.extend(textwrap.wrap(para, cols) or [""])
        artist.set_text("\n".join(lines))
        return lines

    def _suptitle_band(self, footnote_artist):
        """Fraction of the figure height a suptitle needs, or 0 when there is none.

        Measured the same way as the footnote's band: a line of text plus leading,
        over the figure height. Any figure text above the midline that is not the
        footnote is the suptitle -- plot_fit is the only plot that sets one, and it
        uses fig.suptitle because the title belongs to neither of its two panels.
        """
        _width_in, height_in = self.fig.get_size_inches()
        for text in self.fig.texts:
            if text is footnote_artist or text.get_position()[1] <= 0.5:
                continue
            return min(0.2, (text.get_fontsize() * 2.0 / 72) / height_in)
        return 0.0

    def _on_resize(self, _event):
        # Only if the footnote still belongs to the figure on screen: any later plot
        # clears the figure, which removes the artist but not this reference.
        if self._footnote is not None and self._footnote[0] in self.fig.texts:
            self._layout_footnote()
            self.draw_idle()

    def show_message(self, text):
        """Clear the canvas and show a centered note (e.g. 'no echem data yet').

        Long strings — a LinearityError sentence, say — are hard-wrapped so they
        stay inside the axes instead of running off both edges of a small canvas.
        """
        self._new_axes()
        # An empty-state message is NOT a figure, and it must also DISCARD whatever
        # was recorded before it: otherwise last_draw() still returns the previous
        # plot, and a save made now would write that plot under this one's name --
        # a filename asserting what the contents contradict, which is the exact
        # class of error that got "Save Plots" deleted.
        if not self._rendering:
            self._last_draw = None
            self._custom_draw = None
        wrapped = "\n".join(textwrap.fill(line, 48)
                            for line in (text.splitlines() or [""]))
        self.ax.text(0.5, 0.5, wrapped, ha="center", va="center",
                     transform=self.ax.transAxes, color="#888", fontsize=9,
                     wrap=True, clip_on=True)
        self.ax.set_xticks([])
        self.ax.set_yticks([])
        self.draw_idle()

    @_records
    def show_absorbance(self, absorb_df, title=None, wl_min=None, wl_max=None,
                        mark_wl=None):
        """
        Absorbance vs wavelength for every time point in a segment. Traces are
        colored by elapsed time (viridis), with a colorbar so the time evolution
        is legible. title is shown above the plot (the segment label).
        """
        # Both labels: setting only y left the x label of whatever this canvas drew
        # last, so a spectrum exported after a kinetics view read "Time (s)" under
        # a wavelength axis (2026-12-15).
        self._xlabel, self._ylabel = "Wavelength (nm)", "Absorbance"
        self._new_axes()
        wl = absorb_df.index.values
        times = [float(c) for c in absorb_df.columns]
        # matplotlib.colormaps is 3.5+; SpecEchem32's matplotlib predates
        # set_layout_engine (3.6), so it may predate this too. get_cmap is the old
        # spelling and was removed in 3.9, so both are needed. PRE-EXISTING, not
        # introduced with the analysis work -- hardened while fixing the sibling bug.
        try:
            cmap = matplotlib.colormaps["viridis"]
        except AttributeError:
            cmap = matplotlib.cm.get_cmap("viridis")
        norm = Normalize(vmin=min(times), vmax=max(times)) if len(times) > 1 \
            else Normalize(vmin=0.0, vmax=1.0)
        # ONE LineCollection, not one Line2D per spectrum. Every trace is still drawn;
        # only the cost changes. MEASURED 2026-09-25: 151 Line2Ds took 360-410 ms and a
        # 721-spectrum CV 1320 ms on the GUI thread, at the moment the next segment
        # was starting — enough to open 260-463 ms gaps in its spectra.
        data = absorb_df.to_numpy(dtype=float)
        wl_f = np.asarray(wl, dtype=float)
        traces = [np.column_stack([wl_f, data[:, j]]) for j in range(data.shape[1])]
        lc = LineCollection(traces, linewidths=0.8,
                            colors=[cmap(norm(t)) for t in times])
        self.ax.add_collection(lc, autolim=False)
        # Limits from the finite data only: log10 of a non-positive transmittance is
        # -inf/NaN, which a Line2D skipped in autoscale and a collection's datalim may not.
        finite = data[np.isfinite(data)]
        if finite.size and wl_f.size:
            self.ax.update_datalim([(float(np.nanmin(wl_f)), float(finite.min())),
                                    (float(np.nanmax(wl_f)), float(finite.max()))])
            self.ax.autoscale_view()
        if wl_min is not None and wl_max is not None:
            self.ax.set_xlim(wl_min, wl_max)
            # Rescale y to the data inside the window — otherwise the y-axis stays
            # fixed to the full-spectrum range (dominated by the pi-pi* peak) and a
            # zoom into the weaker polaron region looks squished.
            mask = (wl >= wl_min) & (wl <= wl_max)
            windowed = absorb_df.to_numpy()[mask]
            finite = windowed[np.isfinite(windowed)]
            if finite.size:
                lo, hi = float(finite.min()), float(finite.max())
                pad = (hi - lo) * 0.05 or 0.01   # small margin; guard flat data
                self.ax.set_ylim(lo - pad, hi + pad)
        if mark_wl is not None:
            # Where the kinetics/modulation views are sampling. Without it you have to
            # estimate a wavelength off the x-axis and type it in blind.
            self.ax.axvline(mark_wl, color="#d62728", lw=1.2, alpha=0.85, zorder=5)
            self.ax.annotate(f"{mark_wl:.1f} nm", xy=(mark_wl, 1.0),
                             xycoords=("data", "axes fraction"),
                             xytext=(3, -3), textcoords="offset points",
                             ha="left", va="top", fontsize=8, color="#d62728",
                             clip_on=True)
        self._decorate(title)
        sm = ScalarMappable(norm=norm, cmap=cmap)
        sm.set_array([])
        self.fig.colorbar(sm, ax=self.ax, label="Time (s)")
        self.draw_idle()
