"""
Analysis maths for the GUI's Results and Analysis tabs.

Design: docs/analysis-design.md.

No Qt. No hardware. No plotting. Everything here takes arrays and returns numbers, so
it can be tested against synthetic data where the answer is known — which matters
because a fit that is quietly wrong looks exactly like a fit that is right.
"""
import logging

import numpy as np
from scipy.optimize import curve_fit
from scipy.stats import t as student_t
from scipy.special import gamma

logger = logging.getLogger(__name__)

# A fit whose parameter uncertainty is this fraction of the parameter is not a
# measurement. curve_fit does not raise on a bad fit — it returns a huge covariance —
# so without a check the table would show a confident-looking number.
FIT_SD_REJECT_FRACTION = 0.5

# A tau far longer than the data it was fitted to is an extrapolation, not a
# measurement, and the SD check cannot catch it: a nearly straight line is a very
# WELL-DETERMINED exponential with an enormous tau and a tiny uncertainty. MEASURED
# on the 20250710 reference run, where the charge integral returned tau = 5.5e11 s from a
# 60 s segment -- 17000 years -- and flattened every real point on the ladder to zero.
# 10x the window is generous: a decay that slow is 5% complete by the end.
FIT_MAX_TAU_SPANS = 10.0

# ...and the same argument at the other end, which was missing. A tau SHORTER than
# the interval between samples cannot be measured from those samples: at tau = dt a
# decay is 63% finished before the second point exists. curve_fit will happily park
# tau at its TAU_MIN floor of 1e-9 s, and such a fit passes every other check --
# tau > 0, far below the window, and a tiny tau carries a tiny SD so the uncertainty
# test is satisfied too.
#
# Seen on the bench 2026-10-01: a stretched fit of Doping 7 collapsed to <tau> = 0
# with beta ~ 0.66 at three pixels around 813.5-814.8 nm and was drawn as a passing
# point, while its neighbours 1 nm away were a smooth 0.31 s. The DATA there is
# real -- a fast transition followed by a slow leak into the bipolaron -- and a
# single stretched exponential cannot represent two components, so the optimizer
# takes a degenerate branch. Which branch varies: tau to the floor at those pixels,
# and tau to 1e14 on synthetic data of the same shape. Either way the number is not
# a relaxation time, and the guards exist to say so rather than to judge the data.
#
# 1.0 is deliberately permissive: the job is to catch tau heading for zero, not to
# police marginal fits. A flagged fit is still shown with its numbers.
FIT_MIN_TAU_SAMPLES = 1.0

# A biexp whose two taus come out within this ratio has not found two processes.
# Seen 2026-11-06 on a real film: every wavelength of a band returned tau1 = tau2
# (1.158 and 1.163 s) with amplitudes of -41.6 and +41.2 cancelling to the 0.42
# that actually changed. Exp fitted the same data cleanly and stretched settled at
# beta = 1.00. The fits were flagged only as "uncertainty too large", which does not
# tell a student what to do next.
BIEXP_SAME_TAU_RATIO = 1.2

# The other way a biexp says "one process": a component carrying almost none of the
# change, with a tau it cannot pin down (on synthetic single-exponential data, 0.1-1%
# of the amplitude and tau = 4-207 s). Only NAMED when the fit already failed the
# uncertainty check -- a small slow component that IS well determined is real
# physics (a slow leak into the bipolaron) and still passes.
BIEXP_TINY_FRACTION = 0.05


# --- the models -------------------------------------------------------------
# The same three OECT_processing's banded_fits offers, so a fit done here and one done in Jupyter
# mean the same thing.

def order_biexp(model, popt, pcov=None):
    """Put the FAST component first: (A, B1, tau1, B2, tau2) with tau1 <= tau2.

    model_biexp is SYMMETRIC under exchanging (B1, tau1) with (B2, tau2) -- the same
    curve, two valid parameter vectors -- so curve_fit is free to return either, and
    does. Reported from the bench 2026-10-01: on a dedoping ladder the +0.40 V rung
    came back with tau1 = 2.1 s against tau2 = 0.25 s while every other rung had
    tau1 < tau2. Nothing was wrong with those fits; the LABELS were swapped, which
    silently mixes the two components wherever tau1 and tau2 are compared across
    segments -- a band plot against potential being exactly that.

    The same permutation is applied to the covariance, or the uncertainties stay
    attached to the parameters they no longer describe.
    """
    if model != "biexp" or popt is None or len(popt) != 5 or popt[2] <= popt[4]:
        return popt, pcov
    order = np.array([0, 3, 4, 1, 2])
    return (np.asarray(popt)[order],
            None if pcov is None else np.asarray(pcov)[np.ix_(order, order)])


def model_exp(t, a, b, tau):
    """A + B·exp(−t/τ)"""
    return a + b * np.exp(-t / tau)


def model_biexp(t, a, b1, tau1, b2, tau2):
    """A + B₁·exp(−t/τ₁) + B₂·exp(−t/τ₂) — a fast component and a slow one, which on a
    potential step is capacitance plus ion motion."""
    return a + b1 * np.exp(-t / tau1) + b2 * np.exp(-t / tau2)


def model_stretched(t, a, b, tau, beta):
    """A + B·exp(−(t/τ)^β)

    Only defined for t >= 0: a negative number to a fractional power is NaN, and
    numpy says so with an "invalid value encountered in power" warning. Negative
    t arises when a curve is evaluated over a whole segment whose fit window starts
    later; FitResult.curve() masks those points to NaN anyway, so they are clipped
    to 0 here rather than computed and then thrown away.
    """
    t = np.maximum(np.asarray(t, dtype=float), 0.0)
    return a + b * np.exp(-((t / tau) ** beta))


MODELS = {
    "exp": (model_exp, ("A", "B", "tau")),
    "biexp": (model_biexp, ("A", "B1", "tau1", "B2", "tau2")),
    "stretched": (model_stretched, ("A", "B", "tau", "beta")),
}

# The functional form, shown beside the Model dropdown -- Requested: "why don't you put the
# equation to the right of the model choice area above instead of adding yet more info
# in the graph?" It belongs where the model is CHOSEN, and the legend is already dense.
# A is what the curve approaches as t -> inf; B is the amplitude of the part that
# decays; y(0) = A + sum(B). ASCII so it renders on any matplotlib.
MODEL_FORMULAS = {
    "exp": "A + B*exp(-t/tau)",
    "biexp": "A + B1*exp(-t/tau1) + B2*exp(-t/tau2)",
    "stretched": "A + B*exp(-(t/tau)^beta)",
}


# A time constant is positive by definition, and a stretched exponential requires
# 0 < beta <= 1 -- above 1 it is a COMPRESSED exponential, a different physical
# claim that this model is not offering. Bounding them keeps the optimizer out of
# regions that were only ever rejected after the fact.
#
# BETA_MIN is not 0: <tau> = (tau/beta)*gamma(1/beta), and gamma overflows past
# 1/beta ~ 170. 0.05 is far below any physically meaningful stretch (polymer work
# lives around 0.3-0.9) while keeping the mean relaxation time computable.
TAU_MIN = 1e-9
BETA_MIN = 0.05
BETA_MAX = 1.0

_INF = np.inf
MODEL_BOUNDS = {
    #             A      B       tau
    "exp": ([-_INF, -_INF, TAU_MIN],
            [_INF, _INF, _INF]),
    #             A      B1      tau1     B2      tau2
    "biexp": ([-_INF, -_INF, TAU_MIN, -_INF, TAU_MIN],
              [_INF, _INF, _INF, _INF, _INF]),
    #             A      B       tau      beta
    "stretched": ([-_INF, -_INF, TAU_MIN, BETA_MIN],
                  [_INF, _INF, _INF, BETA_MAX]),
}


def mean_relaxation_time(model, params):
    """⟨τ⟩ — the physically comparable timescale, which is NOT the raw τ.

    For a stretched exponential τ alone is not the relaxation time, so a ratio of raw
    τ between two datasets would be wrong in a way that looks entirely plausible. The
    ratio view must use this.

        exp        <τ> = τ
        biexp      <τ> = (|B₁|τ₁ + |B₂|τ₂) / (|B₁| + |B₂|)   amplitude-weighted
        stretched  <τ> = (τ/β)·Γ(1/β)
    """
    if model == "exp":
        return float(params[2])
    if model == "biexp":
        _, b1, tau1, b2, tau2 = params
        # |B|, not B. The textbook amplitude-weighted mean assumes both components
        # decay the same way, and then the signs agree and it does not matter. When
        # a fit puts a small RISING component against a large falling one -- which
        # the 20250710 reference run does above +0.5 V -- the signed weights partly
        # cancel and the "mean" leaves the range of its own components: 0.117 s from
        # tau1 = 0.553 s and tau2 = 4.11 s, and NEGATIVE once the denominator crosses
        # zero. A mean relaxation time outside [min(tau), max(tau)] is not one.
        denom = abs(b1) + abs(b2)
        if denom == 0:
            return float("nan")
        return float((abs(b1) * tau1 + abs(b2) * tau2) / denom)
    if model == "stretched":
        _, _, tau, beta = params
        if beta <= 0:
            return float("nan")
        return float((tau / beta) * gamma(1.0 / beta))
    raise ValueError(f"unknown model {model!r}")


# --- wavelength selection ----------------------------------------------------

# Below this the lamp and optics deliver nothing on these rigs -- MEASURED 416 counts
# at 381 nm on the 2026-07-09 run, against ~41000 in the visible. Requested: "there should be no
# data below 410 nm or so." Pixels outside the window never win the selection.
ANALYSIS_WL_MIN = 410.0
# The optics are specified 300-1100 nm; the detector reports further, and the
# crop keeps a pixel or two past the edge. Guarding only the BLUE end was an
# asymmetry, not a decision: the comment on ANALYSIS_WL_MIN names exactly the
# failure that then happened at the red end (2026-10-01).
ANALYSIS_WL_MAX = 1100.0


def auto_wavelengths(absorbance, wavelengths, early=0, late=-1,
                     wl_min=ANALYSIS_WL_MIN, wl_max=ANALYSIS_WL_MAX):
    """(λ_grows, λ_bleaches) from the SIGNED change in absorbance.

    NOTE the return is "grows, bleaches", NOT "polaron, pi". Which band is which
    depends on the segment: DOPING grows the polaron and bleaches pi-pi*, while
    DEDOPING does the reverse -- the polaron decays and pi-pi* recovers. Callers
    must map by data type; see gui/tabs/analysis_tab.py::_probe_wavelength.

    On doping, π→π* BLEACHES while the polaron band GROWS. Taking |ΔA| would return
    whichever is larger — often the bleach — and silently hand back the π band when the
    caller believed they were watching the polaron. The signed difference separates
    them, and costs one subtraction:

        ΔA = A(late) − A(early)
        λ_polaron = argmax(ΔA)        the growth
        λ_π       = argmin(ΔA)        the bleach

    `absorbance` is (n_wavelengths, n_times) — the shape compute_absorbance returns.
    """
    a = np.asarray(absorbance, dtype=float)
    wl = np.asarray(wavelengths, dtype=float)
    if a.ndim != 2 or a.shape[0] != len(wl):
        raise ValueError(
            f"absorbance must be (n_wavelengths, n_times) matching {len(wl)} "
            f"wavelengths; got {a.shape}")
    if a.shape[1] < 2:
        return None, None

    delta = a[:, late] - a[:, early]
    if not np.any(np.isfinite(delta)):
        return None, None
    delta = np.where(np.isfinite(delta), delta, 0.0)

    # Outside the usable optical window nothing is a measurement, whatever its SNR.
    keep = np.ones(len(wl), dtype=bool)
    if wl_min is not None:
        keep &= wl >= wl_min
    if wl_max is not None:
        keep &= wl <= wl_max

    # Reject pixels whose change is not significant against their own noise, or the
    # blue edge wins on noise alone. MEASURED on the 2026-07-09 run: at 381 nm the lamp
    # delivers 416 counts -- the dark floor -- and absorbance there swings +0.143
    # with SNR 1.8, beating the sample's real band (SNR 682).
    # Raw argmax picked 381 nm for every segment of that run.
    #
    # Rejecting rather than dividing by the noise keeps clean data behaving exactly
    # as before: when every pixel is significant, this is still argmax of dA.
    significant = _significant(a, delta)
    if significant is not None:
        keep &= significant
    if not keep.any():
        keep = np.ones(len(wl), dtype=bool)

    # Excluded pixels go to -inf for the max and +inf for the min. Zeroing them
    # instead would let a rejected pixel WIN whenever every surviving delta has the
    # same sign -- 0.0 beats any positive value at argmin.
    grows = np.where(keep, delta, -np.inf)
    bleaches = np.where(keep, delta, np.inf)
    return (float(wl[_band_extremum(grows, keep)]),
            float(wl[_band_extremum(-bleaches, keep)]))


# A peak has to stand this far above its surroundings, as a fraction of the whole
# spread of dA, before it counts as a band rather than a wiggle. dA is a single
# difference of two spectra, so it carries the full single-shot noise.
PEAK_PROMINENCE_FRACTION = 0.05


def _band_extremum(signal, keep):
    """Index of the strongest PEAK in `signal`, or its global argmax if it has none.

    A band has a maximum; a tail does not. Reported from the bench 2026-10-01: at
    +0.80 V the NIR rises monotonically to the edge of the detector, so a plain
    argmax walked to the last pixel -- dA ~0.30 there against ~0.26 at the real
    polaron band, with ten times the noise. Capping the window alone does not help,
    because the argmax then simply sits at the cap; what separates a band from a
    tail is having a peak at all.

    Falls back to the global argmax when nothing is prominent enough, so data with
    one broad feature and no structure behaves exactly as it did before.
    """
    from scipy.ndimage import uniform_filter1d
    from scipy.signal import find_peaks

    finite = signal[np.isfinite(signal)]
    if finite.size < 3:
        return int(np.argmax(signal))
    spread = float(np.nanmax(finite) - np.nanmin(finite))
    if spread <= 0:
        return int(np.argmax(signal))

    # -inf breaks find_peaks; park excluded pixels at the floor so they neither
    # form a peak nor shoulder one.
    y = np.where(np.isfinite(signal), signal, float(np.nanmin(finite)))

    # SMOOTHED before peaks are looked for. dA is a difference of two single
    # spectra, so it carries the full single-shot noise, and in the NIR -- where
    # silicon is running out of quantum efficiency -- that noise makes peaks of its
    # own that clear any prominence bar set against the overall spread. Measured:
    # without this the rule still picked 1089 nm out of a rising tail. The window is
    # a few nm, far narrower than any absorption band and far wider than the
    # pixel-to-pixel noise it is there to remove.
    window = max(5, len(y) // 64)
    smooth = uniform_filter1d(y, size=window, mode="nearest")

    peaks, _props = find_peaks(smooth,
                               prominence=PEAK_PROMINENCE_FRACTION * spread)
    # A peak needs real data on BOTH sides. Excluded pixels are floored, so a tail
    # rising into the mask goes up, up, then falls off a cliff -- which manufactures
    # a maximum exactly at the boundary, and the rule would then select the thing it
    # exists to avoid. Measured: without this, a monotonic NIR tail "peaked" at
    # 1094 nm, one smoothing window inside the 1100 nm cap.
    edge = np.flatnonzero(keep)
    if edge.size == 0:
        return int(np.argmax(signal))
    first, last = int(edge[0]), int(edge[-1])
    guard = window
    # And not only at the OUTER edges. The significance test also drops pixels
    # INSIDE the window, and the floor makes the same cliff at every interior gap:
    # a tail rising into one "peaks" at its edge (2026-10-03 review; a synthetic
    # 780 nm band lost to a gap at 1000 nm, picked at 999). So a peak needs kept
    # pixels on both sides for a full smoothing window, wherever the gap is.
    peaks = [i for i in peaks
             if keep[i] and first + guard <= i <= last - guard
             and keep[i - guard:i + guard + 1].all()]
    if not peaks:
        return int(np.argmax(signal))
    # The smoothed peak locates the BAND; the reported wavelength is the best pixel
    # within it, so the answer still lands on a measured maximum.
    best = int(max(peaks, key=lambda i: smooth[i]))
    lo, hi = max(0, best - window), min(len(y), best + window + 1)
    local = np.where(keep[lo:hi], y[lo:hi], -np.inf)
    if not np.any(np.isfinite(local)):
        return best
    return int(lo + np.argmax(local))


# A pixel whose change is under this many times its own noise is not a measurement
# of anything. 1100 nm on the 2026-07-09 run scores 7.8 -- silicon running out of quantum
# efficiency -- while the real bands score in the hundreds.
WAVELENGTH_SNR_MIN = 10.0


def _significant(a, delta):
    """Boolean mask of pixels whose |dA| clears WAVELENGTH_SNR_MIN times their noise.

    Noise is the SD of the SECOND difference along time over sqrt(6) -- the standard
    trend-free estimator. The FIRST difference would measure how fast the signal is
    CHANGING rather than how noisy it is, and on smooth data that is mostly signal.

    None when it cannot be estimated (fewer than 3 time points), so the caller keeps
    every pixel rather than discarding the lot.
    """
    if a.shape[1] < 3:
        return None
    with np.errstate(invalid="ignore"):
        noise = np.nanstd(np.diff(a, 2, axis=1), axis=1) / np.sqrt(6.0)
    finite = np.isfinite(noise) & (noise > 0)
    if not finite.any():
        return None
    snr = np.divide(np.abs(delta), noise, out=np.full_like(delta, np.inf),
                    where=finite)
    return snr >= WAVELENGTH_SNR_MIN


def probe_wavelength(absorbance, wavelengths, doping=True):
    """The POLARON wavelength -- which is NOT always the band that grows.

    On DOPING the polaron grows while pi-pi* bleaches, so the polaron is the growth.
    On DEDOPING and pre-dedoping it is the other way round: the polaron DECAYS while
    pi-pi* recovers, and taking the growth there returns pi labeled as the polaron.

    ONE definition, because both the Results tab and the Analysis tab need it and the
    first copy of this logic only went into one of them.
    """
    grows, bleaches = auto_wavelengths(absorbance, wavelengths)
    if grows is None:
        return None
    return grows if doping else bleaches


def cv_probe_wavelength(absorbance, wavelengths,
                        wl_min=ANALYSIS_WL_MIN, wl_max=ANALYSIS_WL_MAX):
    """The polaron wavelength for a CV: the band that GROWS most by the time the
    film is most doped.

    A CV returns to where it started, so the end-minus-start difference that
    probe_wavelength uses measures only drift. The comparison is instead against
    the spectrum that differs MOST from the first, which is the doped vertex --
    found from the spectra themselves, since the CV file carries no time column to
    locate the vertex by potential. On the 20250710 reference run that is 66 s into
    a 73 s sweep and gives 799 nm.
    """
    a = np.asarray(absorbance, dtype=float)
    wl = np.asarray(wavelengths, dtype=float)
    if a.ndim != 2 or a.shape[1] < 2:
        return None
    keep = np.ones(len(wl), dtype=bool)
    if wl_min is not None:
        keep &= wl >= wl_min
    if wl_max is not None:
        keep &= wl <= wl_max
    change = np.nansum(np.abs(a[keep] - a[keep, :1]), axis=0)
    if not np.any(change > 0):
        return None
    grows, _bleaches = auto_wavelengths(a, wl, late=int(np.nanargmax(change)),
                                        wl_min=wl_min, wl_max=wl_max)
    return grows


# --- fitting -----------------------------------------------------------------

class FitResult:
    """One fit. `ok` is False when the fit did not converge or its uncertainty makes
    the number meaningless — the caller shows the reason rather than a plausible
    wrong value."""

    def __init__(self, model, params=None, sd=None, ok=False, reason="", n=0,
                 t0=0.0, t_first=None, t_last=None, cov=None, short_reason=""):
        self.model = model
        self.params = params
        self.sd = sd
        # The FULL covariance, not just its diagonal: <tau> is a nonlinear function
        # of several parameters, so its uncertainty needs the off-diagonal terms.
        # tau and beta of a stretched exponential are strongly anticorrelated, and
        # ignoring that overstates the error badly.
        self.cov = cov
        self.ok = ok
        self.reason = reason
        # A few words for the short legend (docs/fit-legend-plan.md); `reason` is
        # the full sentence and is always shown somewhere beside it.
        self.short_reason = short_reason
        self.n = n
        # The model's time origin on the segment's axis. 0 for every fit since
        # 2026-11-14 (the trigger); kept so a curve is always drawn from the
        # origin it was fitted against.
        self.t0 = t0
        self.t_first = t_first    # first/last time actually fitted, for shading
        self.t_last = t_last      # the window on a plot of the whole trace

    def curve(self, time):
        """The fitted model evaluated at absolute segment times, for plotting over
        the data. Available for a REJECTED fit too, as long as it converged -- seeing
        what a bad fit looks like is how you work out what to change. None only when
        there are no parameters at all (curve_fit raised, or too few points).

        NaN outside the fitted window — the fit makes no claim there, and
        extrapolating a decay backwards through the capacitive spike would draw a
        confident line through data it never saw."""
        if self.params is None:
            return None
        t = np.asarray(time, dtype=float)
        func, _names = MODELS[self.model]
        y = func(t - self.t0, *self.params)
        if self.t_first is not None:
            y = np.where((t >= self.t_first) & (t <= self.t_last), y, np.nan)
        return y

    @property
    def tau(self):
        """The raw τ the user tunes against. For biexp this is the SLOWER component;
        ⟨τ⟩ is what the ratio view uses.

        Available whenever the fit CONVERGED, pass or fail. Requested: "even when a fit
        'fails', the result should still be viewable... since you didn't share the
        results the scientist doesn't have information to make informed decisions."
        `ok` says whether it passed the physical checks, not whether it has numbers.
        """
        if self.params is None:
            return None
        if self.model == "biexp":
            return float(max(self.params[2], self.params[4]))
        return float(self.params[2])

    @property
    def beta(self):
        return float(self.params[3]) \
            if self.params is not None and self.model == "stretched" else None

    @property
    def tau_sd(self):
        if self.params is None or self.sd is None:
            return None
        if self.model == "biexp":
            return float(self.sd[2] if self.params[2] >= self.params[4] else self.sd[4])
        return float(self.sd[2])

    @property
    def needs_review(self):
        """Converged, but a physical check objected. NOT "failed".

        Requested: "the scientist should have results and make decisions and not have the
        software make decisions about whether the user should see data or fits to
        data... I would highlight these fits as questionable or requiring extra
        review."

        So the software's job here is to raise a concern, never to withhold. The fit
        has a curve and a full set of parameters; `reason` says what to look at.
        """
        return (not self.ok) and self.params is not None

    @property
    def did_not_converge(self):
        """No parameters at all — curve_fit raised, the covariance was singular, or
        there were fewer points than parameters. A statement of fact, not a verdict:
        there is genuinely nothing to show."""
        return self.params is None

    @property
    def mixed_amplitude_signs(self):
        """True when a multi-component fit's prefactors disagree in sign.

        Requested: "generally the two prefactors need to be the same sign (except say if
        there is a bipolaron stealing abs from the polaron then there are competing
        processes)."

        So this is NOT automatically wrong. Two components of one process pull the
        same way; opposite signs mean either competing processes -- a bipolaron band
        growing at the polaron's expense -- or a fit that has wandered somewhere
        unphysical. Only someone who knows the sample can tell which, so the fit
        says it rather than deciding.
        """
        if self.params is None:
            return False
        amps = [v for name, v in zip(MODELS[self.model][1], self.params)
                if name.startswith("B")]
        return len(amps) > 1 and not (all(a >= 0 for a in amps)
                                      or all(a <= 0 for a in amps))

    @property
    def y_at_start(self):
        """The model at the START of its fitted window: A + sum of the prefactors.

        An identity of every model here, and the one number that ties the fitted
        amplitudes back to the data -- it must match the first point the fit saw.
        """
        if self.params is None:
            return None
        amplitudes = [v for name, v in zip(MODELS[self.model][1], self.params)
                      if name.startswith("B")]
        return float(self.params[0] + sum(amplitudes))

    @property
    def mean_tau(self):
        return (mean_relaxation_time(self.model, self.params)
                if self.params is not None else None)

    @property
    def mean_tau_sd(self):
        """1-sigma on <tau>, by the delta method: sigma^2 = grad(f)' C grad(f).

        <tau> is what the ladder plots, and for biexp and stretched it is a nonlinear
        combination of the fitted parameters -- so its uncertainty is NOT tau_sd. The
        gradient is numerical because the closed forms (one of which involves the
        digamma function) would be a second place for the mean-time definition to live
        and drift out of step with mean_relaxation_time.
        """
        if self.params is None or self.cov is None:
            return None
        params = np.asarray(self.params, dtype=float)
        grad = np.zeros(len(params))
        for i, value in enumerate(params):
            step = 1e-6 * max(abs(value), 1e-8)
            up, down = params.copy(), params.copy()
            up[i], down[i] = value + step, value - step
            try:
                grad[i] = ((mean_relaxation_time(self.model, up)
                            - mean_relaxation_time(self.model, down)) / (2 * step))
            except (ValueError, ZeroDivisionError, FloatingPointError):
                return None
        var = float(grad @ np.asarray(self.cov, dtype=float) @ grad)
        return float(np.sqrt(var)) if np.isfinite(var) and var >= 0 else None

    @property
    def mean_tau_ci95(self):
        """Half-width of the 95% confidence interval on <tau>.

        Student t on (n - p) degrees of freedom, not a flat 1.96: with 600 points the
        two agree to <1%, but a short segment fitted with a 5-parameter biexp can have
        few enough degrees of freedom for it to matter.
        """
        sd = self.mean_tau_sd
        if sd is None:
            return None
        dof = self.n - len(self.params)
        if dof < 1:
            return None
        return float(student_t.ppf(0.975, dof) * sd)

    def ci95(self, sd):
        """Half-width of the 95% interval for a parameter with this SD, on the same
        Student t as mean_tau_ci95, so every quantity on the ladder is bracketed the
        same way."""
        if sd is None or self.params is None:
            return None
        dof = self.n - len(self.params)
        if dof < 1:
            return None
        return float(student_t.ppf(0.975, dof) * sd)

    @property
    def tau_ci95(self):
        return self.ci95(self.tau_sd)

    def tau_component(self, which):
        """(tau, 95% half-width, share of the amplitude) of the "fast" or "slow"
        component; (None, None, None) where there is none.

        A biexp has two time constants and the Kinetics plot shows both (requested
        2026-12-08: plotting only the slower one hid the fast one that carried ~99%
        of a rise). The share is |B| over the sum of |B|, the weighting <tau> uses,
        so a 1% component reads as the minor one. A single-tau model's tau is its
        "fast" (only) component, with all of the amplitude.
        """
        if self.params is None:
            return None, None, None
        sd = self.sd
        if self.model != "biexp":
            if which != "fast":
                return None, None, None
            return (float(self.params[2]),
                    None if sd is None else self.ci95(float(sd[2])), 1.0)
        b1, t1, b2, t2 = (float(v) for v in self.params[1:5])
        comps = sorted([(t1, 2, abs(b1)), (t2, 4, abs(b2))])
        tau, idx, amp = comps[0] if which == "fast" else comps[1]
        total = abs(b1) + abs(b2)
        share = amp / total if total > 0 else None
        return tau, None if sd is None else self.ci95(float(sd[idx])), share

    @property
    def beta_ci95(self):
        if self.beta is None or self.sd is None:
            return None
        return self.ci95(float(self.sd[3]))

    def residual_split(self, time, values):
        """(noise, systematic, fraction_of_swing) for the residual over the window.

        Successive differences cancel any smooth trend, so the point-to-point scatter
        of the residual IS the measurement noise; whatever RMS is left over and above
        that is a smooth curve the model failed to follow.

            noise      = SD(diff(resid)) / sqrt(2)
            systematic = sqrt(max(SD(resid)^2 - noise^2, 0))

        This is the "is it the right model" readout. A residual dominated by noise
        means the model has taken everything there is; one dominated by systematic
        means it has not, however small the uncertainty on its parameters. MEASURED
        on the 20250710 reference run Doping 0 @ 800 nm: noise 3.2e-4 OD, systematic
        1.5e-3 OD -- 4.6x the noise, but only 1.4% of a 0.106 OD swing.

        None when there is no curve or too few points inside the window.
        """
        curve = self.curve(time)
        if curve is None:
            return None
        y = np.asarray(values, dtype=float)
        resid = y - curve
        keep = np.isfinite(resid)
        resid = resid[keep]
        if resid.size < 3:
            return None
        total = float(np.std(resid, ddof=1))
        noise = float(np.std(np.diff(resid), ddof=1) / np.sqrt(2.0))
        systematic = float(np.sqrt(max(total ** 2 - noise ** 2, 0.0)))
        swing = float(np.nanmax(y[keep]) - np.nanmin(y[keep])) if keep.any() else 0.0
        fraction = systematic / swing if swing > 0 else float("nan")
        return noise, systematic, fraction

    def describe(self, short=False):
        """Every fitted parameter, one string per line, for the plot legend.

        short=True is the short legend (2026-12-09, docs/fit-legend-plan.md): the
        time constants, each with its prefactor (its sign says rising or decaying),
        beta, mean tau and the review reason in a few words, to 3 figures. A, y(0)
        and n are left out: the Fits table and All fits carry them.

        Requested: "for biexp and strexp, I think it is important to include prefactor 1,
        tau1, prefactor 2, tau2, and mean tau." The legend showed only the SLOWER tau
        of a biexp, so the fast component -- the capacitive one, and the reason for
        choosing biexp at all -- was invisible.

        The baseline A is left out: it is an offset, not a kinetic parameter. It is
        still on self.params for anyone who wants it.

        Note the two DIFFERENT intervals, which is why each is labeled: the
        per-parameter +/- is 1 SD straight off the covariance diagonal, while <tau>
        carries the 95% CI that the ladder plots.
        """
        if self.params is None:
            return []
        names = MODELS[self.model][1]
        sds = self.sd if self.sd is not None else [float("nan")] * len(names)
        if short:
            return self._describe_short(names, sds)
        lines = [f"{self.model}   (+/- = 1 SD)"
                 + ("" if self.ok else "   [NEEDS REVIEW — see below]")]
        for name, value, sd in zip(names, self.params, sds):
            unit = " s" if name.startswith("tau") else ""
            lines.append(f"{name} = {value:.4g} +/- {sd:.2g}{unit}")
        # y(0) = A + sum(B) is an identity of the model, and it is the check the user
        # asked for: it must equal the first fitted data point. Showing it also makes
        # the sign of B readable -- B < 0 is a RISING component, climbing to the
        # plateau A from below, which is what a growing polaron band does. Without A
        # on screen a negative prefactor looks like an error rather than a direction.
        lines.append(f"y(0) = {self.y_at_start:.4g}   (A + sum of prefactors)")
        if self.mixed_amplitude_signs:
            lines.append("! prefactors differ in SIGN — competing processes"
                         " (e.g. bipolaron vs polaron), or a poor fit")
        ci = self.mean_tau_ci95
        lines.append(f"mean tau = {self.mean_tau:.4g}"
                     + (f" +/- {ci:.2g}" if ci is not None else "")
                     + " s (95% CI)")
        lines.append(f"{self.n} pts")
        if not self.ok:
            # The concern, alongside the numbers rather than instead of them. The
            # software raises it; the scientist decides what it means.
            lines.append(f"NEEDS REVIEW: {self.reason}")
        return lines

    def _describe_short(self, names, sds):
        lines = [f"{self.model}   (+/- = 1 SD)"]
        if not self.ok:
            lines.append(f"NEEDS REVIEW: {self.short_reason or self.reason}")
        value = dict(zip(names, self.params))
        for name, v, sd in zip(names, self.params, sds):
            if name.startswith("tau"):
                prefactor = "B" + name[3:]
                lines.append(f"{name} = {v:.3g} +/- {sd:.2g} s   "
                             f"({prefactor} {value[prefactor]:.3g})")
            elif name == "beta":
                lines.append(f"beta = {v:.3g} +/- {sd:.2g}")
        if self.mixed_amplitude_signs:
            lines.append("! prefactors differ in SIGN")
        if self.model != "exp":
            ci = self.mean_tau_ci95
            lines.append(f"mean tau = {self.mean_tau:.3g}"
                         + (f" +/- {ci:.2g}" if ci is not None else "")
                         + " s (95% CI)")
        return lines

    def __repr__(self):
        if not self.ok:
            return f"<FitResult {self.model} FAILED: {self.reason}>"
        return f"<FitResult {self.model} tau={self.tau:.4g} <tau>={self.mean_tau:.4g}>"


def _clip_to_bounds(p0, lower, upper):
    """curve_fit raises if the starting point sits outside the bounds. Nudged just
    inside rather than onto the edge: a parameter pinned exactly at its bound has no
    room to move and the fit stalls there."""
    p0 = np.asarray(p0, dtype=float)
    lo, hi = np.asarray(lower, float), np.asarray(upper, float)
    inset = np.where(np.isfinite(lo) & np.isfinite(hi), (hi - lo) * 1e-6, 0.0)
    return np.clip(p0, lo + inset, hi - inset)


def _initial_guess(model, t, y):
    """Starting parameters. curve_fit's default of all-ones does not converge on data
    whose timescale is seconds and whose amplitude is microamps."""
    span = float(t[-1] - t[0]) or 1.0
    a0, b0 = float(y[-1]), float(y[0] - y[-1])
    if model == "exp":
        return [a0, b0, span / 3]
    if model == "biexp":
        return [a0, b0 / 2, span / 20, b0 / 2, span / 3]
    return [a0, b0, span / 3, 0.8]


def _shift_guess(model, p0, shift):
    """Starting parameters guessed on the window (time from its first point),
    carried back to an origin `shift` s earlier: each amplitude as it would be at
    t = 0. The exponent is capped so a fast guess with a late start cannot overflow."""
    p0 = list(p0)
    if shift <= 0:
        return p0

    def back(b, tau, beta=1.0):
        return b * float(np.exp(min((shift / tau) ** beta, 30.0)))
    if model == "exp":
        p0[1] = back(p0[1], p0[2])
    elif model == "biexp":
        p0[1], p0[3] = back(p0[1], p0[2]), back(p0[3], p0[4])
    else:
        p0[1] = back(p0[1], p0[2], p0[3])
    return p0


def fit_transient(time, values, model="exp", t_start=None, t_stop=None):
    """Fit one transient over a window. Never raises — a bad fit comes back `ok=False`.

    Fitting is on a button rather than automatic, so a failure here is a normal outcome
    the user reacts to by changing the model or the window.
    """
    if model not in MODELS:
        raise ValueError(f"model must be one of {sorted(MODELS)}; got {model!r}")
    func, _names = MODELS[model]

    t = np.asarray(time, dtype=float)
    y = np.asarray(values, dtype=float)
    keep = np.isfinite(t) & np.isfinite(y)
    if t_start is not None:
        keep &= t >= t_start
    if t_stop is not None:
        keep &= t <= t_stop
    t, y = t[keep], y[keep]

    n_params = len(MODELS[model][1])
    if len(t) <= n_params:
        return FitResult(model, reason=f"only {len(t)} points in the window "
                                       f"for a {n_params}-parameter fit", n=len(t))

    # Time zero is the segment's zero -- the trigger -- whatever window is fitted.
    # The window only chooses WHICH points are fitted. Anchoring the model at the
    # window start instead made biexp and stretched results depend on the start
    # chosen: raising it 1 s (as one does to skip the capacitive spike) moved <tau>
    # by +30% with a CI under 1% (2026-11-14). A single exponential was immune, as
    # a shift only rescales its amplitude. Amplitudes are therefore values AT t = 0.
    t0 = 0.0
    try:
        # The least-squares SEARCH legitimately probes nonsense parameters on its way
        # to the answer: tau -> 0 (divide by zero), tau < 0 under a fractional beta
        # ((-x)**beta -> nan), a tiny tau1 (exp overflow). numpy warns on each, and
        # those warnings were reaching the user's shell on every fit -- three of them
        # on the first launch under SpecEchem32 -- which reads like a malfunction when it is the
        # optimizer doing its job. What matters is the OUTCOME, and that is validated
        # below: a fit that ends up in one of those regions is rejected by the tau
        # and uncertainty checks, not by whether a trial step warned.
        #
        # Scoped to this call rather than set module-wide, so a genuine numerical
        # fault anywhere else still surfaces.
        lower, upper = MODEL_BOUNDS[model]
        p0 = _clip_to_bounds(_shift_guess(model, _initial_guess(model, t - t[0], y),
                                          float(t[0] - t0)), lower, upper)
        with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
            popt, pcov = curve_fit(func, t - t0, y, p0=p0,
                                   bounds=(lower, upper), maxfev=10000)
    except Exception as exc:  # noqa: BLE001 — a failed fit is a normal outcome
        return FitResult(model, reason=str(exc), n=len(t))

    # Before anything reads params[2] or params[4] as "the fast one" / "the slow
    # one" -- including sd, which is taken from the diagonal below.
    popt, pcov = order_biexp(model, popt, pcov)

    sd = np.sqrt(np.abs(np.diag(pcov)))
    if not np.all(np.isfinite(sd)):
        return FitResult(model, reason="uncertainty is undefined (singular covariance)",
                         n=len(t))

    result = FitResult(model, params=popt, sd=sd, ok=True, n=len(t),
                       t0=t0, t_first=float(t[0]), t_last=float(t[-1]), cov=pcov)
    tau, tau_sd = result.tau, result.tau_sd
    if tau is None or tau <= 0:
        return _rejected(result, f"nonphysical tau ({tau})", "nonphysical tau")
    span = float(t[-1] - t[0])
    if span > 0 and tau > FIT_MAX_TAU_SPANS * span:
        return _rejected(
            result,
            f"tau ({tau:.3g} s) exceeds {FIT_MAX_TAU_SPANS:g}x the {span:.3g} s "
            f"window - not measurable from it", "tau too long for the window")
    dt = float(np.median(np.diff(t))) if len(t) > 1 else 0.0
    if dt > 0 and tau < FIT_MIN_TAU_SAMPLES * dt:
        return _rejected(
            result,
            f"tau ({tau:.3g} s) is below the {dt:.3g} s sampling interval - "
            f"not measurable from it", "tau below the sampling interval")
    # The window check above is on the raw tau. For a stretched exponential the
    # quantity that gets PLOTTED is <tau> = (tau/beta)*gamma(1/beta), which runs far
    # above tau as beta falls -- measured 2026-10-01 on two-component synthetic data:
    # tau = 15.9 s passed every check while <tau> came out 3152 s from a 61 s window,
    # beta = 0.19. A mean relaxation time 50x the measurement is not a measurement.
    mean_tau = mean_relaxation_time(model, result.params)
    if (span > 0 and np.isfinite(mean_tau)
            and mean_tau > FIT_MAX_TAU_SPANS * span):
        return _rejected(
            result,
            f"mean relaxation time ({mean_tau:.3g} s) exceeds "
            f"{FIT_MAX_TAU_SPANS:g}x the {span:.3g} s window - not measurable from it",
            "mean tau too long for the window")
    if model == "biexp":
        fast, slow = float(result.params[2]), float(result.params[4])
        if fast > 0 and slow / fast < BIEXP_SAME_TAU_RATIO:
            return _rejected(
                result, f"the two taus are the same ({fast:.4g} and {slow:.4g} s): "
                        f"the data looks single-exponential - try exp",
                "the two taus are the same - try exp")
        # The checks above and below read result.tau, the SLOW one. A fast tau under
        # the sampling interval makes B1*exp(-t/tau1) one sample wide: the fit spends
        # a component on the first point (a capacitive spike, an offset) and the
        # amplitude-weighted mean drops with it -- 3 s data read 0.31 s, unflagged.
        fast_sd = float(result.sd[2])
        if dt > 0 and fast < FIT_MIN_TAU_SAMPLES * dt:
            return _rejected(
                result, f"the fast tau ({fast:.3g} s) is below the {dt:.3g} s "
                        f"sampling interval: its amplitude rests on about one sample "
                        f"- raise the start or try exp",
                "fast tau below the sampling interval")
        if fast_sd > FIT_SD_REJECT_FRACTION * fast:
            return _rejected(
                result, f"fast tau uncertainty too large (tau1 = {fast:.4g} +/- "
                        f"{fast_sd:.4g})", "fast tau too uncertain")
    if tau_sd > FIT_SD_REJECT_FRACTION * abs(tau):
        if model == "biexp":
            b1, b2 = abs(float(result.params[1])), abs(float(result.params[3]))
            share = min(b1, b2) / (b1 + b2) if b1 + b2 > 0 else 0.0
            if share < BIEXP_TINY_FRACTION:
                return _rejected(
                    result, f"one component carries {100 * share:.1f}% of the change "
                            f"(tau = {tau:.4g} +/- {tau_sd:.4g}): the data looks "
                            f"single-exponential - try exp",
                    f"minor component ({100 * share:.1f}%) - try exp")
        return _rejected(
            result, f"uncertainty too large (tau = {tau:.4g} +/- {tau_sd:.4g})",
            "tau too uncertain")
    return result


class BandFit:
    """Every wavelength in a band, fitted the same way. -> `.results`

    The scientific point is tau(lambda): a relaxation time that VARIES across an
    absorption band is evidence the band is not one species relaxing, which a single
    probe wavelength cannot show you.

    Failures do not stop the band. One wavelength that will not converge comes back
    as a rejected FitResult beside the others, because "never withhold a result"
    applies to the neighbours too -- and because a band is most interesting at its
    edges, which is exactly where fits get hard.
    """

    def __init__(self, wavelengths, results, model, wl_start, wl_stop,
                 t_first=None, t_last=None, low_snr=()):
        self.wavelengths = np.asarray(wavelengths, dtype=float)
        self.results = list(results)
        # PARALLEL, and checked: wavelengths come from the row index while results
        # come from the fitting loop, so a change to either could silently shift one
        # against the other and every tau would then be labelled with the wrong
        # wavelength -- a wrong answer, not a crash. Caught by mutation testing
        # 2026-09-30, where dropping the loop's first iteration left the arrays
        # misaligned and the tests still passed.
        if len(self.results) != self.wavelengths.size:
            raise ValueError(
                f"BandFit: {self.wavelengths.size} wavelengths but "
                f"{len(self.results)} results — they must be parallel.")
        self.model = model
        self.wl_start = wl_start
        self.wl_stop = wl_stop
        self.t_first = t_first
        self.t_last = t_last
        # Wavelengths whose change never rose above the noise. Fitted anyway and
        # flagged, not skipped: the user chose this band deliberately, and silently
        # dropping pixels would misrepresent where the band ends.
        self.low_snr = np.asarray(low_snr, dtype=float)

    def __len__(self):
        return len(self.results)

    @property
    def ok(self):
        """The subset that converged AND passed the checks."""
        return [(w, r) for w, r in zip(self.wavelengths, self.results) if r.ok]

    @property
    def converged(self):
        """Converged, pass OR fail -- what you plot. A fit rejected for a wide error
        bar still has a tau worth seeing next to its neighbours."""
        return [(w, r) for w, r in zip(self.wavelengths, self.results)
                if r.params is not None]

    def taus(self, only_ok=False):
        """(wavelengths, tau) for plotting tau against wavelength. NaN where a fit
        produced nothing, so the arrays stay aligned with `self.wavelengths`."""
        keep = {id(r) for _w, r in (self.ok if only_ok else self.converged)}
        tau = np.array([(r.tau if id(r) in keep and r.tau is not None else np.nan)
                        for r in self.results], dtype=float)
        return self.wavelengths, tau

    def summary(self):
        """Counts, for a one-line status. Says how many were rejected AND why not
        every rejection is the same thing."""
        n = len(self.results)
        converged = sum(1 for r in self.results if r.params is not None)
        return {"n": n, "converged": converged, "ok": sum(1 for r in self.results if r.ok),
                "no_convergence": n - converged, "low_snr": len(self.low_snr)}

    def table(self):
        """One row per wavelength, every parameter and its uncertainty.

        A DataFrame rather than an array: the original returns bare taus, which
        cannot say which parameter is which, carries no uncertainty, and cannot
        record that a wavelength failed.
        """
        import pandas as pd
        _func, names = MODELS[self.model]
        rows = []
        for wl, r in zip(self.wavelengths, self.results):
            row = {"wavelength_nm": wl, "ok": r.ok, "reason": r.reason,
                   "n_points": r.n}
            for i, name in enumerate(names):
                row[name] = r.params[i] if r.params is not None else np.nan
                row[f"{name}_sd"] = (r.sd[i] if r.sd is not None
                                     and i < len(r.sd) else np.nan)
            # A `tau` column for EVERY model, so the table matches what taus()
            # plots and bands fitted with different models stay comparable. For exp
            # and stretched this repeats the parameter of the same name; for biexp
            # it is the SLOWER component, which is FitResult.tau's definition and is
            # not otherwise in the table under any single name.
            row["tau"] = r.tau if r.params is not None else np.nan
            row["tau_mean"] = (mean_relaxation_time(self.model, r.params)
                               if r.params is not None else np.nan)
            row["low_snr"] = bool(np.any(np.isclose(self.low_snr, wl)))
            # Already on every FitResult and already printed in the single-fit
            # legend, but it never reached the band: neither the table, the CSV nor
            # the plots could see where a biexp had found two COMPETING processes.
            # On a doping ladder that is where the bipolaron starts taking
            # absorbance from the polaron, which is the thing being looked for.
            row["mixed_signs"] = bool(r.mixed_amplitude_signs)
            rows.append(row)
        return pd.DataFrame(rows)


def fit_band(absorbance, wavelengths, time, wl_start, wl_stop, model="exp",
             t_start=None, t_stop=None):
    """Fit the transient at every wavelength between wl_start and wl_stop. -> BandFit

    `absorbance` is (n_wavelengths, n_times) -- the orientation compute_absorbance
    produces and the Results tab holds.

    Deliberately different from the equivalent in the downstream repo in three ways,
    each of which cost something there:

    1. **A failure does not stop the band.** Its version calls curve_fit bare, so one
       non-converging wavelength raises and the whole band is lost. Ours records a
       rejected FitResult and carries on.
    2. **Every wavelength is fitted.** Its version starts at `index.values[1:]`,
       silently dropping the first, with no comment saying why.
    3. **The segment's OWN time axis is used.** Its version takes the axis from a
       different, smoothed product (`time_spectra_norm_sm`), which is only correct
       while those two happen to share a grid.

    And it reuses fit_transient, so every wavelength gets the same bounds, the same
    rejection rules and the same uncertainties as a single-wavelength fit. A band
    whose fits were computed differently from the single fit above it would be worse
    than no band at all.
    """
    absorbance = np.asarray(absorbance, dtype=float)
    wl = np.asarray(wavelengths, dtype=float)
    t = np.asarray(time, dtype=float)
    if absorbance.ndim != 2 or absorbance.shape[0] != wl.size:
        raise ValueError(
            f"absorbance must be (n_wavelengths, n_times) matching {wl.size} "
            f"wavelengths; got {absorbance.shape}")
    lo, hi = (wl_start, wl_stop) if wl_start <= wl_stop else (wl_stop, wl_start)
    rows = np.where((wl >= lo) & (wl <= hi))[0]
    if rows.size == 0:
        raise ValueError(
            f"no wavelengths between {lo:g} and {hi:g} nm "
            f"(this segment covers {wl.min():.1f}-{wl.max():.1f} nm)")

    band = absorbance[rows, :]

    # Which pixels in the band are measuring anything, by the SAME test that stops
    # the noisy blue edge winning automatic band selection. FLAGGED, never skipped:
    # the user chose this band deliberately, and silently dropping pixels would
    # misrepresent where it ends. One call for the whole band -- the estimator needs
    # the time axis, so it is a 2-D test, not a per-row one.
    low_snr = []
    with np.errstate(invalid="ignore"):
        delta = np.nanmax(band, axis=1) - np.nanmin(band, axis=1)
    delta = np.where(np.isfinite(delta), delta, 0.0)
    mask = _significant(band, delta)
    if mask is not None:
        low_snr = list(wl[rows][~mask])

    results = []
    first = last = None
    for row in rows:
        result = fit_transient(t, absorbance[row, :], model, t_start, t_stop)
        results.append(result)
        if first is None and result.t_first is not None:
            first, last = result.t_first, result.t_last

    return BandFit(wl[rows], results, model, lo, hi, first, last, low_snr)


def _rejected(result, reason, short=""):
    """A fit that CONVERGED but failed a physical check, keeping its parameters.

    Requested: "I think it is still useful to know what the failed fit looks like... so
    perhaps we can understand why and setup a method to get a better fit." A rejected
    exponential running flat through a real decay says change the model; one hugging
    the capacitive spike says move the window. Discarding the parameters threw away
    the only evidence of which.

    ok stays False -- the number is still not a measurement. Only the curve survives.
    """
    return FitResult(result.model, params=result.params, sd=result.sd, ok=False,
                     reason=reason, n=result.n, t0=result.t0,
                     t_first=result.t_first, t_last=result.t_last, cov=result.cov,
                     short_reason=short)


def tau_ratio(numerator, denominator):
    """⟨τ⟩ ratio between two fits, or None if either has no numbers.

    A fit that converged but NEEDS REVIEW still gives a ratio: the caller plots it
    ringed, as the ladder does its points -- leaving a gap was the software deciding
    the scientist should not see it (changed 2026-11-14). None only when a fit did not
    converge, so there is genuinely nothing to divide.
    """
    if numerator is None or denominator is None:
        return None
    if numerator.params is None or denominator.params is None:
        return None
    top, bottom = numerator.mean_tau, denominator.mean_tau
    if not bottom:
        return None
    return float(top / bottom)


# --- density of states from a CV ---------------------------------------------
# Design: docs/analysis-design.md. For a sweep slow enough to be quasi-equilibrium the
# current IS the differential charge, i = v·dQ/dV, so
#
#     g(E) = i / (v · e · V_film)        states eV⁻¹ cm⁻³,   E = −eV
#
# Units: (C/s)·(s/V)/(C·cm³) = eV⁻¹cm⁻³.
#
# The arithmetic is trivial. What is NOT settled here, deliberately: the capacitive
# baseline is NOT subtracted (double-layer charging is not density of states, but
# whatever is removed changes the answer and must be visible), and whether the scan
# rate was slow enough is an empirical question — run several rates and check i/v
# collapses — that no amount of code can answer.

ELEMENTARY_CHARGE = 1.602176634e-19      # C


def scan_rate_from_sweep(potential, duration_s):
    """Scan rate in V/s, from the potential trace and how long the sweep took.

    CV.txt records potential and current only -- no time column (docs/data-format.md),
    so the rate cannot come from it alone. But the CV's spectra file carries corrected
    times, and total path swept / elapsed time IS the rate:

        v = sum(|dV|) / duration

    MEASURED on the reference run: 7.19 V over 73.0 s = 98.4 mV/s, against a nominal
    100 mV/s. Preferring this over the settings value follows the same rule as
    segment potentials -- take it from the data, because the form may describe a
    different experiment.

    Returns None when it cannot be computed. The estimate assumes the spectra cover
    the whole sweep, which is how a CV segment is acquired; a truncated spectra file
    would make it read high.
    """
    v = np.asarray(potential, dtype=float)
    v = v[np.isfinite(v)]
    if v.size < 2 or not duration_s or duration_s <= 0:
        return None
    swept = float(np.abs(np.diff(v)).sum())
    if swept <= 0:
        return None
    return swept / float(duration_s)


def cv_sweeps(potential):
    """Index slices for each monotonic sweep of a CV, split at every reversal.

    A CV runs several cycles and the film is not the same on the first as on the last,
    so the caller picks which to use rather than being handed an average.
    """
    v = np.asarray(potential, dtype=float)
    if v.size < 3:
        return []
    direction = np.sign(np.diff(v))
    direction[direction == 0] = 0
    # ignore zero-steps when deciding where the sweep turns around
    nonzero = direction[direction != 0]
    if nonzero.size == 0:
        return []
    sweeps, start, current = [], 0, nonzero[0]
    for i, step in enumerate(direction):
        if step != 0 and step != current:
            sweeps.append(slice(start, i + 1))
            start, current = i, step
    sweeps.append(slice(start, len(v)))
    return [s for s in sweeps if (s.stop - s.start) >= 3]


def _last_complete_cycle(v, sweeps):
    """The last FULL sweep of each direction, in order.

    A CV usually starts and ends partway along a sweep -- at 0 V rather than at a
    vertex -- so the first and last entries from cv_sweeps are partial. Taking the
    last two gave one full sweep and one truncated tail, which is why the reverse
    curve covered a shorter potential range than the forward one on the same plot.

    A direction with NO full sweep falls back to its longest partial one, marked
    partial: a one-cycle CV that starts at 0 V returns only from the vertex to 0 V
    (62% of the span on one run), and that return was dropped without a word.

    Returns [(slice, partial)].
    """
    spans = [abs(v[s][-1] - v[s][0]) for s in sweeps]
    if not spans:
        return []
    full = max(spans)
    out = []
    for rising in (True, False):
        mine = [(s, span) for s, span in zip(sweeps, spans)
                if (v[s][-1] > v[s][0]) == rising]
        if not mine:
            continue
        complete = [s for s, span in mine if span >= 0.9 * full]
        if complete:
            out.append((complete[-1], False))
        else:
            # longest partial; the later one on a tie
            best = max(range(len(mine)), key=lambda k: (mine[k][1], k))
            out.append((mine[best][0], True))
    return out


def density_of_states(potential, current, scan_rate_v_per_s, volume_cm3=None,
                      last_cycle_only=True, v_min=None, v_max=None):
    """DOS against energy, one entry per sweep direction.

    Returns a list of dicts: {"direction": "forward"|"reverse", "energy_ev",
    "dos", "units"}. With `volume_cm3` the units are states eV⁻¹cm⁻³; without it the
    value is dQ/dV in C/V and `units` says so, rather than a volume being invented.

    `v_min`/`v_max` restrict BOTH directions to the same potential window, applied
    after the sweeps are split so each still spans it. Outside the doping range the
    current is double-layer charging, not the distribution being measured: on one CV
    running -0.5 to +0.7 V, 42% of every curve sat below 0 V and contributed pure
    capacitance to the fit. Trimming to the same window also makes the two directions
    directly comparable, so the hysteresis between them means something.

    `last_cycle_only` keeps the final forward/reverse pair — the film has been cycled
    by then, so it is the closest to a settled response. Directions are kept SEPARATE:
    hysteresis is real and averaging it away hides an effect.
    """
    v = np.asarray(potential, dtype=float)
    i = np.asarray(current, dtype=float)
    if v.size != i.size:
        raise ValueError(f"potential and current differ in length: {v.size} vs {i.size}")
    if not scan_rate_v_per_s or scan_rate_v_per_s <= 0:
        raise ValueError(f"scan rate must be positive, got {scan_rate_v_per_s!r}")

    sweeps = cv_sweeps(v)
    if not sweeps:
        return []
    if last_cycle_only:
        chosen = _last_complete_cycle(v, sweeps)
        if not chosen:
            return []
    else:
        chosen = [(s, False) for s in sweeps]

    denom = ELEMENTARY_CHARGE * volume_cm3 if volume_cm3 else 1.0
    units = ("states eV^-1 cm^-3" if volume_cm3 else "dQ/dV (C/V) — no film volume")

    out = []
    for sweep, partial in chosen:
        vv, ii = v[sweep], i[sweep]
        rising = vv[-1] > vv[0]
        # SIGNED sweep rate. dQ/dV = i / (dV/dt), and on the reverse sweep BOTH are
        # negative, so the quotient is positive -- a DOS is positive in either
        # direction. Dividing by the magnitude flipped the reverse sweep below zero.
        if v_min is not None or v_max is not None:
            keep = np.ones(vv.size, dtype=bool)
            if v_min is not None:
                keep &= vv >= v_min
            if v_max is not None:
                keep &= vv <= v_max
            if keep.sum() < 3:
                continue
            vv, ii = vv[keep], ii[keep]
            rising = vv[-1] > vv[0]
        rate = scan_rate_v_per_s if rising else -scan_rate_v_per_s
        out.append({
            # Rising potential REMOVES electrons from the film (oxidizing, p-doping);
            # falling potential puts them back (reducing, de-doping). Worth saying on
            # the plot: "forward" alone does not tell you which way charge is going.
            "direction": "oxidizing (forward)" if rising else "reducing (reverse)",
            # E = -eV: a more positive potential removes electrons, i.e. probes
            # deeper into the occupied states.
            "energy_ev": -vv,
            "dos": ii / (rate * denom),
            "units": units,
            # Not a full vertex-to-vertex sweep: the potentials it covers, in sweep
            # order, so the plot can say so.
            "partial": partial,
            "v_span": (float(vv[0]), float(vv[-1])),
        })
    return out


def fit_gaussian_dos(energy, dos, temperature_k=298.15):
    """Fit a Gaussian to a DOS curve: the width is what the literature compares.

        g(E) = C + A·exp( −(E − E₀)² / (2σ²) )

    Reported as σ in **meV**, because that is the convention — HOMO distributions come
    out around 55–95 meV and LUMO around 55–65 meV, and a narrow, intense DOS goes with
    edge-on orientation and few film defects while a broadened one goes with face-on and
    defects. See docs/manual.md for the references.

    The constant C is fitted, not assumed zero: an unsubtracted capacitive baseline sits
    under the whole curve and would otherwise be absorbed into A and σ, widening the
    apparent distribution. It is NOT a substitute for a proper baseline subtraction —
    a flat offset is the crudest possible model of double-layer charging.

    Returns a dict with center_ev, sigma_mev, amplitude, offset, their 1-SD errors and
    `ok`/`reason`, or ok=False when there is nothing fittable. Never raises.
    `sigma_intrinsic_mev` (+ `_sd_`) is the width with the thermal smearing at
    `temperature_k` fitted out; `sigma_mev` is the apparent width, as measured.
    """
    e = np.asarray(energy, dtype=float)
    g = np.asarray(dos, dtype=float)
    # g > 0, not merely finite. A NEGATIVE density of states is unphysical, and it
    # happens for a real reason: just past a sweep vertex the current has not reversed
    # yet, so dividing by the now-negative sweep rate flips the sign. MEASURED on one
    # CV, the reverse sweep runs negative above +0.57 V -- 13% of the window -- and
    # including those points dragged the Gaussian onto its bound and hid a peak that
    # is plainly there at +0.28 V.
    keep = np.isfinite(e) & np.isfinite(g) & (g > 0)
    e, g = e[keep], g[keep]
    if e.size < 5:
        return {"ok": False, "reason": f"only {e.size} physical points (g > 0)"}

    order = np.argsort(e)          # curve_fit does not care, but a sorted x is easier
    e, g = e[order], g[order]      # to reason about and to plot back
    span = float(e[-1] - e[0])
    if span <= 0:
        return {"ok": False, "reason": "no energy range"}

    peak = float(np.nanmax(g))
    floor = float(np.nanmin(g))
    p0 = [peak - floor, float(e[int(np.nanargmax(g))]), span / 6.0, floor]

    def model(x, amplitude, center, sigma, offset):
        return offset + amplitude * np.exp(-((x - center) ** 2) / (2.0 * sigma ** 2))

    try:
        with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
            popt, pcov = curve_fit(
                model, e, g, p0=p0, maxfev=10000,
                # sigma > 0, and the center must stay inside the measured window --
                # an unbounded fit will happily put the peak off the edge of the data
                # and report a width that describes nothing.
                bounds=([-np.inf, e[0], 1e-6, -np.inf],
                        [np.inf, e[-1], span, np.inf]),
                # x_scale="jac" is REQUIRED here, not a nicety. Bounds switch
                # curve_fit from LM to TRF, whose default scaling assumes parameters
                # of comparable magnitude -- and these span twenty orders (amplitude
                # ~1e20 against sigma ~0.075). Without it the fit converges to a
                # plausible-looking wrong width: 108 meV for a 75 meV Gaussian, and
                # ~103-116 meV whatever the truth, i.e. it reports roughly the same
                # answer regardless of the data.
                x_scale="jac")
    except Exception as exc:  # noqa: BLE001 — a failed fit is a normal outcome
        return {"ok": False, "reason": str(exc)}

    sd = np.sqrt(np.abs(np.diag(pcov)))
    if not np.all(np.isfinite(sd)):
        return {"ok": False, "reason": "uncertainty is undefined (singular covariance)"}
    amplitude, center, sigma, offset = (float(v) for v in popt)

    # A fit sitting ON its bound is not a measurement. sigma is bounded by the width
    # of the measured window, so sigma -> span means "no resolved peak in here", not
    # "a very broad peak". MEASURED on a 1.198 V window: the reverse sweep returned
    # sigma = 1198 meV, i.e. exactly the bound.
    at_bound = sigma >= 0.98 * span
    # Even off the bound, a width far outside what a DOS looks like usually means the
    # capacitive baseline is still in the data (it is -- nothing subtracts it yet) or
    # the sweep does not span the distribution.
    implausible = sigma * 1000.0 > 250.0
    concern = ""
    if at_bound:
        concern = (f"sigma hit the window width ({span * 1000:.0f} meV) — no resolved "
                   f"peak in this range")
    elif implausible:
        concern = (f"sigma {sigma * 1000:.0f} meV is far above the 55–95 meV a HOMO "
                   f"distribution usually shows — likely the unsubtracted capacitive "
                   f"baseline, or a sweep that does not span the distribution")

    thermal = _fit_thermal_gaussian(e, g, popt, bounds=(
        [-np.inf, e[0], 1e-6, -np.inf], [np.inf, e[-1], span, np.inf]),
        temperature_k=temperature_k)
    return {
        "ok": True,
        "reason": "",
        "needs_review": bool(concern),
        "concern": concern,
        "amplitude": amplitude, "amplitude_sd": float(sd[0]),
        "center_ev": center, "center_sd": float(sd[1]),
        "sigma_mev": sigma * 1000.0, "sigma_sd_mev": float(sd[2]) * 1000.0,
        "offset": offset, "offset_sd": float(sd[3]),
        "curve": model(e, *popt),
        "energy": e,
        # The same Gaussian with the thermal smearing taken out (see
        # _fit_thermal_gaussian): None when that fit did not converge.
        "temperature_k": float(temperature_k),
        "sigma_intrinsic_mev": thermal[0] if thermal else None,
        "sigma_intrinsic_sd_mev": thermal[1] if thermal else None,
    }


K_B_EV = 8.617333262e-5          # Boltzmann constant, eV/K


def fermi_derivative(x, kt):
    """-df/dE of the Fermi function, a unit-area sech^2 of width ~3.5 kT."""
    return 1.0 / (4.0 * kt * np.cosh(np.clip(x / (2.0 * kt), -350, 350)) ** 2)


def _fit_thermal_gaussian(e, g, p0, bounds, temperature_k):
    """(sigma, sd) in meV of the Gaussian that, smeared by the Fermi derivative at
    `temperature_k`, best fits g -- or None.

    g = i/(nu*e*V) is the zero-temperature reading: what a sweep measures is the DOS
    convolved with -df/dE, so the fitted sigma is the intrinsic width broadened by
    temperature (variances add; the smearing's is (pi kT)^2/3, ~47 meV at 298 K).
    Subtracting variances is biased 3-10% here, because a sech^2 is not a Gaussian,
    so the convolution itself is fitted. Both widths are reported; which one a paper
    quotes is the scientist's call.
    """
    kt = K_B_EV * float(temperature_k)
    du = kt / 10.0
    u = np.arange(-12.0 * kt, 12.0 * kt + du / 2, du)
    w = fermi_derivative(u, kt) * du
    w /= w.sum()

    def model(x, amplitude, center, sigma, offset):
        d = x[:, None] - u[None, :] - center
        return offset + amplitude * (np.exp(-d ** 2 / (2.0 * sigma ** 2)) @ w)

    try:
        with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
            popt, pcov = curve_fit(model, e, g, p0=p0, bounds=bounds, maxfev=10000,
                                   x_scale="jac")
    except Exception:  # noqa: BLE001 -- the apparent width still stands
        return None
    sd = float(np.sqrt(abs(pcov[2, 2])))
    if not np.isfinite(sd):
        return None
    return float(popt[2]) * 1000.0, sd * 1000.0


def fit_exponential_tail(energy, dos):
    """Characteristic energy of an exponential DOS tail, in meV.

        g(E) = g0 · exp( (E − E_ref) / E0 )      i.e. a straight line in log g vs E

    This is what a RISING EDGE supports. A Gaussian needs a peak; fitted to a
    monotonic edge it reports whatever width least-squares settled on and rails
    against the window. On one CV the sweep stops at +0.7 V, well before the
    distribution turns over, so the Gaussian never resolves and E0 is the honest
    descriptor instead — and exponential tails are a recognized feature of
    amorphous organic semiconductors in their own right, not just a fallback.

    Fitted as a straight line to log(g), which is what the log axis already shows, so
    a good fit looks straight on the plot. Non-positive points are dropped — the log
    is undefined there and they are sweep-turnaround artifacts.

    Returns a dict with e0_mev, its 1-SD, the fitted curve, and `ok`/`reason`.
    """
    e = np.asarray(energy, dtype=float)
    g = np.asarray(dos, dtype=float)
    keep = np.isfinite(e) & np.isfinite(g) & (g > 0)
    e, g = e[keep], g[keep]
    if e.size < 5:
        return {"ok": False, "reason": f"only {e.size} positive points"}

    order = np.argsort(e)
    e, g = e[order], g[order]
    try:
        # A straight line in log space. polyfit gives the covariance, so the slope
        # carries an uncertainty rather than being quoted bare.
        coeffs, cov = np.polyfit(e, np.log(g), 1, cov=True)
    except Exception as exc:  # noqa: BLE001 — a failed fit is a normal outcome
        return {"ok": False, "reason": str(exc)}
    slope, intercept = float(coeffs[0]), float(coeffs[1])
    if slope == 0 or not np.isfinite(slope):
        return {"ok": False, "reason": "no slope in log(g)"}

    e0_ev = 1.0 / slope
    slope_sd = float(np.sqrt(abs(cov[0, 0])))
    # dE0/dslope = -1/slope^2, so the fractional error carries straight across.
    e0_sd_ev = abs(e0_ev) * (slope_sd / abs(slope)) if slope else float("nan")
    fitted = np.exp(intercept + slope * e)
    # How straight it actually is, in log space -- an R^2 well below 1 means the tail
    # is not exponential and E0 describes little.
    residual = np.log(g) - np.log(fitted)
    total = np.log(g) - np.mean(np.log(g))
    r_squared = 1.0 - float(np.sum(residual ** 2) / np.sum(total ** 2)) \
        if np.sum(total ** 2) > 0 else float("nan")
    return {
        "ok": True, "reason": "",
        "e0_mev": e0_ev * 1000.0, "e0_sd_mev": e0_sd_ev * 1000.0,
        "r_squared": r_squared, "energy": e, "curve": fitted,
    }


def _interior_peak(g):
    """Index of the highest point that is the maximum of its own neighbourhood
    (±5% of the points) and lies at least that far from either end; None if no
    point qualifies -- e.g. a curve still rising at the window's edge."""
    n = len(g)
    w = max(2, n // 20)
    best = None
    for i in range(w, n - w):
        if g[i] >= g[i - w:i + w + 1].max() and (best is None or g[i] > g[best]):
            best = i
    return best


def dos_equilibrium_check(curves):
    """Do the two sweep directions agree enough for g(E) to mean anything?

    The DOS formula g = i / (v·e·V) assumes quasi-equilibrium: the film keeps up with
    the sweep, so the current at each potential reports the states there. If it holds,
    the two directions measure the SAME distribution and should nearly superimpose.

    They are therefore each other's control, and this is the only check available from
    one CV. MEASURED on one film at 100 mV/s: the anodic current is still rising at
    +0.70 V while the cathodic peaks at +0.25 V, a separation above 450 mV where a
    film at equilibrium gives ~0 mV (the ~59 mV of a reversible couple is for a
    DISSOLVED, diffusing species). The two "DOS" curves came out near
    mirror images — which is not a density of states with hysteresis, it is a film
    that cannot follow the sweep.

    Returns (ok, message). A pass is not proof of equilibrium — only a scan-rate
    series showing i/v collapsing onto one curve is that — but a failure is decisive.

    Each direction's peak is its highest INTERIOR maximum, never a point at the
    window's edge: a sweep still climbing at the vertex (side current) has its
    largest g there, and comparing that against the other direction's real peak
    reported "784 mV apart" on a 2 mV/s CV whose waves were ~250 mV apart
    (2026-12-15). A direction with no interior peak has its peak somewhere past the
    edge, so the separation is a LOWER BOUND ("at least"), measured from the edge --
    the still-rising sweep is the very case this check exists for. When neither
    has an interior peak, their highest points are compared: at equilibrium both sit
    at the same edge, so highest at different potentials is a concern too (until
    2026-12-22 this passed in silence, even at opposite ends of the window).
    """
    peaks = {}
    for curve in curves:
        g = np.asarray(curve["dos"], dtype=float)
        e = np.asarray(curve["energy_ev"], dtype=float)
        good = np.isfinite(g) & np.isfinite(e) & (g > 0)
        if good.sum() < 3:
            continue
        peak = _interior_peak(g[good])
        inside = peak is not None
        if not inside:
            peak = int(np.argmax(g[good]))                 # the edge it rises to
        peaks[curve["direction"]] = (float(e[good][peak]), inside)
    if len(peaks) < 2:
        return True, ""

    (_, (a, a_in)), (_, (b, b_in)) = sorted(peaks.items())
    separation = abs(a - b)
    if separation <= 0.15:
        return True, ""
    if a_in and b_in:
        apart = f"the two directions peak {separation * 1000:.0f} mV apart"
    elif not (a_in or b_in):
        apart = (f"neither sweep has a peak inside the window, and they are highest "
                 f"{separation * 1000:.0f} mV apart")
    else:
        rising = [d for d, (_, inside) in peaks.items() if not inside][0].split()[0]
        apart = (f"the {rising} sweep has no peak inside the window -- it is still "
                 f"rising at the edge, at least {separation * 1000:.0f} mV from the "
                 f"other direction's peak")
    return False, (
        f"{apart}, so the film is not "
        f"keeping up with the sweep — g = i/(v·e·V) assumes it does, and neither curve "
        f"is a density of states until a slower scan brings them together")
