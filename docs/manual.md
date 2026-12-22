# spec-echem — user manual

How to drive the GUI, and what the numbers it reports actually mean. The **Manual**
button at the top right of every tab opens this file in a window. Beside it, a
coloured label names the data set on screen: **Running** (green) from Start,
**Last run** (blue) when it ends, **Loaded** (blue) after Data → Load. The window
title carries the same folder name, so a screenshot says which run it shows.

Two halves. **Part 1** is the tabs: what each control does and what it is for. **Part 2**
is the mathematics: which functions are fitted, how the mean relaxation time and its
confidence interval are computed, what makes a fit get flagged, how the density of
states is calculated, and how the charge, PITT, GITT and impedance numbers are made.
Part 2 opens with a table of **every analysis method**, its formula, the code that
computes it and the section that explains it, so any number on screen can be checked
by hand. Part 2 exists because several of these numbers are easy to misread — the mean
relaxation time is *not* the fitted τ, and the 95% interval is narrower than the true
uncertainty for a reason worth understanding.

A principle that runs through the whole program: **it raises concerns; it does not hide
results.** No fit, plot, or table is withheld because software judged it unworthy. Where
a check objects, the objection appears next to the number, and the decision is yours.

---

# Part 1 — The tabs

## 1. Instrument

Connect to hardware and establish the optical baseline. Nothing else works until dark
and reference spectra exist.

**The Save location**, in the bar above every tab, is the parent folder: run folders,
`darks/`, `refs/` and `logs/` go in it. Set it first: Save Dark and Save Reference write
under it. The run folder's name is on the Parameters tab.

| Control | What it does |
|---|---|
| **Connect** | Opens the spectrometer and, in Python mode, the potentiostat. Logs serial numbers into the run log so a data folder can name the hardware that produced it. |
| **Integration time** | Exposure per spectrum, in **milliseconds**. Passed straight to the detector. |
| **Scan averages** | Spectra averaged per recorded point. Total time per point is integration × averages — this is what sets your real cadence. |
| **Dark** | Detector response with the light blocked. Subtracted from everything. |
| **Reference** | Full-intensity spectrum through a blank. The denominator of the absorbance. |
| **Test (sample)** | A single non-destructive spectrum. Use it after swapping the sample — it does **not** overwrite the reference. **Save** writes it (wavelength, counts, absorbance, and the dark and reference it was measured against) to `test_spectra/` under the data root; **Load** shows a saved one, e.g. a film before and after a set of experiments. |
| **Linearity check** | Ramps the integration time and finds where the detector stops responding linearly. Recommends a working exposure. |

**Order matters.** Dark and reference are taken with a blank in the beam. Once the sample
is in, use *Test (sample)*, never *Collect New* — recollecting the reference through the
sample destroys the baseline the whole run depends on.

### The linearity check

Detector response is linear until it approaches saturation, then rolls over. The check
ramps exposure, tracks one pixel, fits the linear region, and reports:

- **limit** — where the response departs the fit by more than the tolerance (default 2%).
- **recommended** — the exposure to actually use, usually set by the **fill cap** (default
  85% of full scale) rather than by the linearity limit, because the detector stays linear
  almost to the clip.

The ramp bounds are settings (`lin_start_ms`, `lin_stop_ms`). **They must sit above your
detector's minimum integration time** — a ramp below it measures nothing meaningful.

### The detector's minimum integration time

The SDK does **not** state it. A full `DeviceConfigType` dump on a 2048-pixel detector
shows only pixel count, sensor type, gains, offsets and calibration polynomials — no
minimum or maximum. So the device is asked directly, by bisecting what
`AVS_PrepareMeasure` will accept.

That acceptance was checked against the detector's own integral before being trusted.
On one detector `PrepareMeasure` accepted **0.009033 ms**, and counts against exposure
fit

```
counts = 112 + 26051 · t        within 1% from 0.009 ms to 0.1 ms
```

so those short exposures are genuinely integrated, not clamped. **Host timing cannot
show this** — a USB round trip plus a 2048-pixel readout is ~1.5 ms, which swamps
everything below 1 ms, and an attempt to measure the floor with a stopwatch produced a
number that was pure artefact.

Detectors differ by a large factor here: one accepts ~0.009 ms, another has a floor
around 1.05 ms. A hardcoded default cannot serve both, which is why it is probed.
`examples/probe_min_integration.py` runs all of this standalone, including the
counts-versus-exposure check, which needs the lamp on.

Note what the same data says about the *upper* end: above ~0.1 ms the measured counts
fall progressively below the linear fit — 13% low at 0.2 ms, 48% at 0.5 ms. That is the
detector saturating at that lamp level, and it is exactly what the linearity check
exists to find.

## 2. Parameters

Everything about *this run*. Saved to `{folder}/{folder}_metadata.json` at run start, so a
data folder is self-documenting.

- **Sample info** — name, electrolyte, notes.
- **Film thickness** and **immersed film area** — the size planned for *this* run,
  saved into its metadata. They set every per-volume number: carrier and charge
  density (Charge tab), the DOS (CV and PITT tabs), the GITT's D (thickness) and its
  charge-per-volume estimate. A size measured *after* a run is entered for that run,
  not here: **Edit…** on the film bar at the top of Analysis, which writes the
  per-run record (see The film bar, §5).
- **CV** — vertices, scan rate, cycles.
- **Doping ladder** — start, step, end. In Python mode these *drive* the run; in External
  mode the sequence file holds the real values and these are documentation. The end is a
  **limit, never exceeded**: the ladder runs start, start + step, … and stops at the last
  potential at or below the end. Start 0.05, step 0.1, end 0.2 gives 0.05 and 0.15 —
  two steps. Each step's potential is written to the run log as it starts.
- **Dedoping** and **pre-dedoping** potentials.
- **Data folder** — `YYYYMMDD_Description`, created under the save location.
- **PITT** and **GITT** — titrations that run after the doping ladder; see below.

**Save Settings File / Load Settings File.** A loaded file sets the experiment, but
never this rig's wiring. The `[bench]` and `[autolab]` sections of `config/bench.ini`
(data folder, potentiostat mode, trigger, the Autolab's SDK paths, DIO pins, chrono
mode, pre-record wait and current range) are kept, and a popup lists any value in the
file that was ignored. An old file once brought back a 5 s wait before every hold;
this is why. Exposure, averages, the wavelength window and the linearity ramp *are*
taken from the file, as are all the experiment's own settings.

### PITT, GITT and the impedance box

All three measure how much charge the film takes up as its potential changes: the
same question the CV's density of states asks, but each one is closer to equilibrium.
They need a Python-driven potentiostat (the Gamry in Python mode, or the Autolab):
External mode cannot run them, because there the sequence file decides the waveform.
Start refuses a combination the connected instrument cannot run.

They run after the CV and the doping ladder: the PITT first, then the GITT. Each is
saved **as HDF5 only**, whatever the file format above says, with one group per step:
`{folder}_pitt.h5` and `{folder}_gitt.h5` (layout in
[`data-format.md`](data-format.md) §5, §6 and §8). A staircase holds tens of thousands
of spectra, too many for text files. The Data tab lists every step as a segment.

Each group shows an **estimate** under its settings: how many steps, and how long the
run can take. Read it before Start. Anything that would stop the run is shown in red
right there, so a bad setting is caught before the cell is switched on.

**Analysis:** a PITT's charge per step, dQ/dE, g(E), D and its impedance sweeps
(with the film models) are on the Analysis tab's **PITT** tab, and a GITT's on its
**GITT** tab (§5). The **Film** tab puts PITT, GITT, impedance and CV on one plot. All
the data are in the `.h5` files.

#### PITT — potential staircase

The potential steps from **Start** to **Stop** in increments of **Step**, and holds at
each one while the film charges. The charge that flows at each step, divided by the
step size, is the film's capacitance at that potential, dQ/dE. Small steps give a
finely resolved curve but a smaller current to measure per step; 10–20 mV is typical.

- **Stop is a ceiling.** The last step is the last one at or below it.
- **How long each step holds.** By default every step holds for the full **Hold each
  step for** time. A step is only at equilibrium if its current has fallen to the
  film's steady leak, so pick a hold longer than the film's slowest response. A
  step that ends early leaves charge uncounted.
- **End each step when the current has decayed to … % of its peak** (off by default)
  ends a step sooner, once the current is small. It saves time on a fast film. The
  **Minimum hold** keeps a step from ending before its transient is recorded. A step
  that reaches the **Maximum hold** never met the cutoff, so it is not at equilibrium.
  A cutoff below the current range's noise floor can never be met, and those steps
  all run to the maximum. **Ignore samples taken before the potential reaches the
  setpoint** keeps the charging spike at a step's start from being taken as its peak.
  Those samples are still saved.
- **Spectra at full rate for … then one spectrum every …** The optical change is
  fastest just after a step, so spectra come at the full rate first and then slow
  down, which keeps a long staircase's file size reasonable. The current is sampled
  at the full rate the whole time.
- **Also step back down to the start** repeats the staircase in reverse. If the film
  were at equilibrium, the way down would retrace the way up. A gap between them is
  either slow kinetics or true hysteresis, and comparing the two legs is how to tell
  which. It doubles the time.
- **Dedope at the end** holds at a potential of its own after the last step, to leave
  the film dedoped. It is not part of the measurement and is never swept.

The current range is the run's usual one (`gamry_current_range` or
`autolab_current_range`). Each step's end is drawn on the Run tab as it finishes.

#### The impedance box (ER-EIS) — part of the PITT

Ticking **Sweep impedance after each step's hold** adds a frequency sweep at the
step's potential, once its hold is over, with the cell still on and spectra still
running at the slow rate. The PITT gives the charge per step; the impedance separates
what stores that charge (the double layer at high frequency, the film's chemical
capacitance at low frequency) and how fast ions reach it. Comparing the two is a
check on whether the PITT steps really reached equilibrium.

**Gamry only for now.** The Autolab's impedance module is being repaired; Start
refuses the box on the Autolab.

- **Sweep every Nth potential** — 1 sweeps every step, 3 every third. Counted from the
  start potential, so the way back down sweeps the same potentials as the way up and
  the two can be compared. Sweeps are slow, so a sweep every 3rd or 4th step usually
  gives the curve's shape for a fraction of the time.
- **Highest frequency** and **Lowest frequency** — the sweep runs high to low. The
  film's chemical capacitance only shows below the frequency where ions have time
  to fill it, often well below 1 Hz. Each point takes at least a few periods, so
  the low end dominates the time: up to about 30 s per point at 0.1 Hz, and
  roughly twice that at 0.05 Hz. The
  estimate includes the sweeps.
- **Points per decade** — 5 is enough to see the shape of the spectrum.
- **AC amplitude** — small enough that the film responds linearly (5–10 mV).
  Whether the instrument reads it as rms or peak is not yet confirmed, and the run
  saves what the instrument reports so it can be checked later.

A swept step's current has a gap the length of its sweep; its charge is taken from
the hold before it. **Stop** and **Abort** wait for the frequency being measured to
finish, up to about 30 s at 0.1 Hz, and then switch the cell off.

On the Data tab, a swept step shows its Nyquist plot.

#### GITT — current pulses

Instead of setting the potential, the GITT passes a fixed **Pulse current** for a
fixed **Pulse length**, so each pulse puts in a known charge (current × time). Then
it rests at 0 A, with the cell still on, while the potential relaxes towards
equilibrium. The relaxed potential after each pulse traces the equilibrium
charge–potential curve. How the potential rises during a pulse (versus the square
root of time) gives the ion diffusion coefficient, which needs the **film
thickness** above.

- **Pulse current** — + oxidises (dopes a p-type film), − reduces. Choose it from
  the charge you want per pulse: the estimate shows the total charge, and per volume
  of film when the film size is filled in.
- **Number of pulses** and **Relax at 0 A for** — the relaxation should be long
  enough for the potential to stop drifting, or the "equilibrium" curve is not one.
  A potential still drifting at 0 A has two possible causes. The film may be
  losing charge (a side reaction, e.g. in an electrolyte that is not degassed), or
  the charge from the pulse may still be spreading through the film. The absorbance
  tells them apart: lost charge undoes the pulse's spectral change, while charge
  still spreading carries it on. In the 2026-12-04 runs the potential fell
  120-200 uV/s while the absorbance kept moving in the doping direction, so that
  drift was not charge loss. As is standard for GITT, the tab takes E at the end
  of the relaxation, reports the drift and flags it, and corrects nothing for it;
  a longer relaxation is the remedy.
- **Rest before the first pulse** — at 0 A, to record where the film starts. On the
  Autolab the cell always opens at 0 A, rest or not, and the first pulse waits until
  the first spectrum has come back: that proves the trigger works before any current
  flows. If the trigger never arrives, the cell sits at 0 A and the run log says
  "No trigger after 10 s"; Abort.
- **End a relaxation early once dE/dt is below …** (off by default) — like the PITT
  cutoff: it saves time on a film that settles quickly. dE/dt is a straight-line fit
  over the window you set, starting 1 s after the pulse ends.
- **Stop below / Stop above** — the safety window. **The run ends** the moment the
  potential leaves it. A current source drives the potential wherever it has to,
  and a film that runs out of capacity can be pushed into electrolyte breakdown.
  Set the window to the potentials the film can tolerate. It applies DURING the
  pulses, and a pulse drives the potential above where it relaxes to: by the
  instant drop (current × the Rs (switch-off) on the GITT tab) plus the film's own response.
  On a film on the Reference 600 (2026-12-04), 50 µA pulses rose 0.2–0.25 V above
  the relaxed potential, so a +0.8 V limit ended the run once the film had relaxed
  to +0.6 V. To reach further, use a smaller current (more pulses), or a wider
  window if the film tolerates it.
- **Pulse length and D** — D is only valid for a pulse much shorter than L²/D. On
  that film (125 nm), 2 s pulses passed from the third step on and 10 s pulses
  were over the limit (τ at 0.16–0.5 of L²/D), though their D came within 15–20%
  of the 2 s run's; start around 1–2 s.
- **Charge cap** — the total charge of all pulses together. Start refuses a plan that
  exceeds it. It mainly catches a units slip (µA typed as mA).
- **Spectra at full rate for …** — after each pulse starts and again after it ends,
  since both are when the spectrum changes fastest.

The current range is chosen from the pulse current, not from the run's usual setting.
On the Gamry the instrument times the pulse itself; on the Autolab, Python switches it
to 0 A, which is accurate to one sample interval.

## 3. Run

Builds the segment list and executes it. Live echem trace and post-segment spectra.

Segments run in order: CV → pre-dedoping → (doping, dedoping) × N. Pre-dedoping can be set
to run but discard its data — a reset step whose numbers you do not want.

**Stop** finishes the current acquisition cleanly. **Abort** is immediate, and keeps what
the current segment recorded up to that moment: the files are written as usual, the HDF5
marks the segment `ended = "aborted"`, and the run log says how many spectra it got. A CV
keeps its finished cycles and the part of the one in progress.

## 4. Data

Review what was recorded: a viewer (called **Results** until 2026-12-09). Anything
derived across steps is on the Analysis tab; the **Modulation** view, absorbance at the
end of each doping step against potential, moved to Analysis › Ladder › Modulation. The
**Optical view** selector switches what the upper canvas shows for the selected
segment:

| View | Shows |
|---|---|
| **Spectra (all times)** | Every spectrum in the segment, colored by elapsed time. Click the plot to set the analysis wavelength — a red line marks it. |
| **Kinetics (one wavelength)** | Absorbance against time at one wavelength. On a CV each cycle has its own fixed colour and the reducing sweeps are dashed, as on the I vs E plot beside it. |

The **wavelength** box always shows the wavelength in use, as a number. With **auto**
ticked (the default) it follows the polaron band for each segment, so the number changes
as you step through a run. On a CV it is the band that grows most by the most-doped point
of the sweep. Typing a number or clicking the spectrum turns auto off; a click also
carries the wavelength to the Analysis tab. The CV's density of states, an Optical view
here until 2026-12-10, is on Analysis › **CV**.

**Cursor (read x, y)** reads values off the plots as the mouse moves, snapping to the
nearest data point: the electrochemistry plot always, and the upper plot in the Kinetics
view. Never on the spectra view, where a click picks the wavelength, and never in an
exported figure. Off by default.

**Convert to HDF5** rebuilds a run's `.h5` files from its text files, for runs recorded
before 2026-09-29. The text files are never changed.

**Export for OECT analysis** writes the doping and dedoping steps to an `oect/` subfolder,
in the layout the downstream code reads. It is a partial view: that layout has no place
for the raw counts, the dark and reference, the CV or the run's settings, so keep the
run's own files as the record.

## 5. Analysis

Fitting, after a run. Since 2026-12-09 each sub-tab holds one figure (two on Fits,
both about the same step). Fitting one step's response in time is done in one place,
**Fits**; everything drawn across steps is in its experiment's tab:

| Sub-tab | What it holds |
|---|---|
| **Fits** | One step: its trace and fit (absorbance, current or charge), and under it τ against wavelength for the same step. Ladder and PITT steps are both fitted here. |
| **Ladder** | Across a run's steps: **Kinetics** (the fit results against potential; a PITT's steps too), **Charge**, **Modulation** (absorbance at the end of each doping step) and **Band** (band fits at every step, §6). |
| **PITT** | **Steps** (charge, dQ/dE and D per step) and **Impedance** (the sweeps the PITT took). |
| **GITT** | A GITT pulse by pulse. |
| **CV** | The CV's density of states (Part 2, *Density of states*), with a **log/linear** DOS axis, other runs' CVs added as a **scan-rate series**, and a PITT's g(E) per step beside it. |
| **Film** | D, C and R from every technique on one plot (called **Compare** until 2026-12-09). |

**Click a point on Ladder › Kinetics** to open that step's fit on **Fits**, with the
trace the point belongs to selected.

### The film bar

One row across the top of the Analysis tab, in view whichever sub-tab is open (since
2026-12-08; the film size was edited on the Charge tab and the R on the PITT tab).
Everything on it is saved with the run, in `{folder}_film.json`.

| Control | What it does |
|---|---|
| **Film** | The film size in use, in **orange** while it is an estimate and **green** once measured (red if the film file cannot be read). Hover for the full text and its history. |
| **Edit…** | Enter a measured thickness and area, with ± and a note (e.g. "profilometer"). |
| **Copy from run…** | Take the size already entered for another run of the same film. This run's series R is kept: it belongs to the cell. |
| **Series R** | The resistance in front of the film, for D's correction on PITT steps with no impedance sweep that gives one (PITT tab, below). Saved with the run when you leave the box; **none** means no correction, and D is then a lower bound. |

**Film size measured after the run.** Thickness and area are usually estimates at
Start: set **Film size is: an estimate** on the Parameters tab. Every density plot and
CSV then says *ESTIMATE (provisional)* until a measured size is entered here. Edits are
saved beside the run in `{folder}_film.json` as a history: the first entry is the run's
own values, each edit adds one, and the latest is used. The run's metadata is never
changed, so what was assumed and what was measured both stay on record. **This one
record is the run's film size everywhere**: the Charge, PITT, GITT and CV tabs all
read it, so an edit redraws every view. Only per-volume numbers change: carrier and charge
density, C per volume and g(E), the DOS, and the GITT's D. The charge, the bleach,
C and R do not depend on film size.

**Where a series R comes from.** Everything in series in front of the film: the
solution, the ITO/FTO contact and any interfacial resistance. It need not be precise.
In order of ease: a GITT on the same film (its **Rs (switch-off)**, the jump in E when
the current stops, over the current; called R_off until 2026-12-09); an impedance
sweep's high-frequency intercept (Rs, or Rs + Rct with an arc); the instrument's own
current-interrupt or a quick high-frequency EIS outside spec-echem; or, for an order of
magnitude only, a PITT step's size over its first current peak (this reads R high,
since 10 samples/s misses the true peak). Like the film size, R has a history in the
file: the latest is used.

**Colours mean the same thing on every Analysis tab.** Blue is doping or a PITT's
forward leg, red is dedoping or the return leg; nothing else is red or blue. An orange
ring marks a point that needs review (the reason is in the table). The Kinetics plot
gives each trace its own colour (absorbance purple, current green, charge ochre) and
shows direction, and so ladder or PITT, by line and marker (below). A GITT's two bands are purple
(rises most) and ochre (falls most); the impedance models are purple, ochre, green and
gray.

**Tabs with nothing for this run are greyed out.** Hover one for what would fill it (a
GITT run greys Fits, Ladder, PITT and CV, for example). They follow the run's plan, so
a PITT tab is open from Start, before its first step is saved. Film is always open: it
works across runs; so is Ladder › Band.

**On Fits**, the controls and the fit table sit side by side, with the buttons in a
row under them, then the fit, then the band:

| Control | Purpose |
|---|---|
| **Experiment** | Only when a run has more than one experiment (a doping ladder and a PITT, say): **All**, or the steps of one. The same choice on Fits and Ladder — the Segment list, the Ladder and **Fit all** follow it. The pre-dedope is listed under every choice. Fits already made are kept, and the Ladder's footnote says when steps are filtered out. |
| **Segment** | Which step to fit. Shows its potential; a dedoping step also shows the potential it was doped to first, e.g. `Dedoping 4 (−0.500 V after +0.600 V)`, since every dedoping step shares one potential. CVs are not offered — a sweep has no single transient. |
| **Model** | `exp`, `biexp`, or `stretched`. The equation appears beside it. |
| **Fit window** | First and last point used, in seconds. The end shows each segment's own end time until you change it, and an untouched end always fits to the end of whichever segment is being fitted, so **Fit all segments** never cuts a longer one short. A value you type applies to every segment. |
| **Wavelength** | The wavelength fitted, always as a number. **auto** follows the polaron band per segment; typing a value turns it off. |
| **Fit segment / Fit all segments** | Fits absorbance, current and charge. |
| **Export all figures…** | This step's three fits and the Kinetics ladder, each with its data as CSV, to the run's `figures` folder. |
| **Fit table** | One row per trace; **click a row to plot it**. Columns follow the model the fits were made with: `exp` τ; `biexp` τ1, τ2; `stretched` τ, β; and always ⟨τ⟩ with its 95% CI, which is what the ladder plots. Each value's SD is on its tooltip. Amplitudes and the offset are in the full plot legend and in **All fits…**. |
| **Legend** (under the plot) | **short** (the default): each τ with its amplitude in brackets, β, ⟨τ⟩, a review in a few words (the whole reason in amber under the plot), and y(0) only when it disagrees with the first data point by more than 3× the residual noise. **full**: every number, as before. The table and **All fits…** always have them all; **Export…** offers short, full or no legend. |
| **All fits…** | Every fit in the run, one row per segment per trace. Carries **every fitted parameter with its SD** — the columns follow whichever model was used — plus y(0), ⟨τ⟩, its 95% CI, the point count and the residual split. **Copy as CSV** / **Save CSV…**. |
| **Band** (under the fit) | τ against wavelength for this step, with the **Model** and **Fit window** above, over the range in the boxes (it opens 100 nm wide, centred on the fitted wavelength, and keeps a range you type). **Fit band** fits it. A step that Ladder › Band's **Fit all segments** has fitted is shown here from that, and the line under the plot says so. What the plot means: §6. |

The rest of this section takes the other sub-tabs in turn. In the PITT, GITT and
Impedance views the **Plot** list is grouped by what a view tells you: *Charge*,
*Transport*, *One step*, *All steps*. (**PITT** was called **Titration** until
2026-11-21.) **Ladder › Kinetics** has these controls:

| Control | Purpose |
|---|---|
| **Plot** (Kinetics) | What the ladder draws: **mean tau** (⟨τ⟩, the physical timescale for every model), **tau** (the raw fitted τ; a `biexp` has two, and both are drawn: *tau1 fast* filled, *tau2 slow* hollow on a thinner line, with each point's share of the amplitude under the cursor; a single-τ fit's τ is on the fast series), **beta** (from a `stretched` fit only; otherwise the plot says so), or **tau(abs) / tau(current)**. Every value carries its 95% CI. A PITT's steps are drawn at their setpoints, the forward and return legs as separate series; its end dedope has no place and is named as left out. Color says the trace: purple for absorbance, green for current, ochre for charge. The line and marker say the direction: doping solid with circles, dedoping dashed with squares, PITT forward dash-dot with up triangles, PITT return dotted with down triangles. A PITT's lines are also heavier than a ladder's. Hover over a point to read it off; click it to open its fit. Each series joins only its own points. **Fit all segments** fits every PITT step. |
| **Show / log y** | Which traces appear on the ladder, and whether its y-axis is logarithmic. **charge** starts unticked: its ⟨τ⟩ typically runs ~100× the others and flattens them. It is still fitted and in the table. |
| **hide flagged points** | Leave the ringed needs-review points off the ladder, so both axes scale to the fits you trust. Off by default. Does nothing in the ratio view, which rings nothing, so it is disabled there. |
| **potential range** | Restrict the ladder to a span of potentials. Off by default; while off, the boxes show the span plotted, so ticking it removes nothing until you move an end. A rung counts as inside if its measured potential is within 10 mV of the range. |

### Ladder › Charge

For each doping and dedoping step: the charge that flowed, the carrier density that
makes, and how much of the neutral absorption it bleached. Where the Kinetics ladder
says how *fast* a film switched at each potential, this says how *much*.

| Control | Purpose |
|---|---|
| **Plot** | **Charge vs potential**, **Carrier density vs potential**, **Charge density vs potential**, **Bleach vs carrier density**, **Bleach vs charge density**, or **Q out / Q in vs potential**. |
| **Bleach at / neutral peak** | The wavelength the bleach is read at. **neutral peak** uses the strongest absorption of the neutral film, the band that bleaches. At a polaron wavelength the "bleach" comes out negative, because that band grows. |
| **Equilibrium: last … s** | The end of each step. Absorbance and current are averaged over it, drift is measured over it, and its mean current is the leak (below). |
| **move < … %** | A step is ringed if its absorbance or current still moved by more than this share of the step's whole change over that last span. |
| **step ≥ … × tau** | ...or if the step was shorter than this many relaxation times (5 τ = 99.3% complete for a single exponential; about 96% for a stretched one with β = 0.5). Uses the Kinetics fits of absorbance and current that passed review; a step not yet fitted gets only the drift check, and the table says which checks were made. |
| **Save table (CSV)…** | Every number for every step, with the film size, A₀ and every note behind them. The plot footnote is a short version. |


What each number is:

- **Charge** is the integral of the current over the step. In the usual sequence every
  doping step starts from the dedoped film, so a doping step's charge is already the
  total needed to reach that potential; nothing is added up across steps.
- **Leak-corrected** charge subtracts a side-reaction current, the "leak": the mean
  current over the step's last few seconds. Whether it flowed at that level for the
  whole step or grew from zero is not known, so the corrected charge is the midpoint of
  the two (Q_raw − ¾ × leak × duration) and half their difference is part of its
  uncertainty. Raw and corrected are both drawn, so the size of the correction is
  visible.
- **Carrier density** is |Q| / (e × area × thickness), with the run's film size: the
  latest entry of its film record (an edit, or the size the run recorded at Start).
  An older run that recorded none uses the Parameters tab, and the plot footnote says
  which.
- **Charge density** is |Q| / (area × thickness), in C/cm³: the same quantity as the
  carrier density times e, in the units an electrochemist usually reports.
- **Bleach** is (A₀ − A) / A₀ at the chosen wavelength, with A at the end of the step and
  A₀ the neutral film at the end of pre-dedoping (or, with no pre-dedoping, the first
  spectra of the first doping step). The bleach plot has doping steps only: a dedoping
  step ends neutral, so its point would put a neutral film at the charge it removed.
- **Q out / Q in** is the leak-corrected charge of each dedoping step over its doping
  step's. Below 1, charge stayed in the film or went to a side reaction.

These are equilibrium values only if the step got there. A step that fails a check
is **ringed, never removed**, and the table gives the reason. Several checks, because each
misses something: a slow step (τ = 20 s in a 60 s hold) moves only ~1.5% in its last 5 s
and passes the drift check, yet is only 95% complete. A third check asks whether the
current at the end is still changing: carried back over the whole step at that rate,
would it be more than 5% of Q? The drift check compares against the step's peak
current, so a 1 µA background still moving after a 300 µA spike passes it; this one
does not. (The lowest step of one run: the current crossed zero at 14 s and was still
growing more negative at 60 s.)

#### Uncertainties

Hover any column header in the table for what that column is. The legend's
**corrected (midpoint)** is the leak-corrected charge described above.

| Column | What it is |
|---|---|
| **Q_u_mC** | The ± drawn as error bars: the background model (above), the **integration check** (the integral from every sample against every other sample — large when a fast first second is undersampled) and **noise** (2σ of the last few seconds' scatter, on the integral and on the leak), in quadrature. Half-ranges are bounds, not standard deviations, so read it as a rough 95% range. |
| **u_background_mC, u_integration_mC, u_noise_mC** | The three parts, so you can see which one dominates. On a low step it is the background (±6% at 0.0 V on one run); noise is usually under 0.1%. |
| **Q_head_max_mC** | The charge **before the first current sample**, which no sample covers and which is **not in Q**. The cell switches on some 0.1 s before the first sample, while the current is at its largest. The time comes from the run log's timing lines (Autolab runs; on other runs the column is empty and the footnote says so), and an exponential through the first three samples is run back over it. The real current just after switch-on is capped by the cell resistance, so this is an **upper bound**. Dedoping decays faster, so its share is larger (~15% against ~10% for doping on one run), and **Q out / Q in reads low** by roughly the difference. |
| **carriers_u, charge_density_u** | From Q_u alone. |
| *(error bars)* | Dark, and drawn over the symbols: most are shorter than a symbol and in the series' own color they vanished inside it. The footnote gives the largest bar on the plot ("largest bars: y ±…, x ±…"); the table has every one. |
| **bleach_u** | 2× the standard error of A at the end of the step and of A₀, from block averages (neighbouring spectra drift together, so the plain standard error is too small). |

Two things are kept **out** of the error bars, because they move every point the same
way and a bar would hide that:

- **Film size.** Parameters tab → **Thickness ±** and **Area ±**, saved with the run.
  At 0 they read "2 sig. figs": half a unit in the second significant figure, so
  100 nm → ±5 nm and 2.4 cm² → ±0.05 cm², ±5.4% on the volume. The footnote gives it
  as one ±% for every density. It matters when comparing films, not potentials.
- **The bleach floor.** Dedoping steps should end back at a bleach of 0. What they end
  at (the footnote's "dedoping ends at bleach … to …") is baseline drift plus charge
  left in the film, a floor under every bleach — often larger than bleach_u.

Film-to-film and run-to-run scatter is usually larger than all of these. Only repeat
films measure it: report the mean and standard deviation of repeats, with these numbers
as the check that a single run's values are trustworthy.

The fit plot shows the data, the fitted curve, and a **residual panel above** (the
convention in XPS/NMR/IR fitting). The residuals are the point: an exponential and a
stretched exponential look nearly identical drawn over the same decay, and structure in
the residuals is how you tell them apart.

### PITT › Steps

For a run with a PITT. It reads `{folder}_pitt.h5` and never changes it. Each step
of the staircase gives one row of the table; **Save table (CSV)** writes them all,
with a few `#` lines naming the run, the film size and how the numbers were made.
During a run the file grows a step at a time: each step is saved once the next one
has ended, so the table and plots fill in as the staircase goes (the GITT tab too).
A step swept for impedance is drawn and fitted over its hold only, here and in the
plots above: the spectra taken through the sweep and the current sampled after it are
in the file, but they are not the step's response. **Cursor (read x, y)** reads values
off any view, as on the fit plot.

What each step's numbers mean:

- **E** is the *measured* potential, averaged over the end of the step, not the
  setpoint (the Reference 600 sits about 1 mV off it). **dE** is the change from
  the step before, and dQ/dE is placed at the midpoint between the two: it is the
  capacitance averaged over that interval, and a forward and a return step over the
  same interval then sit at the same potential (at each step's own E they would sit a
  whole step apart, which reads as hysteresis). **show each step's interval** (on by
  default) draws that interval as a horizontal bar.
- **dQ** is the charge that flowed in the step, less the steady current at its end
  (I_ss, the leak) taken as flowing all step. The other possibility, a leak that
  rose steadily from the previous step's, is **dQ_ramp**; half the difference is
  the background part of **dQ_u**. With the integration check and the noise, that
  makes the error bars, as on the Charge tab.
- **Q_head** is the charge before the first current sample. The current is largest
  right after the setpoint changes, and no sample covers that moment, so the
  sampled charge is always a little low. Q_head runs an exponential through the
  first samples back to the start of the step. It is a correction of one sign,
  so it is its own column, not part of dQ_u. **include the charge before the first
  sample** draws dQ/dE with it added; the sampled-only values stay faint behind.
- **C = dQ/dE**, and with the film size (the film bar's **Film**), C per
  volume and **g(E) = C / (e × volume)** at the energy −E, as in the CV's density of
  states. The first step has no dQ/dE (the potential before it is not known), and
  neither has the end dedope.
- **R_dc** is dE over the change in the leak: the resistance of whatever carries
  the steady current.
- The double layer is NOT in a PITT dQ: it charges in about a millisecond, before
  any sample. A PITT C is the film's own (chemical) capacitance.
- **D** comes from each step's late current, which decays as one exponential
  I = A e^(−kt) + I_bg once the faster terms have died away. The fit runs over the
  last three quarters of the hold; **tau_long** = 1/k and **I_bg_long** are its
  numbers. With no resistance in front of the film, D = 4L²k/π². A resistance R
  slows the decay, so D is corrected for it (**R_used**, **R_source**, and
  **b_ratio**: 1 means R made no difference, 0.5 means it doubled D's correction).
  R is the step's own impedance sweep, Rs + Rct of its CPE Randles fit, when the
  sweep pins Rct down; otherwise the **Series R** on the film bar; otherwise none. With no R, **D** is the uncorrected value
  and is said to be a **lower bound**: on the 2026-12-04 film the correction raised D
  by up to 2.3×. **D_uncorr** is always there for comparison. A GITT's Rs (switch-off) or an
  impedance Rs + Rct on the same film is a fair value to type. D goes as L², so it
  rests on the film thickness (film bar) as much as on the fit.

A step a check objects to keeps its numbers, with `?` beside them in the table, a
ring on the plot, and the reason in **reasons**: the hold reached its maximum, the
step was cut short (dQ is then a lower bound), the current was still changing at the
end by more than its own noise, Q_head or the background is a large part of dQ, dQ
has the wrong sign, or the measured E is more than 2 mV from the setpoint. An
impedance sweep's concerns are in **Z_concerns**, since they say nothing about dQ,
and D's in **D_concerns** (with `?` beside D): the late current is not one
exponential, the decay is too slow for the hold to resolve, the fit window starts
too early, there is no R, R is from a sweep that fails the self-consistency check,
or the correction is more than 2×.

The views:

| Plot | What it shows |
|---|---|
| **dQ/dE vs potential** | Forward and return legs. If the film is at equilibrium the two lie on one curve; the CSV notes the Gaussian centre of each and how far apart they are. |
| **Charge Q(E)** | The running sum of dQ along each leg, from 0 at the first step. The return leg ends at the charge left in the film (the CSV's "closure"). |
| **D vs potential (long-time decay)** | D per step at its midpoint, forward and return legs, the uncorrected D faint behind the corrected one, and the impedance transmission line's D where a sweep gives one. Bars are the fit's k only. A **D axis** choice beside the plot list sets **log** (the default) or **linear**. |
| **Step current, with the long-time fit** | One step's current less I_ss, and the long-time fit over its window. On the log axis (the default) it is \|I − I_ss\|; the signed axes show which way it flows. A straight tail is a single exponential; a curve that bends is diffusion. Points after an impedance sweep are grey and not in dQ. |
| **All steps: current vs run time** | Every step's \|I\| on one log axis against the run's own clock, so the whole staircase reads as one experiment: how fast each step decays, and whether the leak grows. |
| **All steps: overlaid from each start** | Every step's \|I\| against time from its own start, on a log axis. Steps that decay alike lie on top of each other; one that is slower stands out. It plots \|I\|, not \|I − I_ss\|, because the latter crosses zero in the tail and wrecks a log axis. |

The three current views (the two below and the one-step current above) have a **Current axis** choice. **log \|I\|** (the default) puts the tails beside the peaks but cannot show a sign: a current that crosses zero dips sharply there, and a tail that flows the other way looks like the rest. **signed, log** draws the signed I, anodic up and cathodic down, on a log scale either side of zero, linear only in a thin band at zero (its width, a decade below the smallest step-end current, is stated under the plot). **signed, linear** draws I as it is; the tails flatten beside the peaks.
| **All steps: spectra at each step's end** | The last spectrum of every step, less the first spectrum of the first step: how the film's absorption moved along the staircase. |
| **All steps: bands vs potential** | ΔA at the end of each step at two wavelengths, the largest fall (the bleach) and the largest rise (the polaron), against the step's measured E. Both wavelengths come from the step that changed most (see Part 2, *Every-step views*). |

In the every-step views the colour runs from dark (early) to light (late), and the
legend names at most five steps: the first, the last and a few between.

A swept step is marked `[Z]` in the step list; its impedance is on the **Impedance**
tab.

The formulas, the windows and every threshold behind a concern are in Part 2,
*PITT — charge per step* and *Impedance — C′, the models and the self-consistency
check*.

### GITT

For a run with a GITT. It reads `{folder}_gitt.h5` and never changes it. Each step is
one pulse at the set current followed by its relaxation at 0 A; a rest before the
first pulse, if the run had one, comes first and sets the starting potential. Each
step gives one row of the table; **Save table (CSV)** writes them all, with `#` lines
naming the run and the film thickness used. The thickness is the film bar's, as for
every other tab.

What each step's numbers mean (the formulas are in Part 2, *GITT — per pulse*):

- **q** is the measured current integrated over the whole step, pulse and relaxation.
  **q_set** = I × pulse length is what was asked for; they should agree within 5%. At
  0 A the Autolab still passes a small zero offset, and that is charge the film
  received too, which is why q, not q_set, is used.
- **E_relaxed** is the mean potential at the end of the relaxation, and **drift** its
  slope there. A relaxation still drifting gives a bound, not an equilibrium value.
- **Rs (switch-off)** is the step in E when the current switches off, divided by I
  (column `Rs_switch_off_ohm`; called R_off until 2026-12-09, which read as an offset). It is
  the solution resistance PLUS the film's fast interfacial arc, which settles well
  inside the first 0.1 s sample: on the 2026-12-04 film it was 2–3 kΩ and matched
  the impedance sweep's Rs + Rct (2.1 kΩ at 0.6 V), not Rs (~200 Ω).
- **dE_s** is the change in E_relaxed from the step before, and **C = q / dE_s** the
  film's capacitance over that step.
- **dE/d√t** and its **R²**: during a pulse into a film limited by diffusion, E is a
  straight line in √t. The fit leaves out the pulse's first sample.
- **dE_t** = dE/d√t × √τ: the √t line carried back to the moment the current
  switched on. The steepest part of the transient comes before the first sample
  (0.1 s), so E(last) − E(first sample) reads dE_t short and D high (by 1.2–1.6× on
  a simulated film).
- **D** by Weppner–Huggins, using the film thickness. It is valid only while the
  pulse is short compared with the diffusion time across the film (τ ≪ L²/D), and
  the step says so when it is not. τ is the applied pulse length.

A step a check objects to keeps its numbers, with `?` beside the flagged columns, a
ring on the plot, and the reason in **reasons**: the potential left the safety window
(the run stopped there), the step ended some other way than planned, the measured
charge is more than 5% from the set charge, the relaxation had not levelled off, the
pulse is not linear in √t (R² < 0.99), or τ is not ≪ L²/D.

| Plot | What it shows |
|---|---|
| **Relaxed E vs charge** | The equilibrium titration curve: E_relaxed against the running total of q (0 at the rest), with E at the end of each pulse beside it. The gap between the two is the overpotential the pulse needed. |
| **C per pulse vs potential** | C at the midpoint of each step's relaxed potentials. |
| **D vs potential (Weppner–Huggins)** | D per pulse at the same midpoint, on a log axis by default (the **D axis** choice beside the plot list switches it to linear); a ringed pulse is in the table with its reason (often τ not ≪ L²/D on the first pulses). |
| **Step potential** | One step's E against time: the pulse, the IR step at switch-off, the relaxation. |
| **All steps: potential vs run time** | Every step on the run's own clock: the whole titration as one trace. |
| **All steps: overlaid from each start** | Every step's E − E at its start, in mV, against time from the pulse: pulses that respond alike lie on top of each other. |
| **Absorbance: bands vs charge** | As on the PITT tab, against the running charge instead of potential. |
| **Absorbance: ΔA per charge vs potential** | Each band's ΔA over the whole step divided by the charge q. With the film area set (film bar) it is the coloration efficiency η = ΔA / (q/area), cm² C⁻¹; without it, ΔA per mC. |
| **Absorbance: ΔA after the pulse vs potential** | The share of each step's ΔA that arrived after the current stopped, in %. |
| **Absorbance: one step, ΔA vs time** | The chosen step's two bands from its first spectrum, with the moment the current stopped marked. |
| **Absorbance: spectra at each step's end** | As on the PITT tab. |

**The absorbance through each pulse.** Each pulse puts a known charge into the film,
so the spectra say what that charge did. The two bands are the run's own: the
wavelengths of the largest rise and the largest fall at the most-changed step's end,
as for *Bands vs charge*, each averaged over ±5 nm. For each pulse (not the rest):

- **dA** runs from the step's first spectrum (the pulse's start) to the mean of the
  relaxation's last 5 s.
- **dA_after** is the part that arrived after the current stopped, and
  **frac_after** its share of dA. No charge enters then, so a change means charge
  spreading through the film's depth, or the film itself changing (polarons pairing,
  the film reorganising). Below 0, the band moved back.
- **dA_per_q** and **η** (with the area) are dA per charge. η stays constant if
  every charge makes the same species. A trend says charge is going somewhere else:
  a different species, something optically silent, or a band near saturation.

Concerns, in **A_concerns**, ring the point and keep the number: dA within 3× the
band's noise over the last 5 s (no share after the pulse is given then); the band
still moving more than 10% of dA over the last 10 s (as for E_relaxed: dA and the
part after the pulse are bounds); a step that ended before relaxing (an E limit),
whose dA is the pulse's alone.

### PITT › Impedance

For a run whose PITT had the impedance box ticked. It reads the PITT tab's analysis
(one film size, one typed R) and lists only the swept steps; a step whose sweep fails
the self-consistency check is marked `[fails KK]`, and one whose DC potential (the
instrument's own `vdc`) strayed more than 10 mV from the step's is marked `[not at this
E]`: it is not that step's impedance, and its R is never used for the PITT D. Every
sweep is fitted with four models:

| Model | Circuit | When it is the one |
|---|---|---|
| **CPE alone** | Rs + CPE | A film that passes no DC current on the sweep's time scale: the low-doping steps of the 2026-12-04 film. |
| **CPE Randles** | Rs + CPE ∥ Rct | An interfacial arc: that film at 0.4 and 0.6 V, Rct falling as doping rose. |
| **CPE + transmission line** | Rs + CPE ∥ (Rct + Z_TL) | The film's ion resistance and capacitance spread through its thickness, giving D = L²/(R_ion·C). Only meaningful once the sweep reaches the film's capacitance, below about 1/(2π·L²/D) — about 2 mHz for, say, D = 10⁻¹² cm²/s and 100 nm. |
| **Randles (ideal Cdl)** | Rs + Cdl ∥ Rct | For reference: it missed every sweep of the first real film by 10–20%. |

A **CPE** (constant-phase element) is a capacitor whose phase is not quite −90°:
admittance Q(jω)ⁿ, n = 1 a capacitor. On the first film n was 0.78–0.83 at every
potential, and no ideal-capacitor model fitted.

| Plot | What it shows |
|---|---|
| **Fit: Nyquist, residuals above** | The sweep and each model's curve, the residuals (% of \|Z\|, real ●, imaginary □) in a strip above. The legend gives each model's misfit and AICc; the parameters are in the table, and in the legend when one model is chosen; `?` marks a parameter this sweep does not determine. |
| **Fit: Bode \|Z\| and phase, residuals above** | The same against frequency: where a model leaves the data shows here more plainly than on a Nyquist plot. |
| **Self-consistency (Kramers–Kronig)** | How far each point is from the nearest response ANY linear, unchanging system could give. Within ±5% passes. A sweep that fails changed while it was measured (the film drifting during a slow sweep, the instrument changing range) or was not linear; no model fitted below where it fails can be trusted. |
| **C′ vs frequency** | C′ = Im[1/(Z − R_s)]/ω, the capacitance behind the series resistance, with −1/(ωZ″) beside it for reference. With any DC path the latter climbs without limit at low frequency, which is why C′ is the one to read. The plateau at low frequency is the film's capacitance; if C′ is still rising at the lowest frequency, the value there is a lower bound and the PITT table's **Z_concerns** says so. |
| **All sweeps: Nyquist** | Every sweep on one plot, dark (early) to light (late); a sweep failing the check is dotted. |

On the Bode and C′ views an **Axis** choice sets the \|Z\| or C axis to **log** (the
default) or **linear**. Frequency stays on a log axis.

**Model** draws one model or all four. The table has one row per sweep and model:
rms misfit, AICc and **dAICc** (its difference from the lowest; under about 2 does
not tell two models apart), every parameter with its SD, the transmission line's D,
the self-consistency result and the model's concerns. **Save table (CSV)** writes it.

### Film

Called **Compare** until 2026-12-09. D, C and R against potential from every technique on one plot (**Plot** picks which; D and R are on a log axis by default, and the **Axis** choice beside it switches them to linear):

| | GITT | PITT | Impedance |
|---|---|---|---|
| **D** | Weppner–Huggins per pulse | long-time decay, R-corrected (dotted when there is no R: a lower bound) | transmission line, when the sweep determines it |
| **C** | q / dE_s per pulse | dQ/dE per step (with the head) | C′ at the lowest frequency; the transmission line's C |

**C** also has the CV, when a run has one: **i / v** from the last complete cycle,
each direction, averaged over every 50 mV (◇; the reducing sweep hollow and dashed, as
a return leg). Like the DOS it includes the double layer and is a capacitance only at
quasi-equilibrium: when the two directions' peaks disagree, every CV point is ringed
with that reason.
| **R** | Rs (switch-off) at each pulse's end | | Rs + Rct of the CPE Randles fit |

It takes the loaded run and any others added with **Add run…** (a GITT and a PITT on
one film are usually two runs); **Clear added** drops them. Every run is analysed with
the film bar's film size and series R. Circles are GITT, squares PITT,
triangles impedance, diamonds CV; the return leg is hollow and dashed. A point a check objects to
is ringed, and the table under the plot has every point with its reasons. Where the
techniques agree a number is believable; where they part, the difference is the
finding.

## 6. Band fits

Fits the transient at **every wavelength** in a range, for one segment or for the
whole ladder, and plots τ against wavelength. One step's band is under its fit on
Analysis › **Fits** (§5); every step's is Analysis › Ladder › **Band**, described here.
Band Fits was a top-level tab of its own until 2026-12-09. A τ that varies across an absorption
band says the band is not one species relaxing, which a single probe wavelength
cannot show.

| Control | Purpose |
|---|---|
| **Segment** | The step to fit. CVs are not offered: a sweep has no single transient. |
| **Wavelengths** | The range fitted, one fit per detector pixel. |
| **Model / Time window** | As on Fits (0 = the whole segment). Pre-filled from it the first time the view is shown, and its own after that. |
| **Fit this segment / Fit all segments** | One segment, or every segment offered. |
| **Show all segments / Plot potentials / log tau axis** | The ladder of band results against potential, a range of potentials to show, and a logarithmic τ axis. |
| **Save CSV…** | Every wavelength's fit, in long format across segments. |

Each wavelength is fitted exactly as a single-wavelength fit is on the Analysis tab:
the same models, bounds, uncertainties and checks (Part 2, *The models* to *When a fit
is flagged*). A wavelength that does not converge is recorded as such and the rest of
the band carries on.

---

# Part 2 — The mathematics

## Every analysis method, and where to check it

Each row is one number the program reports: how it is made, the function that makes
it, and the section that explains it. The functions are in `spec_echem/`, which has no
Qt and no hardware, so any of them can be called from a notebook on your own data to
check a number by hand. Every saved CSV starts with `#` lines saying which settings
made it (see *Where things are recorded*).

| Number | Method | Function | Section |
|---|---|---|---|
| Absorbance A | −log₁₀((sample − dark)/(reference − dark)) | `data.compute_absorbance` | *Absorbance* |
| Probe wavelength (auto) | argmax / argmin of the signed ΔA, ≥ 410 nm, ≥ 10× noise | `analysis.probe_wavelength` | *Choosing the wavelength* |
| τ, τ₁, τ₂, β | bounded least squares (exp, biexp, stretched); t = 0 at the trigger | `analysis.fit_transient` | *The models* |
| ⟨τ⟩ and its 95% CI | integral mean of the fitted decay; delta method, full covariance, Student t | `analysis.fit_transient` | *Mean relaxation time*, *Uncertainty* |
| Residual split | successive-difference noise against model miss | `analysis.fit_transient` | *The interval is a within-model number* |
| τ across a band | the same fit at every pixel | `analysis.fit_band` | §6 Band fits |
| Step charge Q | trapezoid ∫I dt; leak = tail mean; corrected = Q − ¾·leak·T | `charge.analyse_step` | §5 Ladder › Charge |
| Integration check | the same integral from every other sample | `charge.integrate_every_other` | §5 Uncertainties |
| Q_head | an exponential through the first 3 samples, run back to switch-on | `charge.head_charge_max` | §5 Uncertainties |
| Carrier / charge density | \|Q\| / (e·A·d), \|Q\| / (A·d) | `charge.carrier_density`, `charge.charge_density` | §5 Ladder › Charge |
| Bleach | (A₀ − A)/A₀; its ± from block averages | `charge.bleach_fraction`, `charge.block_sem` | §5 Ladder › Charge |
| Q out / Q in | \|Q_dedope\| / \|Q_dope\| | `charge.reversibility` | §5 Ladder › Charge |
| PITT dQ, dQ_ramp, dQ_u | ∫I dt − I_ss·T; the ramp bound; three parts in quadrature | `pitt_analysis.analyse_pitt_step` | *PITT — charge per step* |
| PITT C, C/V, g(E), R_dc | dQ/dE at E_mid; C/(e·V) at −E_mid; dE/ΔI_ss | `pitt_analysis.analyse_pitt_step` | *PITT — charge per step* |
| PITT Q(E), hysteresis | running sum of dQ per leg; gap, closure, centre shift | `pitt_analysis.running_charge`, `pitt_analysis.staircase_hysteresis` | *PITT — charge per step* |
| GITT q, E_relaxed, Rs (switch-off), C | per pulse, on the step's own clock | `gitt_analysis.analyse_gitt_step` | *GITT — per pulse* |
| GITT D | Weppner–Huggins, 4L²/(πτ)·(dE_s/dE_t)², valid for τ ≪ L²/D | `gitt_analysis.analyse_gitt_step` | *GITT — per pulse* |
| Bands per step | largest fall and rise of the most-changed step's ΔA | `staircase_views.band_wavelengths` | *Every-step views* |
| C′(ω), C at low f, Cdl | Im[1/(Z − R_s)]/ω; a plateau test; the flattest high-f stretch | `impedance.capacitance_spectrum`, `impedance.low_frequency_capacitance`, `impedance.high_frequency_capacitance` | *Impedance — C′, the models and the self-consistency check* |
| Randles R_s, R_ct, C_dl | least squares on the relative complex residual | `impedance.fit_impedance` | *Impedance — C′, the models and the self-consistency check* |
| CPE, CPE Randles, CPE + line; best model | the same, in four models; lowest AICc | `impedance.fit_all`, `impedance.best_model` | *Impedance — C′, the models and the self-consistency check* |
| Self-consistency (KK) | linear Kramers–Kronig: fixed R ∥ C ladder, worst point > 5% fails | `impedance.kk_check` | *Impedance — C′, the models and the self-consistency check* |
| Impedance D | L²/(R_ion·C) of the CPE + line fit | `impedance.tl_diffusion` | *Impedance — C′, the models and the self-consistency check* |
| PITT D | late current = A e^(−kt) + I_bg; Wen–Huggins, R-corrected by Montella | `pitt_analysis.long_time_fit`, `pitt_analysis.montella_d`, `pitt_analysis.step_diffusion` | *PITT — charge per step* |
| D, C, R by technique | the above, side by side by potential | `cross_check.run_points` | §5 Film |
| CV DOS g(E) | i/(v·e·V), v measured from the data | `analysis.density_of_states` | *Density of states* |
| DOS σ and centre | Gaussian + constant; also with the kT smearing fitted out | `analysis.fit_gaussian_dos` | *How it is plotted, and why* |
| Tail energy E₀ | a straight line in log g against E, with its R² | `analysis.fit_exponential_tail` | *The equilibrium check* |
| Sweep separation | the two directions' highest interior peaks, flagged past 150 mV; a lower bound when one sweep has no peak in the window | `analysis.dos_equilibrium_check` | *The equilibrium check* |

The film volume is V = area × thickness throughout, from the run's film record (§5).

## Absorbance

```
A = −log₁₀( (sample − dark) / (reference − dark) )
```

Computed at acquisition and stored; the analysis never recomputes it.

## Choosing the wavelength

**auto** uses the **signed** change in absorbance across the segment:

```
ΔA = A(end) − A(start)
λ_grows    = argmax(ΔA)
λ_bleaches = argmin(ΔA)
```

Signed, not `|ΔA|` — the bleach is often larger than the growth, so a magnitude would
return π–π* while you believed you were watching the polaron.

**Which one is the polaron depends on the segment.** On doping the polaron grows and π–π*
bleaches; on **dedoping the polaron decays** while π–π* recovers. The program maps by
segment type.

**A CV is compared against its most-doped point, not its end.** A CV returns to where it
started, so A(end) − A(start) measures only drift. Instead the comparison is against the
spectrum that differs most from the first — the doped vertex, found from the spectra
themselves because the CV file has no time column to locate it by potential. On one real
run that spectrum came 66 s into a 73 s sweep, and the growing band was 799 nm.

Two guards, both learned from real data:

- **Pixels below 410 nm never win.** At the blue edge the lamp delivers essentially
  nothing — a measured 416 counts against 41 250 at 780 nm — so the absorbance there
  swings wildly on noise alone and was beating the real polaron band on every segment.
- **A pixel must clear 10× its own noise.** Noise is estimated from the *second*
  difference along time (÷√6), which cancels any smooth trend; the first difference would
  measure how fast the signal is changing, not how noisy it is.

## The models

```
exp         y = A + B·exp(−t/τ)
biexp       y = A + B₁·exp(−t/τ₁) + B₂·exp(−t/τ₂)
stretched   y = A + B·exp(−(t/τ)^β)
```

- **A** is the asymptote — what the curve approaches as t grows.
- **B** is the amplitude of the part that decays. **A negative B means a rising
  component**, which is correct for a polaron band growing to a plateau.
- Hence **y(0) = A + ΣB**, shown on the full legend next to the measured first point
  (on the short one only when they disagree). They
  should agree roughly; a large gap says the model misses the earliest behavior.

For a sum of parts, **the prefactors normally share a sign** — two components of one
process pull the same way. Opposite signs mean either competing processes (one band
feeding another) or a fit that has wandered somewhere unphysical. The program flags it and
leaves the interpretation to you.

### Bounds

- `τ > 0` — a negative time constant is a growing exponential, not a slow decay.
- `0.05 ≤ β ≤ 1` — above 1 is a *compressed* exponential, a different physical claim this
  model does not make. The lower bound exists because ⟨τ⟩ involves Γ(1/β), which overflows
  past 1/β ≈ 170.

## Mean relaxation time ⟨τ⟩ — and why it is not τ

The ladder plots **⟨τ⟩**, not the fitted τ. For a stretched exponential τ alone is *not*
the relaxation time, so comparing raw τ between models or samples would be wrong in a way
that looks entirely plausible.

```
exp         ⟨τ⟩ = τ
biexp       ⟨τ⟩ = (|B₁|τ₁ + |B₂|τ₂) / (|B₁| + |B₂|)
stretched   ⟨τ⟩ = (τ/β)·Γ(1/β)
```

Both non-trivial forms are the integral definition **⟨τ⟩ = ∫₀^∞ f dt / f(0)**, where f is
the decaying part — verified numerically, not assumed.

**One deliberate departure.** The biexp form uses `|B|`, not `B`. With same-sign
amplitudes the two agree exactly. With *opposite* signs the signed version partly cancels
and leaves the range of its own components — a measured case gave 0.117 s from τ₁ = 0.553 s
and τ₂ = 4.11 s, and went negative once the denominator crossed zero. A mean outside
[min τ, max τ] is not a mean. So for competing processes the ladder shows a bounded
weighted average, and the sign flag tells you that you are in that regime.

## Uncertainty

⟨τ⟩ is a nonlinear function of several fitted parameters, so its uncertainty is **not**
the τ standard deviation. It is propagated by the delta method using the **full**
covariance matrix:

```
σ² = ∇f ᵀ C ∇f          gradient computed numerically
CI₉₅ = t(0.975, n−p) · σ
```

The off-diagonal terms matter: τ and β are strongly anticorrelated in a stretched fit, and
using only the diagonal overstates the error. Student *t* rather than a flat 1.96 because a
short segment fitted with a five-parameter biexp can have few degrees of freedom.

Validated against Monte Carlo — refitting noisy realisations and taking the spread of ⟨τ⟩ —
agreeing to 2% (stretched) and 16% (biexp), and reducing exactly to the τ standard
deviation for a single exponential.

### The interval is a WITHIN-MODEL number

It answers "given this model over this window, how well is ⟨τ⟩ pinned". It does **not**
cover whether the model is right. The covariance assumes independent residuals, and a
systematic misfit breaks that assumption — but widening the bar would hide a model problem
rather than fix it.

The honest companion is the **residual split**, on the full legend and in **All fits…**:

```
resid: noise 3.2e-04, model-miss 1.5e-03 (1.4% of swing)
```

Successive differences cancel any smooth trend, so the point-to-point scatter **is** the
measurement noise; the RMS above that is a curve the model failed to follow. This ranks
models directly. On one measured segment: exp left 10.2× the noise, stretched 4.6×, biexp
2.2× — so biexp described that transient four times better than stretched, which no
parameter uncertainty could have told you.

**That ranking is specific to a system.** A more dispersive material may well rank
stretched above biexp. Re-read the split per sample.

## When a fit is flagged

Two tiers, and neither hides anything:

- **FIT DID NOT CONVERGE** — no parameters exist. There is genuinely nothing to show.
- **NEEDS REVIEW** — it converged but a check objected. The curve is drawn dashed in
  amber, **every parameter stays in the full legend** (the short one names the concern
  in a few words, the whole reason under the plot), the table shows `? value`, and the point
  is plotted on the ladder with a ring. The reason travels with the numbers.

Checks that raise a concern:

| Check | Why |
|---|---|
| τ ≤ 0 | Not a decay. |
| β outside (0, 1] | Not a stretched exponential. |
| **τ > 10 × the fitted window** | Not measurable from the data. A near-straight line is a *very* well-determined exponential with an enormous τ and a tiny uncertainty, so the SD check cannot catch it. A measured case returned τ = 5.5×10¹¹ s from a 60 s segment. |
| SD > 50% of τ | The number is not a measurement. |
| Prefactors differ in sign | Competing processes, or a fit gone wrong. |

A flagged ⟨τ⟩ can be orders of magnitude from the rest and flatten the ladder. That is the
honest cost of not hiding it — use **log y**, or uncheck that trace.

### Leaving rungs out on purpose

Well below threshold there is little to switch. The transients are small, the fits are
poor, and a τ of 10⁷ s from a trace that never settles will flatten every rung above it
onto the axis. Two controls under the ladder deal with that, and the distinction between
them and everything else in this document matters:

**Nothing here is automatic.** The software flags; it never removes. These two controls
remove, and they only do it because you ticked them. Both are off by default, both state
in a footnote under the plot exactly what they took out, and the footnote says *"these
are choices made here, not fit failures"* so a figure cannot be mistaken for one where
the data simply was not there.

- **hide flagged points** blanks the ringed needs-review points. The rungs keep their
  potentials — the surviving points are not renumbered onto a shorter axis — but the
  visible range follows what is left, which is the whole purpose. The fits are still in
  the table and in **All fits…**; only the plot changes.
- **potential range** restricts the ladder to a span. Use it to drop rungs below the
  doping onset. Ticking the box fills the ends with the full span that is currently
  plotted, so it never removes anything until you move one, and a range you set is not
  silently widened when you fit another segment.

If the filters empty the plot, it says which filter did it rather than sending you to the
**Show** toggles.

**The honest use of both is to show the trend among fits you trust, not to improve one.**
A ladder with rungs removed is a different figure from one without, and the footnote is
what lets a reader tell. If a rung below threshold fits badly, that is itself a result
about where the film starts switching — worth noting before you hide it.

## PITT — charge per step

Code: `spec_echem/pitt_analysis.py`, `analyse_pitt_step`. Step k goes from the
potential of step k−1 to its own setpoint. Time is the step's own clock.

**Which samples count.** Every sample of the step, except on a step swept for
impedance: there the hold is the samples before the first gap longer than 5 sample
periods, the sweep is that gap, and the samples after it are left out of the charge
(the table counts them). A gap in any other step is the Gamry starting a new curve
mid-hold, at the same potential with the cell on, and the samples after it still
count. A Gamry curve returns at most 1000 points, so a hold longer than 90 s at
0.1 s runs as several curves end to end.

**The tail** is the last min(5 s, 0.2 × hold) of the step. Over it:

```
E      = mean(E_measured)              never the setpoint
E_u    = block standard error of E     (charge.block_sem, 5 blocks)
I_ss   = mean(I)                       the steady (leak) current
```

**The charge**, with T the hold's duration and I_ss,prev the previous step's:

```
Q_raw    = ∫ I dt                              trapezoid
dQ       = Q_raw − I_ss · T                    leak constant all step
dQ_ramp  = Q_raw − ½ (I_ss,prev + I_ss) · T    leak rising from the previous step's
u_background  = |dQ − dQ_ramp| / 2
u_integration = |Q_raw − Q_every-other-sample|
u_noise  = 2σ · √(Σ wᵢ²)
dQ_u     = √(u_background² + u_integration² + u_noise²)
```

σ is the scatter of the tail current about a straight line, and wᵢ is each sample's
weight in dQ: its trapezoid weight, less T/n_tail for a tail sample, because the leak
subtracted is the mean of those same samples.

**The head.** Q_head = `charge.head_charge_max(t, I − I_ss, t₀)`: an exponential
through the first 3 samples, integrated back over the t₀ before the first sample. It
is an upper bound (the real current is capped by the cell resistance) and a bias of
one sign, so it is a column of its own and never part of dQ_u. 0 if the first sample
is at t = 0.

**Per potential**, with ΔE = E_k − E_(k−1):

```
E_mid  = ½ (E_k + E_(k−1))
C      = dQ / ΔE                   C_u/C = √((dQ_u/dQ)² + (ΔE_u/ΔE)²)
C_head = (dQ + Q_head) / ΔE
C/V    = C / V                     F cm⁻³
g(E)   = C / (e · V)               at the energy −E_mid, eV⁻¹ cm⁻³
R_dc   = ΔE / (I_ss − I_ss,prev)
```

The first step and the end dedope have no C: the potential before the first step is
not measured, and the dedope is a reset, not a step of the staircase.

**Concerns**, with the thresholds that raise them:

| Concern | When |
|---|---|
| reached the maximum hold | the step ended on its maximum: not at equilibrium |
| cut short | ended by Stop, Abort or an error: dQ is a lower bound |
| cutoff never judged | the cutoff was below one count of the Autolab's current range |
| never settled | the potential never reached the setpoint |
| E off the setpoint | \|E − setpoint\| > 2 mV |
| current still changing | the tail slope carried over the step, \|slope\|·T²/2, > 5% of dQ, **and** the slope > 2× its own standard error |
| background large | u_background > 20% of \|dQ\| |
| head large | \|Q_head\| > 10% of \|dQ\| |
| wrong sign | dQ and ΔE have opposite signs |

**Along the staircase** (`running_charge`, `staircase_hysteresis`): Q(E) is the
running sum of dQ from 0 at the first step; the return leg carries on from the
forward total. The *gap* is the largest \|Q_forward − Q_return\| at the same
setpoint, over the forward total. The *closure* is the charge at the end of the
return leg over the forward total (0 = all of it came back). The *centre shift* is
the return leg's Gaussian centre less the forward leg's, from `fit_gaussian_dos` on C
against −E_mid, with at least 5 steps per leg.

**D from the long-time decay** (`long_time_fit`, `montella_d`, `step_diffusion`).
For a film on a blocking substrate stepped in potential, the current after the
first moments is a sum of exponentials, and late in the step the slowest is left:

```
I(t) ≈ A exp(−k t) + I_bg          fitted over t ≥ t₀ = 0.25 × the hold
no series R:   k = π² D / (4 L²)                      (Wen and Huggins)
series R:      k = b² D / L²,   b tan b = L² / (D R C)   (Montella, 2002)
               i.e. tan b = b / (k R C), solved for b in (0, π/2), then D = k L² / b²
```

C is the step's dQ/dE. b/(π/2) is **b_ratio**: 1 when R does not matter. Without R
the first line is used, and since R only slows the decay, that D is a **lower bound**.
**I_bg** is a slow background beside the decay (on the 2026-12-04 film, 0.7–2.7 µA on
the forward steps and near 0 on the return ones: doping had a slow process that
dedoping lacked). D's uncertainty is the fit's k only, not L, which enters as L².

Fitting the whole transient (R and D at once, Crank's series) was tried first and is
not used: on 100 s holds of a real film it could not tell R from D.

| D concern | Threshold |
|---|---|
| not one exponential | rms misfit over the window > 5% of the mean \|I − I_bg\| |
| not resolved | 1/k > half the hold |
| window too early | k·t₀ < 0.3: the next term (≥ 9× faster) may not have died away |
| no R | no sweep that determines Rct and none typed: D is a lower bound |
| R from a failed sweep | the sweep giving R fails the Kramers–Kronig check |
| sweep not at the step's E | the sweep's `vdc` strayed > 10 mV from the step's: its R is not used (typed R instead, else none) |
| correction large | b_ratio < 0.5: D rests on R more than on the decay |
| faster than RC | k·R·C > 1: no b exists, so R or C is wrong; D is the uncorrected one |
| line's C not the film's | the transmission line's C < 20% of the step's dQ/dE: its D is not the film's |

**The cross-check with the CV** (2026-12-10): the PITT's g(E) per step is drawn on
Analysis › CV beside the CV's DOS, and its C on the Film tab beside the CV's i/v.

## GITT — per pulse

Code: `spec_echem/gitt_analysis.py`, `analyse_gitt_step`. Each step is a pulse at the
set current I followed by its relaxation at 0 A. Time is the step's own clock, which
starts with the pulse; it is not re-zeroed to the first sample (about 50 ms in).

**Which samples are the pulse:** those with \|I\| > ½\|I_set\|. Everything after the
last of them is the relaxation.

```
q          = ∫ I dt over the whole step         trapezoid; q_total = running sum
q_set      = I_set × applied pulse length
τ          = time from the first pulse sample to the last
```

**The relaxation's end.** The tail is the last min(5 s, 0.2 × the relaxation):

```
E_relaxed  = mean(E) over the tail
drift      = slope of a straight line through E over the last 10 s,
             starting no earlier than 1 s after switch-off (the IR step is not drift)
```

**The IR step at switch-off.** The last pulse sample comes up to one sample interval
before the current actually stops, and the film keeps charging in that time. So E at
the end of the pulse is carried forward along the pulse's own slope (a line through
the last 1 s of the pulse) to the applied pulse length:

```
E_end  = E_last pulse sample + slope_pulse × (τ_applied − t_last pulse sample)
Rs (switch-off) = (E_end − E_first relaxation sample) / I_set
```

Without that carry R reads low: by a third on a 3 mF film sampled every 100 ms.

**Per step**, with E_start the previous step's E_relaxed:

```
dE_s     = E_relaxed − E_start           the equilibrium change
C        = q / dE_s
dE/d√t   = slope of E against √t over the pulse (first sample left out), with its R²
dE_t     = dE/d√t × √τ                   the change under current, back to switch-on
```

The drift at the end of the relaxation is reported and flagged, never corrected
for: standard GITT practice takes E at the end of the relaxation as the
quasi-equilibrium value.

**Weppner–Huggins D**, for a film of thickness L (in cm):

```
D        = (4 L² / (π τ)) · (dE_s / dE_t)²
τ_limit  = L² / D
```

The formula assumes semi-infinite diffusion: the pulse must end before the diffusion
front reaches the back of the film. That is τ ≪ L²/D, taken here as τ ≤ 0.1 L²/D.
Past it D is reported and flagged invalid, and the fix is a shorter pulse. Both D and
the limit scale as L², so a wrong thickness moves D but not the verdict.

**Concerns:**

| Concern | When |
|---|---|
| left the window | the step ended on the E limit: the run stopped there |
| ended otherwise | the step ended some way other than fixed or relaxed |
| charge off | \|q − q_set\| > 5% of \|q_set\| |
| not relaxed | \|drift\| × 10 s > 10% of \|dE_s\|: E_relaxed is a bound |
| not √t | R² of E against √t < 0.99 |
| D invalid | τ > 0.1 × L²/D |

## Every-step views

Code: `spec_echem/staircase_views.py` (the numbers) and `gui/tabs/staircase_draw.py`
(the plots), shared by the PITT and GITT tabs.

- **Timeline** uses each step's `time_potentiostat`, the run's continuous clock; the
  overlays use the step's own clock.
- **Spectra at each step's end**: the last spectrum of each step less the reference,
  the first spectrum of the first step (the film before the titration moved it).
- **Bands**: the step whose end spectrum differs most from the reference (the largest
  \|ΔA\| at any wavelength) picks the two wavelengths, since the last step may be a
  dedope back to the start. Its ΔA is smoothed over 9 points, the outer 5% of the
  detector at each end is left out, and the wavelengths of the most negative and
  most positive ΔA are the *largest fall* and *largest rise*. ΔA at those two
  wavelengths is then read for every step.

## Impedance — C′, the models and the self-consistency check

Code: `spec_echem/impedance.py`. A sweep at one DC potential gives Z at each frequency
f, ω = 2πf. Use the measured frequency (`zfreq`), not the one asked for, and only rows
marked `ok`.

```
R_s     = Re Z at the highest frequency
C′(ω)   = Im[1 / (Z − R_s)] / ω          the capacitance behind R_s
C_s(ω)  = −1 / (ω Z″)                    for reference only
```

Why C′ and not C_s: with any DC path behind R_s (a charge-transfer resistance, a
leak), C_s climbs without limit at low frequency, to 3150 µF at 1 Hz on a 1 µF dummy.
For R ∥ C, C′ equals C at every frequency, and for any RC network it falls with
frequency towards the total capacitance.

- **C at low frequency** is C′ at the lowest frequency. The plateau is reached when
  \|d ln C′ / d ln f\| ≤ 0.1 over the lowest 3 points (C′ then within about 5% of its
  limit). Not reached: it is a **lower bound** and says so.
- **Its ±** comes from the instrument's accuracy found on the Randles dummy (\|Z\| to
  0.5%, phase to 0.1°), propagated linearly through C′. It is large where the phase of
  Z − R_s is small; below 5° there is a concern.
- **R_s is an upper bound** when the phase at the highest frequency is beyond 10°:
  the high-frequency limit was not reached.
- **Cdl** (model-free) is the geometric mean of C′ over the flattest 3-point stretch
  on the high-frequency side.
- **The Randles fit**, Z = R_s + R_ct ∥ C_dl, is least squares on the relative
  complex residual (Z_fit − Z)/\|Z\|, real and imaginary parts, in log parameters. A parameter
  with a relative SD above 50% is "not determined by this sweep", and an rms misfit
  \|ΔZ\|/\|Z\| above 2% "misses the data".

**The film models** (`fit_all`), fitted the same way, seven starts each and the CPE +
transmission line also from the CPE Randles result:

```
CPE                    Z_Q  = 1 / (Q (jω)ⁿ),   0.3 ≤ n ≤ 1
CPE alone              Z = R_s + Z_Q
CPE Randles            Z = R_s + 1 / (1/R_ct + Q (jω)ⁿ)
transmission line      Z_TL = √(R_ion/(jωC)) · coth √(jω R_ion C)
CPE + line             Z = R_s + 1 / (1/(R_ct + Z_TL) + Q (jω)ⁿ)
                       D = L² / (R_ion C)
AICc                   n ln(RSS/n) + 2k + 2k(k+1)/(n − k − 1),   n = 2 × frequencies
```

The lowest AICc is **best**; a difference under about 2 does not separate two models.
n at 1 is reported as "an ideal capacitor here", not as a failure. The series R that
a PITT step's D uses is R_s + R_ct of the CPE Randles fit, when R_ct is determined
(`series_r`).

**The self-consistency check** (`kk_check`, the linear Kramers–Kronig test): fit Z with
a series R, a series C and a ladder of R ∥ C elements whose time constants are FIXED,
1.5 per decade across the sweep, by linear least squares weighted 1/\|Z\|. Any linear,
stable, unchanging system can be written that way, so a sweep the ladder cannot follow
is not one. Few enough elements that it cannot follow noise or a jump. The worst point
beyond **5% of \|Z\|** fails: on 2026-12-04 the consistent sweeps' worst points were
0.5–3.8% and the failing ones 7.6–23%, all at 1–4 Hz on the PITT2 runs at 0.4 V and up.

## Density of states

On Analysis › **CV** (the Data tab until 2026-12-10). **Plot** chooses this view or the
CV's optics (*Absorbance and dA/dE against potential*, after this section). The film size is the film bar's,
and the line under the plot says which size was used and where it came from
(`measured <date>`, `ESTIMATE, provisional`, or the Parameters tab for a run that
recorded none).

| Control | Purpose |
|---|---|
| **DOS range** | The potential window, the same for both directions (below). |
| **DOS axis** | **log** (default) or **linear**. Linear shows the shape near the peak and draws the non-positive points that a log axis has to leave out. |
| **energy on Y** | The transpose (*Axis orientation*, below). |
| **PITT** | When the run, or an added run, has a PITT: each step's g(E) = dQ/dE / (e·V) as a square at −E_mid, with the extrapolated head when there is one; hollow for the return leg. The same quantity from a staircase, each step much closer to equilibrium than a sweep. Steps outside the DOS range are left out, as the CV is. |
| **Fit curves** | On (default): the Gaussian, or the exponential tail when there is no peak, drawn through each direction. Off: the data alone; the fitted widths stay in the legend. A scan-rate series never draws them. |
| **Footnote** | On (default): the text under the plot (scan rate, film size, what the markers mean, any NOT AT EQUILIBRIUM warning). Off: no text under the plot; a warning moves to the line above the plot instead. The exported CSV's header carries all of it either way. |
| **Add run… / Clear added** | Other runs' CVs on the same plot: a **scan-rate series**. Each curve is labelled with its rate (measured from its spectra, else its recorded rate, and the footnote says which); one color per run, solid oxidizing, dashed reducing. The film bar's size is used for every run, so add only runs on the same film. In a series the model curves are left out; each label still carries its σ or E₀. |

> **Status: not yet validated.** The calculation is implemented and its arithmetic has
> been checked against the raw CV. Three things stand between it and a trusted DOS:
>
> - **No CV has yet been shown to be at quasi-equilibrium.** That takes a scan-rate
>   series whose i/v curves converge as the scan slows, with the two directions
>   coming together. The first series on a real film (2026-12-11) did not show this.
>   Every plot says NOT AT EQUILIBRIUM when its two directions disagree.
> - **No baseline is subtracted:** neither the capacitive one nor a steady faradaic
>   current. Dividing by v magnifies a steady current at slow rates. On 2026-12-11 a
>   reduction current of about −1 µA below 0 V and a side current above +0.45 V
>   dominated the 2 mV/s curve.
> - **The energy is relative,** the applied potential negated, not referred to
>   vacuum (see the end of this section).
>
> Treat σ and E₀ as exploratory. The PITT's g(E), each step much closer to
> equilibrium, is the better comparison.

For a sweep slow enough to be quasi-equilibrium, the current *is* the differential charge:

```
i = v · dQ/dV        →        g(E) = i / (v · e · V_film)        E = −eV
```

Units: (C/s)·(s/V)/(C·cm³) = eV⁻¹cm⁻³. `V_film = area × thickness`.

**Which sweeps are used.** The last full sweep in each direction. A CV of one cycle
that starts at 0 V (0 → −0.5 → +0.8 → 0 V, say) has no full sweep back down: its
return runs only from the top vertex to 0 V. Then the longest partial sweep is used
instead. Its legend entry says `[partial: +0.80 to +0.00 V]`, and the footnote says
the sweep is partial. Run two or more cycles to get a full return.

**The scan rate is measured from the data**, not taken from the form. `CV.txt` has no time
column, but the CV's spectra file carries corrected times, and total path swept ÷ elapsed
time is the rate. On one run that gave 98.4 mV/s against a nominal 100 — and it works for
runs with no metadata at all.

**The sweep rate is signed.** On the reverse sweep both `i` and `dV/dt` are negative, so
the quotient is positive — a DOS is positive whichever way the sweep runs.

**Last complete cycle, directions separate.** A CV usually starts and ends partway along a
sweep, so the first and last sweeps are partial and are skipped. Forward and reverse are
never averaged: hysteresis between them is a real effect.

Rising potential removes electrons (**oxidizing**, p-doping); falling potential puts them
back (**reducing**). The curves are labeled accordingly.

### How it is plotted, and why

**Log y-axis.** A DOS spans orders of magnitude and the literature reports the
distribution "over about two of them"; a linear axis flattens the tails, which is where
the interesting part is. Points at or below zero cannot appear on a log axis — those are
the sweep turnarounds, where the current has not reversed yet — so the plot states how
many were excluded rather than losing them quietly.

**A Gaussian is fitted to each direction, and σ is reported in meV.** That width is the
quantitative descriptor the literature compares: HOMO distributions typically come out
**55–95 meV** and LUMO **55–65 meV**, with a narrow, intense DOS associated with edge-on
orientation and few film defects, and a broadened one with face-on orientation and
defects. A constant offset is fitted alongside, so an unsubtracted capacitive baseline is
partly absorbed rather than inflating σ.

**Two widths are shown.** The DOS read from a CV is the true DOS smeared by temperature
(the derivative of the Fermi function, about 47 meV wide in σ terms at 298 K), so the
fitted σ is broader than the film's own. The legend gives the width as measured and,
below it, the width with that smearing fitted out ("without kT", at 298 K):
a measured 74 meV is about 59 meV intrinsic. Check which one a paper you compare against
quotes before comparing.

Two things get flagged rather than reported as measurements:

- **σ at the window width** — the fit has railed against its bound, which means no peak
  is resolved in the range swept, not that the peak is very broad.
- **σ far above ~250 meV** — usually the unsubtracted capacitive baseline, or a sweep
  that does not span the distribution.

**The potential window matters more than anything else here**, and the one rule that
must not be broken is that **the same window is applied to both directions**. The *DOS
range* controls do exactly that: whatever bounds you set, oxidizing and reducing get the
same ones, so the hysteresis between them means something. A window that clips one
direction and not the other manufactures a difference that is not in the film.

The default is **−0.5 V to the sweep's own maximum** (filled in as a number, rounded up to the next mV, and refilled for each new CV unless you have changed it), which on a typical −0.5 to +0.7 V CV is the whole
sweep. The tempting alternative — starting at 0 V, below which a p-doping film is
nominally neutral — turns out to be the asymmetric case in disguise. On one real CV it
removed nothing from the oxidizing curve (its density at the 0 V edge is 0.3% of peak)
while cutting the low-energy half off the reducing one, whose Gaussian then railed at a
flagged 559 meV instead of resolving at 208 meV.

The cost of the wider window is that the capacitive region is included: outside the
doping range the current is double-layer charging, not the distribution being measured.
A constant offset is fitted alongside the Gaussian, which absorbs part of it. Raise the
lower bound if your film's doping **onset** is well above 0 V — it is film-dependent and
can be several hundred mV higher — but raise it for both directions, which is what the
control does.

### The equilibrium check — read this before quoting a σ

`g = i / (v·e·V_film)` rests entirely on `i = v·dQ/dV`, which says the film's charge
state is a function of potential alone. That is true only if the film keeps up with the
sweep. If it lags, the current at a given potential reflects how fast charge is moving,
not how many states are there, and the number the formula returns is a transient.

**The two directions are each other's control.** At equilibrium they measure the same
distribution and their peaks coincide: an ideal film shows ~0 mV between them. (The
familiar ~59 mV is for a *dissolved* species, where diffusion separates the peaks; a
film on the electrode has no diffusion to the surface.) The
tab computes the separation and, past **150 mV**, prints a red warning under the plot.
On a run well past that limit, every σ and E₀ on the figure describes a transient
rather than a density of states.

**Each direction's peak is its highest maximum inside the window**, never a point at
the window's edge. A sweep that runs into side current near the vertex has its largest
g there; comparing that with the other direction's real peak once reported "784 mV
apart" for waves about 260 mV apart (fixed 2026-12-15). When one sweep has no peak
inside the window at all, it is still rising at the edge, and the warning says so: the
two directions are **at least** the distance from that edge to the other peak apart.
When neither sweep has a peak inside the window there is nothing to compare, and no
warning is printed. Figures exported before 2026-12-15 may carry the old, larger
number; export them again.

The curves are still drawn and the fits still reported — they are the best available
estimate and the decision is yours — but the warning is the thing to act on. The fix is
experimental, not computational: **repeat the CV at a slower scan rate**. If σ and the
peak position stop moving as the rate drops, the film is at quasi-equilibrium and the
numbers mean what they say. If they keep moving, they do not.

A large separation is not always an artifact to be eliminated. Molecular rearrangement
in the doped state can genuinely shift the distribution seen on the way back, and a
lower-energy distribution after doped rearrangement is a reasonable expectation. But
that interpretation is only available *after* a scan-rate series has shown the
separation is not simply kinetic lag.

**If the sweep stops before the distribution turns over, there is no Gaussian to fit.**
A Gaussian needs a peak; fitted to a monotonic rising edge it rails against the window
and reports a width describing nothing. The tab then falls back to the **exponential tail
energy E₀** — the slope of log g against E, which is what an edge actually supports, and
a recognized feature of amorphous organic semiconductors in its own right.

E₀ comes with an **R²**, and that is the real guard: a tail that is not straight in log g
still produces a number, and only R² says it means nothing. On one real CV the two
directions gave R² = 0.66 and 0.36, so **neither a Gaussian nor a single exponential
describes that window** — which is a result, not a failure. Only a model the data
supports is drawn.

**Axis orientation.** Both conventions are in use, and which is right depends on what
the figure sits next to:

- **Energy horizontal, log DOS vertical** — what this tab does, and what the
  electrochemical-DOS papers use when the distribution is shown on its own.
- **Energy vertical, DOS horizontal** — the solid-state convention, used when the DOS is
  placed beside a band-structure or energy-level diagram so the two *share* the energy
  axis. If you want to line the DOS up against HOMO/LUMO levels, this is the one.

Nothing about the calculation changes; it is a transpose. The **energy on Y** checkbox
switches between them, and the log scale follows the DOS axis across the swap.

### What this implementation does NOT do yet

**The energy axis is the applied potential, negated — not an absolute scale.** The
convention is to reference to vacuum via an internal ferrocene standard:

```
E(vs vacuum) = −( E_applied vs Fc/Fc⁺ + 4.8 eV )
```

so a HOMO lands around −4.5 to −5.5 eV and can be compared with published values. Until
a reference offset and a measured ferrocene E½ are supplied, the axis here is **relative**
and the absolute numbers should not be compared with the literature.

Two cautions if you add that calibration. A recent absolute-calibration study puts
ferrocene's adiabatic ionisation energy in MeCN at **4.94 ± 0.05 eV** rather than the
customary 4.8, and notes that competing reference scales differ by **up to 0.3 eV**. And
a *pseudo* reference electrode drifts, so it cannot place an absolute scale on its own —
a ferrocene calibration in the same electrolyte is what fixes it.

### References for the DOS treatment

- Bässler *et al.*, *Mapping the Density of States Distribution of Organic Semiconductors
  by Employing Energy Resolved–Electrochemical Impedance Spectroscopy*, **Adv. Funct.
  Mater.** 2021 — Gaussian DOS over two orders of magnitude; σ ≈ 55–95 meV (HOMO),
  55–65 meV (LUMO). <https://advanced.onlinelibrary.wiley.com/doi/10.1002/adfm.202007738>
- *Tailoring the Density of State of n-Type Conjugated Polymers through Solvent
  Engineering for Organic Electrochemical Transistors*, **ACS Appl. Mater. Interfaces**
  2024 — DOS profile vs morphology; narrow/intense for edge-on, broadened for face-on.
  <https://pubs.acs.org/aamick/article-abstract/16/30/39693/1218480/Tailoring-the-Density-of-State-of-n-Type>
- *Absolute Calibration for Cyclic Voltammetry from the Solution-Phase Ionisation of
  Ferrocene*, **ACS Electrochem.** 2026 — ferrocene IE 4.94 ± 0.05 eV in MeCN; scale
  discrepancies up to 0.3 eV. <https://pubs.acs.org/doi/10.1021/acselectrochem.5c00382>
- *Modeling cyclic voltammetry and electrochemical impedance spectroscopy measurements of
  PEDOT:PSS layers with finite density of states*, **J. Appl. Phys.** 2026.
  <https://pubs.aip.org/aip/jap/article-abstract/139/22/225501/3394458/Modeling-cyclic-voltammetry-and-electrochemical>

### The area to enter

**The immersed coated area, one side** — the part below the electrolyte line.

- **Not the whole coated strip.** Film above the meniscus cannot dope; doping needs ion
  insertion, so a dry region contributes no charge however well connected. A 1 × 3 cm strip
  immersed 2 cm is 2 cm², not 3.
- **Not the optical spot.** The current integrates over the whole wetted film whether or
  not it is illuminated.
- It varies with immersion depth, so **check it each run**. The area scales the DOS
  directly; the wrong one gives the right shape at the wrong magnitude.
- Set it to **0** if unknown and the axis falls back to dQ/dV in C/V, rather than reporting
  a magnitude nothing supports.

### What the DOS does NOT do

- **No capacitive baseline subtraction.** Double-layer charging is not density of states,
  but whatever is removed changes the answer, so nothing is removed silently. A roughly
  flat pedestal across the window is the double layer. Bare conductive substrate in contact
  with electrolyte — uncoated margins, pinholes — adds to this without adding film states.
- **No automatic check that the scan rate was slow enough.** That is empirical: run
  several rates, add them with **Add run…**, and see whether `i/v` collapses onto one
  curve. If it does not, the result is a rate measurement, not a DOS. The PITT's points
  are the other check: a staircase is far closer to equilibrium than a sweep.
- **It assumes a uniform film of known volume.** Patchy coverage breaks that in a way the
  number cannot reveal. Treat absolute magnitudes as approximate; comparisons between runs
  on the same film are the trustworthy part.

---

## Absorbance and dA/dE against potential

Also on Analysis › **CV**, from **Plot**:

| Plot | What it shows |
|---|---|
| **Absorbance vs potential** | One band's absorbance against the potential it was measured at: the optical twin of the I vs E plot. The gap between the oxidizing and reducing sweeps is how far the film lags the sweep. |
| **dA/dE vs potential (optical DOS)** | The slope of that curve. Only what the film absorbs counts, so the double-layer charging and side currents in i/v are not in it. Where its shape matches the electrical DOS, both are believable; where they part, the difference is current that does not dope the film. A bleach falls as E rises, so its dA/dE is negative. |

Every cycle is drawn, solid oxidizing and dashed reducing. Each cycle number has
one fixed colour on every CV plot (I vs E, A vs t, A vs E, dA/dE) and in every run,
so cycle 2 of one run can be matched by eye to cycle 2 of another: black, purple,
green, ochre, pink, then the list repeats from cycle 6. The legend's first row is the key to the line style,
"── E ↑  - - E ↓", so it reads without the footnote; the legend sits in whichever
corner the data leaves emptiest. A cycle ends where the trace comes back through its starting
potential moving the way it first moved, as the potentiostat software counts them,
so a CV that starts at 0 V and ends there has a partial first sweep inside cycle 1.

| Control | Purpose |
|---|---|
| **Band** | **polaron** (the band that rises) or **π–π\*** (the band that bleaches). |
| **wavelength** and **auto** | With auto ticked, the wavelength that rises (polaron) or falls (π–π\*) most between the spectrum at the lowest potential and the one at the highest. Typing a wavelength turns auto off. |
| **dA/dE over** | The potential window for each point's slope: a straight-line fit to A over that many mV. 60 mV by default. Wider is smoother and blurs features narrower than the window. At 50 mV/s, with spectra about 10 mV apart, 30 mV holds only three spectra and is noisy. |

**How each spectrum gets its potential.** `CV.txt` has no time column, so each
spectrum is placed by the path swept: at the measured scan rate (above), the time since
the first spectrum gives the distance along the recorded potential trace. The two ends
line up exactly. A time offset between the instruments of 30 ms is 1.5 mV at 50 mV/s.

These views draw the loaded run only; added runs stay on the DOS view.

## Where things are recorded

**Every saved CSV starts with `#` lines that say how its numbers were made**, so two
files with the same columns can be told apart later. They name the run and the build,
and then whatever changes the numbers:

- **A fit plot:** the segment and trace; the wavelength and whether **auto** picked it
  or it was **typed**; the model; the window actually fitted, with its point count; the
  fit status; and every parameter.
- **The ladder:** one line per fitted segment, giving its wavelength, model and window.
- **Band fits:** the model, the wavelength range and the time window.
- **The Charge tab:** the film size, A₀, and the equilibrium-check settings.
- **The PITT and GITT tabs:** the run, the film size (or thickness) used, and how
  the numbers were made.

These lines describe the fit as it was made, not the controls as they are now. Read
the files with `pandas.read_csv(path, comment="#")`.

| What | Where |
|---|---|
| Output file formats | [`data-format.md`](data-format.md) — do not change |
| Analysis design and what real data changed | [`analysis-design.md`](analysis-design.md) |
| Operating procedure | [`sop.md`](sop.md) |
| Open work | [`../TODO.md`](../TODO.md) |
