# Output File Format — DO NOT CHANGE

This file is the authoritative specification for every data file spec-echem writes.
Downstream analysis tools (`rajgiriUW/specechem_processing`, which took over the readers
from `rajgiriUW/OECT_processing` on 2026-11-10) depend on these formats. **Do not
change column names, order, separator, or filename conventions without explicit instruction.**

All files are **tab-separated**, written under the run folder:

```
{data_root}/{added_path}/            e.g.  .../specechem_data/20260705_film1/
```

where `added_path` has the form `YYYYMMDD_Description`.

Each experiment segment produces a **spectra** file (always) and, in Python mode, a matching
**echem** file (current/potential from the Gamry). External mode writes only spectra; the
Gamry Framework writes its own `.DTA`, converted separately by
`notebooks/gamry_dta_conversion.ipynb`.

**The exceptions are a PITT staircase ([§5](#5-pitt-staircase--hdf5-only)) and a GITT
([§6](#6-gitt-titration--hdf5-only)), which write HDF5 only** — no spectra or echem text
file of any kind.

---

## 1. Spectra files (optical, UV-Vis)

| Data type | Filename |
|-----------|----------|
| Cyclic voltammetry | `CVspectra.txt` |
| Doping | `spectra(N).txt` |
| Dedoping | `dedopingspectra(N).txt` |
| Pre-dedoping | `prededopingspectra(N).txt` |

`N` = `run_number` (cycle counter). **Parentheses in filenames are literal** —
`spectra(0).txt`, not `spectra_0.txt`.

**8 columns:**

| # | Header | Content | Notes |
|---|--------|---------|-------|
| 1 | Wavelength (nm) | Wavelength calibration | Same for every time point |
| 2 | Absorbance | Calculated absorbance | A = −log₁₀((Sample − Dark) / (Ref − Dark)) |
| 3 | Column 3 (a. u.) | Dark spectrum | Only for time_point == 0; empty otherwise |
| 4 | Column 4 (a. u.) | Reference spectrum | Only for time_point == 0; empty otherwise |
| 5 | Measured value (a.u.) | Raw intensity | Direct spectrometer output |
| 6 | `Spectrum number` **or** `Index` | Integer index | Sequential across all time points. **The header differs by file type** — see the note below |
| 7 | Time (s) | Absolute timestamp | Seconds since acquisition start |
| 8 | Corrected time (s) | Relative timestamp | Time relative to first spectrum in step |

**Column 6's header is not the same in every file.** `spectra(N).txt` (doping,
`DATA_TYPE_DOPING`) writes **`Spectrum number`**; `CVspectra.txt`,
`dedopingspectra(N).txt` and `prededopingspectra(N).txt` all write **`Index`**. The
column's contents are identical either way — a sequential integer — and this is
deliberate rather than a defect (`spec_echem/data.py`, `col6_name`), inherited from the
notebook-era output that downstream analysis already reads. It is recorded here because
this file is the authority a reader would be written against, and reading column 6 by
NAME rather than by position will silently miss three of the four file types.

**Absorbance calculation pipeline:**

```
raw spectra (wavelength_pixels × num_time_points)
    → transmittance = (spectra - dark) / (ref - dark)
    → absorbance = -1 * np.log10(transmittance)
    → absorb3_df = pd.DataFrame(absorb3)
    → absorb4 = absorb3_df.T
    → absorb5 = absorb4.set_index(wavelengths)
    → absorb6 = absorb5.T  →  absorb6.index = timeStamp_diff
    → absorb7 = absorb6.T  ← this is what gets written to file
```

---

## 2. Echem files (current/potential, Python mode only)

Added in Phase 2.5. When Python drives the Gamry (`ToolkitPotentiostat`), the
current/potential returned by `curve.acq_data()` is written next to the spectra file. Written
by `spec_echem/data.py:write_echem_file`; the column contract is defined by
`CV_COLUMNS` / `CHRONO_COLUMNS` in `spec_echem/gamry_data.py`.

Timestamps are **not** copied from the spectra file — they come from the potentiostat's own
clock (the two instruments are synchronized in hardware, not by shared timestamps).

### 2a. Cyclic voltammetry — `CV.txt`

**2 columns**, all points, cycles concatenated into one series (the `cycle` field from the
device is available but not split out):

| # | Header |
|---|--------|
| 1 | `WE(1).Potential (V)` |
| 2 | `WE(1).Current (A)` |

### 2b. Chrono holds — `steps(N).txt` / `dedoping(N).txt` / `prededoping(N).txt`

| Data type | Filename |
|-----------|----------|
| Doping | `steps(N).txt` |
| Dedoping | `dedoping(N).txt` |
| Pre-dedoping | `prededoping(N).txt` |

**5 columns:**

| # | Header | Content |
|---|--------|---------|
| 1 | `Time (s)` | Device time − time[0] (starts at 0) |
| 2 | `Corrected time (s)` | Same as column 1 (starts at 0) |
| 3 | `WE(1).Potential (V)` | Potential |
| 4 | `WE(1).Current (A)` | Current |
| 5 | `Index` | Integer 0 .. n−1 |

**Note on `Time (s)`:** the legacy `.DTA` converter set `Time = Corrected + 100`. That `+100`
offset is **dropped** here — verified against `OECT_processing/.../uvvis.py`
(`current_vs_time`), which reads step files by column *name* and only uses `Corrected time (s)`
and `WE(1).Current (A)`; `Time (s)` is never referenced. Both time columns therefore start at 0.
The column is kept present because spec-echem's own reader (`read_chrono`) requires all 5.

### 2c. Native Gamry `.dta` (optional, on by default)

When `save_dta` is true (default), a genuine Gamry `.DTA` is also written via
`tkp.print_default_dta_file`, into a **`dta/` subfolder** of the run folder:

```
{data_root}/{added_path}/dta/CV.dta
                             /steps(N).dta
                             /dedoping(N).dta
                             /prededoping(N).dta
```

Lowercase `.dta` matches the toolkitpy convention. These open directly in Gamry Echem Analyst
and are for archival / cross-check; the clean `.txt` files above are the analysis interface.

---

## 4. HDF5 files — written IN ADDITION, never instead

Since 2026-09-29 a run also writes HDF5 beside the ascii. **The 8-column format above is
unchanged and remains the authority**: downstream analysis depends on those names, so the
text files are still the source of truth. The H5 is additive and best-effort — if `h5py`
is missing or a write fails, the run and the ascii are unaffected and the run log says so.

Why: a 14-segment run is ~645 MB of ascii, because every wavelength is reprinted for every
time point. Measured on a real CV (1261 wavelengths × 721 spectra): **83.6 MB of ascii
becomes 7.3 MB of HDF5**, and it carries strictly more.

### Four files per run, one per segment type

```
{folder}/{folder}_cv.h5
         {folder}_prededoping.h5
         {folder}_doping.h5            all doping cycles
         {folder}_dedoping.h5          all dedoping cycles
```

Cycles are groups **keyed by cycle number**, never by potential: a potential repeats —
every dedoping step shares one — the ladder need not be monotonic, and a chronoamperometry
scheme need not be an ordered ladder at all. Potential is an *attribute* of a cycle, never
its address.

### Layout

```
/ (root) attrs
    schema_version   "1"
    run_id           the run folder name
    data_type        1/2/3/4          data_type_name   "CV" | "Doping" | ...
    build_id         the code that wrote it
    metadata_json    the ENTIRE {folder}_metadata.json, verbatim
    run_started, sample_name, electrolyte, notes, instrument identities
                     promoted from that JSON so a viewer shows them

/wavelength                  float64 (n_wl)        units="nm"

/{cycle}/  attrs: run_number, label, num_points, delta_time, trigger,
                  potential_set       what was asked for   (absent for a CV)
                  potential_measured  median of the trace  (absent without echem)
                  ended = "aborted"   only on a segment cut short by Abort: its
                                      data runs up to the abort (since 2026-12-15)

    counts_vs_time      uint16 or float32 (n_wl, n_t)  units="counts"
    absorbance_vs_time  float32           (n_wl, n_t)  units="-log10(T)"
    dark                float64 (n_wl)
    reference           float64 (n_wl)
    time                float64 (n_t)  seconds from THIS segment's first spectrum
    time_spectrometer   float64 (n_t)  the spectrometer's own clock, unrebased

    echem/time | echem/potential | echem/current     three parallel 1-D arrays,
                     absent in External mode (no potentiostat, so no data)
```

Every dataset carries `units`; every 2-D one carries `dims` ("wavelength x time").

### Five things worth knowing

**`potential_set`, never a bare `potential`.** The bare name belongs to the *measured*
trace in `echem/`. Everything inside `echem/` is measured by definition, so one word means
one thing in one file.

**The counts dtype is chosen, not assumed.** The ADC is 16-bit, so a single scan is an
exact integer — but `scan_averages` defaults to 200 and an averaged count is not. Measured
on real data: a fractional part of up to exactly 0.5. The writer stores `uint16` only when
the array really is integral and in range, `float32` otherwise.

**`n_echem` is not `n_t`.** The potentiostat and the spectrometer are independent devices
on independent clocks — roughly 300 echem points against 301 spectra for a 30 s hold.
Neither is resampled onto the other; correlating them is the reader's decision.

**No `charge`.** It is derived (trapezoidal integration of current), and a derived quantity
in an archive drifts out of agreement with its source. The OECT export computes it.

**Compression is off by default.** Measured: gzip buys 21%, not the 2-4× first estimated,
for ~120 ms a segment, and level 9 is byte-identical to level 4. `hdf5_compression` in the
settings turns it on for archiving.

### The one knowing compromise: float32

**Absorbance and averaged counts are stored as float32, so the round trip is exact to
about seven significant figures rather than bit-exact.** Decided deliberately 2026-09-29,
with the numbers measured on a real 13-segment run rather than estimated:

| column | agreement after text → h5 → text |
|---|---|
| wavelength, dark, reference, Index / Spectrum number, both time columns | **exact** |
| echem potential, current, corrected time | **exact** |
| Absorbance | max 3.0e-08 |
| Measured value (counts) | max 1.9e-03 |

The counts figure is the one that looks alarming and is not: 1.9e-03 at ~54,700 counts is
**3.6e-08 relative**, seven orders of magnitude below the shot noise of √54,700 ≈ 234
counts. Nothing measurable is lost.

float64 counts would round-trip bit-exactly at roughly **+50% file size**. That trade was
considered and declined — the error is far below the physics, and the format's whole
purpose is size.

**When this would be worth revisiting:** a detector with a much larger dynamic range (the
absolute error scales with magnitude), or a use that needs the archive to be
*bit*-reproducible rather than *physically* faithful — a checksum-verified deposit, say.
Neither applies today. `counts_dtype()` already stores integral counts as exact `uint16`,
so a run at one scan average is bit-exact as it stands; only averaged counts take the
float32 path.

Reproduce any of this with `python examples/h5_to_ascii.py <run> --out /tmp/x --compare`.

**Where each one writes.** The archival `.h5` goes INTO the run folder, because it is that
run's own data — like its ascii, its metadata JSON and its log — and a run folder being
self-contained is a property the rest of the project relies on. `--out` overrides it for a
source on read-only media or a conversion that must not touch an archived original. The
OECT export defaults to `<run>/oect/` but is a DELIVERABLE rather than the run's data, so
sending it elsewhere with `--out` is the normal case there, not the exception.

### Reading, converting, exporting

| | |
|---|---|
| `spec_echem.data.read_segment_h5(path, cycle)` | absorbance, shaped exactly like `read_spectra_absorbance()` |
| `spec_echem.data.discover_run_h5(folder)` | segments in run order, mirroring `discover_run_segments()` |
| `examples/ascii_to_h5.py`, or the Results tab's **Convert to HDF5** | rebuild the H5 for a run recorded before this existed (`spec_echem.h5_backfill`) |
| `examples/h5_to_ascii.py` | regenerate the ascii FROM the H5 — the round-trip evidence |
| `examples/export_oect.py`, or the Results tab's **Export for OECT analysis** | a derived view in the downstream pipeline's own layout |
| `examples/bench_h5_size.py` | bytes and write time on this machine's disk |
| `spec_echem.oect_export` | a derived view in the downstream pipeline's own layout |

**A backfilled file cannot have `time_spectrometer`.** `write_spectra_file` computes
`Time (s)` and `Corrected time (s)` identically — a leftover from when `Time` carried a
+100 offset — so the device clock was never in the ascii. Backfilled files omit the
dataset and set `time_spectrometer_recovered = False` rather than store a copy of `time`
under that name.

---

## 5. PITT staircase — HDF5 ONLY

Data type **5**. A potential staircase held step by step until each step's current
settles (PITT, potentiostatic intermittent titration), read electrically and optically.
Written to **one file and nothing else**:

```
{folder}/{folder}_pitt.h5
```

**Why no text files.** At full rate a staircase is tens of thousands of spectra — a
121-step run can hold one for hours. And the downstream reader sorts files by
`'spectra(' in name`, so a text file named in this family's pattern would be filed as a
**doping** step, not ignored. There is nothing for it to misread.

**One group per STEP**, in exactly the §4 layout, so the readers and the Results tab
take a step like any other segment. The cell ran as **one continuous waveform** — never
switched off between steps — and the data is split at each setpoint change, using the
step each sample was tagged with when it was taken; the two instruments' clocks are never
matched. A step swept for impedance (ER-EIS, §8) also has an `impedance/` subgroup.
A step's group adds:

```
/{step}/  attrs: role            "forward" | "return" | "dedope"
                 end_reason      "cutoff" | "max_hold" | "fixed" | "stopped" | "aborted"
                                 | "error"
                 hold_s          how long the step was held
                 peak_current_A  the largest SAMPLED |I| in the step -- since 2026-10-19,
                                 by default only from samples taken once the
                                 potential had settled on the setpoint (below)
                 n_spectra
                 label           "PITT {step}"
                 potential_set   the step's setpoint, from the plan

    echem/time               s since THIS step's setpoint was applied
    echem/time_potentiostat  the potentiostat's clock, continuous across all steps

/ (root) attrs:  pitt_steps_json   every step that RAN, in order, with how it ended
                 pitt_completed    every planned step ran to its own end
                 pitt_error        what ended the run, present only when an error did
                 pitt_in_progress  present (True) only DURING a run, see below
```

**Written as the run goes (since 2026-12-04).** Each step goes into the file once
the step after it has ended, with `pitt_in_progress` True, `pitt_completed` False
and `pitt_steps_json` listing only the steps written so far. At the end the whole file
is rebuilt as `<name>.partial` and swapped in, so a finished file is exactly what a
single end-of-run write gives and has no `pitt_in_progress`. A file that still has it
is from a run that never reached its end (a crash or power loss): every step in it is
complete, and the steps after it are lost.

**Reading `end_reason`.** `cutoff` means the current fell to the set fraction of the
step's peak after the minimum hold: settled. **`max_hold` means it did NOT** — that step
is not at equilibrium, and the run log says by how much. `fixed` is a step held for a set time
and not ended by the current: the optional dedope at the end always, and EVERY step when
"End each step when the current has decayed to __ %" is unticked (`pitt_cutoff_enabled`,
the default since 2026-10-19) -- each then holds for the hold time. A `fixed` step says
nothing about equilibrium either way. `stopped` / `aborted` mark the step the user interrupted;
every step before it, and that one, are kept. `error` marks the step an exception cut short
(a lost instrument, a failed range restore); it and every step before it are kept too, and
the root attr `pitt_error` says what happened.

**The charge before the first sample is not in the data.** dQ is integrated from the
sampled current, so whatever flowed between the setpoint change and the first sample —
`1 − exp(−t/τ)` of the step's charge for a single-exponential step — is missing. The loop
samples the current FIRST after each change to keep that short (one sample, ~50 ms in
Autolab Ei mode: ~5% at τ = 1 s), and each step's `first_sample_s` in `pitt_steps_json`
records how long it was, so an analysis can extrapolate or report what it missed.

**The peak, and so the cutoff, ignores the charging spike** (since 2026-10-19,
`pitt_peak_settled`, on by default). Samples taken before the measured potential reached
the setpoint -- within 0.5 mV of it, or within 0.3 mV of the sample before (stopped
moving, for an instrument that settles a steady offset away) -- do not set the peak and
cannot count towards the cutoff. They ARE saved, like every other sample. Each step in
`pitt_steps_json` records `n_unsettled` (how many were left out), `peak_all_A` (the
largest |I| of any sample) and `settle_fallback` (true when the potential had not settled
by the minimum hold, after which every sample counted). With the setting off, or in a
file written before it existed, `peak_current_A` is the largest of all samples.
`cutoff_unresolved` (present when a current cutoff was set) is true when the cutoff was
below one count of the current range, so the step could not be judged settled whatever
the cell did; a `max_hold` step with it true says nothing about equilibrium.

**A step's echem runs past `hold_s` when the GUI drew it** (since 2026-10-17). In the
GUI each step is drawn as it ends, and the staircase holds that setpoint until the drawing
is done — the current still sampled on every tick, no spectra — before the next step. Those
samples belong to the step just ended (its `echem/time` exceeds `hold_s`), so its charge
has no gap; the hold is that step's `display_wait_s` in `pitt_steps_json`, typically a few
hundred ms and never more than 5 s. `hold_s` stays the time the end rule fired. The last
step, and any run outside the GUI, has no `display_wait_s`.

**No charge, as in §4.** dQ per step is derived, and is computed by the analysis.

| | |
|---|---|
| `spec_echem.data.write_pitt_h5(record, ...)` | the writer: one group per step, the step table at the root |
| `spec_echem.data.read_segment_h5(path, step)` | a step's absorbance, as for any segment |
| `spec_echem.data.read_segment_echem_h5(path, step)` | a step's echem, in the text readers' column names |
| `spec_echem.data.discover_run_h5(folder)` | finds the steps, after the doping ladder |
| `spec_echem.pitt` | the plan, the step-end rule and the spectrum cadence that produced the file |

---

## 6. GITT titration — HDF5 ONLY

Data type **6** (since 2026-10-29). A galvanostatic titration (GITT): current pulses, each
followed by a relaxation at 0 A with the cell left ON, read electrically and optically.
The galvanostatic sibling of §5, written the same way, to one file and nothing else:

```
{folder}/{folder}_gitt.h5
```

Not text, for §5's reasons. **One group per titration STEP**: a pulse and the relaxation
after it. An optional first step is a rest at 0 A before any pulse, giving the starting
potential. The cell ran as one continuous waveform, and the data is split by the step
each sample was tagged with, as in §5. A step's group is §4's layout plus:

```
/{step}/  attrs: role             "rest" | "titration"
                 end_reason       "fixed" | "relaxed" | "max_hold" | "e_limit"
                                  | "stopped" | "aborted" | "error"
                 hold_s           how long the step ran, pulse + relaxation
                 current_set_A    the pulse current from the plan (+ oxidises); 0 at rest
                 pulse_s          the pulse length from the plan; 0 at rest
                 pulse_s_applied  the pulse as the driver applied it, when it says
                 n_spectra
                 label            "GITT {step}"
                 (no potential_set: the potential is the measurement here)

    echem/time               s since THIS step began; its pulse is time < pulse_s
    echem/time_potentiostat  the potentiostat's clock, continuous across all steps

/ (root) attrs:  gitt_steps_json   every step that RAN, in order, with how it ended
                 gitt_completed    every planned step ran to its own end
                 gitt_error        what ended the run, present only when an error did
                 gitt_in_progress  present (True) only DURING a run, see below
```

**Written as the run goes (since 2026-12-04).** Each step goes into the file once
the step after it has ended, with `gitt_in_progress` True, `gitt_completed` False
and `gitt_steps_json` listing only the steps written so far. At the end the whole file
is rebuilt as `<name>.partial` and swapped in, so a finished file is exactly what a
single end-of-run write gives and has no `gitt_in_progress`. A file that still has it
is from a run that never reached its end (a crash or power loss): every step in it is
complete, and the steps after it are lost.

**Reading `end_reason`.**
- `fixed`: the relaxation ran its set time. That is every step when "End a relaxation
  early once dE/dt is below" is unticked (`gitt_relax_settle_enabled`, the default).
- `relaxed`: dE/dt fell below the threshold. It is a straight-line fit over the last
  `gitt_relax_window_s` of the relaxation, skipping its first 1 s, and must hold for 5
  samples in a row.
- `max_hold`: with that rule on, the relaxation ran out first. Its last potential is
  **not** an equilibrium one.
- **`e_limit`: the potential left the window** (`gitt_e_min_v` to `gitt_e_max_v`). The
  cell was switched off there and **the run ended**. Every step up to and including that
  one is kept.
- `stopped` / `aborted` / `error`: as in §5.

Each row of `gitt_steps_json` also carries `e_last_V`, the last potential the step
sampled, and `relax_dvdt_V_s`, the last dE/dt fitted (NaN with the rule off).

**How the pulse is timed differs by instrument.** On a Gamry, the instrument times it:
each step is one curve of `[I] × n` then `[0 A]`, sampled on its own clock. So
`pulse_s_applied` is a whole number of sample periods, and a `CiivCurve` stop on the
potential also ends a pulse inside the instrument. On the Autolab, Python times it: the
first sample at or after `pulse_s` writes 0 A. So the pulse is up to one sample tick
long, and `pulse_s_applied` records it. The Autolab's window check is Python's only.
Since 2026-12-16 the Autolab cell opens at 0 A and the first step (a pulse, or the
optional rest) begins only once spectrum 0 is back, so a slow trigger cannot lengthen a
pulse; that step's `echem/time` starts there. Before then the first pulse began at
cell-on.

**Not stored, by design:** ΔQ per pulse, the relaxed potentials, the IR drop and D_ion.
All are derived from the echem: the Analysis tab's GITT tab computes them
(`spec_echem.gitt_analysis`).

**The relaxations are not exactly at zero current.** The Autolab reads a small current
at a 0 A setpoint, about 1.6e-4 of the range's full scale (measured), and Start warns
when that is large next to the pulse. The Gamrys read about 1 nA, roughly 100× less
relative to full scale. See `docs/bench-2026-10-26.md`.

| | |
|---|---|
| `spec_echem.data.write_gitt_h5(record, ...)` | the writer, sharing §5's per-step code |
| `spec_echem.data.read_segment_h5(path, step)` | a step's absorbance, as for any segment |
| `spec_echem.data.read_segment_echem_h5(path, step)` | a step's echem, in the text readers' column names |
| `spec_echem.data.discover_run_h5(folder)` | finds the steps, after the PITT |
| `spec_echem.gitt` | the plan, the limits, the step-end rule and the spectrum cadence |


## 7. Film size history — `{folder}_film.json` (2026-11-11)

Written only when a film size or a series R is entered after the run (the film bar at
the top of Analysis; the Charge tab before 2026-12-08). It never replaces anything: the
run's `{folder}_metadata.json` keeps the values set at Start.

```json
{"format": "spec-echem film size", "version": 1,
 "entries": [
   {"thickness_nm": 150.0, "thickness_u_nm": 0.0, "area_cm2": 1.6, "area_u_cm2": 0.0,
    "status": "estimate", "note": "", "source": "run metadata",
    "time": "2026-11-11T09:00:00", "build": ""},
   {"thickness_nm": 142.0, "thickness_u_nm": 5.0, "area_cm2": 1.55, "area_u_cm2": 0.02,
    "status": "measured", "note": "profilometer", "source": "film bar",
    "time": "2026-11-14T10:12:03", "build": "<build id>"}],
 "series_r": [
   {"ohm": 850.0, "note": "", "source": "film bar",
    "time": "2026-12-08T14:02:11", "build": "<build id>"}]}
```

- **Entries are oldest first and never edited; the LAST one is in use.**
- Entry 1 is the run's own values from its metadata (its `time` is the run start). A run
  from before `film_size_status` existed says `run metadata (status not recorded)`.
- `status` is `estimate` or `measured`. An uncertainty of 0 means two significant figures.
- `source` is `run metadata`, `film bar` (`Charge tab` in files written before
  2026-12-08), or `copied from <run> (...)`.
- `series_r` (optional, since 2026-12-08): the series R typed for the run, its own
  append-only list so that neither history rewrites the other; the LAST entry is in
  use. `ohm` is a positive number, or `null` for "none" (no correction). A file
  without the key has no R typed. Copying a film size from another run does not copy
  its R: R belongs to the cell.
- Thickness and area must be greater than zero. A file that cannot be read is reported
  on the film bar and in every note that uses it, not ignored.


## 8. Impedance sweeps in a PITT (ER-EIS) — in the PITT's file

Since 2026-11-12. A box on the PITT, not a file of its own: with **Sweep impedance after
each step's hold** ticked, a step runs as usual (its hold, its end rule, its spectra),
and once the hold has ended normally a frequency sweep runs from high to low at the same
DC potential, with the cell left ON and spectra carrying on at the PITT's slow rate.
Every `pitt_eis_every_n`-th potential is swept, counted from the start, on the return
leg too; never the end dedope. Everything goes into §5's file:

```
{folder}/{folder}_pitt.h5
```

(Data type 7 is unused. For one day it was a separate `{folder}_ereis.h5`, before any
data had been taken.)

**Gamry (Python mode) only, for now**: the Autolab's FRA32M failed NOVA's own test
(2026-10-26) and is awaiting repair. The file is not Gamry-specific. A swept step's
group is §5's, plus:

```
/{step}/  attrs: sweep_end        "complete" | "stopped" | "aborted" | "error"; absent on a step
                                  not swept, or when the run ended during its hold
                 sweep_s          how long the sweep took, s
                 n_freq           frequencies the instrument returned a value for
                 n_spectra        hold + sweep

    echem/time               s since this step's setpoint was applied: the hold, then
                             a GAP the length of the sweep (the current is not
                             sampled while impedance is measured), then any hold
                             sampled after it. dQ for the step belongs to t <= hold_s.
    impedance/               one row per frequency, in the order measured (high to low):
        frequency_set        Hz, as asked
        ok                   1 = the instrument returned a value, 0 = it did not
        t_point              s the point took
        time_potentiostat    s since cell on, when the point started
        ...                  every column the instrument reported, as reported. On the
                             Gamry (ZCurve): zfreq (Hz), zreal, zimag, zmod (Ohm),
                             zphz (deg), zsig, idc (A), vdc (V), and others, among them
                             vmod/imod, which could settle the amplitude's units.
                             NaN where a point has no value.
```

`Z'' = zimag` is **negative for a capacitive cell**, as the Gamry reports it; a Nyquist
plot draws -Z'' upward. A swept step's row of `pitt_steps_json` also carries
`current_before_sweep_A` and `current_after_sweep_A` when a hold was sampled after the
sweep: they should agree. ReadZ leaves the current range lower than it found it, and a
hold on that range reads a flat ~109% of its full scale with no error; the driver puts
the range and filters back and reads the range back, and **the run stops** if it cannot.

**`vdc` and `idc` are the cell's DC during each frequency** -- and before 2026-12-04
they showed the sweep was NOT at the step's potential. On the Reference 600 (Randles
dummy, 2026-11-13) the first frequency read the step's potential (+100.98 mV at
+0.1 V) and every later one about 1 mV, with idc 0.2-0.7 uA where +0.1 V on that dummy
draws ~31 uA: the cell had gone back to the run's FIRST step potential. ReadZ holds the
potentiostat's `set_voltage`, which was left at the first step's value; its `set_vdc` is
only an estimate, as `set_idc` is. This was first read here as "residuals", which was
wrong; a film showed it on 2026-12-04, its absorbance returning toward the start during
every sweep. Since then the driver sets `set_voltage` to the step's potential before each
sweep, and warns in the run log if `vdc` strays more than 10 mV from it. **Sweeps in files
written before that fix were measured at the first step's potential, not `potential_set`,
from the second frequency on**, and the film's state changed during each.

**The AC amplitude** (`pitt_eis_vac_mv`) is handed to ReadZ as volts. `vmod` reads it
back (9.4-10.4 mV for 10 mV; 9.36 mV at 10 kHz at every step, where `gain` is 0.936), so
the setting and `vmod` share one convention. Which one, rms or peak, these columns
cannot say: `imod` = `vmod`/`zmod` either way. Gamry's software states its AC amplitude
in mV rms, so rms is likely; a Gamry Framework EIS on the same dummy at 10 mV rms,
compared with this `vmod`, would settle it.

**Not stored, by design:** C(ω) = -1/(ω Z''), the double-layer and chemical
capacitances, g(E), and equivalent-circuit fits. All are derived from the raw Z, and the
analysis is not built yet.

| | |
|---|---|
| `spec_echem.data.write_pitt_h5(record, ...)` | §5's writer; adds `impedance/` to swept steps |
| `spec_echem.data.read_impedance_h5(path, step)` | a step's impedance as a DataFrame, or None |
| `spec_echem.ereis` | which steps sweep, the frequency list, the time estimate, the checks |

