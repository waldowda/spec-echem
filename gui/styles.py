"""One table of plot encodings for every Analysis panel (Phase 0 of
docs/analysis-organization.md, 2026-12-07).

Each panel carried its own copy of these, and the copies drifted: the "needs review"
ring was defined five times. A color or marker should mean the same thing on every
tab, so it is defined once, here. Callers copy before changing a style ({**STYLE} or
dict(STYLE)); never mutate these.
"""

# A point a physical check objected to: drawn, ringed, never hidden (the scientist
# decides). Orange, hollow, larger than any data marker.
RING = {"marker": "o", "ms": 11, "mfc": "none", "mec": "#e07b00", "mew": 1.6,
        "linestyle": "none"}

# Direction of a staircase or ladder: doping / a PITT's forward leg rise, dedoping /
# the return leg fall. Blue solid circles up, red dashed squares down.
RISING = {"color": "#1f77b4", "marker": "o", "linestyle": "-"}
FALLING = {"color": "#d62728", "marker": "s", "linestyle": "--"}

# The Kinetics plot draws a ladder and a PITT together, so there hue says which
# EXPERIMENT (blue: the ladder; green: the PITT), lightness which trace (absorbance
# mid, current dark, charge light), and dash + marker which direction. The two hues
# and each three-step ramp were checked for color-blind separation.
LADDER_STYLE = {"doping": ("-", "o"), "dedoping": ("--", "s"),
                "PITT forward": ("-.", "^"), "PITT return": (":", "v")}
LADDER_COLORS = {
    "ladder": {"absorbance": "#2a78d6", "current": "#184f95", "charge": "#86b6ef"},
    "PITT": {"absorbance": "#14956a", "current": "#07533a", "charge": "#4dbf93"},
}

# A GITT's two bands: the wavelength whose absorbance rises most over a pulse, and
# the one that falls most. Red and blue belong to DIRECTION (above), so bands have
# their own pair (decided 2026-12-07; they were red and blue, the other way round
# from doping/dedoping): purple up-triangles rise, ochre down-triangles fall.
# Checked for color-blind separation (worst dE 28.6, protan).
BAND_STYLE = {"rise": {"color": "#7b3fb5", "marker": "^", "linestyle": "-"},
              "fall": {"color": "#a6761d", "marker": "v", "linestyle": "-"}}

# Compare: which technique a point came from.
METHOD_MARKERS = {"GITT": "o", "PITT": "s", "impedance": "^"}

# Impedance: one color per equivalent-circuit model. Not red or blue (direction),
# not orange (the review ring): purple, ochre, green and a neutral gray (2026-12-07;
# worst all-pairs dE 8.9 deutan, 16.3 normal vision).
MODEL_COLORS = {"cpe": "#7b3fb5", "cpe_randles": "#a6761d", "cpe_tl": "#14956a",
                "randles": "#5c5c5c"}
