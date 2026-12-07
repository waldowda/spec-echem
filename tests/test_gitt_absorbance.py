"""The absorbance through each GITT pulse (spec_echem/gitt_absorbance.py)."""
import json

import numpy as np
import pytest

from spec_echem import gitt_absorbance as gab

h5py = pytest.importorskip("h5py")

PULSE_S = 2.0


def _times():
    return np.concatenate([np.arange(0, 5, 0.1), np.arange(5, 61, 1.0)])


def _band(t, jump, after, tau=8.0):
    """A band that rises by `jump` over the pulse, then by `after` more."""
    under = np.clip(t / PULSE_S, 0, 1) * jump
    later = np.where(t > PULSE_S, after * (1 - np.exp(-(t - PULSE_S) / tau)), 0.0)
    return 0.5 + under + later


def test_the_part_after_the_pulse_is_found():
    t = _times()
    ch = gab.band_change(t, _band(t, 0.006, 0.004), PULSE_S)
    assert ch["da"] == pytest.approx(0.010, rel=0.01)
    assert ch["da_after"] == pytest.approx(0.004, rel=0.03)
    assert ch["frac_after"] == pytest.approx(0.4, abs=0.02)
    assert ch["reasons"] == []


def test_a_step_cut_in_its_pulse_has_no_after_part():
    t = _times()
    cut = t <= 1.6
    ch = gab.band_change(t[cut], _band(t[cut], 0.006, 0.004), PULSE_S)
    assert ch["da"] == pytest.approx(0.0048, rel=0.05)
    assert ch["da_after"] is None and ch["frac_after"] is None
    assert "no relaxation" in ch["reasons"][0]


def test_a_change_within_the_noise_is_named_and_kept():
    t = _times()
    rng = np.random.default_rng(1)
    a = 0.5 + 0.002 * rng.standard_normal(t.size)
    ch = gab.band_change(t, a, PULSE_S)
    assert ch["da"] is not None                      # kept, not withheld
    assert ch["frac_after"] is None
    assert "noise" in ch["reasons"][0]


def test_a_band_still_moving_at_the_end_is_named():
    t = _times()
    creep = np.where(t > PULSE_S, 5e-4 * (t - PULSE_S), 0.0)   # 0.005 per 10 s
    ch = gab.band_change(t, _band(t, 0.006, 0.0) + creep, PULSE_S)
    assert any("still changing" in r for r in ch["reasons"])
    assert ch["da"] is not None and ch["frac_after"] is not None   # kept


def _write(path, wl, steps):
    rows = []
    with h5py.File(path, "w") as f:
        f["wavelength"] = wl
        for k, (role, a) in enumerate(steps):
            rows.append(dict(index=k, role=role, pulse_s=PULSE_S))
            g = f.create_group(str(k))
            g["time"] = _times()
            g["absorbance_vs_time"] = a
        f.attrs["gitt_steps_json"] = json.dumps(rows)


class _R:
    def __init__(self, index, role, q):
        self.index, self.role, self.q = index, role, q


def test_every_pulse_gets_both_bands_and_the_coloration_efficiency(tmp_path):
    wl = np.linspace(400, 1000, 121)
    t = _times()
    rise = np.exp(-((wl - 800) / 40) ** 2)[:, None]
    fall = np.exp(-((wl - 520) / 30) ** 2)[:, None]
    flat = np.full((wl.size, t.size), 0.5)
    steps = [("rest", flat)]
    for k in (1, 2):
        b = _band(t, 0.006, 0.004)[None, :] - 0.5
        steps.append(("titration", 0.5 + (k - 1) * 0.01 * (rise - fall) + b * (rise - fall)))
    path = tmp_path / "g.h5"
    _write(path, wl, steps)
    results = [_R(0, "rest", 1e-12), _R(1, "titration", 1e-4), _R(2, "titration", 1e-4)]
    bands, per = gab.analyse_absorbance(path, results, area_cm2=2.0)
    assert bands["rise"] == pytest.approx(800, abs=10)
    assert bands["fall"] == pytest.approx(520, abs=10)
    assert sorted(per) == [1, 2]                     # the rest is not a pulse
    assert per[1]["rise"]["eta"] == pytest.approx(0.010 / (1e-4 / 2.0), rel=0.05)
    assert per[1]["fall"]["da"] < 0
    assert gab.analyse_absorbance(path, results)[1][1]["rise"]["eta"] is None
    row = gab.table_rows(bands, per)[1]
    assert set(row) == {n for n, _u in gab.TABLE_COLUMNS}
