# Release checklist: `gui-dev` → v0.4.0

Written 2026-12-07. `main` is v0.3.1 (2026-09-18); `gui-dev` is 286 commits ahead.
Since then: PITT, GITT, PITT impedance, the Autolab Ei backend, HDF5 output, and the
Analysis tabs (Kinetics, Charge, PITT, GITT, Impedance, Compare). Most of it has run
on hardware; some has run only against the fakes. Tick each item here as it closes;
open work that is not a release gate stays in [`TODO.md`](../TODO.md).

The rule for what blocks: **a release must not lose or corrupt data, and must not
claim more than has been shown.** A feature that works only on fakes can ship if the
release notes and the GUI say so; a known path to a wrong number or a live cell
cannot.

## 1. Decide the scope

- [x] **Freeze `gui-dev`.** Only fixes from here until the tag. (Frozen 2026-12-16.)
- [x] **The `fast-tau-check` branch:** dropped 2026-12-16. The same check went into
      `gui-dev` on 2026-11-14 (`5309dd7`: a fast tau under the sampling interval marks
      the fit NEEDS REVIEW, numbers kept); the branch was redundant.
- [x] **Label what is fakes-only or experimental** in the GUI and the release notes.
      (Done 2026-12-22: "not yet validated" under the plots, "experimental" on the box.)
      Candidates: PITT impedance (Gamry only; amplitude rms vs peak unconfirmed), the
      DOS view (the manual says what is not yet validated; the plot flags NOT AT EQUILIBRIUM), the transmission-line and film
      impedance models (not built). Nothing presented as finished that has not run on
      a rig.

## 2. Close the known safety and correctness items (blockers)

From the v0.4.0 reviews in `TODO.md`:

- [x] **Autolab GITT, first pulse with no E window.** While spectrum 0 waits for its
      trigger nothing reads E, so a first pulse ran its whole length (+ ~1 s)
      unguarded. **Fixed 2026-12-16 (fakes):** the cell opens at 0 A and the first
      pulse starts only once spectrum 0 is back (`gitt_begin`).
- [x] **Autolab cell-off failure after a failed 0 A write:** the error now says
      whether current may still flow, and the next PITT/GITT refuses to start until
      `Ei` reads the cell off (fixed 2026-12-16, fakes). On the rig: does
      `Ei.CellOnOff` read the relay's state or echo the last write?
- [x] **Autolab GITT with a trigger that reaches nothing** (dummy, `autolab_dio_mask`
      on an unused pin): since 2026-12-16 the cell should sit at 0 A with NO pulse,
      the "No trigger after 10 s" warning should appear, and Abort should switch the
      cell off. Put the mask back after. **Rig 2026-12-18 (PGSTAT302N, mask 0x02):**
      cell opened at 0 A, no pulse started, the warning at 10 s, Abort, nothing saved;
      the next run (mask back at 0x01) triggered normally.
- [x] **The 3 test failures in the Win11 base env.** Get their names and output; fix
      or show they are environment-only. 2026-12-17/18: six failed in the 32-bit env
      and five in the 64-bit one; all diagnosed and fixed (see CHANGELOG). The Windows
      font fix for the three width tests is still to be confirmed by a rerun there.
      **64-bit env confirmed 2026-12-18:** 1400 passed, 4 skipped, none failed.
      **32-bit env confirmed 2026-12-22** (Reference 600 PC): 1428 passed, 3 skipped,
      none failed.
- [x] **Gamry `CiivCurve` t = 0 point** (dummy): settles whether the applied pulse
      length is exact or ±1 period. **Exact:** `pulse_s_applied` 10.0 s on every pulse
      (Reference 600, 2026-12-17). The Autolab's Python-timed pulses read 10.05-10.065 s
      (2026-12-18), inside its ±1 tick.

## 3. Tests

- [x] Full suite passes on the Mac. (2026-12-22: 1430 passed, 1 skipped; again at the tag.)
- [x] Full suite passes in **both** Win11 envs: the 32-bit Python 3.7 one (Gamry,
      Python mode) and the 64-bit one (Autolab). Python 3.7 is the one most likely
      to break (grammar, matplotlib fallbacks).
      64-bit (PGSTAT302N PC, matplotlib 3.11.1): passes, 2026-12-18.
      32-bit (Reference 600 PC): passes, 2026-12-22.
- [ ] A fresh clone installs from `requirements.txt` / `setup.py` on each Win11 box,
      with the 32-bit h5py pin, and the GUI starts.
      32-bit (Reference 600 PC): passes, 2026-12-22, vendor libraries included.

## 4. Rig gates: one normal run of each experiment

The v0.3.0 gate was "a normal run ends `Run finished: done.` with every segment ✓";
the same here, per rig and experiment. Back up `config/bench.ini` first.

| Experiment | Reference 600 | PGSTAT302N |
|---|---|---|
| CV + doping/dedoping ladder | [x] 2026-12-17 (dummy) | [x] 2026-11-20 (film) |
| PITT, with return leg and end dedope | [x] 2026-12-17 (dummy) | [x] 2026-12-18 (dummy) |
| GITT (E-window stop reached) | [x] 2026-12-17 (dummy, lower stop) | [x] 2026-12-18 (dummy, upper stop) |
| PITT with impedance | [x] 2026-12-04 (film) | n/a (FRA under repair) |

For each: every segment ✓; spectra cadence on target; steps saved as the run goes,
no `.partial` left; the run log names the build. Real-film runs since 2026-11-20
already cover several cells of this table; tick those from their logs.

- [x] **GITT on a dummy** (series RC, 1 kΩ + 1000 µF): the staircase it should give
      (TODO § GITT on dummies, item 1), on both rigs. Run with 10 kΩ + 100 µF (same
      τ): C = 110 µF, IR 10 mV, a ~90 mV staircase on both rigs (2026-12-17/18); the
      dE/dt rule ended a Randles dummy's relaxations `relaxed` (τ 4.4 s, 2026-12-18).

- [x] **Gamry Abort on a dummy, after the 2026-12-22 change** (cell off before the data is
      read back): the log says "echem kept up to the abort: N points from the recorded
      trace". **Reference 600, 2026-12-22, twice:** cell off at once; 148 and 137 points,
      one per spectrum, in the text and HDF5 files.

## 5. The analysis on the rig PC

- [x] Every Analysis tab opens a real run at the Win11 canvas size with nothing
      clipped: Kinetics, Charge, PITT, GITT (incl. Absorbance), Impedance, Compare.
      Reference 600 PC, 2026-12-17: no sideways scrolling; a saved fit figure's
      footnote overlapped its x label on matplotlib 3.5.3 (fixed, see CHANGELOG).
- [ ] **Charge tab on a fresh run:** every view, the CSV, and a step that genuinely
      fails the 5 τ or drift check.
- [x] **Export:** one exported CSV opened beside its plot on real data. Checked by
      eye on the Reference 600 PC, 2026-12-17: the numbers matched the plot.

## 6. Data format and downstream

- [x] `docs/data-format.md` matches what the writers produce (HDF5 §4–§8: PITT,
      GITT, impedance, film file). Compare one real `_pitt.h5` and `_gitt.h5`
      against it. (2026-12-16: five real files, both rigs; `cutoff_unresolved` and the
      Autolab GITT 0 A start added, a stale "analysis not built" removed.)
- [x] One real-film run read cleanly by the downstream readers
      (`rajgiriUW/specechem_processing`). 2026-12-22, at its `9281209`: complete doping
      ladders from both rigs, text and HDF5, give our numbers exactly (text against
      HDF5 to 3e-8 in absorbance), and its kinetics and banded fits run.
- [ ] **Tell that maintainer: a ladder ended by Abort is refused.** Since 2026-12-15 the
      interrupted step is saved short, and `ended = "aborted"` marks it in the HDF5; the
      readers need steps of equal length. Without the short step the same run reads
      cleanly.
- [ ] The 8-column spectra text files are unchanged from v0.3.1 (golden tests).

## 7. Public-repo vet (the whole release, not just the last commit)

- [x] Grep every file tracked on `gui-dev`, and `git log main..gui-dev` messages,
      for sample identity, people, institutions, serial numbers and usernames in
      paths (the standing pre-commit pattern). (2026-12-16: files clean; the only
      name is the author's own, in the credits and in six older commit messages.)
- [x] No tracked file or folder name encodes a sample.
- [x] Read the CHANGELOG and the manual for meaning, not just words: methods and
      evidence only, nothing about what a sample is or means. (2026-12-16: no sample
      identity; real-film numbers appear only as evidence for a method or a fix. A
      diffusion example that read like a measured value was made generic.)

## 8. Documentation

- [ ] `docs/manual.md` covers every tab and setting that ships; rebuild the PDF
      (`docs/build_manual_pdf.sh`).
- [x] `README.md` front page: what the release does, which rigs, which env for which
      potentiostat, the citation.
- [x] `STATUS.md` brought up to date (2026-12-22).
- [x] `CLAUDE.md`: the test count and any stale "fakes only" lines.
- [x] `docs/sop.md`: the student-facing steps for PITT and GITT (2026-12-22).
- [ ] CHANGELOG `[Unreleased]` → `[0.4.0] — <date>`, with a short summary at the top
      (it is ~670 lines; readers need the headline first) and a "not yet validated on
      hardware" list.

## 9. Cut it

1. Bump `__version__` in `spec_echem/build_info.py` (the single source).
2. Commit; `git merge --no-ff gui-dev` into `main`; tag `v0.4.0`; push both and the tag.
3. GitHub release from the tag, so Zenodo archives it. Wait for the version DOI
   (ingest took ~40 min last time).
4. Put the version DOI in `README.md` and the CHANGELOG; fast-forward `gui-dev` to
   `main`.
5. On both Win11 boxes: back up `config/bench.ini`, pull, confirm the GUI title shows
   `0.4.0`.

## Not gates (stay in TODO)

Richer kinetic models, the transmission-line D, the CV cross-check in Compare, the
Autolab FRA, faster early-step sampling, the hardware charge integrator, current-range
UI moves, the ascii retirement. Each is useful; none makes this release wrong.
