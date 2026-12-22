# spec-echem — TODO

Open work only. **Pruned 2026-11-09:** finished items now leave this file when they are
closed. Their reasoning, measurements and the record of what was closed are in
[`docs/todo-history.md`](docs/todo-history.md), and section names cited by older docs and
commits ("Figure output", "Live CV plot…", the PITT build history) are there.
The CHANGELOG says what shipped; git log says when.

## Needs the rig

- [ ] **Abort keeps the data: check each driver on a dummy cell** (built 2026-12-15 on
      the simulated instruments). Start a 3-cycle CV, Abort in cycle 2, and check that
      the run log says "echem kept up to the abort: N points from the recorded trace",
      that the echem .txt and the h5 hold cycle 1 and part of cycle 2, and that the cell
      went off at once. Gamry (Reference 600) and Autolab (PGSTAT302N, procedure mode
      for the CV; Ei mode on a doping hold). If the log says it fell back to the live
      plot's copy or the per-spectrum readings, note which.

- [ ] **CV current sampling on BOTH rigs, for accurate CV charge: next after the
      2026-12-22 review fixes** (the user, 2026-12-22). Autolab: read the CV
      procedure's Alpha value in NOVA (the item below). Gamry: is there an equivalent?
      Print `signal.acq_ctrl()` after a CV signal is built; if it is a sampling mode,
      `set_acq_ctrl` may change it. Then the same dummy CV on each (10 kOhm + 100 uF,
      1 mV/s, 10 mV steps, 0 -> 0.1 V): sampling late in the step reads about 0,
      the whole step about +0.1 uA.
- [ ] **Gamry Abort after the 2026-12-22 change** (dummy): the cell is now switched off
      BEFORE the stopped curve is read. Abort a CV mid-cycle and check that the log says
      "echem kept up to the abort: N points from the recorded trace".
- [ ] **Autolab CV: how does the staircase sample the current?** (from the 2026-12-11
      runs). `FHCyclicVoltammetry2` is a 10 mV staircase. If it records the current at
      the END of each step, a slow scan reads low: at 2 mV/s each step lasts 5 s, about
      a film's charging time, and the 2 mV/s run read about half the i/v of 20 and
      50 mV/s. That would also let charging speed shape the peaks. Check in NOVA
      whether the procedure integrates the current or samples it at the end of the step.
      If a parameter controls this, expose it like the other CV parameters
      (`CV_PARAMS`, `_apply_parameters`). Until then, use a 1-2 mV `cv_step_size` for
      slow CVs.
- [ ] **Smaller findings of the 2026-12-22 review** (v0.5.0 unless one bites):
      a single backward potential sample can split a CV cycle in two, or draw a false
      reverse DOS (need a minimum sweep, as `cv_rising` has); a current spike in a GITT
      relaxation moves the detected pulse end; a Gamry GITT pulse over ~890 points is
      refused only after the run starts; a crash while overwriting an old PITT/GITT
      folder can leave a file mixing both runs; the PITT tab refits every earlier sweep
      as each step is saved; D's uncertainty leaves out how the R correction depends on
      k (x1.2-1.3 low on one run, up to ~x4.5); GITT q reads 0.6-2.6% low (before
      the first sample, and at switch-off); "closure" does not say when the return leg
      was cut short; loading a settings file drops unsaved rig choices with no message.
- [ ] **Autolab CV starting and stopping at a vertex** (Initial E = Final E = lower
      limit, e.g. -0.5 V): not yet run. Check it runs `cv_cycles` full cycles and ends
      at the vertex, since `NrOfStopCrossings` counts crossings of the stop value. The
      CV's FHWait is 0 (`autolab_wait_s`), so the sweep starts straight from open
      circuit; expect a reduction transient in the first points.

- [ ] **Real-film runs 2026-12-04 (Reference 600; runs `20261204_*`): what is left.**
      An old film in an aqueous electrolyte, not degassed, Ag/AgCl pseudo-reference.
      PITT (120 s holds, 18 steps), PITT with impedance, two GITTs; the analysis of all
      of it is NOT yet at a working level (the user's judgement, 2026-12-04): a review
      session with the user comes before any number from these runs is used.
      Confirmed on the rig that night: curves chained past the 1000-point limit (PITT,
      120 s holds); ReadZ held at the step's potential through every sweep
      (`PITT-EIS3`: vdc within 1 mV, absorbance stable, no dedoping); steps saved as
      the run goes, no `.partial` left, on PITT and GITT; the GITT window stop.
      1. **PITT:** the return leg RAN (`PITT1`, 0 -> 0.8 -> 0 V, 0.1 V steps, 120 s
         holds): the return gives back 91% of the forward charge and its centre sits
         ~64 mV below the forward's; kinetics vs hysteresis is now an analysis
         question, not a rig one. Still for the rig: the cutoff on a
         film (judge it against the settled leak floor rather than zero? a noise-floor
         check for the Gamry?). Look for a blip in the step current at a chain join
         (~90 s). An early first sample helps Q_head.
      2. **PITT impedance:** rms vs peak amplitude (item 4 below); Stop mid-sweep
         (item 5); 1-2 steps swept down to ~0.01 Hz: no sweep so far reaches the film's
         capacitance, so the transmission line's C and R_ion stay undetermined. The "current after the sweep is
         not the current before it" warning fired on a 0.2 V step whose current was
         still decaying at a few hundred nA (`PITT-EIS3`): loosen it for small,
         decaying currents?
      3. **GITT:** the film doped little below ~0.6 V in every run. With a +0.8 V stop,
         50 uA pulses overshot the relaxed potential by 0.2-0.25 V and ended the run
         at a relaxed +0.6 V (`GITT2`). Next: a smaller current (more pulses) or, if
         the film tolerates it, a wider window. Relaxations drift down 120-200 uV/s
         at 60 s, so "relaxed" E is not equilibrium; the absorbance kept moving in
         the doping direction meanwhile (30-68% of each step's bleach arrived after
         the pulse), so the drift looks like charge still spreading, not charge
         lost. A GITT with a ~5 min relaxation on 2-3 pulses would settle it.
      4. **GITT relaxation longer than one curve** (>~90 s at 0.1 s), to see the
         chaining hold on the rig; none tonight exceeded 70 s.
- [ ] **GITT on dummies** (built 2026-10-29; a film ran first, 2026-12-04).
      The UDC4 Randles (tau 3 ms) looks like a resistor at 0.1 s, so use about
      **1000 uF** (electrolytic is fine for + pulses: + toward WE, keep E under ~1 V):
      1. **Series RC**, 1 kOhm + 1000 uF, +10 uA, 10 s pulses, 30 s relax, 3 pulses,
         window -0.1 to +0.5 V. Expect a 10 mV IR step at each pulse start and end, a
         10 mV/s ramp during pulses, flat relaxations: a 100 mV staircase. Discharge
         between runs.
      2. **Randles**: add 10 kOhm across the capacitor (tau 10 s); tick the dE/dt rule and
         the relaxations should end `relaxed` before 30 s.
      3. **Lower window stop**: -10 uA with a lower limit (`set_stop_v_min` is untried
         on hardware; the upper stop worked on the film).
      4. **Autolab**: the same three. 10 uA should be quiet about the 0 A offset; 0.2 uA
         should warn. Check `pulse_s_applied` in `gitt_steps_json`.
      Not built: a return leg, an end dedope.
- [ ] **PITT impedance (ER-EIS), Gamry; Autolab parked (see Later).** Built
      2026-11-12, run on the Randles dummy 2026-11-12/13 and on a film 2026-12-04
      (above). Still to do:
      4. **Amplitude units:** `vmod` = the setting, so rms vs peak needs a Framework EIS
         at 10 mV rms on the same dummy to compare.
      5. **Stop mid-sweep:** the frequency in hand finishes, `sweep_end` = stopped, cell
         off.
      **Analysis:** built: `spec_echem/impedance.py`, `pitt_analysis.py`, the PITT and
      GITT tabs. Not built: the transmission-line step fit (a better head, tau_d, D),
      the impedance film models (Cmu, R_ion). Is
      Q_head small on a film, and does C' plateau?
- [ ] **Charge tab on a fresh run:** every view, the CSV, and a step that genuinely
      fails the 5 tau or drift check.
- [ ] **Sample the current faster in the first second of a chrono step** (as PITT's fast
      phase does), so the charge before the first sample is measured, not estimated.
      Probe the achievable rate on a dummy first. Gamry runs log no cell-ON-to-first-
      sample time, so their `Q_head_max_mC` column is empty.
- [ ] **Check one real-film run downstream in `specechem_processing`** (the readers moved there from `OECT_processing` 2026-11-10). Real-film runs exist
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
- [ ] **Autolab liveness check: stop a run within a second when the USB link dies**
      (the user, 2026-12-10). On 2026-12-10 the PGSTAT302N dropped off USB 15 s into a
      CV (WinUSB "The device does not recognize the command", NOVA closed), right
      after a current-overload line, i.e. during the procedure's own auto-range. The
      SDK's `SequenceMonitor` then floods the console, and our poll loop cannot see
      it: `IsMeasuring` sticks True on a dead link (`docs/autolab-run-api.md` §4.7),
      `IsConnected` is unproven, so the run waits out the 3 x duration ceiling and
      logs only "still running ... may be truncated". Wanted: a check that makes a
      real USB round trip each poll (or each ~1 s), so the run stops at once, logs
      "Autolab lost (USB)", sets `device_lost()` and saves what it has.
      1. **On the 10 kOhm dummy only, never a film:** find which SDK call actually
         raises on a dead link (`IsConnected`, a register read such as
         `Ei.Sampler.Sample()`, a DIO read) by pulling the USB mid-run, as
         `examples/bench_autolab_fault.py` does (`RUN_USB_PULL`). Recovery needs the
         app closed and the Autolab power-cycled.
      2. Then build it in `AutolabPotentiostat._poll_to_completion` and the Ei/PITT
         loops, with a fake that goes dead mid-run in `fakes.py`.
      3. If drops recur: note whether each follows an overload line. A CV with the
         `.nox` current range FIXED (no auto-range) tells cable/USB from instrument.

## Needs a decision

- [ ] **Reorganize the analysis** ([`docs/analysis-organization.md`](docs/analysis-organization.md),
      2026-12-07): experiment-first or quantity-first; Results as a viewer only; Band
      Fits' place; which phases before v0.4.0 (recommended: 0 and 1). Decided
      2026-12-07: experiment-first, Results viewer only, Band Fits into Ladder,
      v0.4.0 can wait (§5). Order: Phases 0 and 1, the user checks them, then 2 and 3,
      then Band Fits into Ladder. **Phases 0 and 1 BUILT and checked (2026-12-08);
      Phase 2 BUILT 2026-12-09 (decisions: Fits shared, band under the fit,
      "Rs (switch-off)"), checked and liked by the user 2026-12-09. Phase 3 BUILT
      2026-12-10 (CV tab: DOS, log/linear, scan-rate series, the PITT's g(E) beside
      it; CV C on Film); 2026-12-11 Fit curves / Footnote boxes on CV and an
      Experiment filter on Fits and Ladder; all pushed 2026-12-11. Then Phase 4
      (optional).**
- [ ] **The every-step legend names only five steps** (`staircase_draw.MAX_LABELS`),
      which led to misreading which steps cross zero (2026-12-09). Consider labelling
      more, or naming the hidden ones in the footnote.
- [ ] **A hold before the CV** — on hold (2026-10-07: the doped start was a setup slip).
      Keep or drop.
- [ ] **Move the current-range control to tab 1**, one control beside the instrument
      choice (two dropdowns cost two runs on 2026-09-25). And: a range per segment TYPE?
- [ ] **Past Gamry data** from Python-mode runs before 2026-09-25 (range never set): does
      anything need re-taking?
- [ ] **When to stop writing the ascii.** Tell the `specechem_processing` maintainer first.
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

- [ ] **macOS: the first Load Run of a session sometimes returns nothing** (seen
      2026-12-11 and 2026-12-14; the log shows `the folder dialog returned ''`). The
      native panel, not the app. Qt's own dialog fixed it but was rejected (the native
      one is far more useful); now the dialog opens where the last run came from.
      Watch the app log; if it recurs, try a narrower fix that keeps the native panel.

- [ ] **PITT, impedance and GITT analysis: what is left** (PITT D, the impedance
      models, the KK check and the Compare tab built 2026-12-05; prototypes in
      `private-notes/gitt-prototype/`; film size for the 2026-12-04 runs: 125 nm,
      2.4 cm2, the user's).
      1. **Check the new tabs on the rig PC** with the 2026-12-04 runs (layout at the
         Win11 canvas size; the Compare tab's Add run…).
      2. The transmission-line D needs a sweep to ~0.01 Hz (diffusion time L^2/D
         ~50 s); none so far reaches it.

- [ ] **3 test failures in the Win11 base env** (they pass on the Mac). Get the
      failing names and output from that box first.

- [ ] **Look for O₂ reduction in the −0.5 V dedoping holds (2026-11-20).** When the
      bench test runs are analysed, check the end of each dedoping hold. A film's
      dedoping current decays toward zero, while O₂ reduction leaves a steady cathodic
      plateau. Check both the non-aqueous runs (PGSTAT302N) and the aqueous runs (Reference 600), and
      compare the plateau with the Charge tab's leak term. If it's there, the dedoping
      charge is inflated and the cell needs purging. The spectra are not affected.

- [ ] **Cut v0.4.0** — 286 commits since v0.3.1; the gates are in
      [`docs/release-checklist.md`](docs/release-checklist.md). The review of the hardware paths
      (potentiostat runners, `acquire_pitt`, worker) ran 2026-11-14; fix its findings
      below, then merge to `main`.
- [ ] **v0.4.0 review findings** — 8 of 9 FIXED 2026-11-14, each with a fakes test
      (see the CHANGELOG); the `ich_filter()` getter exists (the 2026-10-23 probe read
      it before and after ReadZ, `docs/bench-2026-10-26.md`). Left:
  - [ ] On the rig (Autolab, dummy): a GITT whose trigger edge reaches nothing, without
        touching the cable: set `autolab_dio_mask` to an unused pin (e.g. `0x02`; pin 1
        is the trigger). Since 2026-12-16 expect the cell at 0 A with NO pulse (read
        the current), the "No trigger after 10 s" warning, and the cell off at Abort.
        Put the mask back to `0x01` after.
  - Not fixing for now: Abort can call `Abort()` on an earlier CV's finished Autolab
    procedure (SDK effect unknown). A Gamry GITT `pulse_s` under half a period rounds
    to no pulse.
- [ ] **Second review of the fixes (2026-11-15)** — 8 of 8 FIXED with tests (the last
      two 2026-12-16, see the CHANGELOG). Left, on the rig:
  - Autolab: does `Ei.CellOnOff` read the relay's real state or echo the last write?
    The refusal after a failed cell-off clears only when it reads Off.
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
- [ ] **CV DOS: normalise by absorbance** (the user, 2026-12-14). An option on
      Analysis > CV to divide each CV's DOS by the film's absorbance at a chosen
      wavelength (the pi-pi* band, from the spectrum just before that CV) instead of
      the film volume from thickness x area. For a film that is slowly dissolving or
      degrading, each CV is then scaled by the film still there, and the shapes
      (onset, peak, width) compare across CVs and across films. Say which
      normalisation was used on the plot and in the CSV.
- [ ] **Check the Igor .itx export against the GUI's figures** (the user, 2026-12-13):
      the graph Igor builds from an .itx is not that similar to the matplotlib one.
      By design (`spec_echem/igor_export.py` header) it writes the waves and a bare
      `Display`, leaving styling to Igor. Decide how close it should come (axis labels
      and scaling, colours, markers vs lines, log axes, the residual strip above,
      legend, footnote), then compare a few figure types side by side.
- [ ] **Igor export:** the `resid.` label sits on the trace; populate the legend as
      matplotlib's does; two segments in one experiment never tried; the 721-trace
      spectra graph is slow (display a subset, an image, or open the .h5). Best settled
      by the user styling one graph in Igor and handing over the command history.

## With collaborators

- [ ] **DOS:** v2 with a capacitive baseline (shown on the plot); an absolute energy axis
      (needs a ferrocene calibration in the same electrolyte); a scan-rate series before
      any DOS is trusted.

## Later — wanted, not scheduled

- **v0.5.0: reorganize the Parameters tab into an experiment sequence (planned
  2026-12-16; NOT before v0.4.0 is cut).** Today it is one long page.
  - A tab per experiment type (CV, dope/dedope ladder, PITT, GITT).
  - An ordered sequence of blocks above the tabs, e.g. CV → ladder and/or PITT/GITT →
    CV at the end, so the before/after CVs are on the same film in one run. A single
    experiment is a sequence of one. "Pre-dedope before this" is a box on any block,
    not a block of its own.
  - Several CVs in one run: the CV tab is a table, parameters as columns (E start,
    vertices, rate, cycles, step), one row per CV, each its own segment.
  - Spectra settings are prefilled per row from the run's; the INTERVAL can differ per
    row (1 s on a slow CV, not 0.1 s). Integration time stays run-wide: the dark and
    reference are only valid at the one they were taken at.
  - Files: H5 only for the new features (text output is on its way out; the
    downstream reader gets the export converter). More CVs = more groups in
    `{folder}_cv.h5`, each with its own parameters; a run-level sequence table
    (order, type, file, group, start time) in the metadata.
  - Stage it: CVs + ladder + pre-dedope in any order first; PITT/GITT in a sequence
    after (their own loop and file make them the larger change).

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
