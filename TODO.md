# spec-echem — TODO

Open work only. **Pruned 2026-11-09:** finished items now leave this file when they are
closed. Their reasoning, measurements and the record of what was closed are in
[`docs/todo-history.md`](docs/todo-history.md), and section names cited by older docs and
commits ("Figure output", "Live CV plot…", the PITT build history) are there.
The CHANGELOG says what shipped; git log says when.

## Needs the rig

- [ ] **PITT on a real film — the priority.** Runs end to end on both Gamrys and the
      Autolab with dummies; cutoff-ended steps seen only on the Autolab (2026-10-19). The
      cutoff is opt-in (default: fixed holds). Next: a film on the Reference 600, with the
      return leg (kinetics vs hysteresis). A slow series-RC dummy (1 MOhm + 1 uF, tau 1 s,
      0.15 V steps, 10% cutoff) would show the Gamry ending a step on the cutoff.
      Open questions for films: judge the cutoff against the settled leak floor rather
      than zero? A noise-floor check for the Gamry? PITT analysis (dQ per step, g(E))
      waits until the user is ready.
- [ ] **GITT on dummies, then a film.** Built 2026-10-29, tested on fakes only
      (`spec_echem/gitt.py`, `docs/data-format.md` §6, probe results in
      `docs/bench-2026-10-26.md`). The UDC4 Randles (tau 3 ms) looks like a resistor at
      0.1 s, so use about **1000 uF** (electrolytic is fine for + pulses: + toward WE,
      keep E under ~1 V):
      1. **Series RC**, 1 kOhm + 1000 uF, +10 uA, 10 s pulses, 30 s relax, 3 pulses,
         window -0.1 to +0.5 V. Expect a 10 mV IR step at each pulse start and end, a
         10 mV/s ramp during pulses, flat relaxations: a 100 mV staircase. Discharge
         between runs.
      2. **Randles**: add 10 kOhm across the capacitor (tau 10 s); tick the dE/dt rule and
         the relaxations should end `relaxed` before 30 s.
      3. **Window stop**: run 1 with the upper limit at +0.15 V; it must END in the 2nd
         pulse with `e_limit`, cell off. Repeat with -10 uA and a lower limit
         (`set_stop_v_min` is untried on hardware).
      4. **Autolab**: the same three. 10 uA should be quiet about the 0 A offset; 0.2 uA
         should warn. Check `pulse_s_applied` in `gitt_steps_json`.
      Not built: return leg, end dedope, analysis (dQ, relaxed E, IR drop, D_ion).
- [ ] **PITT impedance (ER-EIS) on the Randles dummy, then a film (Gamry; Autolab
      parked, see Later).** Built 2026-11-12 as a box on the PITT, tested on fakes only
      (`spec_echem/ereis.py`, `docs/data-format.md` §8). On the Reference 600, UDC4
      Randles side (200 Ohm + 3010 Ohm || 1 uF), Python mode, PITT only: 0.0 to +0.2 V in
      100 mV (3 steps), cutoff off, max hold 10 s, also step back down, impedance ticked:
      every potential, 10 kHz to 1 Hz at 5 per decade, 10 mV.
      **Ran 2026-11-12/13, forward twice, then with the return leg:** |Z| 202 Ohm
      (10 kHz) to 3.21 kOhm (1 Hz) at all 5 steps, up and back; no range warning;
      14.5-14.7 s per sweep against an estimate of 13.9 s (5% low; it is a floor); the
      live Nyquist plot works; the first spectra of each step are no later after a
      plot switch than at step 0 (first gap 0.14 s vs 0.19 s). Those sweeps were NOT at
      the step's potential after the first frequency (fixed 2026-12-04, see
      `docs/data-format.md` §8). Still to do: item 5 below,
      and item 4 (vmod = the setting, so rms vs peak needs a Framework EIS at 10 mV rms
      on the same dummy to compare).
      1. **Nyquist on Results:** a semicircle from Z' ~200 Ohm (10 kHz) to ~3210 Ohm
         (1 Hz), top at -Z'' ~1505 Ohm near 53 Hz, the same at every step and on the
         way back. The run log gives |Z| at both ends per step.
      2. **No range warning in the log** ("current after the impedance sweep ... is not
         the current before it"); `current_before_sweep_A` / `_after_` in
         `pitt_steps_json` agree (~31 uA at +0.1 V).
      3. **Time:** compare the Parameters estimate with `sweep_s` per step.
      4. **Amplitude units:** read `vmod`/`imod` (if present) in a step's `impedance/`:
         10 mV rms or peak?
      5. **Stop mid-sweep:** the frequency in hand finishes, `sweep_end` = stopped, cell
         off.
      Then a film. **Analysis:** a design exists (kept outside the repo, 2026-11-14).
      Built: `spec_echem/impedance.py` (C'(w), plateau test, model-free Rs and Cdl,
      Randles fit; NOT -1/(w Z''), which diverges with any DC path) and, 2026-11-17,
      `spec_echem/pitt_analysis.py` + the PITT tab (dQ/dE with the head, g(E),
      Q(E), hysteresis, the sweeps). Not built, waiting on a real film: the
      transmission-line step fit (a better head, tau_d, D), the impedance film models
      (Cmu, R_ion), the PITT / EIS / CV cross-check. GITT analysis and its tab built
      2026-11-20, with every-step views on PITT and GITT; on the rig, a GITT with
      ~1 s pulses for a valid D. On the first film:
      is Q_head small (then the step fit can wait), and does C' plateau?
      What a first film run should include: an early first sample, and on a few steps
      a sweep down to ~0.05 Hz.
- [ ] **Charge tab on a fresh run:** every view, the CSV, and a step that genuinely
      fails the 5 tau or drift check.
- [ ] **Sample the current faster in the first second of a chrono step** (as PITT's fast
      phase does), so the charge before the first sample is measured, not estimated.
      Probe the achievable rate on a dummy first. Gamry runs log no cell-ON-to-first-
      sample time, so their `Q_head_max_mC` column is empty.
- [ ] **Check one real-film run downstream in `OECT_processing`.** Real-film runs exist
      since 2026-10-07 (CVs) and 2026-11-05 (doping ladders); that the output analyses
      cleanly there has not been recorded.
- [ ] **Figure export: open an exported CSV beside its plot** on real data (only ever
      checked on synthetic).
- [ ] **Autolab hold noise vs NOVA** on the same dummy (bandwidth, integration time).
      Also explain the isolated -5 to -6 nA single-sample dips that follow late Ei samples
      (~10% of late samples dip; <1% of a step's charge). Does NOVA's own sampling show
      them?
- [ ] **Autolab zero offset per run.** It is not a stable constant (CR09_10mA read
      +1.6 uA one day, -1.1 uA another). Measure it cell-off at 0 V on the run's range
      and write it to the run metadata; never subtract it from recorded data. Also: what
      calibration does NOVA offer, and how often?
- [ ] **Gamry "Noise Reject" equivalent** — check the Reference 600 on its 600 uA range
      first; the 1010E already reaches ~4 nA with the filters alone.
- [ ] **Decode the `acq_data` overload field** from the DEBUG values a real run logs
      when flags appear; then decide whether an uncorroborated warning is worth restoring.
- [ ] **Stray Stop:** if a run ever stops on its own again, it is not the focus bug fixed
      earlier (Stop and Abort are click-focus only). Close this if it has not recurred.
- [ ] **Document the trigger-cable build** (connector, conductor, ground/shield, length)
      in `docs/sop.md` §2.1. Needs bench notes or photos.
- [ ] **Write down how toolkitpy gets into the conda env** on a machine where it works.
      Moot once the pip-installable 64-bit toolkit lands.
- [ ] **Current-range ladder on a Reference 610+**, if one is to hand
      (`examples/probe_gamry_ladder.py`, read-only).
- [ ] **Two-thread simplification check** in `potentiostat.py` (per-segment thread +
      fresh session + `acq_data()` in the loop): still needed? Hardware-tested only.
      Related: a Gamry Connect opens two sessions (identity, then ladder); merging them
      halves the open/close cycles on a USB stack that has failed under them.
- [ ] **Does the PGSTAT302N have a hardware charge integrator?** Would remove the
      head-of-step charge loss entirely. Deferred by the user.

## Needs a decision

- [ ] **The `fast-tau-check` branch** (`9daaee6`, built 2026-10-03, not merged). On real
      data it flags 2.5% of biexp fits, nearly all in the first steps of one run, and it
      flags the whole fit though the slow tau may be fine. Merge as is; flag only the
      fast component; or drop it.
- [ ] **A hold before the CV** — on hold (2026-10-07: the doped start was a setup slip).
      Keep or drop.
- [ ] **Move the current-range control to tab 1**, one control beside the instrument
      choice (two dropdowns cost two runs on 2026-09-25). And: a range per segment TYPE?
- [ ] **Past Gamry data** from Python-mode runs before 2026-09-25 (range never set): does
      anything need re-taking?
- [ ] **When to stop writing the ascii.** Tell the `OECT_processing` maintainer first.
- [ ] **Lock the auto wavelength across a ladder?** It drifts with potential on the
      reference run (details in private notes).
- [ ] **Probe fallback when no peak survives:** say "no band found" rather than the
      global argmax?
- [ ] **The Modulation view** does not depend on the selected segment but sits behind
      the segment selector. Move it, or show the selector does not apply.
- [ ] **Re-clone both Win11 boxes:** history rewritten again 2026-11-15 (the Mac and the Autolab rig's box are done).
      Rename the old clone, disable its push (`git remote set-url --push origin DISABLED`),
      clone `gui-dev` fresh, copy over `config/bench.ini`. Never push from an old clone.
      **Copy `config/bench.ini` out BEFORE deleting anything** (it is untracked): the
      Autolab box lost it 2026-11-20 and ran three bad runs. If lost, rebuild it from
      an old run's `_metadata.json` (see `config/bench.example.ini`).
- [ ] **Optional:** ask GitHub to purge cached views of old commits, and Zenodo support
      about the v0.3.0/v0.3.1 archives (they predate both rewrites).

## Code, no rig needed

- [ ] **Look for O₂ reduction in the −0.5 V dedoping holds (2026-11-20).** When the
      bench test runs are analysed, check the end of each dedoping hold. A film's
      dedoping current decays toward zero, while O₂ reduction leaves a steady cathodic
      plateau. Check both the ACN runs (Autolab) and the aqueous NaCl runs (Gamry), and
      compare the plateau with the Charge tab's leak term. If it's there, the dedoping
      charge is inflated and the cell needs purging. The spectra are not affected.

- [ ] **Cut v0.4.0** — 243 commits since v0.3.1. The review of the hardware paths
      (potentiostat runners, `acquire_pitt`, worker) ran 2026-11-14; fix its findings
      below, then merge to `main`.
- [ ] **v0.4.0 review findings** — 8 of 9 FIXED 2026-11-14, each with a fakes test
      (see the CHANGELOG); the `ich_filter()` getter exists (the 2026-10-23 probe read
      it before and after ReadZ, `docs/bench-2026-10-26.md`). Left:
  - [ ] On the rig (Autolab, dummy): a GITT whose trigger edge reaches nothing, without
        touching the cable: set `autolab_dio_mask` to an unused pin (e.g. `0x02`; pin 1
        is the trigger). Confirm the pulse is cut ~1 s past its end, cell off, with the
        "No spectrum came back" error. Put the mask back to `0x01` after.
  - Not fixing for now: Abort can call `Abort()` on an earlier CV's finished Autolab
    procedure (SDK effect unknown). A Gamry GITT `pulse_s` under half a period rounds
    to no pulse.
- [ ] **Second review of the fixes (2026-11-15)** — 6 of 8 FIXED with tests (see the
      CHANGELOG). Left, needing a decision:
  - Autolab GITT: while spectrum 0 waits for its trigger nothing reads E, so a first
    pulse runs its whole length (+ ~1 s) with no potential window. Options: (a) start
    every Autolab GITT with a short 0 A rest, so the trigger is proven before current
    flows; (b) cut at the no-trigger warning when no spectrum has ever arrived.
  - Autolab cell-off failure after a failed 0 A write: say plainly that current may
    still flow, and have the next PITT/GITT prepare refuse while `Ei` reads the cell
    on (check on the rig that the SDK reads the cell state).
  - On the rig (Gamry, dummy): does `CiivCurve` record a t = 0 point? The applied
    pulse `min(seen, n_pulse) * period` is +/-1 period until checked.
- [ ] **Charge plots in "Export all figures"** (it writes the fit traces and the Kinetics
      ladder only).
- [ ] **One doping step on the 2026-11-05 run:** exp passes at only 8 of 180 wavelengths
      (details in private notes). Look at that trace.
- [ ] **Same-sign prefactors option** on the Analysis tab, off by default: fit twice
      (all B >= 0, all B <= 0), keep the better; key it off the `B*` names in `MODELS`.
- [ ] **Richer models**, in this order (design in `docs/analysis-design.md`):
      1. joint polaron + pi-pi* fit with SHARED tau;
      2. write down the polaron -> bipolaron derivations (they specify tau3);
      3. tri-exponential with tau1/tau2 pinned by step 1 (tau3 is not identifiable alone);
      4. re-check the model ranking per system.
- [ ] **A second probe wavelength for the bipolaron band** — fit two at once and compare.
- [ ] **Offer only the current ranges the connected Autolab accepts** (11 of 20). Needs
      the instrument connected before the Parameters tab is filled.
- [ ] **A range-finding test run:** drive only the ladder's extremes on a coarse range,
      report peak and settled currents and a suggested range. Not autoscaling.
- [ ] **`Find saturation` at the floor:** when Start is already the detector's minimum,
      advise only "attenuate the light". (`LIN_STOP_FLOOR_SPANS = 8` is a starting
      guess, not physics.)
- [ ] **Student guide for the data folder:** Save location is the PARENT, the folder
      name is the subfolder the app creates (heads off double nesting).
- [ ] **Auto-verify the Gamry when Python mode is selected?** Weigh the session open/
      close cost against the click it saves.
- [ ] **GUI tests still missing:** load-before-connect, dark/ref dropped when the
      wavelength window widens, and the Results segment selector across refreshes.
- [ ] **Igor export:** the `resid.` label sits on the trace; populate the legend as
      matplotlib's does; two segments in one experiment never tried; the 721-trace
      spectra graph is slow (display a subset, an image, or open the .h5). Best settled
      by the user styling one graph in Igor and handing over the command history.

## With collaborators

- [ ] **DOS:** v2 with a capacitive baseline (shown on the plot); an absolute energy axis
      (needs a ferrocene calibration in the same electrolyte); a scan-rate series before
      any DOS is trusted.

## Later — wanted, not scheduled

- **Autolab impedance (ER-EIS): parked (2026-11-12), blocked on hardware.** Gamry-only
  ER-EIS is TEMPORARY: once this is fixed, add an Autolab driver for the PITT's
  impedance sweep (the loop and the file are not Gamry-specific; Start refuses the box
  on the Autolab until then). NOVA's own TestFRA fails on its dummy (the AC signal
  seems never to reach the cell). Send Metrohm the failed TestFRA data; ask earlier EIS
  users when it last worked. Once NOVA reads a 10 kOhm dummy correctly, rerun
  `examples/probe_autolab_gitt_eis.py --fra`, `--fra --fra-vdc 0.1`, `--fra-manual`, and
  a Randles for the sign convention.

- Per-monomer doping level (needs film density and monomer mass).
- Tune `FIT_MAX_TAU_SPANS = 10` and `FIT_SD_REJECT_FRACTION = 0.5` against a second
  sample (judgement calls, set on one).
- After figures are made from real data: review the single-column preset; move
  `private-notes/figure-export-design.md` to `docs/figure-export.md`.
- Expose the hard-coded `measconfig` fields (smoothing, saturation detection, averaging).
- Linearity ramp defaults remembered per light source.
- AvaLight lamp/shutter control (automates dark and reference). Check the hardware first.
- Import an arbitrary `.nox` and run it (Autolab).
- Pre-dedoping files in a subfolder (also avoids an `OECT_processing` mis-sort).
- Gamry DTA converter, if the parser is ever ours: pre-dedoping files, the `+100` time
  offset, positional CV column drop. Our own `.DTA` parser only if `gamry_parser`
  breaks or distribution needs it.
