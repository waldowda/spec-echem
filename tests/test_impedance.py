"""The model-free impedance estimators and the Randles fit (spec_echem/impedance.py),
on synthetic sweeps with known answers. The 2026-11-13 Randles dummy gave R_s 200.5,
R_ct 3007 ohm and Cdl 1.003 uF with the same code; that file is not in the repo."""
import numpy as np
import pandas as pd
import pytest

from spec_echem import impedance as imp

F = np.logspace(4, 0, 21)          # 10 kHz to 1 Hz, 5 per decade, as the PITT sweeps


def _noisy(z, rel=0.002, seed=0):
    rng = np.random.default_rng(seed)
    return z * (1 + rel * rng.normal(size=z.size)) * np.exp(
        1j * np.radians(0.1) * rng.normal(size=z.size))


def _ladder(f, rs, cdl, rct, cmu):
    """Rs + [Cdl || (Rct + Cmu)]: a blocking capacitance behind a resistance."""
    w = 2 * np.pi * f
    return rs + 1.0 / (1j * w * cdl + 1.0 / (rct + 1.0 / (1j * w * cmu)))


def test_c_parallel_is_c_at_every_frequency_where_minus_one_over_wz_diverges():
    """The reason C' is the estimator: on R || C, -1/(wZ'') read 3150 uF at 1 Hz
    for the 1 uF dummy."""
    z = imp.z_randles(F, 200.0, 3010.0, 1e-6)
    cp, cs = imp.capacitance_spectrum(F, z, 200.0)
    assert cp == pytest.approx(np.full(F.size, 1e-6), rel=1e-9)
    assert cs[-1] > 1e3 * 1e-6


def test_the_randles_fit_recovers_the_dummy_within_its_uncertainty():
    true = {"rs": 200.0, "rct": 3010.0, "cdl": 1e-6}
    fit = imp.fit_impedance(F, _noisy(imp.z_randles(F, **true)), "randles")
    assert fit["status"] == "ok" and not fit["concerns"]
    for name, value in true.items():
        assert abs(fit["params"][name] - value) < 3 * fit["sd"][name]
        assert fit["params"][name] == pytest.approx(value, rel=0.01)
    assert fit["rel_rms"] < 0.005


def test_a_parameter_the_sweep_cannot_see_is_marked_not_hidden():
    """A 1 pF double layer is invisible below 10 kHz behind 3 kohm, so the sweep is a
    plain 3210 ohm resistor and cannot say how it splits into Rs and Rct. The values
    are returned, the total is right, and both undetermined ones are marked."""
    z = _noisy(imp.z_randles(F, 200.0, 3010.0, 1e-12))
    fit = imp.fit_impedance(F, z, "randles")
    assert fit["status"] == "needs_review"
    assert any(c.startswith("cdl ") for c in fit["concerns"])
    assert any(c.startswith("rct ") for c in fit["concerns"])
    assert fit["params"]["rs"] + fit["params"]["rct"] == pytest.approx(3210.0, rel=0.005)


def test_too_few_frequencies_did_not_converge():
    fit = imp.fit_impedance(F[:1], imp.z_randles(F[:1], 200.0, 3010.0, 1e-6))
    assert fit["status"] == "did_not_converge" and "params" not in fit


def test_the_plateau_is_reached_only_well_below_the_knee():
    """Rct*Cmu = 1 s: the knee is at 0.16 Hz. Swept to 0.01 Hz C' reaches Cdl + Cmu;
    stopped at 1 Hz it is still rising and is a lower bound, and says so."""
    rs, cdl, rct, cmu = 100.0, 1e-6, 1e3, 1e-3
    deep = np.logspace(4, -2, 31)
    low = imp.low_frequency_capacitance(deep, _ladder(deep, rs, cdl, rct, cmu), rs)
    assert low["reached"] and not any("plateau" in c for c in low["concerns"])
    assert low["c_lf"] == pytest.approx(cdl + cmu, rel=0.05)

    short = imp.low_frequency_capacitance(F, _ladder(F, rs, cdl, rct, cmu), rs)
    assert not short["reached"]
    assert short["c_lf"] < cdl + cmu                           # a lower bound
    assert any("lower bound" in c for c in short["concerns"])


def test_c_parallel_never_rises_with_frequency():
    rs = 100.0
    cp, _cs = imp.capacitance_spectrum(F, _ladder(F, rs, 1e-6, 1e3, 1e-3), rs)
    # F runs high to low, so C' must never fall along the array.
    assert np.all(np.diff(cp) >= -1e-9 * cp.max())


def test_the_double_layer_comes_from_the_flat_high_frequency_side():
    rs, cdl = 100.0, 7e-6
    f = np.logspace(5, -1, 31)
    high = imp.high_frequency_capacitance(f, _ladder(f, rs, cdl, 1e4, 1e-3), rs)
    assert high["cdl"] == pytest.approx(cdl, rel=0.05)


def test_a_small_low_frequency_angle_is_raised_with_its_uncertainty():
    """On the dummy at 1 Hz the phase of Z - Rs is under 1 deg and C' is 0.89 +/-
    0.10 uF: the number stays, with the reason and the size of the doubt."""
    z = imp.z_randles(F, 200.0, 3010.0, 1e-6)
    low = imp.low_frequency_capacitance(F, z, 200.0)
    assert abs(low["phase_deg"]) < imp.LF_RESISTIVE_PHASE_DEG
    assert any(c.startswith("resistive") for c in low["concerns"])
    assert low["c_lf_u"] > 0.05                  # ~10%, against ~2% at 10 kHz


def test_rs_is_an_upper_bound_when_the_sweep_stops_too_low():
    f = np.logspace(2, 0, 11)                                  # stops at 100 Hz
    frame = pd.DataFrame({"zfreq": f, "zreal": imp.z_randles(f, 200.0, 3010.0, 1e-6).real,
                          "zimag": imp.z_randles(f, 200.0, 3010.0, 1e-6).imag})
    sweep = imp.analyse_sweep(frame)
    assert sweep["rs"] > 200.0
    assert any("high-frequency limit not reached" in c for c in sweep["concerns"])


def test_a_sweep_uses_the_measured_frequency_and_skips_failed_rows():
    z = imp.z_randles(F, 200.0, 3010.0, 1e-6)
    frame = pd.DataFrame({"frequency_set": F, "zfreq": F * 1.009, "zreal": z.real,
                          "zimag": z.imag, "ok": np.r_[1, 0, np.ones(F.size - 2)]})
    frame.loc[1, ["zreal", "zimag"]] = [1e6, -1e6]      # finite: only `ok` says no
    f, _z = imp.sweep_arrays(frame)
    assert f.size == F.size - 1 and f[0] == pytest.approx(F[0] * 1.009)
    sweep = imp.analyse_sweep(frame)
    assert "1 frequency without a value" in sweep["concerns"]
    assert sweep["randles"]["params"]["cdl"] == pytest.approx(1e-6 / 1.009, rel=0.01)


def test_the_uncertainty_of_c_parallel_matches_a_monte_carlo():
    rs = 100.0
    z = _ladder(F, rs, 1e-6, 1e3, 1e-3)
    rng = np.random.default_rng(3)
    draws = np.array([
        imp.capacitance_spectrum(F, z * (1 + imp.Z_MOD_REL_U * rng.normal(size=F.size))
                                 * np.exp(1j * np.radians(imp.Z_PHASE_U_DEG)
                                          * rng.normal(size=F.size)), rs)[0]
        for _ in range(4000)])
    spread = draws.std(axis=0) / np.abs(draws.mean(axis=0))
    assert imp.capacitance_u(F, z, rs) == pytest.approx(spread, rel=0.15)


# --- the film models and the Kramers-Kronig check (2026-12-05) ------------------

F_WIDE = np.logspace(5, -1, 31)    # 100 kHz to 0.1 Hz, as the 2026-12-04 PITT2 runs
F_DEEP = np.logspace(4, -3, 36)    # down to 1 mHz: low enough to reach the film's C


def test_cpe_randles_recovers_its_parameters_and_beats_the_ideal_capacitor():
    """The shape of the first real film at 0.6 V (2026-12-04): an arc whose high-
    frequency phase falls too slowly for any ideal capacitor."""
    true = dict(rs=180.0, rct=2800.0, q=4e-5, n=0.79)
    z = _noisy(imp.z_cpe_randles(F_WIDE, **true))
    fits = imp.fit_all(F_WIDE, z)
    assert imp.best_model(fits) in ("cpe_randles", "cpe_tl")
    p = fits["cpe_randles"]["params"]
    for name, value in true.items():
        assert p[name] == pytest.approx(value, rel=0.03), name
    assert fits["cpe_randles"]["aicc"] < fits["randles"]["aicc"] - 50
    r, source = imp.series_r(fits)
    assert r == pytest.approx(true["rs"] + true["rct"], rel=0.03)
    assert "Rct" in source


def test_a_blocking_cpe_is_best_alone_and_gives_no_series_r():
    """Low doping on the first film: a CPE and nothing else on the sweep's time scale."""
    z = _noisy(imp.z_cpe(F_WIDE, 190.0, 2.2e-5, 0.82))
    fits = imp.fit_all(F_WIDE, z)
    assert fits["cpe"]["params"]["n"] == pytest.approx(0.82, abs=0.01)
    # CPE Randles cannot beat it: its Rct runs off where the sweep cannot see it.
    assert fits["cpe"]["aicc"] < fits["cpe_randles"]["aicc"]
    r, why = imp.series_r(fits)
    assert r is None and "does not determine" in why


def test_the_transmission_line_gives_d_once_the_sweep_reaches_the_film_capacitance():
    length_nm, d = 125.0, 3e-12
    c_chem = 2e-3
    rion = (length_nm * 1e-7) ** 2 / (d * c_chem)        # tau_d = L^2/D ~ 52 s
    z = _noisy(imp.z_cpe_tl(F_DEEP, 190.0, 300.0, 2e-5, 0.8, rion, c_chem))
    fits = imp.fit_all(F_DEEP, z)
    fit = fits["cpe_tl"]
    assert fit["params"]["c_chem"] == pytest.approx(c_chem, rel=0.05)
    assert imp.tl_diffusion(fit, length_nm) == pytest.approx(d, rel=0.1)
    assert imp.tl_diffusion(fit, None) is None


def test_the_transmission_line_is_not_determined_above_the_film_capacitance():
    """The same film swept only to 1 Hz: its C and Rion are out of reach, said so."""
    rion = (125e-7) ** 2 / (3e-12 * 2e-3)
    z = _noisy(imp.z_cpe_tl(F, 190.0, 300.0, 2e-5, 0.8, rion, 2e-3))
    fit = imp.fit_impedance(F, z, "cpe_tl")
    assert imp.tl_diffusion(fit, 125.0) is None
    assert any("not determined" in c or "at its bound" in c for c in fit["concerns"])


def test_an_ideal_capacitor_puts_n_at_one_and_says_so():
    z = _noisy(imp.z_randles(F, 200.0, 3010.0, 1e-6))
    fit = imp.fit_impedance(F, z, "cpe_randles")
    assert fit["params"]["n"] == pytest.approx(1.0, abs=0.01)
    assert fit["params"]["n"] <= 1.0
    assert fit["params"]["rct"] == pytest.approx(3010.0, rel=0.01)


def test_the_kk_check_passes_a_linear_sweep_and_fails_one_that_changed_mid_sweep():
    z = _noisy(imp.z_cpe_randles(F_WIDE, 180.0, 2800.0, 4e-5, 0.79))
    good = imp.kk_check(F_WIDE, z)
    # The ladder is coarse by design (1.5 per decade), so a CPE leaves ~1-2%.
    assert good["passed"] and good["worst_pct"] < 2.5 and not good["concerns"]
    # The film moved during the slow end of the sweep: |Z| 15% higher below 3 Hz.
    drifted = z * np.where(F_WIDE < 3.0, 1.15, 1.0)
    bad = imp.kk_check(F_WIDE, drifted)
    assert bad["passed"] is False and bad["worst_pct"] > imp.KK_WORST_LIMIT_PCT
    assert 0.5 < bad["f_worst"] < 10.0
    assert "Kramers-Kronig" in bad["concerns"][0]


def test_a_sweep_carries_every_model_its_best_and_the_kk_result():
    z = _noisy(imp.z_cpe_randles(F_WIDE, 180.0, 2800.0, 4e-5, 0.79))
    frame = pd.DataFrame({"zfreq": F_WIDE, "zreal": z.real, "zimag": z.imag,
                          "ok": np.ones(F_WIDE.size)})
    sweep = imp.analyse_sweep(frame)
    assert set(sweep["fits"]) == set(imp.MODELS) == set(imp.MODEL_ORDER)
    assert sweep["randles"] is sweep["fits"]["randles"]
    assert sweep["kk"]["passed"] and sweep["best"] in imp.MODELS
    assert sweep["r_series"] == pytest.approx(2980.0, rel=0.03)


def test_a_sweep_not_at_the_steps_potential_is_named():
    z = _noisy(imp.z_cpe_randles(F_WIDE, 180.0, 2800.0, 4e-5, 0.79))
    vdc = np.full(F_WIDE.size, 0.001)
    vdc[0] = 0.401          # the 2026-12-04 shape: only the first frequency at the step's E
    frame = pd.DataFrame({"zfreq": F_WIDE, "zreal": z.real, "zimag": z.imag,
                          "ok": np.ones(F_WIDE.size), "vdc": vdc})
    sweep = imp.analyse_sweep(frame, potential=0.4)
    assert "not the step's" in sweep["e_concern"]
    assert sweep["e_concern"] in sweep["concerns"]
    frame["vdc"] = 0.4 + 0.004 * np.sin(np.arange(F_WIDE.size))   # within 10 mV
    assert imp.analyse_sweep(frame, potential=0.4)["e_concern"] is None
    assert imp.analyse_sweep(frame)["e_concern"] is None           # no E given
