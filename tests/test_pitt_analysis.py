"""PITT staircase analysis (spec_echem/pitt_analysis.py), end to end on the fake
series-RC cell, whose dQ/dE is known exactly: C at every step."""
import numpy as np
import pytest

from spec_echem import pitt_analysis as pa
from spec_echem.acquisition import acquire_pitt
from spec_echem.data import write_pitt_h5
from spec_echem.fakes import FakeEreisPotentiostat, FakeSpectrometer
from spec_echem.pitt import (END_FIXED, END_MAX_HOLD, END_STOPPED, ROLE_DEDOPE,
                             ROLE_FORWARD, ROLE_RETURN, pitt_plan)
from tests.test_pitt_run import Clock, ClockedSpectrometer, _written, settings

h5py = pytest.importorskip("h5py")

C = 1e-3
R = 1e3                                  # tau = 1 s; the first sample is at 0.05 s


def fixed(**over):
    return settings(**dict(dict(pitt_cutoff_enabled=False, pitt_max_hold_s=10.0), **over))


def test_an_rc_cell_gives_its_capacitance_once_the_head_is_added(tmp_path):
    _rec, path = _written(tmp_path, fixed(), r_series=R, c=C)
    res = pa.analyse_staircase(path)
    assert [r.index for r in res] == [0, 1, 2]
    assert res[0].c is None and "first step" in res[0].notes[0]
    for r in res[1:]:
        assert r.end_reason == END_FIXED and r.status == "ok", r.reasons
        assert r.de == pytest.approx(0.1)
        # The charge before the first sample (t0 = 0.05 s) is not sampled...
        t0 = 0.05
        assert r.c == pytest.approx(C * np.exp(-t0 / (R * C)), rel=0.01)
        # ...and the extrapolated head puts it back.
        assert r.c_head == pytest.approx(C, rel=0.005)
        assert r.q_head == pytest.approx(C * 0.1 * (1 - np.exp(-t0 / (R * C))), rel=0.05)
    assert res[1].e_mid == pytest.approx(0.05) and res[2].e_mid == pytest.approx(0.15)


def test_a_leak_is_taken_off_as_the_steps_own_tail_current(tmp_path):
    r_leak = 1e5
    # 20 s: at 10 s the 2 s tail still holds exp(-8) of the transient, 1.4% of I_ss.
    _rec, path = _written(tmp_path, fixed(pitt_max_hold_s=20.0), r_series=R, c=C,
                          r_leak=r_leak)
    res = pa.analyse_staircase(path)
    for r in res[1:]:
        assert r.i_ss == pytest.approx(r.e / r_leak, rel=1e-3)
        assert r.c_head == pytest.approx(C, rel=0.01)
        # The far bound (a background ramping from the previous step's leak) is
        # what u_background spans, and the truth lies inside it.
        assert abs(r.dq - C * 0.1 * np.exp(-0.05)) < r.q_u + 1e-9
        assert r.r_dc == pytest.approx(r_leak, rel=1e-3)


def test_the_film_size_gives_the_density_of_states(tmp_path):
    _rec, path = _written(tmp_path, fixed(), r_series=R, c=C)
    res = pa.analyse_staircase(path, area_cm2=1.0, thickness_nm=100.0)
    v = 1.0 * 100e-7
    r = res[1]
    assert r.c_chem == pytest.approx(r.c / v)
    assert r.g == pytest.approx(r.c / (pa.E_CHARGE_C * v))
    assert r.g_head == pytest.approx(r.c_head / (pa.E_CHARGE_C * v))
    assert r.energy_ev == pytest.approx(-r.e_mid)


def test_a_reversible_staircase_closes_and_retraces(tmp_path):
    _rec, path = _written(tmp_path, fixed(pitt_return=True), r_series=R, c=C)
    res = pa.analyse_staircase(path)
    assert [r.role for r in res] == [ROLE_FORWARD] * 3 + [ROLE_RETURN] * 2
    for r in res[3:]:
        assert r.de == pytest.approx(-0.1)
        assert r.c_head == pytest.approx(C, rel=0.005)        # positive on the way down
        assert r.status == "ok", r.reasons
    legs = pa.running_charge(res)
    e_f, q_f = legs[ROLE_FORWARD]
    assert q_f[0] == 0 and q_f[-1] == pytest.approx(2 * res[1].dq)
    hyst = pa.staircase_hysteresis(res)
    assert hyst["closure"] == pytest.approx(0.0, abs=1e-6)
    assert hyst["q_gap_fraction"] == pytest.approx(0.0, abs=1e-6)
    assert hyst["centre_shift_v"] is None              # 2 steps per leg: no fit
    assert pa.staircase_hysteresis(res[:3]) is None


def test_the_end_dedope_has_charge_but_no_dqde(tmp_path):
    _rec, path = _written(tmp_path, fixed(pitt_end_dedope=True, pitt_end_dedope_v=-0.1,
                                          pitt_end_dedope_time_s=5.0),
                          r_series=R, c=C)
    res = pa.analyse_staircase(path)
    last = res[-1]
    assert last.role == ROLE_DEDOPE and last.c is None and last.dq < 0
    assert any("end dedope" in n for n in last.notes)


def test_the_hold_window_stops_at_the_sweep_gap():
    t = np.r_[np.arange(99) * 0.1, 9.8 + 14.0, 9.8 + 14.1]
    keep = pa.hold_window(t)
    assert keep.sum() == 99 and not keep[-2:].any()
    assert pa.hold_window(np.arange(10) * 0.1).all()


def _row(**over):
    row = {"index": 1, "role": ROLE_FORWARD, "potential_set": 0.1,
           "end_reason": END_FIXED}
    row.update(over)
    return row


def _step(t, i, v, row=None, prev_e=0.0, prev_i=0.0):
    prev = pa.PittStepResult(index=0, e=prev_e, e_u=0.0, i_ss=prev_i)
    return pa.analyse_pitt_step(row or _row(), t, i, v, prev=prev)


T = np.arange(1, 101) * 0.1


def test_every_number_stays_when_a_check_objects():
    i = 1e-4 * np.exp(-T)
    v = np.full(T.size, 0.1)
    for reason, words in ((END_MAX_HOLD, "maximum hold"), (END_STOPPED, "lower bound")):
        r = _step(T, i, v, _row(end_reason=reason))
        assert r.status == "needs_review" and words in r.reasons[0]
        assert r.c is not None and r.dq is not None
    wrong = _step(T, -i, v)
    assert any("opposite sign" in x for x in wrong.reasons) and wrong.c < 0
    off = _step(T, i, v + 0.005)
    assert any("from the setpoint" in x for x in off.reasons)


def test_a_current_still_falling_at_the_end_is_flagged_but_noise_is_not():
    rng = np.random.default_rng(1)
    v = np.full(T.size, 0.1)
    slow = 1e-4 * np.exp(-T / 8.0)
    assert any("still changing" in x for x in _step(T, slow, v).reasons)
    # Settled, with noise of 2% of the step's typical current on the tail: the
    # slope is within its own scatter, so no concern.
    noisy = 1e-4 * np.exp(-T / 0.5) + 2e-7 * rng.normal(size=T.size)
    assert not any("still changing" in x for x in _step(T, noisy, v).reasons)


def test_a_large_head_is_named():
    t = 0.5 + np.arange(100) * 0.1              # first sample half a tau in
    r = _step(t, 1e-4 * np.exp(-t), np.full(t.size, 0.1))
    assert any("before the first sample" in x for x in r.reasons)
    assert r.c_head > r.c


def test_the_table_has_every_column_for_every_step(tmp_path):
    _rec, path = _written(tmp_path, fixed(), r_series=R, c=C)
    rows = pa.pitt_table_rows(pa.analyse_staircase(path))
    names = [n for n, _u in pa.TABLE_COLUMNS]
    assert all(list(row) == names for row in rows)
    assert rows[0]["C_F"] is None and rows[1]["C_F"] is not None
    assert rows[1]["status"] == "ok"


def test_a_swept_step_carries_its_impedance_and_leaves_the_sweep_out_of_dq(tmp_path):
    s = fixed(pitt_eis_enabled=True, pitt_eis_every_n=2, pitt_eis_f_high_hz=1e4,
              pitt_eis_f_low_hz=1.0, pitt_eis_points_per_decade=5)
    clock = Clock()
    pot = FakeEreisPotentiostat(s, point_s=0.5, clock=clock, r_series=R, c=C)
    spec = ClockedSpectrometer(clock)
    record = acquire_pitt(spec, pot, pitt_plan(s), s, clock=clock, sleep=clock.sleep)
    wl = FakeSpectrometer().wavelengths()[1]
    path = write_pitt_h5(record, np.full(wl.size, 100.0), np.full(wl.size, 4e4), wl,
                         tmp_path, "20261117_eis", settings=s)
    res = pa.analyse_staircase(path)
    swept = [r for r in res if r.sweep is not None]
    assert [r.index for r in swept] == [0, 2]
    assert swept[1].sweep["randles"]["params"]["cdl"] == pytest.approx(1e-6, rel=0.01)
    assert res[2].c_head == pytest.approx(C, rel=0.01)
    row = pa.pitt_table_rows(res)[2]
    assert row["Rs_ohm"] == pytest.approx(200.0, rel=0.01)


def test_a_noisy_tail_on_a_small_step_rarely_reads_as_a_trend():
    """On a small dQ, any noise slope carried over the step is 'more than 5%'. The
    2-sd condition is what keeps that from firing on most settled steps."""
    v = np.full(T.size, 0.1)
    flagged = 0
    for seed in range(20):
        rng = np.random.default_rng(seed)
        i = 1e-8 * np.exp(-T / 0.5) + 1e-8 * rng.normal(size=T.size)
        flagged += any("still changing" in x for x in _step(T, i, v).reasons)
    assert flagged <= 4


def test_the_background_bound_runs_from_the_previous_steps_leak():
    v = np.full(T.size, 0.1)
    i = 1e-4 * np.exp(-T) + 2e-6
    r = _step(T, i, v, prev_i=1e-6)
    duration = T[-1] - T[0]
    assert r.u_background == pytest.approx(duration * (r.i_ss - 1e-6) / 4.0)
    assert r.dq_ramp == pytest.approx(r.q_raw - 0.5 * (1e-6 + r.i_ss) * duration)


def test_the_noise_term_matches_a_monte_carlo():
    v = np.full(T.size, 0.1)
    clean = 1e-5 * np.exp(-T)
    rng = np.random.default_rng(7)
    sigma = 1e-8
    draws = [_step(T, clean + sigma * rng.normal(size=T.size), v) for _ in range(400)]
    spread = np.std([r.dq for r in draws])
    assert np.median([r.u_noise for r in draws]) == pytest.approx(2 * spread, rel=0.15)


def test_only_a_swept_step_ends_its_hold_at_a_gap():
    """A gap in an unswept step is a Gamry curve chained mid-hold (2026-12-04): the
    samples after it are still the hold. On a swept step the gap is the sweep."""
    t = np.r_[np.arange(1, 901) * 0.1, 90.0 + 0.8 + np.arange(300) * 0.1]
    i = 1e-6 * np.exp(-t / 10.0)
    v = np.full(t.size, 0.1)
    plain = _step(t, i, v)
    assert plain.n_dropped == 0 and plain.n_used == t.size
    swept = _step(t, i, v, row=_row(sweep_end="complete"))
    assert swept.n_dropped == 300


# --- D from the long-time decay (2026-12-05) -------------------------------------

L_CM = 125e-7


def _k_for(d, r, c, length=L_CM):
    """The long-time rate a film of D shows behind R (Montella): b tan b = L^2/(DRC),
    k = b^2 D / L^2."""
    from scipy.optimize import brentq
    lam = length ** 2 / (d * r * c)
    b = brentq(lambda x: x * np.tan(x) - lam, 1e-12, np.pi / 2 - 1e-12)
    return b * b * d / length ** 2


def test_the_r_correction_recovers_d_and_without_it_d_reads_low():
    d, c = 3e-12, 1.7e-3
    for r in (500.0, 3000.0, 7000.0):
        k = _k_for(d, r, c)
        corrected, ratio = pa.montella_d(k, L_CM, r, c)
        assert corrected == pytest.approx(d, rel=1e-6)
        uncorrected, one = pa.montella_d(k, L_CM)
        assert one == 1.0 and uncorrected < d
        assert ratio < 1.0
    # With no R the two agree: Wen-Huggins, k = pi^2 D / 4L^2.
    k0 = np.pi ** 2 * d / (4 * L_CM ** 2)
    assert pa.montella_d(k0, L_CM)[0] == pytest.approx(d, rel=1e-9)


def test_the_long_time_fit_finds_the_rate_and_the_slow_background():
    rng = np.random.default_rng(1)
    t = np.arange(0.2, 120.0, 0.2)
    i = 2e-5 * np.exp(-t / 24.0) + 1e-6 + 2e-9 * rng.normal(size=t.size)
    fit = pa.long_time_fit(t, i)
    assert 1.0 / fit["k"] == pytest.approx(24.0, rel=0.02)
    assert fit["i_bg"] == pytest.approx(1e-6, rel=0.02)
    assert fit["t0"] == pytest.approx(0.2 + 0.25 * (t[-1] - 0.2))
    assert fit["k_u"] > 0 and fit["rel_rms"] < 0.05


def _decay_step(d, r, c, role=ROLE_FORWARD):
    t = np.arange(0.1, 120.0, 0.1)
    i = 2e-5 * np.exp(-_k_for(d, r, c) * t) + 5e-7
    res = pa.PittStepResult(index=3, role=role, hold_s=float(t[-1] - t[0]), c=c)
    return res, t, i


def test_a_step_with_r_and_c_gets_the_corrected_d_and_one_without_r_a_lower_bound():
    d, r, c = 3e-12, 3000.0, 1.7e-3
    res, t, i = _decay_step(d, r, c)
    pa.step_diffusion(res, t, i, 125.0, r, "typed")
    assert res.d == pytest.approx(d, rel=0.01)
    assert res.r_used == r and res.r_source == "typed" and res.b_ratio < 1
    assert res.d_uncorr < res.d and not res.d_reasons
    res, t, i = _decay_step(d, r, c)
    pa.step_diffusion(res, t, i, 125.0)
    assert res.d == res.d_uncorr < d
    assert any("LOWER bound" in x for x in res.d_reasons)
    res, t, i = _decay_step(d, r, c)
    pa.step_diffusion(res, t, i, None, r, "typed")
    assert res.d is None and res.k_long and "no film thickness" in res.d_reasons[-1]


def test_a_decay_the_hold_does_not_resolve_is_flagged():
    t = np.arange(0.1, 30.0, 0.1)
    i = 2e-5 * np.exp(-t / 40.0)
    res = pa.PittStepResult(index=1, role=ROLE_FORWARD, hold_s=float(t[-1] - t[0]),
                            c=1e-3)
    pa.step_diffusion(res, t, i, 125.0, 1000.0, "typed")
    assert any("not resolved" in x for x in res.d_reasons)


def test_the_staircase_takes_r_from_a_sweep_else_the_typed_value(tmp_path):
    s = fixed(pitt_eis_enabled=True, pitt_eis_every_n=2, pitt_eis_f_high_hz=1e4,
              pitt_eis_f_low_hz=1.0, pitt_eis_points_per_decade=5)
    clock = Clock()
    pot = FakeEreisPotentiostat(s, point_s=0.5, clock=clock, r_series=R, c=C)
    record = acquire_pitt(ClockedSpectrometer(clock), pot, pitt_plan(s), s,
                          clock=clock, sleep=clock.sleep)
    wl = FakeSpectrometer().wavelengths()[1]
    path = write_pitt_h5(record, np.full(wl.size, 100.0), np.full(wl.size, 4e4), wl,
                         tmp_path, "20261205_eis", settings=s)
    res = pa.analyse_staircase(path, area_cm2=1.0, thickness_nm=100.0, r_typed=750.0)
    swept = {r.index: r for r in res if r.sweep is not None}
    assert swept
    for r in res:
        if r.k_long is None:
            continue
        if r.index in swept:
            # The fake's sweep is the Randles dummy, 200 + 3010 ohm || 1 uF.
            assert r.r_used == pytest.approx(3210.0, rel=0.02)
            assert "sweep" in r.r_source
        else:
            assert r.r_used == 750.0 and r.r_source == "typed"
    row = pa.pitt_table_rows(res)[2]
    assert row["R_source"] and row["Z_best"] in ("randles", "cpe_randles", "cpe_tl",
                                                 "cpe")
    assert row["Z_KK_worst_pct"] < imp_limit()


def imp_limit():
    from spec_echem.impedance import KK_WORST_LIMIT_PCT
    return KK_WORST_LIMIT_PCT


def test_r_from_a_sweep_not_at_the_steps_potential_is_not_used():
    res = pa.PittStepResult(index=1, potential_set=0.4)
    res.sweep = {"r_series": 3000.0, "r_series_source": "CPE Randles Rs + Rct",
                 "kk": {"passed": True}, "e_concern": "not the step's"}
    assert pa._series_r(res, 750.0) == (750.0, "typed")
    assert any("not at the step's potential" in s for s in res.d_reasons)
    res = pa.PittStepResult(index=1, potential_set=0.4)
    res.sweep = dict(e_concern="not the step's", r_series=3000.0)
    assert pa._series_r(res, None) == (None, None)
