"""
GITT, PITT and impedance side by side: D, C and R against potential, from every
technique a run (or several runs on one film) has. No Qt; Python 3.7.

Requested 2026-12-05 ("all three techniques on one plot"). The three measure the
same film quantities by different routes, so where they agree a number is
believable, and where they part the difference says something:

  D  GITT          Weppner-Huggins, from the sqrt(t) slope and dE_s (gitt_analysis)
     PITT          the long-time decay, R-corrected (pitt_analysis.step_diffusion)
     impedance     L^2 / (Rion C_chem) of the CPE + transmission line fit
  C  GITT          q / dE_s per pulse
     PITT          dQ/dE per step (with the extrapolated head when there is one)
     CV            i / v, last cycle, each direction, averaged per 50 mV
                   (cv_run.capacitance_points; added 2026-12-10, Phase 3)
     impedance     C' at the lowest frequency (a LOWER bound unless its plateau is
                   reached) and the transmission line's C_chem
  R  GITT          the switch-off step at each pulse's end, Rs (switch-off)
     impedance     Rs + Rct of the CPE Randles fit

Every point is returned, with `flagged` and the reasons, as everywhere else: the
software raises concerns, the scientist decides.
"""
import pathlib

QUANTITIES = {
    "D": "D (cm$^2$ s$^{-1}$)",
    "C": "C (F)",
    "R": "R in front of the film (Ω)",
}
LOG_QUANTITIES = ("D", "R")


def _point(quantity, method, run, e, value, u=None, reasons=(), role=None):
    return {"quantity": quantity, "method": method, "run": run, "e": e,
            "value": value, "u": u, "role": role, "flagged": bool(reasons),
            "reasons": "; ".join(reasons)}


def gitt_points(results, run=""):
    """Points from gitt_analysis results: x = the midpoint of the pulse's relaxed
    potentials, before and after."""
    out = []
    for r in results:
        if r.e_start is None or r.e_relaxed is None:
            continue
        e = 0.5 * (r.e_start + r.e_relaxed)
        reasons = list(r.reasons)
        if r.d is not None:
            out.append(_point("D", "GITT", run, e, r.d, reasons=reasons))
        if r.c is not None:
            out.append(_point("C", "GITT", run, e, r.c, reasons=reasons))
        if r.r_off is not None:
            out.append(_point("R", "GITT Rs (switch-off)", run, e, r.r_off,
                              reasons=reasons))
    return out


def pitt_points(results, run=""):
    """Points from pitt_analysis results. D and C at the step's midpoint (they
    average over the step); the impedance at the step's own E (swept at its end)."""
    out = []
    for r in results:
        leg = " (return)" if r.role == "return" else ""
        if r.d is not None and r.e_mid is not None:
            method = ("PITT" if r.r_used else "PITT, no R (lower bound)") + leg
            out.append(_point("D", method, run, r.e_mid, r.d, r.d_u, r.d_reasons,
                              r.role))
        c = r.c_head if r.c_head is not None else r.c
        if c is not None and r.e_mid is not None:
            out.append(_point("C", "PITT" + leg, run, r.e_mid, c, r.c_u, r.reasons,
                              r.role))
        sweep = r.sweep
        if not sweep or r.e is None:
            continue
        z_reasons = list(sweep.get("concerns") or [])
        fits = sweep.get("fits") or {}
        if r.d_tl is not None:
            out.append(_point("D", "impedance (transmission line)", run, r.e, r.d_tl,
                              reasons=z_reasons + r.d_reasons, role=r.role))
        low = sweep.get("low") or {}
        if low.get("c_lf") is not None:
            lf_reasons = z_reasons + ([] if low.get("reached") else
                                      ["plateau not reached: a lower bound"])
            out.append(_point("C", "impedance C' (lowest f)", run, r.e, low["c_lf"],
                              reasons=lf_reasons, role=r.role))
        tl = fits.get("cpe_tl") or {}
        if r.d_tl is not None and (tl.get("params") or {}).get("c_chem"):
            out.append(_point("C", "impedance (transmission line)", run, r.e,
                              tl["params"]["c_chem"], reasons=z_reasons, role=r.role))
        if sweep.get("r_series"):
            out.append(_point("R", "impedance Rs + Rct", run, r.e, sweep["r_series"],
                              reasons=z_reasons, role=r.role))
    return out


def run_points(folder, thickness_nm=None, area_cm2=None, r_typed=None):
    """Every point from one run folder's PITT, GITT and CV, whichever it has.
    -> (points, notes)."""
    from spec_echem import gitt_analysis as ga
    from spec_echem import pitt_analysis as pa
    from spec_echem.data import DATA_TYPE_GITT, DATA_TYPE_PITT, h5_path
    folder = pathlib.Path(folder)
    run = folder.name
    points, notes = [], []
    pitt = pathlib.Path(h5_path(folder, DATA_TYPE_PITT))
    if pitt.exists():
        res = pa.analyse_staircase(pitt, area_cm2=area_cm2 or None,
                                   thickness_nm=thickness_nm or None, r_typed=r_typed)
        points += pitt_points(res, run)
        notes.append("%s: PITT, %d steps" % (run, len(res)))
    gitt = pathlib.Path(h5_path(folder, DATA_TYPE_GITT))
    if gitt.exists():
        res = ga.analyse_gitt(gitt, thickness_nm=thickness_nm or None)
        points += gitt_points(res, run)
        notes.append("%s: GITT, %d steps" % (run, len(res)))
    from spec_echem import cv_run
    try:
        cv_pts, cv_note = cv_run.capacitance_points(cv_run.load_cv(folder))
    except Exception as exc:  # noqa: BLE001 -- a bad CV must not cost the rest
        cv_pts, cv_note = [], "%s: could not read the CV (%s)" % (run, exc)
    points += cv_pts
    if cv_note:
        notes.append(cv_note)
    if not notes:
        notes.append("%s: no PITT, GITT or CV" % run)
    return points, notes


def series(points, quantity):
    """{(run, method): [points sorted by e]} for one quantity."""
    out = {}
    for p in points:
        if p["quantity"] != quantity or p["value"] is None:
            continue
        out.setdefault((p["run"], p["method"]), []).append(p)
    for rows in out.values():
        rows.sort(key=lambda p: p["e"])
    return out
