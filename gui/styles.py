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
# the one that falls most.
BAND_STYLE = {"rise": {"color": "#d62728", "marker": "s", "linestyle": "-"},
              "fall": {"color": "#1f77b4", "marker": "o", "linestyle": "-"}}

# Compare: which technique a point came from.
METHOD_MARKERS = {"GITT": "o", "PITT": "s", "impedance": "^"}

# Impedance: one color per equivalent-circuit model.
MODEL_COLORS = {"cpe": "#ff7f0e", "cpe_randles": "#1f77b4", "cpe_tl": "#2ca02c",
                "randles": "#d62728"}
