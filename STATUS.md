# spec-echem — Project Status

A short, human-readable snapshot of where the project is and what's next, so the thread
isn't lost between sessions. Task-level detail lives in [`TODO.md`](TODO.md); design context
in [`CLAUDE.md`](CLAUDE.md); output formats in [`docs/data-format.md`](docs/data-format.md).

_Last updated: 2026-12-22_

---

## v0.4.0: what it holds and what stands between it and the tag (2026-12-22) — newest

**`gui-dev` is frozen for v0.4.0** (fixes only). It is ~350 commits past v0.3.1 (2026-09-18).
The gates are in [`docs/release-checklist.md`](docs/release-checklist.md).

**What v0.4.0 adds** (detail in the CHANGELOG):
- **Two titrations, on both rigs.** The PITT (a potential staircase; fixed holds or an
  opt-in cutoff; return leg; end dedope) and the GITT (current pulses with 0 A relaxations,
  ended by a potential window). Steps are saved as the run goes; an error or Abort keeps
  every finished step. The Autolab GITT holds 0 A until spectrum 0 proves the trigger.
- **Impedance inside the PITT** (Reference 600 only; the PGSTAT302N's FRA module is under
  repair).
- **HDF5 output** beside the text files by default; the titrations are HDF5 only. The text
  format is unchanged. **Abort keeps what a segment recorded** (2026-12-15).
- **The Analysis tab reorganized by experiment:** Fits; Ladder (Kinetics, Charge,
  Modulation, Band); PITT (Steps, Impedance); GITT; CV (DOS, a scan-rate series, absorbance
  and dA/dE against potential); Film (all techniques on one plot); a film bar holding the
  film size. Results became the **Data** tab (a viewer). Export on every plot.
- **Real-film runs on both rigs** since 2026-11-20 (CVs, ladders, PITT, PITT with
  impedance, GITT); the 2026-12-15 runs found two fixes (the CV
  DOS equilibrium check read a vertex as a peak; the spectra axis label).

**Done since the freeze:**
- **Rig days 2026-12-17 (Reference 600) and 2026-12-18 (PGSTAT302N)** on a 10 kΩ + 100 µF
  dummy: every experiment ran on both, Abort kept its data, the GITT windows stopped the run.
- **The test suite** passes on both PCs: 64-bit (Autolab) and 32-bit (Reference 600).
- **A pre-release review (2026-12-22)** of everything since 2026-11-15: 12 findings fixed,
  each with a test. The smaller ones are in TODO.
- **"Not yet validated" labels** under the plots that need them.

**Left before the tag:**
- **A fresh install** on the Autolab PC. (The Gamry PC passed 2026-12-22: 32-bit, a new
  clone and environment; with the vendor libraries added by the SOP's §1.4 and §1.4a,
  the spectrometer and the Reference 600 both connect.)
- **The Charge tab on a fresh run.** (The downstream readers passed 2026-12-22 on complete
  runs from both rigs; a run ended by Abort is refused, and the maintainer is to be told.)
- **CV current sampling:** the potentiostats average only the end of each staircase step, so
  slow CVs read low in charge (measured on the Reference 600, 2026-12-22; see TODO).
  Averaging 0.1 s readings over each step fixes it on a dummy cell (107% against 3%), in a
  probe script only. The release is on hold until this is settled.
- **Docs:** the manual's PDF, rebuilt from the tagged version.

**After the tag:** v0.5.0 reorganizes the Parameters tab into an experiment sequence (a
tab per experiment, an ordered list of blocks, several CVs per run); plan in TODO.

Sections below are the project's history, newest first. "Where we are" and "What's next"
near the end date from July 2026.

## First real-sample sessions with students, and what they asked for (2026-11-05/06)

The code ran a full doping/dedoping ladder on a real film with its first users
(2026-11-05). Their requests, built and pushed on 2026-11-06 (1069 tests):
- **Usability:** a **show cursor** box for the red wavelength line, also in the Export
  window; **Export…** on every plot; a data cursor on the Analysis traces; the run's
  length on the Parameters tab; saved file names that say which segment, trace,
  wavelength, band and model they hold; film thickness and area in the run log.
- **Fits:** the band ladder shows every potential, even with no passing fit; a biexp
  that found one process says "try exp".
- **Analysis, below the fit plot, now two tabs.** **Kinetics** is the ladder, with a
  Plot dropdown: mean τ, τ, β, ratio. **Charge** shows charge (raw and leak-corrected),
  carrier and charge density, bleach vs density, and Q out/Q in per step. Steps not at
  equilibrium are ringed, never removed. On that run it matched the user's hand
  calculation.
- **Open:** the charge before the first current sample (~11–12% by extrapolation) is
  not counted, and it is the user's call (TODO § Charge tab). Rig check of all of
  the above.

## GITT — a galvanostatic titration beside the PITT (2026-10-29)

**Built, tested on fakes only.** Current pulses, each followed by a relaxation at 0 A
with the cell left on. It is a separate experiment, ticked on the Parameters tab, that
runs after the PITT and reuses the PITT's loop, display and per-step HDF5 file
(`{folder}_gitt.h5`, data type 6, `docs/data-format.md` §6).
- **The potential window ends the run.** On the Gamry, the instrument also stops the
  pulse itself (`CiivCurve`).
- **A charge cap** catches a units slip at Start.
- **Autolab warning:** Start warns when the 0 A offset is large next to the pulse.
- **Opt-in dE/dt rule:** can end a relaxation early.

Groundwork, dummy probes on 2026-10-23 and 2026-10-26 (`docs/bench-2026-10-26.md`):
- **Galvanostatic mode works on all three instruments.** The applied current is within
  0.2%, and E = I × R to about 1%.
- **Gamry impedance (ReadZ) works on both Gamrys**, matching a Randles dummy to 0.7%.
  ReadZ leaves the current range lower than before the sweep, so it must be restored
  afterwards.
- **The Autolab's FRA32M fails NOVA's own module test**, so Autolab impedance waits on
  Metrohm.

**Next:** dummy-cell tests on both rigs (a Randles cell with about 1000 µF, so the
relaxation is slow enough to see; the plan is in TODO), then a film. Not built: a
return leg, an end dedope, and the GITT analysis. ER-EIS is built (2026-11-12) as an
impedance box on the PITT, Gamry only, tested on fakes; the Randles check is in TODO.

---

## PITT — an equilibrium potential staircase, running on both rigs (2026-10-04/05)

**A new segment type for density-of-states work:** step the gate potential in small
increments with the cell held on, and end each step when the current has decayed to a
set fraction of its peak (or at a maximum hold), so each step's spectra and charge are
taken near equilibrium rather than mid-transient. HDF5 only, one group per step
(`docs/data-format.md` §5).

**2026-10-19 — the cutoff ends steps on real hardware, and is now opt-in** (Autolab,
dummy cell with τ ≈ 2 s). The count-rule fix is confirmed (no step ends on zeros a range
cannot resolve). The first steps ever ended by the current decaying showed that the
sample right after a setpoint change could catch the charging spike and set a 3× peak;
the peak now counts only samples taken once the potential has reached the setpoint
(confirmed the same day). The current-based end is now a checkbox, **off by default**:
"End each step when the current has decayed to [__] % of its peak". Unticked, every
step holds for the full time (confirmed on the rig). Seen on the way: isolated ~5.5 nA
dips in the Autolab's Ei current, each after a late sample (TODO, beside the NOVA
comparison), and a few-nA floor that makes a 10% cutoff marginal on nA-scale decays.

- **Autolab PGSTAT302N:** runs from the GUI. The count rule, the cutoff and the
  settled-sample peak are all confirmed on hardware (2026-10-19).
- **Gamry Reference 600:** runs from the GUI, one curve per step (neither built-in
  toolkitpy staircase can end a step early). On a 3.2 kΩ dummy: ~50 spectra per 5 s
  step at 0.10 s, the dummy's resistance recovered to ~1%.
- Fixed on the way: a spurious Gamry OVERLOAD warning, every-other-tick spectra gaps,
  and Load Settings silently putting the Gamry on its 60 pA range.

**2026-10-17 — the 1010E triggers, and a long PITT shows its progress.** With the
trigger cable moved to the Interface 1010E, every segment and all 21 PITT steps
triggered at 100.0 ms cadence, and a 2 kΩ dummy read 1999.8 Ω. Each PITT step is now
drawn as it ends, the setpoint held (current still sampled, no spectra) for the
188–406 ms the drawing takes; the live plot follows the running step. Also confirmed:
the Connect popup's names and recovery from an abort mid-trigger-wait. Fixed: a
trackpad swipe could change the setting under the pointer (a 1 mA range ran as
10 nA); the PITT row's tick; tab 5's missing PITT current. Open, not urgent: the
1010E puts a ~3.36 Hz (as sampled), ~80 nA component on its current reading that the
Reference 600 does not (TODO backlog).

**2026-10-09 — a second Gamry (Interface 1010E) on the same PC.** Connect now asks
which Gamry to use, and the 1010E ran a CV at its own 1 mA range. No spectra with it
yet: the Avantes trigger cable is on the Reference 600. Several bugs found and fixed
on the way (settings overwritten at launch, a pending Avantes measurement after an
abort, the live cycle count).

**2026-10-07 — first real-film CVs through the new code** (Autolab, a 20 mV/s and a
1 mV/s CV on one film). The gap between the sweeps is read optically (what it shows is held
privately); the PITT's return leg is the next measurement. Also added: a live-plot readout (cycle, E, I) and a reference reminder at
Start, both requested at the bench.

**Next — the priority:** a PITT on a real film, with the return leg (kinetics vs
hysteresis), on either rig; on the Gamry, a slow series RC (τ ≈ 1–2 s) to see the
cutoff end a step there too. The PITT analysis (charge per step,
DOS) comes after. The HDF5 writer from the 2026-09-28 plan below has since been built
(`docs/data-format.md` §4).

---

## The Gamry was measuring microamps on its 600 mA range (2026-09-25/28, `gui-dev`)

**A "very noisy" 10 kΩ dummy CV turned out to be a four-decade current-range error that
had been corrupting Python-mode Gamry data since Phase 2.** `initialize_pstat()` set nine
hardware parameters and never the I/E range, so every run inherited the instrument's
power-up `IERange 11` — 600 mA — while measuring microamps. Nothing announced it: no
overload flag fires for a range that is merely too coarse.

- **Cost, measured:** +35 µA reported at 0.000 V and 2,879 nA of noise on a ±50 µA sweep;
  on the 20260709/20260710 film runs, 1.0–2.0 µA of noise against settled currents of
  1–26 µA — **40–200% of the signal**. Those settled currents are not quantitatively
  trustworthy. External mode was never affected.
- **Fixed and confirmed the same evening:** R = **9,900.3 Ω**, against the Autolab's
  9,899–9,901 Ω on the same dummy — two vendors agreeing to 0.01%. CV intercept +35.1 →
  +0.133 µA; chrono hold noise 2,567 → **1.8 nA**. What offset remains is a +1.4 mV
  *potential* offset, not a current one.
- **`gamry_current_range`** is now a deliberate choice (default 6 mA) with a dropdown, and
  **every segment logs its range, its peak, and a finer range if one would fit**.
- **The ladder is read from the instrument**, because `IERange 8` is 600 µA on a
  Reference 600 and 100 µA on an Interface 1010.
- Full evidence, including a retraction: [`docs/gamry-current-range-2026-09-25.md`](docs/gamry-current-range-2026-09-25.md).

**Also settled:** the live-CV wedge is fixed and confirmed on the rig; spectra gaps of
260–463 ms at every chrono segment start are gone (the worker now waits for the GUI
between segments — **do not remove that wait**); Stop and Abort need a deliberate click,
after a run ended itself with nobody touching Stop.

**Next:** Wednesday at the rig with a Reference 610+ and an Interface 1010
(`examples/probe_gamry_ladder.py`); then the HDF5 writer, whose plan is drafted and
awaiting a conversation with the downstream maintainer.

---

## The live-CV wedge is diagnosed, and it was not what we thought (2026-09-24, `gui-dev`)

**529 tests.** A bench afternoon on the Autolab rig with a 10 kOhm dummy settled the
display glitch reported on 2026-09-16, and disproved the fix that had been written for it.

- **The wedge is a LAG.** Seven mid-sweep points displaced by ~31 mV each — about three
  staircase steps — with the potential running ~0.31 s behind the current. A straddle is
  worth at most one step, and because the stale potential is *stable*, the `_read_ei_pair`
  guard cannot see it. It logged zero dropped samples through nine glitches, twice.
- **A second, separate bug:** the plot draws a point at the origin because `pump()` samples
  before the latch has ever been loaded — four samples of exactly `(0, 0)`.
- **`.Signals` fills during a run** (0 → 1040 points), reversing the standing assumption.
  Drawing the live trace from the recorder is now the recommended fix rather than a
  suspected dead end.
- **Recorded data was never affected** — `CV.txt` had zero points off the line out of 480.

**Next:** both fixes are specified in `TODO.md` and neither is implemented. They are
code-only; the rig is needed just to confirm them. Full account, including the traps worth
not re-learning, in [`docs/live-cv-findings-2026-09-24.md`](docs/live-cv-findings-2026-09-24.md).

---

## The detector's floor is read from the hardware (2026-09-16, `gui-dev`) — newest

**454 tests.** Both detectors in this project are now MEASURED, and every exposure the
software chooses follows the one that is actually attached.

| detector | SensorType | floor | below it |
|---|---|---|---|
| the fast part | 22 | 0.009033 ms | accepts, and genuinely integrates |
| `AvaSpec-ULS2048L` | 10 | **1.048 ms** | **rejects, code -11** |

**A ~100x spread, and the code defaults were on the wrong side of it.** `lin_start_ms`
0.022 and `lin_stop_ms` 0.15 both sit below the ULS2048L's floor, where the SDK refuses
the request outright instead of clamping — so the linearity check could not run there at
all, and a fresh checkout raised *inside Connect*. That last part was found by a test:
`test_connect_failure_message_is_still_shown_somewhere` assumes no hardware in CI, and on
an instrument box it took the success path into `on_apply()` and threw.

- **Clamp, never overwrite.** Connect raises a value below the floor and leaves one above
  it alone. An integration time chosen from a linearity check to land ~85% fill is a
  scientific choice; the floor is a hardware constraint. On this rig nothing moves —
  2.6439 / 1.1 / 5.0 are all already above 1.048.
- **Probed every Connect, ~70 ms MEASURED** against ~128 ms for the rest of `init()`, and
  bit-reproducible. Stored per serial in `[detector.<serial>]` so it is tied to the
  detector rather than the machine, but the stored value is only a fallback — a stale
  floor fails silently in exactly the way the probe prevents.
- **Rounded UP to three significant figures**: 1.04803466796875 → **1.05 ms**. The bisect
  resolves to 1e-4 ms, so the raw figure quoted fifteen digits of a number known to four.
  Rounding up keeps it legal; the raw value is still logged and stored.
- **A sub-floor exposure now says so**, naming the request, the floor and the serial,
  instead of a poll loop timing out and looking like a dead instrument.

**Two bugs found on the way, neither of them about integration time:**

- **"Save as defaults" deleted every comment in `config/bench.ini`.** It rewrote the file
  through `configparser`, which parses to a dict and re-emits. On this rig those comments
  carry the measured reasoning behind the current range, the DIO pin and the wait
  parameter — one click would have erased the record of the work. The file is now edited
  as text, in place.
- **The probe script measured on a different ADC scale than the application** (no
  `AVS_UseHighResAdc`) and reported only the mean across 2048 pixels, which cannot tell a
  clipped band from dark current. It now reports peak too — and that immediately showed
  the real story below.

**The accepted minimum turned out not to be the usable minimum**, which is the finding
of the day and the reason the rounding matters. With the beam attenuated (it saturates at
every exposure otherwise — the lamp is too bright to work near the floor, as
`metrohm-rig-status.md` already suspected), counts are linear from 1.05 ms to within 1%:
`counts = 683 + 1361·t`. But at **exactly 1.048 ms**, the value the bisect returns as the
smallest `AVS_PrepareMeasure` accepts, the detector returns 3555 counts where the line
says 2111 — **~2.1 ms of integration, about double what was asked**. Four consecutive
scans agree, and revisiting it after every longer exposure gives the same answer, so it is
not a first-scan artifact. **Confirmed at two light levels differing ~17x**: the equivalent
exposure is 2.11 ms and 2.085 ms against a 1.048 ms request — exactly double both times,
so it is firmware timing, not optics.

So the probe's own boundary value is accepted but not honored, and rounding UP off it is a
safety property rather than a display choice. `init()` now tidies before exposing the
floor, so nothing downstream can select that exposure. Open: whether the fast detector's
boundary value misbehaves the same way — its minimum was verified from 0.009 ms, not from
the boundary itself.

---

## Analysis matured, DOS built, manual written (2026-09-15, `gui-dev`)

**430 tests.** A long session driven almost entirely by running the GUI against real
runs and fixing what that exposed.

**A principle got established and then enforced:** *the software raises concerns; the
scientist decides.* No result is withheld because a check objected. It is in CLAUDE.md
above the analysis section, because it was got wrong twice — first by drawing a rejected
curve while hiding every parameter, then by plotting NaN on the ladder where a rejected
fit belonged.

- **`needs_review` vs `did_not_converge`.** Only the latter shows nothing, because only
  it *has* nothing. A rejected-but-converged fit keeps its curve, every parameter in an
  amber legend, `? value` in the table and a ringed point on the ladder.
- **95% CI on ⟨τ⟩** by the delta method on the full covariance, validated against Monte
  Carlo, with the honest caveat that it is a WITHIN-MODEL number — and a **residual
  split** (noise vs model-miss) as the companion that actually ranks models.
- **⟨τ⟩ can never be negative.** Signed amplitude weighting let a "mean" leave the range
  of its own components; `|B|` fixes it, and mixed signs are now flagged as competing
  processes rather than silently averaged.
- **All fits… dialog** — every segment and trace in one table, which is the only way to
  review across potentials.
- **Density of states v1** — Tab 4 → Optical view → *Density of states (CV only)*, film
  geometry on Tab 2. Scan rate MEASURED from the data (`CV.txt` has no time column, but
  the spectra file does), signed sweep rate, last complete cycle, directions separate
  and labeled oxidizing/reducing.
- **[`docs/manual.md`](docs/manual.md)** — the tabs, and the mathematics behind every
  number the GUI reports.

**Two real bugs found by running it, not by tests:**

- **Loading a second run ran the 32-bit build out of memory.** The reader pulled all
  eight columns to rebuild a matrix needing three, and the new run was built alongside
  the old. Peak went 246 → 476 MiB on the second load; now it stays at 246.
- **A loaded run was labeled with the Parameters tab's potentials** — a segment held at
  +0.700 V titled "+0.400 V". Labels now come from the measured `WE(1).Potential`.

**Minimum integration time — probed, not assumed.** The SDK exposes no minimum; the
device is asked by bisecting `AVS_PrepareMeasure`. On a 2048 px detector that gives
0.009033 ms, verified genuine against `counts = 112 + 26051·t` (within 1% from 0.009 to
0.1 ms). **Next: probe the `AvaSpec-ULS2048L` and wire the default and `lin_start_ms` to
follow it** — the current 0.022/0.15 ramp is entirely below that detector's ~1.05 ms
floor.

**Housekeeping:** personal and institution names removed from all code; hardware is
referred to by model number.

---

## In-GUI analysis, validated on real data (2026-09-14, `gui-dev`)

**Tab 5 "Analysis" exists and works on real runs.** Fitting after a run: exp / biexp /
stretched applied to absorbance, current and charge, with the data and the fitted curve
drawn together above a residual strip, and mean relaxation time plotted against
potential across the ladder. The maths is in `spec_echem/analysis.py` (no Qt, no
hardware); `gui/tabs/analysis_tab.py` is the view. **380 tests.**

Validated against `tests/20250710` (the reference run) (six doping rungs
0.2→0.7 V, outside this repo). **36/36 fits converge.** What the fits say about the sample is held privately.

**Real data broke things synthetic data could not**, which is the headline for anyone
reading this later:

- `auto_wavelengths` picked **381 nm** — the dark floor, 416 counts, SNR 1.8 — over the
  real polaron at 780 nm (SNR 682), on every segment of the 2026-07-09 run. Now gated on
  significance against per-pixel noise, plus `ANALYSIS_WL_MIN = 410` (no usable data
  below ~410 nm on these rigs).
- **The polaron is not always the band that grows.** True on doping; on dedoping it
  decays while π–π* recovers. Both tabs now share `analysis.probe_wavelength`.
- **A loaded run was labeled with the Parameters tab's potentials.** A segment held at
  +0.700 V was titled "+0.400 V". Labels now come from the measured `WE(1).Potential`,
  falling back to the run's own metadata, and never from the live form.
- **τ is bounded** — τ > 0, 0 < β ≤ 1, and τ < 10× the fitted window. The charge integral
  returned τ = 5.5×10¹¹ s from a 60 s segment and flattened the ladder to a flat line.
- **`python -m gui` would not start on SpecEchem32** — `Figure.set_layout_engine` is
  matplotlib 3.6+. Fixed with a fallback; see `plot_canvas._set_layout`.

**Next:** the user is testing on macOS (analysis only); Win11/`SpecEchem32` tomorrow, which is
the only place the matplotlib fallbacks get exercised. Planned but not built: density of
states from the CV — design settled in
[`docs/analysis-design.md`](docs/analysis-design.md), blocked on recording film volume.

---

## First film data (2026-09-11, `gui-dev`)

Full write-up: [`docs/bench-2026-09-11.md`](docs/bench-2026-09-11.md). Four test-film runs
plus a dummy check. **The first spectroelectrochemistry
on a real sample through this code, and nothing had to change to run one.**

- **Timing held on films, unchanged from the resistor**: cell ON → trigger edge
  19–30 ms, `EDGE → spectrum 0` 29–42 ms, cadence 100.0 ms, every run `done`, zero
  non-finite absorbance anywhere.
- The sample observations from these runs are held privately.
- **ACT ON THIS: the current range was 30× too coarse all day.** Largest transient
  anywhere was 625 µA, so `CR10_1mA` was right for every run; `CR09_10mA` carries a
  measured **+1.6 µA zero offset**, which is 10–100% of the settled currents. Peaks are
  fine; settled currents in all four film runs are compromised.
- **Every CV flagged an overload** (never a chrono segment) yet no recorded sweep clips.
  Probably capacitive spikes between recorded staircase points on a sensitive
  auto-selected range — but two analyzes were inconclusive and it is not settled.
- Six GUI/driver defects fixed, all found by running a real experiment: an unnamed
  potential field that cost two runs' dedoping, a dropdown that hid the end of a ladder,
  mode-inappropriate overload advice, connect buttons with no click feedback, a
  bench-file-only current range, and graph titles that named the segment but not the
  potential.

---

## Autolab: `Ei` mode meets the timing requirement (2026-09-09, `gui-dev`) — new

Full write-up: [`docs/bench-2026-09-09.md`](docs/bench-2026-09-09.md). Dummy-resistor
session at the Autolab rig; no sample in the cell.

**The standing requirement is met.** The spectroscopy must start when the electrochemistry
starts, within about 1–40 ms, by hardware. For chrono segments, cell-on to trigger edge is
now **19–30 ms** (was 1134 ms) and cell-on to the first recorded sample **85–125 ms** (was
930 ms). `EDGE -> spectrum 0` is +30–34 ms across every segment, which is the Avantes's own
exposure — proof it is genuinely gated on the pulse rather than free-running.

- **`autolab_ca_mode = ei`** drives doping/dedoping/pre-dedoping from Python: configure
  while the cell is OPEN, then cell ON → edge → sample. No `.nox` is loaded. CV keeps the
  procedure. `procedure` restores the old path.
- **The `.nox` route floors at ~0.93 s** and nothing configurable moves it: it is the
  procedure walking three commands before its recorder, at ~0.23 s each (MEASURED).
- **`Ei.Current` is not a live property** — it holds whatever `Ei.Sampler.Sample()` last
  loaded. This had never been called, so the overload check could never fire *in either
  mode*, and an `Ei` run recorded one identical row forever while looking normal.
- **Three silent defects fixed**: `load_settings` reverted bench defaults it wasn't asked
  about; the stock CA template drove the cell to ±0.5 V after every segment while recording
  nothing; the trigger edge was landing ~0.21 s after the recorder's first sample.
- Trigger pin identified (`autolab_dio_mask = 1`), parameter keys measured against the
  instrument's own `IdNames`, abort validated on hardware.

**Not yet done:** `Ei` mode has only ever seen a 10 kΩ resistor. A resistor has no
transient, so the thing it was built for — capturing the start of a doping current — is
still unobserved.

---

## Metrohm-Autolab rig bring-up (2026-08-28, `gui-dev`) — new

A fresh Win11 box with an Avantes **AvaSpec-ULS2048L** + a Metrohm **Autolab PGSTAT10** (not a Gamry).
Full write-up: [`docs/metrohm-rig-status.md`](docs/metrohm-rig-status.md).

- **All four bench-check steps pass.** Spectrometer imports and measures; Autolab connects under
  **64-bit** Python (no 32/64-bit split on an Autolab rig); and the Autolab digital-out → Avantes
  hardware-trigger line **fires from Python**, polarity correct (new `examples/query_avantes_trigger.py`).
- **The Autolab SDK 2.1 exposes `Ei`, `LoadProcedure`, `Sampler`, and full DIO** (`Dio.DioPortsP1[0]`
  is the trigger line) — so a Python-drives-everything Autolab backend in `potentiostat.py` is the
  recommended direction, not the NOVA-runs-echem "External mode". NOVA's own spectro-EC procedures
  already pulse that same P1.A line; NOVA and spec-echem can't both own the Avantes over USB.
- **Two GUI fixes** (`4f5d731`): `measure_timing()` had an unbounded poll on the GUI thread (froze the
  app when the integration time was below the detector's ~1.05 ms floor); canvas notes could overflow
  a small plot area. **Wavelength spin boxes** now clamp to the connected spectrometer's calibrated
  span (options A+C).
- **Open:** `CAL_START_PX/CAL_STOP_PX` in `spectrometer.py` is a hardcoded pixel slice (410–1124 nm on
  this ULS2048L) — a user on this rig needs >1100 nm. Make it bench-configurable, default unchanged.

---

## 🎉 RELEASED: v0.2.0 on `main`, tagged (2026-07-14) — START HERE

**v0.2.0 is merged to `main` (`--no-ff`) and tagged `v0.2.0`.** `gui-dev` stays the dev branch and is
now **well ahead of `main`** with the post-tag work below. **173 tests** (150 at the tag).

**The 0.2.0 theme is instrument setup.** 0.1.0 could run an experiment; 0.2.0 helps you set the
instrument up correctly first, and remembers how your rig is configured:

- **Linearity check** — hardware-validated. Key finding: the detector stays linear to ~1% right up to
  the hard clip, so a deviation-only criterion gives no headroom (lands at 94% of full scale). The
  recommendation takes the tighter of *5% below the linearity limit* or a **max-fill fraction**
  (default **85% fill / 2% tol**, both confirmed by the user). `Find saturation` bisects.
- **Wavelength window** (opt-in) — crops the noisy lamp edges out of every file.
- **Test (sample)** — read the beam without overwriting dark/ref. Closes a real hole: the reference is
  taken with a blank FTO insert, and after swapping in the sample a plain "Collect New" would have
  silently destroyed the reference by recording the sample as 100%T.
- **Bench defaults** (`config/*.ini`) — per-rig settings, layered under per-experiment settings.
- **Pre-dedoping "run it, but discard the data"** — conditions the film, writes nothing (no spectra,
  no echem, no `.DTA`), stays out of Results. **Verified on hardware in Python mode 2026-07-14** —
  that was the last merge gate, and the `.DTA` suppression path had never executed before it.

### Landed after the tag (on `main`, unreleased — see CHANGELOG `[Unreleased]`)

- **Hardware is now named** in README/SOP: Avantes **AvaSpec-VRS2048CL-EVO** (2048 px, 300–1100 nm
  optical config, 50 µm slit) and a Gamry **Reference 600** — *not* a 600+; that error had been in
  `CLAUDE.md` since before the GUI existed. Everything else is "expected to function within its own
  respective limits". Gamry compatibility is grounded in the vendor's ToolkitPy help:
  `set_digital_out()` is on the **generic `Pstat` class**, not model-gated. New
  `examples/identify_hardware.py`.
- **Reading the spectrometer label explained the `[395:1660]` crop:** the SDK reports a wavelength for
  all 2048 pixels (~144–1308 nm) but the *optics* are only specified 300–1100 nm.
- **Build id** — `spec_echem.build_id()` → `0.2.0`, `0.2.0+7.g0f26a7a`, `.dirty` for an edited tree.
  Written to the **run metadata JSON**, the **run log's first line**, and the **GUI title bar**, so a
  data folder can name the code that produced it. `build_info.py` is now the single source of the
  version (setup.py reads it by regex). Confirmed on the Win11 box.

### Cross-model review + hardening (2026-07-15 → 07-27, `gui-dev`, not yet merged to `main`)

A **Fable** (different-model) review of `gui/` and the concurrency core returned 10 findings; all 10
held up against the code and all are fixed. The headline: after a spectrometer arm-failure, `finish()`
still released the Gamry thread, so **the instrument ran the full CV blind on the sample with zero
spectra recorded**. Also: a silent hang on Gamry setup failure, potentiostat errors logged where no
handler could see them, Stop disabling Abort, the pre-dedoping *Duration* field being collected but
ignored, an `int(x+1)` off-by-one, and mid-run settings mutation.

**All four bench items are now validated on the Win11 rig (2026-07-27) — the review is closed.**
Unplugging the Avantes before Start produced `AVS_Measure failed (code -3)` and the Gamry correctly
did **not** run the waveform; unplugging the Gamry made `prepare()` raise instead of hanging.

Hardening that came out of the same sessions:

- **App log** — logging now starts at **launch**, not at Start: `‹data root›\logs\spec-echem.log`,
  rotated nightly, nothing deleted. Everything before a run (connecting, dark/ref, a *failed*
  connect) used to go nowhere but the shell. Each launch banner records the build, the Python
  env/bitness, and driver availability. The per-run log is unchanged and still travels with the data.
- **Instrument provenance** — the run log and `_metadata.json` now name the spectrometer and
  potentiostat that produced the data, not just the code and settings.
- **The spectrometer no longer prints to the shell** — ten notebook-era `print()` calls became log
  records. Confirmed silent through a full run on the instrument box.
- **First `gui/` tests** (`tests/test_gui_layout.py`) — prompted by a real regression where a longer
  error message dragged the window past its half-column layout, because a `QLabel` in a Qt layout
  demands its full text width rather than clipping.

### Next: v0.3.0 — one bench run gates the merge

`gui-dev` is well ahead of `main` and the work is coherent enough to release as **v0.3.0**
(theme: *provenance and diagnosability*). Before merging, one **normal** Python-mode run has to pass
on the rig — not a failure case. The lost-potentiostat handling can now stop a run and has only
executed against fakes, so the gate is that a healthy run still finishes `done`, and that the
per-segment cadence numbers are unchanged from the 2026-07-27 baseline. Full checklist and the
baseline table are in [`TODO.md`](TODO.md).

### Still open (none blocking)

- **The trigger cable's *build*** — connector, pinout, shielding — is undocumented; only its endpoints
  are. It exists in the user's head and in the one cable on the bench. See `TODO.md`.
- ~~A mid-run Gamry USB pull~~ — **fixed 2026-07-27.** The poll loop *did* detect the lost instrument
  but discarded why it exited, so an abnormal exit looked exactly like a finished step: a full
  spectra file was written beside a truncated echem file (31 MB vs 2 KB on the bench), the segment
  was marked done, and the error surfaced one segment later naming the wrong one. Now warns with the
  segment, elapsed time and points captured, and stops the run at that segment — after writing its
  partial data, since it's real.
- **`gui/` is still barely tested** — 4 of 173 tests touch it. *Every* bug in the 0.2.0 cycle lived in
  GUI wiring and the core suite passed through all of them. The layout tests establish the pattern
  (headless via `QT_QPA_PLATFORM=offscreen`, `importorskip("qtpy")` so no-Qt envs still run).

---

## Landed since the release: spectrometer linearity check (2026-07-13, `gui-dev`)

The Instrument tab has a **`Linearity Check`** box beside Spectrometer Settings (which is now half
width). Run it with the reference solution in place: it ramps integration time, tracks one fixed peak
pixel, fits the linear region, and recommends a working integration time you can accept or override.
**Hardware-validated on the Win11 box the same day.** 126 tests.

**The scientific lesson (worth keeping):** the detector stays linear to within ~1% *right up until it
hard-clips*. So a "deviation from the fitted line" criterion never fires — the ramp just ends at the
clip, and "5% below the limit of linearity" lands at **94% of full scale**, with no headroom for lamp
drift. Tightening the tolerance cannot fix this (the real deviation there was 0.95%). The recommendation
therefore takes the **tighter of two constraints**: 5% below the linearity limit, *or* peak counts at or
below a **max-fill** fraction of full scale. Defaults **85% fill / 2% tolerance**, both confirmed good by
the user on hardware. `Find saturation` bisects to the true threshold (plain doubling could only report a
power-of-two multiple — it said 0.176 ms when saturation was really ~0.111 ms).

Saturation is strongly source-dependent (halogen+ND saturates ~0.11 ms; the AvaLight will differ), so
Start/Stop/Steps stay manual and `Find saturation` re-adapts on a source swap. See `TODO.md` for the
per-source-defaults follow-up.

---

## 🎉 RELEASED: gui-dev → main (2026-07-10)

The GUI development line is **merged to `main` at v0.1.0** (`--no-ff` merge `7bd8cf9`, pushed).
`main` was the old notebook-era version; it now carries the full GUI: 4-tab PyQt5 app, modular
package, External + Python (EchemToolkitPy) Gamry with the DIGOUT0→Avantes trigger sync, Phase 2.5
echem capture, Results / Load-Run / live-echem, and the opt-in wavelength window. **`gui-dev` stays
the working branch.** Version stays 0.1.0 (pre-release); a citable Zenodo 0.2.0 can be tagged later.

**Merge gate met:** output validated end-to-end through `OECT_processing`, including a
**cropped run** (2026-07-10) — the narrower wavelength axis reads cleanly downstream.

Landed this cycle:
- **Configurable wavelength window** — opt-in *software* crop of the noisy lamp edges, with a
  data-driven, override-able recommendation (absolute "Max noise (OD)" knob). Default = full window →
  output byte-identical to before. `spec_echem/spectral_range.py` + `set_wavelength_window`.
  (The `m_StartPixel/m_StopPixel` hardware approach was abandoned — it mis-mapped on real hardware.)
- **Results "Load Run…"** + absorbance y-autoscale.
- **Doc hygiene + README refresh** — deps/DOI/README, `docs/data-format.md`; the README now presents
  the GUI as the workflow with the 32-bit (Python Gamry) vs 64-bit env note.

**Deferred (no rush):** fresh/degassed real-sample scientific demo (~Sept–Oct 2026);
a citable Zenodo 0.2.0 tag; a fuller "Analysis with OECT_processing" README section once the
`OECT_processing` reader is fixed upstream (`specfiles`→`stepfiles` + `prededoping` mis-sort); the pre-dedoping-subfolder idea;
exposing other `measconfig` fields.

---

## (prior) Milestone — first real-sample Python-mode run, validated end to end (2026-07-09)

The user ran a full **Python-mode** sequence (CV + pre-dedope + 3 doping/dedoping cycles) on a real
film (the 2026-07-09 run). The signal was weak, but the **software plumbing is now proven on real data**:

- **File set complete and 1:1 paired** — every `*spectra*.txt` has its clean echem `.txt`
  (`CV/steps/dedoping/prededoping`) and native `.dta` partner; metadata + log present; all colocated
  in the run folder (a Claude session on the Win11 box verified contents, no files modified).
- **Spectra timing is hardware-true** (`examples/plot_spectra_timing.py`): counts exact (CV 721,
  chrono 301 each), every segment's `Corrected time` starts at 0.000, baseline 100–102 ms.
  *Honest caveat:* a ~1.5% fixed per-interval overhead (mean ~101.5 ms) plus **isolated single-point
  spikes of 110–124 ms scattered through the run** (not just warm-up). Non-cumulative, OS/GIL
  scheduling hiccups; harmless because every spectrum carries its own Avantes timestamp. If ever
  wanted gone: raise process priority or target an absolute schedule (not needed for the science).
- **Echem contents verified** — `CV.txt` cols `[Potential, Current]`, sweep −0.498…+0.700 V, both
  polarities, sensible film CV; `steps(0)` held +0.301 V with a proper charging-transient decay;
  every `.dta` CURVE-TABLE count == `.dta` rows == echem `.txt` rows. Chrono echem = 300 pts vs
  spectra 301 — **expected** (independent clocks; instruments share only the trigger).
- **Correct spectroelectrochemistry observed (the real validation).** The absorbance changed
  with each potential step and reversed on dedoping, so the coupled system captured genuine
  SEC behavior, not just well-formed files.

**Nesting question resolved: benign.** Save location had been left on an old `…\specechem_data\20260703_test`
folder, so the run nested one level deeper than canonical — not a double-nest, not a code bug (every
writer joins the path once). Zero impact on analysis. Reinforces the pending parent-vs-subfolder tooltip TODO.

**Also landed 2026-07-09 (Results-tab review, on `gui-dev`, 106 tests):**
- **"Load Run…"** — open a saved run folder and view its spectra + echem without re-running (the tab
  used to only show the current session's run). Reconstructs the absorbance matrices + segment map from
  disk (`read_spectra_absorbance` / `discover_run_segments` in `spec_echem/data.py`); guarded mid-run.
- **Absorbance y-autoscale** — the y-axis now rescales to the selected wavelength range, so zooming into
  the weaker polaron region no longer leaves the traces squished under the π→π* peak.

**🎯 OECT_processing TRIAL PASSED (2026-07-10) — the software gate is met.** Ran the
`OECT_processing` doping pipeline on the real 2026-07-09 data (Mac Mini, dedicated `oect`
conda env). `read_files` → `UVVis.time_dep_spectra` → `current_vs_time` all run **clean end to end**:
correct potentials (0.3/0.5/0.7 V), full 301×1265 spectra-vs-time per step, and doping currents
matching the raw CV. **spec-echem's
output format is confirmed compatible; no output change needed for the merge.** The only fix was in
the `OECT_processing` reader (a May-2026 `specfiles`→`stepfiles` regression — the potential lives in the step files;
applied in our local clone, to be fixed upstream). Second reader nit, also upstream: `prededoping*` files
mis-sort into the dedoping lists (substring match). Upstream plans to make the reader dual-format
(its newer single-file design vs our two-file output), so nothing forces a spec-echem change.

**`gui-dev → main`: ✅ DONE (merged 2026-07-10** — see the release section at the top). Both gates
were met: OECT_processing compatibility proven (incl. a cropped run) + doc hygiene done. The
fresh/degassed scientific gold-standard demo remains deferred (~Sept–Oct 2026) — a quality
milestone, not a blocker, and it did not hold up the release.

---

## Where we are (July 2026; superseded by the v0.4.0 section at the top)

**Phase 2.5 — Python-mode echem data capture — is DONE, hardware-validated, and merged to
`gui-dev`.**

When Python drives the Gamry (`ToolkitPotentiostat`), the potentiostat's current/potential is
now saved alongside the UV-Vis spectra:

- clean analysis `.txt` (`CV.txt`, `steps(N).txt`, `dedoping(N).txt`, `prededoping(N).txt`) in
  the `OECT_processing` format, and
- native Gamry `.dta` in a `dta/` subfolder (on by default; `save_dta` toggle).

Validated headless (`examples/validate_echem_capture.py`, 6/6) and on a real GUI run.
98 tests pass. Also landed this cycle: consistent Load/Save folders (settings/darks/refs all
under the data root) with per-day serial filenames.

Everything before this is also done: the modular package, the 4-tab PyQt5 GUI, hardware
trigger sync (DIGOUT0 → Avantes), and all-Python Gamry control for every segment type
(CV + doping/dedoping/pre-dedoping), all validated against the golden 8-column output.

## The one lesson worth remembering

The Phase 2.5 "empty echem files" bug was a **Python reference-counting / garbage-collection
issue**, not a threading or timing problem. `_build_signal()` returned only the `curve` and
dropped the `signal` local; because `set_signal` stores the signal in C where Python can't see
it, CPython freed it immediately, and the curve then ran a freed (empty) waveform — started,
ran zero samples, died in ~50 ms. **Fix:** return `(curve, signal)` and keep *both* alive
through `run()` and the poll loop. The two-thread / acq_data-polling / build-runway theories
we chased first were all red herrings. (This is also why the current per-segment-thread
machinery is now suspect — see follow-up #1.)

## What's next (priority order, July 2026)

1. **Two-thread simplification check.** Now that the bug was a lifetime issue, is the
   dedicated-per-segment-thread + fresh-session-per-segment + acq_data-in-loop machinery still
   needed, or would a simpler same-thread design work? Best done on the instrument box.
2. **First real-sample test** — a real polymer sample with proper dark (lamp blocked) and
   reference (blank, lamp on), full multi-cycle sequence in one run.
3. ~~Echem plots in the GUI (I-vs-E, I-vs-t).~~ **DONE (2026-07-06)** — absorbance and
   electrochemistry side by side per segment (Results), **plus a live echem trace on the Run tab**
   that builds mid-segment so you can watch a CV and abort before a long doping sweep. Bench-untested
   on real hardware — verify on the box. Possible follow-up: live *absorbance* too.
4. **GUI rearrangement pass** — further tab-layout cleanup (a first pass landed 2026-07-06:
   Instrument tab split into four side-by-side graphs, Run controls moved to top). Still to do:
   auto-verify the Gamry when Python mode is selected, and regroup the External/Python/Identify
   controls (see the "GUI UX" section in `TODO.md`).
5. **Linearity check** on the peak test-counts (saturation warning).
6. **Future/optional:** a compact tidy-DataFrame sidecar to cut `OECT_processing`-format duplication —
   an *additional* output; the `.txt` files stay the compatibility contract.

## The true acceptance test (not yet done)

Everything so far proves the plumbing. The real end-to-end proof is a real polymer sample run
whose output analyzes cleanly in `OECT_processing`. That remains the eventual gold
standard, not yet scheduled.

## Machines

- **Mac Mini** (`~/dev/SpectroElectroChem/spec-echem`) — development; no hardware, imports
  guarded so the package + GUI run against fakes.
- **Win11 `SpecEchem32`** — instrument box (Avantes + Gamry). Claude Code is installed here now,
  which greatly speeds up hardware-loop debugging.
