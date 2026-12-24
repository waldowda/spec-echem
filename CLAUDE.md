# spec-echem — Claude Code Project Context

## What This Project Is

`spec-echem` synchronizes electrochemical measurements (Gamry Ref-600 potentiostat) with
UV-Vis spectroscopy (Avantes spectrometers) for spectroelectrochemistry experiments. The system
performs combined measurements during cyclic voltammetry and doping/dedoping cycles, enabling
simultaneous analysis of electrochemical and optical properties — primarily conjugated polymers
and organic mixed ionic-electronic conductors (OMIECs).

The key technical challenge is precise temporal correlation between the two instruments, solved
via hardware triggering — the Gamry's DIGOUT0 output is wired directly to the Avantes trigger input.

**GitHub:** github.com/waldowda/spec-echem — **PUBLIC** (verified via the API 2026-09-14; this line said "private" until then, which was wrong and is exactly the kind of mistake that puts the wrong thing in a commit). Anything written here is world-readable the moment it is pushed, and stays in the history even if the file is deleted. Meeting notes, remarks about named people, machine paths with usernames, and anything unpublished belong outside the repo.  
**Zenodo DOI:** 10.5281/zenodo.17221313 (all versions; resolves to the newest)  
**Status:** Pre-release — API is not stable

### ⚠️ BEFORE ANY COMMIT: check what is going into a PUBLIC repository

The user, 2026-09-15, standing instruction: *"please note in the future to always check what
is going into the public repo for unpublished info / proprietary info."*

Every commit here is world-readable the moment it is pushed, **and stays in history even
if the file is later deleted or renamed**. Renaming does not scrub it. So check BEFORE
writing, not after.

Keep OUT of this repository:

- **Sample identity and composition.** Refer to data by DATE (`the 20250710 reference
  run`), never by a name encoding polymer, blend ratio or electrolyte. Sample work in
  particular is sparse in the literature and plausibly unpublished.
- **Unpublished results and their interpretation.** Method and evidence are fine; what
  the sample *is* and what it *means* are not. See `private-notes/` (a sibling of this
  repo, not inside it).
- **Personal names and institution names in CODE AND DOCS.** Not in comments, not in
  docstrings, not in test names, not attached to quoted requirements. Write the
  requirement, not who asked for it: "Requested: ..." or just the reason. Refer to
  hardware by MODEL NUMBER — `PGSTAT302N`, `AvaSpec-ULS2048L`, `AvaSpec-VRS2048CL-EVO`,
  `Reference 600` — never by institution or owner. A model number carries no identifier
  and is more useful than "the second rig", since behavior differs by model (minimum
  integration time, current ranges, DIO layout). Where the environment is what matters
  rather than the hardware, name that instead: `SpecEchem32`. (The package
  author field in `setup.py` and the module `Author:` line are legitimate attribution
  and stay.) This rule was written and then broken repeatedly in the same session —
  roughly 60 attributions in source and tests before it was caught.
- Serial numbers, machine paths carrying usernames, meeting notes.
- Raw data folders whose NAME describes the sample — the filename is disclosure even
  when the file contents are clean.

`private-notes/` and the datasets under `../tests/` are deliberately OUTSIDE this
repository. Do not move them in, and do not quote their sample-identifying content here.

**The exposure flagged 2026-09-15 is resolved.** The golden data is now
`tests/golden/20250715_run/`, named by date only, after the 2026-11 history rewrite.
`notebooks/SpecEchem Avantes 0.996-20250717.ipynb` was checked by the user on 2026-12-13,
and its name and content are fine.

---

## Repository Layout — the rules a listing won't tell you

- `spec_echem/` is the core package: **NO Qt, NO hardware imports** (the GUI lives in `gui/`).
- `spec_echem/build_info.py` is the SINGLE source of the version; `setup.py` reads it — don't hardcode it.
- `config/defaults.ini` is tracked (lab-wide); `config/bench.ini` is per-rig and git-ignored.
- Hardware is faked in `spec_echem/fakes.py`, so the whole suite runs with no instruments.
- New Python modules go in `spec_echem/`. Notebooks go in `notebooks/`. Gamry files in `gamry/`.

---

## Hardware Architecture

Three coordinated components:

1. **Gamry Reference 600 Potentiostat** — Applies potentials, measures current. Runs
   sequences defined in `.GSequence` files. Uses DIGOUT0 (digital output pin) to send
   trigger pulses.
   **Two Reference units exist — a 600 and a 610. The 600 is the one in use.** Do not
   "correct" `Reference 600` to 610 on encountering the other unit; this is also why the
   docs say *not a 600+*.

2. **Avantes Spectrometer** — Collects UV-Vis spectra. Controlled via the proprietary `avaspec`
   Python module (comes with the Avantes SDK, not pip-installable).

3. **Hardware Triggering** — Gamry's DIGOUT0 output is wired directly to the Avantes hardware
   trigger input. The `avaspec` SDK detects the trigger via `m_Trigger_m_Mode` in `MeasConfigType`.

---

## Dependencies

`avaspec` and `EchemToolkitPy` are vendor modules, NOT pip-installable.

**Multi-machine constraint:** `avaspec` and `EchemToolkitPy` are only present on machines with
vendor hardware physically connected. Code touching these must handle missing imports gracefully
(conditional imports or mock objects).

**avaspec.py setup (Win11 instrument machine):** Copy from
`C:\AvaSpecX64-DLL_9.14.0.0\examples\PyQt5_simple\avaspec.py` to
`C:\Users\<user>\AppData\Local\anaconda3\envs\SpecEchem\Lib\site-packages\avaspec.py`, then make three edits:
1. Comment out `import globals` (unused vestigial import)
2. Comment out `from PyQt5.QtCore import *` (unused vestigial import)
3. Replace the Windows DLL block to use `os.add_dll_directory(r"C:\AvaSpecX64-DLL_9.14.0.0")`
   before the `WinDLL("avaspecx64.dll")` call (fixes relative path failure in Jupyter)

Do NOT copy a fresh SDK file over this without reapplying these three edits.

---

## Key Modules

### `spec_echem/spectrometer.py` — AvantesSpectrometer class

`set_integration_time()` takes **milliseconds**, passed straight to Avantes `m_IntegrationTime` (no conversion; matches the `integration_time_ms` settings key).

### Acquisition pipeline (modularization DONE — the notebook `get_spectra()` is legacy)

An experiment is a list of `Segment`s, run one at a time:

```python
build_segments(settings) -> [Segment(label, data_type, run_number,
                                     num_points, delta_time, trigger, save=True)]

run_one_segment(spec, segment, dark, ref, wavelengths, data_root, added_path,
                abort_event=None, potentiostat=None)
    # -> (absorbance_df, path)  |  (absorbance_df, None) if segment.save is False
    #    None only if aborted before the first spectrum; an abort after that
    #    WRITES what was recorded, the h5 group marked ended="aborted" (2026-12-15)
```

- `acquire_segment()` (`acquisition.py`) does the triggered collection. `measure()` must fire
  `on_armed` **from inside itself, after arming** — an edge raised before the spectrometer is armed
  is silently MISSED. Only spectrum 0 of a segment is hardware-triggered; the rest free-run.
- `segment.save=False` means "run it, write nothing" (the pre-dedoping *discard* option). All three
  writers honor it: the spectra `.txt`, the echem `.txt`, and `ToolkitPotentiostat._write_dta`.
  Discarded segments also never reach `win.results`, so they don't appear in the Data tab.
- The GUI's Run tab builds the segment list and hands it to a worker thread (`gui/workers.py`).

### Version / build identity

`spec_echem.build_id()` → `"0.2.0"` at a tag, `"0.2.0+7.g0f26a7a"` between tags, `.dirty` suffix for
an edited tree, bare version when there's no git. It is written to the **run metadata JSON**
(`spec_echem_version`), the **first line of every run log**, and the **GUI title bar** — so a data
folder can always name the code that produced it.

`__version__` lives ONLY in `spec_echem/build_info.py`; `setup.py` reads it out by regex. Don't add
a second copy.

---

## Data Type Codes

| Code | Experiment | Output Filename |
|------|-----------|-----------------|
| 1 | Cyclic Voltammetry | `CVspectra.txt` |
| 2 | Doping | `spectra(N).txt` |
| 3 | Dedoping | `dedopingspectra(N).txt` |
| 4 | Pre-dedoping | `prededopingspectra(N).txt` |
| 5 | PITT staircase | **HDF5 only**: `{folder}_pitt.h5`, one group per step — no text file of any kind (see `docs/data-format.md` §5) |
| 6 | GITT titration | **HDF5 only**: `{folder}_gitt.h5`, one group per pulse + relaxation (see `docs/data-format.md` §6) |

N = `run_number`. **Note: parentheses in filenames are literal** — `spectra(0).txt` not `spectra_0.txt`.

---

## Output File Format — DO NOT CHANGE

**The authoritative spec is [`docs/data-format.md`](docs/data-format.md)** — spectra files
(8 columns), the Phase 2.5 echem `.txt` files (`CV.txt` / `steps(N).txt` / etc.), the native
`.dta` outputs, and the absorbance pipeline. Downstream analysis tools (`rajgiriUW/specechem_processing`) depend on these
formats; do not change column names, order, separator, or filename conventions without explicit
instruction.

Files are tab-separated, saved under `{data_root}/{added_path}/`
(e.g. `C:\Users\<user>\Documents\specechem_data\20260705_film1\`).

**Downstream analysis repo:** `rajgiriUW/specechem_processing`
(github.com/rajgiriUW/specechem_processing). The spec-echem readers moved there from
`rajgiriUW/OECT_processing` on 2026-11-10; its `read_files.py` reads spec-echem
output files and explicitly depends on the `spectra(N).txt` / `dedopingspectra(N).txt` naming.
`uvvis_h5` reads the §4 HDF5 files; it is handed one path and does not look for
`_pitt.h5` / `_gitt.h5`.

**Known bug, reported against OECT_processing before the move (not spec-echem):** Two commits May 26–27 2026 accidentally
changed `read_files.py` to read `Potential`/`Vf` from spectra files instead of the Gamry steps
files (`WE(1).Potential (V)`). The 8-column spec-echem format is correct — no changes needed.
Fix: in `read_files.py` lines ~76–85, revert `specfiles[0]` back to `stepfiles[0]`. Report it upstream.

**Steps files dependency:** Gamry `.DTA` steps files must be in the same folder as spectra files
for `current_vs_time()` to work. Gamry and spec-echem output directories must match.

---

## Coding Conventions

- Named constants for data types: `DATA_TYPE_CV = 1`, `DATA_TYPE_DOPING = 2`, etc.
- Input validation with descriptive error messages
- Debug output gated behind a `debug` flag
- **Pandas deprecation fix:** use `df[df.columns[i]] = newvals` not `df.iloc[:, i] = newvals`
- Preserve exact numerical behavior when refactoring — output format must not change
- Hardware-dependent imports must be conditional (handle `ImportError` gracefully)

---

## Planned Work / Active Migration

### Gamry ToolkitPy Migration — IMPLEMENTED (Phase 2), hardware-validated 2026-07-04
All-Python Gamry control via `EchemToolkitPy` (`toolkitpy`) is implemented in
`spec_echem/potentiostat.py` and selectable at runtime alongside the original manual `.GSequence`
workflow.

- **Two modes, one seam:** `ExternalPotentiostat` (human starts a `.GSequence`; byte-identical to
  Phase 1) vs `ToolkitPotentiostat` (Python drives the Gamry and fires DIGOUT0 itself). Both run the
  SAME recipe from `build_segments()` — they differ only in *who starts the Gamry*. The guarded
  `import toolkitpy` auto-forces External mode where the 32-bit stack is absent.
- **Trigger unchanged (and never GPIO):** Gamry DIGOUT0 is wired directly to the Avantes hardware
  trigger input. The DIGOUT0 edge is raised only AFTER the spectrometer is armed (`AVS_Measure`),
  matching the proven legacy ordering.
- **Phase 2.5 — echem capture (2026-07-05):** `ToolkitPotentiostat` runs the Gamry on a **dedicated
  per-segment thread** (owns a fresh toolkitpy session end to end), synced to the spectrometer via an
  `armed` event; `finish()` joins it and hands `acq_data()` to `write_echem_file()` (clean `.txt`) and
  `print_default_dta_file` (native `.dta` in `dta/`). **Root-cause gotcha:** the toolkitpy signal
  object must be kept alive (a live Python ref) through `run()` and the poll loop — a dropped local is
  GC'd immediately and the curve runs an empty/degenerate waveform (0 data). Open follow-up: with the
  signal kept alive, whether the dedicated-thread machinery is still necessary is unconfirmed —
  candidate simplification.
- **⚠️ The I/E range was never set until 2026-09-25 — read
  [`docs/gamry-current-range-2026-09-25.md`](docs/gamry-current-range-2026-09-25.md).**
  `initialize_pstat()` configured nine hardware parameters and not the current range, so
  every Python-mode run sat on the instrument's power-up range, **`IERange 11` = 600 mA**,
  while measuring microamps. On a 10 kΩ dummy that is a +35 µA offset at 0 V and ~2.7 µA of
  noise on a ±50 µA sweep; on the 20260709/20260710 film runs it is 1.0–2.0 µA of noise
  against settled currents of 1–26 µA. **No overload flag fires** — nothing was overloaded,
  the range was just far too coarse. External mode was never affected (Framework sets a
  range rather than inheriting one). NOTE the 20260616 External files are NOT usable as
  evidence about auto-ranging — all 171 points carry overload bits and Vf sits at
  −2.0 to −2.6 V, i.e. an open cell. Now `gamry_current_range` (default **6 mA**, a
  deliberate fixed range like the Autolab's — auto-ranging is offered but marked, since
  Gamry documents it as unsuitable above 1 point/s and we sample at 10) with a
  Parameters-tab dropdown. **Every segment logs the range, the peak current it saw, and
  a finer range if one would fit**, so one test run tells you what a sample wants. An
  overload WARNS and never stops a run or discards a point.
  Treat settled currents from Python-mode runs before this date as not quantitatively
  trustworthy — same conclusion as the Autolab's `CR09_10mA`, same cause.
- **Status:** `toolkitpy` is 32-bit Python only; Gamry's 64-bit version is delayed to
  January 2027 at the earliest (heard 2026-12-22; historically late). Plan around 32-bit until further notice. External mode stays the default + fallback.
- **Architecture gate PASSED (2026-06-18):** in one 32-bit env (`SpecEchem32`, Python 3.7.13),
  `toolkitpy 7.11.0` and `avaspec` both import and the spectrometer measures — so Phase 2 is a single
  32-bit app driving both instruments (no two-process split).
- **Validated on hardware (SpecEchem32, 2026-07-03/04):** all four segment types (CV + doping +
  dedoping + pre-dedoping) run in Python mode with golden 8-column output; the trigger handshake was
  confirmed via `examples/diag_trigger_timing.py` and `examples/bench_coacquire.py`.
- **A CV's current is sampled over the LAST 20% of each staircase step (measured on the
  Reference 600, 2026-12-22), so slow CVs read low in charge and DOS.** It cannot be
  changed from Python: `signal.acq_ctrl()`, `signal.set_acq_ctrl()` and
  `signal_set_sampling_mode()` each crash the process (access violation, toolkitpy
  7.11.0; the two setters in every order tried). Do not call them. A smaller step catches more (1 mV: 79%
  on a dummy where 10 mV read 1%). Probe: `examples/probe_gamry_cv_sampling.py`; its
  `--oversample` (a `signal_array2` staircase, 0.1 s readings averaged per step) reads the
  whole step, 107% on the dummy, but the CV code does not do this yet.
- **A toolkitpy curve hands back only its last (size - 1000) points** (`_extra_buffer` in
  the vendor's `toolkitcurves.py`; a size under 2000 is raised to 2000). Build a curve for
  the points expected + 1000, or keep to 1000 at most, as `GAMRY_CURVE_MAX_POINTS` does.
- **Unchanged:** the Avantes interface and the output format.

### GUI
Planned instrument control GUI to replace the Jupyter notebook workflow.

- **Which env runs the GUI — it depends on the potentiostat, and getting it wrong is silent.**
  This bullet used to say "the GUI talks ONLY to `avaspec`, so run it in the 64-bit `SpecEchem`
  env". That predates Python Gamry mode and contradicts the Phase 2 bullet below; it cost a
  session on 2026-09-25.

  | Potentiostat | Env | Why |
  |---|---|---|
  | **Gamry, Python mode** | **32-bit `SpecEchem32`** (3.7.13) | `toolkitpy` is 32-bit ONLY. It does not exist in the 64-bit env. |
  | **Autolab** | 64-bit `SpecEchem` (3.13) | The Autolab SDK is happy at 64-bit. |
  | **External (either rig)** | Either | Nothing Python-side talks to the potentiostat. |

  **The failure mode:** in the wrong env the "Python — drive the Gamry from here" radio is
  simply greyed out, and it reads as the Gamry being unplugged or broken. It is not — the
  radio is gated on `import toolkitpy` succeeding and knows nothing about the instrument.
  Hover the radio for the import error, or read the launch banner in the app log
  (`{data_root}/logs/spec-echem.log`), which records Python version, bitness and env.

  `conda activate SpecEchem32; python -m gui`. 32-bit PyQt5 install notes are in the Phase 2
  bullet below.
- **Phase 2 (EchemToolkitPy integration, CURRENT until Gamry ships 64-bit, 2027 at the earliest):** GUI runs in
  the **32-bit `SpecEchem32`** env (Python 3.7.13) to call `toolkitpy`. 32-bit PyQt5 is SOLVED —
  install with `pip install --only-binary=:all: "PyQt5==5.15.2" "PyQt5-sip==12.11.0"` (5.15.2 is the
  last self-contained release with a 32-bit win32 wheel that bundles Qt; newer PyQt5 pulls `PyQt5-Qt5`,
  which has no 32-bit wheel). Also needs qtpy/matplotlib/pandas. Python potentiostat control is
  implemented + hardware-validated in this env.
- **Triggering stays Gamry-in-charge / Avantes-listening** — Gamry DIGOUT0 wired to the Avantes
  hardware trigger input. This arrangement is kept through the EchemToolkitPy migration.
- **Doping-potential fields are mode-dependent:** in **External mode** they are documentation-only
  (the `.GSequence` holds the real potentials) and are labeled "recorded for reference"; in **Python
  mode** they DRIVE the run — `ToolkitPotentiostat` applies `doping_potential_start + run_number*step`,
  `dedoping_potential`, `prededoping_potential`, and the CV vertices (`cv_initial_v` / `cv_limit1_v` /
  `cv_limit2_v` / `cv_final_v`). Saved to the run metadata JSON in both modes.
- **Logging:** one log file per run, named to match data folder and saved alongside data:
  `specechem_data/YYYYMMDD_Name/YYYYMMDD_Name.log`. DEBUG to file, INFO to UI status log.
- **Stop vs Abort:** Stop finishes current acquisition cleanly; Abort is immediate (confirm dialog).
  NOTE: Abort must check `abort_event` inside the spectrometer measure poll loop, not just the
  acquisition loop — otherwise Abort won't respond while blocked waiting for a trigger (the most
  common wait state). `threading.Event` is stdlib, so this doesn't violate the no-Qt-in-core rule.
- **Run metadata:** `write_run_metadata()` writes `{folder}/{folder}_metadata.json` at run start —
  `spec_echem_version` (the build id), sample name, electrolyte, notes, and a full settings snapshot,
  making each data folder self-documenting.
- GUI design rationale (binding, plotting library, layout, threading pattern) is in `gui/CLAUDE.md`.

### More than one Gamry on one PC (2026-10-09)

A Reference 600 and an Interface 1010E can both be on USB. `tkp.Pstat("PSTAT")` alone
is documented for ONE instrument, so every driver path goes through
`open_gamry_pstat(section)`. Connect asks which one in a popup when more than one is
found (`list_gamry_instruments()`: `tkp.enum_sections()` -- **initialise the toolkit
first, or the process dies silently** -- plus each one's label). The choice is window
state (`MainWindow.gamry_section`), written into the settings at every collect, so
Load Settings cannot drop it; none chosen with several connected is an ERROR. The
1010E reports IERange 4..12 = 10 nA..1 A in decades, so ranges and advice always come
from the instrument's own ladder. **The Avantes trigger is wired to ONE Gamry's
DIGOUT0**; a run on the other gets no spectra and warns after 10 s. Both use the same
15-pin connector and pins (7 = Digital Out 0, 6 = ground; `docs/sop.md` §2.1), so one
cable fits either, but the 1010's pin 6 is EARTH (the 600's is isolated) and its
output is CMOS. The 1010E triggered every segment (2026-10-17) but shows a ~3.36 Hz
(aliased) ~80-114 nA component on the CURRENT that the 600 does not -- TODO backlog.

### PITT staircase (data type 5) — runs on both rigs (2026-10-05)

`spec_echem/pitt.py` (plan, step-end rule, cadence), `acquisition.acquire_pitt` (one
loop, cell held on throughout), `data.write_pitt_h5` (HDF5 only, a group per step).
- **Autolab:** the Ei setpoint is rewritten with the cell on. A cutoff below one
  count of the range (`AUTOLAB_COUNT_FRACTION`) is never judged met.
- **Gamry:** ONE CURVE PER STEP on a dedicated thread (`_GamryPittRunner`). Direct
  `measure_v`/`measure_i` take ~176 ms each; StopAt ends a whole array2 curve and
  `m_step` ignores it, so neither built-in staircase can end a step early. The cell
  stays on between curves. `pitt_sample()` must NEVER wait for a point. The saved
  echem is the instrument's own points, not the loop's samples.
- **Each step is shown as it ENDS (2026-10-17):** `on_step_done` holds the setpoint
  until the GUI has drawn (<= 5 s), sampling current every tick and taking NO spectra,
  so the draw never lands mid-step and the step's charge has no gap. Recorded as
  `display_wait_s` (188-406 ms on the rig). Never draw mid-step. The live plot reads
  the worker's `pitt_record` (`pitt_live`), not `live_data()`.
- **The peak counts only SETTLED samples (2026-10-19, `pitt_peak_settled`):** a sample
  before the measured E is within 0.5 mV of the setpoint, or within 0.3 mV of the last
  sample, is saved but left out of the peak -- on the PGSTAT302N the first sample sat on
  the charging spike and set a 3x peak. Do not use one setpoint tolerance alone: the
  Reference 600 settles a steady +1.4 mV off. The cutoff ended steps on hardware the
  same day (Autolab); not yet seen on a Gamry.
- **The cutoff is OPT-IN (2026-10-19, `pitt_cutoff_enabled`, default False):** off,
  every step is a fixed hold of `pitt_max_hold_s` ending `fixed` (no 'did not settle'
  warning). Test helpers that exercise the cutoff must set it True.
- **PITT analysis (2026-11-17):** `spec_echem/pitt_analysis.py` + the Analysis tab's
  PITT tab (`gui/tabs/titration_panel.py`; named Titration until 2026-11-21). E is the MEASURED tail mean, never
  the setpoint; background = the step's own tail current (constant), far bound = a
  ramp from the previous step's; Q_head is its own column, never in dQ_u; an
  impedance concern goes in `Z_concerns`, never on the step's dQ. Not built: the
  transmission-line step fit (D), impedance film models, the cross-check.
- **GITT analysis (2026-11-20):** `spec_echem/gitt_analysis.py` + the Analysis
  tab's GITT tab (`gui/tabs/gitt_panel.py`). Per pulse: q (measured, whole step) vs q_set, E_relaxed (tail) + drift, R_off
  (last pulse sample carried along the pulse slope to `pulse_s_applied`, else R reads
  low), C = q/dE_s, leak = -C dE/dt beside C (C_leak, never folded in), dE/dsqrt(t)
  + R2, Weppner-Huggins D with a tau << L^2/D check. Time is the step's own clock
  (pulse starts at 0), not re-zeroed. First real film (20261120, 150 nm, 10 s
  pulses): every D flagged invalid (tau ~ L^2/D); shorter pulses needed.
- **Every-step views (2026-11-20):** `spec_echem/staircase_views.py` (data, no Qt) +
  `gui/tabs/staircase_draw.py`, used by both the PITT and GITT tabs. Timeline uses
  echem `time_potentiostat` (the run's clock). The PITT overlay plots |I|, NOT
  |I - I_ss| (that crosses zero in the tail and wrecks the log axis). Tests that click
  every Analysis Export button must skip the charge/titration/gitt panels' buttons,
  or the real dialog opens and the suite hangs.

### GITT (data type 6) — built 2026-10-29; run on real films on both rigs (2026-11-20, 2026-12-04)

The probe results it rests on (both Gamrys, the Autolab, impedance too):
[`docs/bench-2026-10-26.md`](docs/bench-2026-10-26.md).

`spec_echem/gitt.py`; runs through `acquire_pitt(..., kind="gitt")`, so PITT fixes
reach it. One step = a pulse + its 0 A relaxation (cell on), so the display hold at a
step's end is always at 0 A — never hold mid-pulse.
- **Gamry:** `_GamryGittRunner`, one `CiivCurve` per step built as `[I] x n` then
  `[0 A]`, so the INSTRUMENT times the pulse. Its StopAt on E ends a pulse;
  `ChronoCurve`'s does not. The DAC is zeroed before cell-on. The range is chosen as
  3 x |I|, not `gamry_current_range`.
- **Autolab:** Ei GALVANOSTATIC, so `Setpoint` is in amps. The cell opens at 0 A and
  the first pulse starts at `gitt_begin()`, once spectrum 0 is back (2026-12-16:
  nothing reads E during that wait). The first `pitt_sample()`
  at or after `pulse_s` writes 0 A (Python timing, ±1 tick). A failed cell-off sets
  `_cell_left_on`; the next PITT/GITT refuses until `Ei.CellOnOff` reads Off. `pitt_end()` restores
  potentiostatic. The E window is Python's only. The range comes from the pulse
  (`gitt_autolab_range`).
- **The E window ENDS THE RUN** (`e_limit`), as does the driver's `gitt_e_stopped()`.

### ER-EIS: an impedance sweep inside a PITT — built 2026-11-12; run on a real film on the Reference 600 (2026-12-04); Gamry only for now

A box on the PITT (`pitt_eis_enabled`), not a staircase or file of its own (folded in
the same day; data type 7 is unused). `spec_echem/ereis.py` says which steps sweep
(`ereis_sweep_steps`: every `pitt_eis_every_n`-th potential from the start, return leg
included, never the dedope). In `acquire_pitt`, once a swept step's hold ends normally,
`_sweep` runs at the same DC potential, cell on, spectra at `pitt_slow_interval_s`.
Impedance goes into `{folder}_pitt.h5` as `impedance/` in each swept step (§8).
Gamry-only is TEMPORARY: the Autolab's FRA32M is under repair; add an Autolab driver
(`ereis_prepare/sweep_start/poll/sweep_done/sweep_cancel`) once NOVA's TestFRA passes.
- **Gamry:** `_GamryEreisRunner` stops the hold curve, runs ReadZ per frequency on the
  curve thread (the base runner's `_service` hook), then restarts the hold at the same
  potential. **ReadZ leaves ie_range and the I filter moved; `_restore` puts them back
  and reads ie_range back, and RAISES (ending the run) if it cannot.** Never start a
  hold curve before that restore. **ReadZ holds the DC at the potentiostat's
  `set_voltage`, NOT `set_vdc`** (an estimate): set it to the step's potential before
  every sweep, or the sweep runs at the first step's potential (2026-12-04: it did, and
  dedoped a film each sweep). ReadZ.measure() blocks: Stop and Abort wait for the
  frequency in hand (up to ~30 s at 0.1 Hz) before the cell goes off.
- A swept step's echem has a gap the length of its sweep; its dQ belongs to t <= hold_s.
- **An error never costs the collected steps (2026-11-14):** `acquire_pitt` closes the
  step in hand as `error` (a sweep as `sweep_end = error`) and re-raises; the runner
  writes the h5 (root `pitt_error`/`gitt_error`) and then re-raises. A Gamry curve
  thread that will not stop (Abort mid-ReadZ) is reported as lost, and every later Gamry
  start refuses until it has ended. On the Autolab a GITT pulse is cut if the
  spectrometer wait runs `GITT_PULSE_GRACE_S` past its end (`_PulseGuard`).
- The amplitude's units (rms vs peak) are unconfirmed; vmod/imod are saved to settle it.
- **Analysis (`spec_echem/impedance.py`, first part):** use C'(w) = Im[1/(Z - Rs)]/w,
  NEVER -1/(w Z'') (it diverges with any DC path), `zfreq` not `frequency_set`, and
  rows with `ok`. C' at the lowest frequency is a lower bound until the plateau test
  passes. The film fits and the PITT side wait on real film data.

### Metrohm / Autolab rig — Python drives it; chrono runs from `Ei` (2026-09-09)

**Read [`docs/bench-2026-09-11.md`](docs/bench-2026-09-11.md) first** (the first film
data), then [`bench-2026-09-09.md`](docs/bench-2026-09-09.md) (where `Ei` mode and the
timing came from). Headlines:

- **Validated on real samples 2026-09-11.** Four test-film runs; the timing measured on a
  resistor held unchanged on films, and nothing needed changing to run one.
- **The current range wants dropping to `CR10_1mA`.** Every film run used `CR09_10mA`
  and nothing exceeded 625 µA; that range has a MEASURED +1.6 µA zero offset, which is
  10–100% of the settled currents those runs recorded.
- **Every CV flags an overload and none of them clip.** `autolab_current_range` does not
  apply to a CV — it runs the procedure, which auto-ranges. Unresolved; see §4 there.

- **Two backends for a chrono hold**, chosen by `autolab_ca_mode`:
  - `procedure` — loads the `.nox` for every segment.
  - `ei` (default since 2026-11-20, with `autolab_wait_s = 0`) — Python writes Mode/CurrentRange/Setpoint while the cell is still OPEN, then
    cell ON → trigger edge → samples `Ei` itself. **No procedure is loaded.** CV always
    keeps the procedure; the staircase is a real waveform worth the instrument generating.
  Both used to default to the stock template (procedure, 5 s FHWait at the doping
  potential before recording) and were fixed only in one rig's bench.ini; a reclone
  that deleted the file lost the first 5 s of every hold (2026-11-20).
- **Why `ei` exists:** `Measure()` hands control to the `.nox`, which walks
  `FHGetSetValues → FHSetSetpointPotential → FHSwitchCell` before `FHLevel` records.
  MEASURED ~0.93 s, and it is a sum of per-command overheads (one command ≈ 0.23 s), so
  no parameter shortens it — `FHWait=0` and `UseFastOptions` both changed nothing.
  `ei` gets cell-on → edge to **19–30 ms** and → first sample to **85–125 ms**.
- **`Ei.Current` IS NOT LIVE.** It, `Ei.Potential` and the overload flags hold whatever
  `Ei.Sampler.Sample()` last loaded. Call `sample_ei(inst)` BEFORE any read — `pump()`
  does. Without it a run records one identical row forever and looks entirely normal
  (that was `20260909_test11`). `fakes._FakeEi` models the latch on purpose; set
  `true_potential`/`true_current` in tests, not `Potential`/`Current`.
- **Never verify a hardware value at `1e-9`.** Procedure parameters are software values
  and round-trip exactly; `Ei.Setpoint` is a DAC and snaps (55 µV). See
  `AUTOLAB_SETPOINT_TOL_V`.
- **The trigger is pin 1** (`autolab_dio_mask = 1`) of `DioPortsP1[0]` = `Port_A`.
  `Port_C_Upper`/`Port_C_Lower` are the NIBBLES of `Port_C`, so a different port index is
  not automatically an independent line.
- **`Interval time in µs` is a vendor mislabel** — MICRO SIGN U+00B5, and the value is in
  SECONDS. Do not "fix" it into a 10⁶ scaling bug.
- **Timing is measured, not inferred.** Every segment logs `timing, from cell ON:` with
  the cell-on / edge / spectrum-0 marks and `EDGE -> spectrum 0`, which is what proves the
  Avantes is genuinely gated on the pulse (+30–34 ms = its own exposure).

### Metrohm / Autolab rig — bring-up, findings in `docs/metrohm-rig-status.md`
spec-echem was brought up on a Metrohm-Autolab rig (Autolab **PGSTAT302N** + AvaSpec-**ULS2048L**,
2026-08-28). **Read [`docs/metrohm-rig-status.md`](docs/metrohm-rig-status.md)** — it is the
cross-session handoff. Headlines: the Autolab connects under **64-bit** Python (no 32/64-bit split,
unlike Gamry); the SDK 2.1 **does** expose digital I/O (`Instrument.Dio`) plus `Ei` / `LoadProcedure`
/ `Sampler`; and the DIO→Avantes hardware trigger works from one Python process
(`examples/query_avantes_trigger.py`). So a Python-driven Autolab backend in `potentiostat.py` (the
analogue of `ToolkitPotentiostat`) is the recommended direction. **That backend now exists
and is hardware-validated — see the section above.** Open item there: the calibrated
pixel window (`CAL_START_PX`/`CAL_STOP_PX` in `spectrometer.py`) is hardcoded for the original
VRS2048CL-EVO. **Closed 2026-09-04 as not worth changing:** measured with the lamp on, this
ULS2048L has 66 counts of signal above its floor at 1100 nm, 17 at the 1123.7 nm edge and 0 past
1150 — silicon QE ends by ~1050 nm, so the existing window already reaches past usable signal.
>1100 nm needs an InGaAs detector, not a config change. See `docs/bench-2026-09-04.md`.

### Settings: two layers, don't confuse them
- **Experiment settings** (`settings.py`, `DEFAULT_SETTINGS`) — *this run*: sample, folder, CV
  vertices, potentials. Saved/loaded as JSON from the Parameters tab.
- **Bench defaults** (`bench.py`, `config/*.ini`) — *this rig*: integration time, scan averages,
  wavelength window, linearity ramp, `data_root`, `potentiostat_mode`. `config/defaults.ini` is
  tracked and lab-wide; `config/bench.ini` is per-machine and gitignored ("Save as defaults").
  Precedence: code defaults → lab defaults → this machine → an explicitly loaded experiment JSON,
  EXCEPT the rig keys (`bench.RIG_KEYS` = the `[bench]` + `[autolab]` sections, current range
  included): a loaded JSON never overrides those, and a popup + app log lists any it ignored
  (since 2026-11-20; an old file had brought back procedure mode with the 5 s wait).
  `data_root` and `potentiostat_mode` are deliberately ABSENT from the tracked file (machine-specific).

### ⚠️ The software raises concerns; the SCIENTIST decides

The user, 2026-09-15, standing principle: *"the scientist should have results and make
decisions and not have the software make decisions about whether the user should see
data or fits to data."*

Never withhold a result. A check that objects to a fit raises a **concern**, visibly,
next to the number — it does not delete the number, blank the cell, or leave a gap on a
plot. This has been got wrong twice: once by drawing the curve but hiding every
parameter, and once by plotting NaN on the ladder where a rejected fit belonged.

The vocabulary matters and is deliberate:

- **`did_not_converge`** — no parameters exist. "FIT DID NOT CONVERGE". A statement of
  fact: there is nothing to show. The only case where nothing is displayed.
- **`needs_review`** — converged, but a physical check objected. "NEEDS REVIEW", amber,
  never "FAILED". The curve is drawn dashed, every parameter is in the legend with the
  reason beside it, the table shows `? <value>`, and the ladder plots the point ringed.
- **`ok`** means "passed the checks". It must NOT gate whether numbers are available —
  that conflation is what caused both regressions.

### In-GUI analysis (Tab 5) — DONE and validated on real data 2026-09-14

Fitting after a run: `spec_echem/analysis.py` holds the maths (no Qt, no hardware) and
`gui/tabs/analysis_tab.py` the view. **Read [`docs/analysis-design.md`](docs/analysis-design.md)**
— it carries the design, what real data changed, and the planned CV density-of-states view.

- **`auto_wavelengths` returns `(grows, bleaches)`, NOT `(polaron, pi)`.** Which is which
  depends on the segment: doping grows the polaron, dedoping decays it while π–π*
  recovers. Always go through `analysis.probe_wavelength(…, doping=…)` — the first copy
  of that logic lived in one tab only and the other quietly followed the wrong band.
- **Pixels below `ANALYSIS_WL_MIN` (410 nm) never win band selection**, nor do pixels
  whose change is under 10× their own noise. MEASURED: 416 counts at 381 nm against
  41250 at 780 nm, and the blue edge was beating the real polaron on every segment.
- **A fit's time zero is the TRIGGER (segment t = 0), never the window start** (2026-11-14):
  the window chooses points only. Anchoring at the window start made biexp/stretched <tau>
  depend on the start chosen (+30% at 1 s).
- **Fits are bounded**: τ > 0, 0 < β ≤ 1 (above 1 is a *compressed* exponential),
  β ≥ 0.05 (⟨τ⟩ = (τ/β)·Γ(1/β) overflows past 1/β ≈ 170), and τ < 10× the fitted window.
- **Segment potentials come from the DATA**, via `MainWindow.segment_potential()` →
  `gamry_data.measured_potential()` (median of `WE(1).Potential`), falling back to the
  loaded run's own metadata. Never from the live Parameters tab: that mislabeled a
  +0.700 V segment as "+0.400 V".
- **`plot_canvas` carries matplotlib-version fallbacks** (`_set_layout`, the colormap
  lookup) because SpecEchem32 is Python 3.7. Do not "simplify" them away until that env
  is gone — `set_layout_engine` (3.6+) crashed the GUI at startup there.

### Known gaps (see TODO.md)
- **`gui/` coverage — no longer the gap it was.** 1434 tests total (1433 pass, 1 skip; counted 2026-12-22);
  `tests/test_gui_layout.py` alone holds 249 and `tests/test_dark_save.py` another 3, both
  headless via `QT_QPA_PLATFORM=offscreen`. This line read "165 total, exactly 4 touch `gui/`"
  until 2026-09-24, which was badly stale — recount before quoting it. The reason the coverage
  was built still stands: every bug in the 0.2.0 cycle lived in GUI wiring and the core suite
  passed through all of them. Qt-dependent tests must `pytest.importorskip("qtpy")` — the suite
  has to keep running in environments with no Qt.
  A `window` fixture must `deleteLater()` its MainWindow, not just close it: closed
  windows piled up and the app-wide style-switch test segfaulted (2026-11-21).
- **The live-CV wedge fix is confirmed on the rig (2026-09-25).** Read
  [`docs/bench-2026-09-25.md`](docs/bench-2026-09-25.md) first. **Between segments the
  worker waits for the GUI to finish drawing** (Python-driven modes only, cell off).
  Without it, the redraw of the previous segment held the GIL during the next one's first
  ~2 s, the doping transient, and left 260-463 ms spectra gaps. Do not remove the wait
  to save time.
- **The trigger cable's build** (connector, pinout, shielding) is undocumented — only its endpoints.

---

## Citation

```
Waldow, D. (2026). spec-echem: Spectroelectrochemistry instrument control system.
Zenodo. https://doi.org/10.5281/zenodo.17221313
```
