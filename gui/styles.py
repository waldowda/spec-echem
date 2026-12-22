"""One table of plot encodings for every Analysis panel (Phase 0 of
docs/analysis-organization.md, 2026-12-07).

Each panel carried its own copy of these, and the copies drifted: the "needs review"
ring was defined five times. A color or marker should mean the same thing on every
tab, so it is defined once, here. Callers copy before changing a style ({**STYLE} or
dict(STYLE)); never mutate these.
"""

# What v0.4.0 has not shown yet (wording agreed 2026-12-22). The line goes under the
# plot, so an exported figure carries it, and into the saved table's header; the tip
# goes on the plot menu. Delete an entry's use when its result is validated.
NOT_VALIDATED = {
    "dos": "Not yet validated: no baseline subtracted; energy scale is relative.",
    "d": "Not yet validated: D has not been checked against a known film.",
    "impedance": "Model not yet validated on films.",
    "compare": "D and impedance values are not yet validated; agreement between methods "
               "is the test.",
}
NOT_VALIDATED_TIP = {
    "dos": "Not yet validated: no CV has yet been shown to be at equilibrium.\n"
           "Compare slower scans: if the curves come together, trust it more.",
    "pitt_d": "D is not yet validated. It depends on the film thickness squared and\n"
              "on the series R. Use it to compare steps on one film rather than as\n"
              "an absolute value.",
    "gitt_d": "D is not yet validated. It is valid only when the pulse is much shorter\n"
              "than the film's diffusion time. Pulses that fail this are ringed.",
    "impedance": "The model fits are not yet validated on films. A \"?\" marks a value\n"
                 "this sweep cannot determine. A good fit does not prove the model\n"
                 "is right.",
}

# A point a physical check objected to: drawn, ringed, never hidden (the scientist
# decides). Orange, hollow, larger than any data marker.
RING = {"marker": "o", "ms": 11, "mfc": "none", "mec": "#e07b00", "mew": 1.6,
        "linestyle": "none"}

# Direction of a staircase or ladder: doping / a PITT's forward leg rise, dedoping /
# the return leg fall. Blue solid circles up, red dashed squares down.
RISING = {"color": "#1f77b4", "marker": "o", "linestyle": "-"}
FALLING = {"color": "#d62728", "marker": "s", "linestyle": "--"}

# The Kinetics plot draws absorbance, current and charge together, so hue says which
# TRACE: purple absorbance, green current, ochre charge (2026-12-08; three shades of
# one blue were too close to tell apart, worst dE 14.7). Not red or blue (direction),
# not orange (the ring); all pairs pass the color-blind check (worst dE 8.9, deutan).
# Dash + marker say the direction, and so also which experiment: the ladder is solid
# or dashed with circles/squares, a PITT dash-dot or dotted with triangles.
LADDER_STYLE = {"doping": ("-", "o"), "dedoping": ("--", "s"),
                "PITT forward": ("-.", "^"), "PITT return": (":", "v")}
LADDER_COLORS = {"absorbance": "#7b3fb5", "current": "#14956a", "charge": "#a6761d"}
# Markers big enough to tell apart, and a PITT's line heavier than a ladder's, so a
# ladder and a PITT on one plot do not rest on marker shape alone (2026-12-08).
LADDER_MS = 6
LADDER_LW = {"ladder": 1.2, "PITT": 2.2}

# A GITT's two bands: the wavelength whose absorbance rises most over a pulse, and
# the one that falls most. Red and blue belong to DIRECTION (above), so bands have
# their own pair (decided 2026-12-07; they were red and blue, the other way round
# from doping/dedoping): purple up-triangles rise, ochre down-triangles fall.
# Checked for color-blind separation (worst dE 28.6, protan).
BAND_STYLE = {"rise": {"color": "#7b3fb5", "marker": "^", "linestyle": "-"},
              "fall": {"color": "#a6761d", "marker": "v", "linestyle": "-"}}

# Compare: which technique a point came from.
METHOD_MARKERS = {"GITT": "o", "PITT": "s", "impedance": "^", "CV": "D"}

# Impedance: one color per equivalent-circuit model. Not red or blue (direction),
# not orange (the review ring): purple, ochre, green and a neutral gray (2026-12-07;
# worst all-pairs dE 8.9 deutan, 16.3 normal vision).
MODEL_COLORS = {"cpe": "#7b3fb5", "cpe_randles": "#a6761d", "cpe_tl": "#14956a",
                "randles": "#5c5c5c"}

# A CV's cycles: cycle N is the same color in every run and on every CV plot (I vs E,
# A vs E, dA/dE, the kinetics trace), so cycles can be matched by eye across runs
# (requested 2026-12-16; viridis spread over the run's own cycle count gave cycle 2 a
# different shade in a 3-cycle and a 6-cycle run). Past five the list repeats.
# Not red or blue (direction), not orange (the ring). Black, purple, green, ochre,
# pink: worst all-pairs dE 8.9 deutan, 16.3 normal vision; no sixth color
# found that kept every pair apart.
CYCLE_COLORS = ("#222222", "#7b3fb5", "#14956a", "#a6761d", "#e377c2")

# A CV sweep's direction, on every CV plot: oxidizing solid, reducing dashed.
CV_LINESTYLE = {"oxidizing": "-", "reducing": "--"}


def cycle_color(cycle):
    """The color of CV cycle `cycle` (1, 2, ...); repeats after len(CYCLE_COLORS)."""
    return CYCLE_COLORS[(int(cycle) - 1) % len(CYCLE_COLORS)]
