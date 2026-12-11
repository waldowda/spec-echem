"""spec_echem.cv_run: a run's CV and its scan rate, and the CV's C(E) for the Film
tab's cross-check (Phase 3, 2026-12-10)."""
import json

import numpy as np
import pytest

from spec_echem import cross_check as cc
from spec_echem import cv_run
from spec_echem.data import DATA_TYPE_CV, EchemData, write_echem_file

C_PEAK = 2e-3          # F, the film's peak capacitance
RATE = 0.1             # V/s


def _gauss(v, centre):
    return C_PEAK * np.exp(-0.5 * ((v - centre) / 0.1) ** 2)


def _write_cv(tmp_path, name="run", lag_v=0.0, spectra_s=None, rate_mv=None):
    """Two cycles -0.5 -> +0.7 V at RATE, i = C(V) dV/dt with a Gaussian C. A
    `lag_v` shifts the reducing sweep's peak, as a film that cannot keep up does."""
    t = np.arange(0.0, 4 * 1.2 / RATE, 0.02)
    phase = (t * RATE / 1.2) % 2.0
    v = -0.5 + 1.2 * np.where(phase < 1.0, phase, 2.0 - phase)
    rising = np.gradient(v, t) > 0
    centre = np.where(rising, 0.2, 0.2 - lag_v)
    i = _gauss(v, centre) * np.gradient(v, t)
    write_echem_file(EchemData(time=t, potential=v, current=i), DATA_TYPE_CV, 0,
                     tmp_path, name)
    folder = tmp_path / name
    if spectra_s is not None:
        (folder / "CVspectra.txt").write_text(
            "Corrected time (s)\n" + "\n".join(str(x) for x in (0.0, spectra_s)) + "\n")
    if rate_mv is not None:
        (folder / f"{name}_metadata.json").write_text(
            json.dumps({"settings": {"cv_scan_rate": rate_mv}}))
    return folder, t


def test_the_scan_rate_is_measured_from_the_spectra_times(tmp_path):
    folder, t = _write_cv(tmp_path, spectra_s=None, rate_mv=999.0)
    duration = float(t[-1] - t[0])
    (folder / "CVspectra.txt").write_text(
        "Corrected time (s)\n0.0\n%r\n" % duration)
    cv = cv_run.load_cv(folder)
    assert cv["rate_source"] == "measured"
    assert cv["rate"] == pytest.approx(RATE, rel=0.01)


def test_the_recorded_rate_is_the_fallback_in_v_per_s(tmp_path):
    folder, _t = _write_cv(tmp_path, rate_mv=100.0)
    cv = cv_run.load_cv(folder)
    assert cv["rate_source"] == "nominal" and cv["rate"] == pytest.approx(0.1)


def test_no_cv_and_no_rate_are_states_not_errors(tmp_path):
    (tmp_path / "empty").mkdir()
    assert cv_run.load_cv(tmp_path / "empty") is None
    folder, _t = _write_cv(tmp_path)
    cv = cv_run.load_cv(folder)
    assert cv["rate"] is None and cv["rate_source"] is None
    assert cv_run.capacitance_points(cv) == ([], None)


def test_the_cv_capacitance_is_i_over_v_binned_per_direction(tmp_path):
    folder, _t = _write_cv(tmp_path, rate_mv=100.0)
    points, note = cv_run.capacitance_points(cv_run.load_cv(folder))
    assert note == "run: CV, 100.0 mV/s (nominal)"
    ox = [p for p in points if p["method"] == "CV (oxidizing)"]
    red = [p for p in points if p["method"] == "CV (reducing, return)"]
    assert ox and red and len(ox) + len(red) == len(points)
    assert all(p["quantity"] == "C" and p["value"] > 0 for p in points)
    assert {p["role"] for p in red} == {"return"} and {p["role"] for p in ox} == {None}
    # one point per 50 mV: no two points of a direction in the same bin
    for rows in (ox, red):
        bins = [int(np.floor(p["e"] / cv_run.CV_BIN_V)) for p in rows]
        assert len(bins) == len(set(bins))
    # at equilibrium both directions are the film's C(E), unflagged
    peak = max(ox, key=lambda p: p["value"])
    assert peak["e"] == pytest.approx(0.2, abs=0.05)
    assert peak["value"] == pytest.approx(C_PEAK, rel=0.05)
    assert not any(p["flagged"] for p in points)


def test_a_cv_out_of_equilibrium_flags_every_point_and_hides_none(tmp_path):
    folder, _t = _write_cv(tmp_path, lag_v=0.4, rate_mv=100.0)
    points, _note = cv_run.capacitance_points(cv_run.load_cv(folder))
    assert points and all(p["flagged"] for p in points)
    assert all(p["reasons"].startswith("not at equilibrium") for p in points)


def test_the_film_cross_check_carries_the_cv(tmp_path):
    folder, _t = _write_cv(tmp_path, rate_mv=100.0)
    points, notes = cc.run_points(folder)
    assert notes == ["run: CV, 100.0 mV/s (nominal)"]
    groups = cc.series(points, "C")
    assert set(groups) == {("run", "CV (oxidizing)"), ("run", "CV (reducing, return)")}


def test_a_run_with_nothing_says_so(tmp_path):
    (tmp_path / "bare").mkdir()
    assert cc.run_points(tmp_path / "bare") == ([], ["bare: no PITT, GITT or CV"])
