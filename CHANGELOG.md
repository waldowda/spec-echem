# Changelog

All notable changes to spec-echem are recorded here.

This project is **pre-release** — the API is not stable, and minor versions may change it.
The output file format is the exception: it is treated as fixed, because downstream analysis
([`specechem_processing`](https://github.com/rajgiriUW/specechem_processing)) depends on the exact column
names, ordering, and filenames. See [`docs/data-format.md`](docs/data-format.md).

---

## [Unreleased]

**v0.4.0 in brief** (since v0.3.1): titrations with spectra on both rigs (PITT and
GITT, each step saved as the run goes), an impedance sweep inside the PITT (Reference
600 only for now), HDF5 output (PITT and GITT are HDF5 only; the text formats are
unchanged), and an Analysis tab organized by experiment: Fits, Ladder, PITT, GITT, CV
(density of states, A and dA/dE against potential, scan-rate series) and Film, with
export on every plot. Abort now keeps what a segment recorded.

**Not yet validated on hardware or on real data:** the density of states (no CV yet
shown at quasi-equilibrium; no baseline subtracted; the energy axis is relative), the
impedance film models, the PITT and GITT diffusion coefficients (not checked against a
known film), the AC amplitude's units (rms
or peak), the Autolab's cell-off check (2026-12-16; `Ei.CellOnOff` not yet compared with
the instrument), the 2026-12-22 refusal to start an Autolab CV or
doping run on a cell left on (simulated instruments only so far), and the Gamry Interface 1010E beyond its trigger runs. Checked on
dummy cells on both rigs 2026-12-17/18: Abort keeping data, the GITT window stops,
the Autolab GITT's 0 A start (including a trigger that never arrives), and Test
(sample) Save and Load.

### Added — "not yet validated" labels (2026-12-22)
- The plots of the CV density of states, the PITT and GITT D, the impedance model fits
  and the Film comparison say under the plot, and so in an exported figure, that they
  are not yet validated; the plot menu's tooltip says why. The PITT's impedance box is
  marked experimental. No number is hidden or changed.

### Changed — documentation (2026-12-22)
- The SOP says how to install `toolkitpy` and the 32-bit `avaspec.py`, tried on a new
  environment.
- The SOP covers PITT, GITT, the Data and Analysis tabs, the HDF5 files, the Autolab rig
  and the h5py install; README, STATUS and the release checklist are brought up to date.

### Fixed — findings of the pre-release review (2026-12-22)
A review of everything since 2026-11-15; each fix has a test. The Gamry
cell change was checked on a dummy the same day; the Autolab ones ran only against the
simulated instrument.
- **The Abort question said "the cell goes off now" in External mode**, where spec-echem
  cannot switch it. It now says to stop the sequence at the potentiostat too, and that
  during an impedance sweep the cell goes off once the frequency in hand finishes.
- **A Gamry Abort switches the cell off before reading the data back**, not after.
- **After an Autolab PITT or GITT that could not switch the cell off**, a CV or doping
  run is refused too (only a PITT or GITT was), and a PITT started after such a GITT
  no longer has its first step's potential overwritten with 0 V.
- **Three cases closed the whole app** from the PITT and GITT tabs: a data file busy or
  damaged when a view read it, a PITT step with under 3 current samples, and a GITT
  pulse that left the relaxed potential exactly unchanged. Each now says so instead.
- **An unreadable PITT, GITT or film file left the previous run's results (or series R)
  on screen** under the new run. They are cleared, and the tab names the file.
- **Exported Kramers-Kronig and C' figures had a linear frequency axis**; two GITT views
  lost their guide lines. Exports now match the screen.
- **An exported impedance fit lost its title and most of its residuals** (fit figures
  with a note under them were pushed up by the note's height).
- **Connecting without the Avantes library said "name 'AVS_Init' is not defined".** It now
  says the library could not be loaded, why, and that Simulated works without it.
- **The Nyquist plot was short, with an empty band over it.** It now fills the space;
  models that fit alike are drawn as interleaved dashes so each color shows. With matplotlib
  older than 3.6, enlarging the window also left a gap above the note under a fit plot.
- **The legends of the density of states and the impedance fits covered the data.** The
  DOS fits are now dotted in their sweep's color with no entries of their own; with
  several impedance models drawn, their parameters are in the table, and choosing one
  model puts them back in the legend.
- **A saved Test scan carries the dark and reference its absorbance was taken against**,
  not ones collected since.
- **The CV density of states' NOT AT EQUILIBRIUM check passed in silence when neither
  sweep had a peak inside the window**, even with the two highest at opposite ends. It
  now compares where each is highest.

### Fixed — a saved fit figure's labels on matplotlib < 3.6; tests on Windows (2026-12-17/18)
- **On matplotlib older than 3.6 (SpecEchem32 has 3.5.3), a saved fit figure's
  footnote sat on its x-axis label, and the residual panel covered the main panel's
  offset text ("1e-5").** Seen on the Reference 600 rig. The footnote's band is now
  reserved by running the constrained layout once and lifting the axes above it.
  Newer matplotlib is unchanged. A test checks both labels as drawn.
- Tests that failed on the rig PC and not on the Mac, none from a fault in the GUI:
  the ladder-shading test read a Rectangle method that older matplotlib's Polygon
  lacks; the Gamry connect test listed the PC's real Gamrys (two) and then hung or
  failed; three layout-width tests measured text with no fonts at all, because Qt's
  offscreen platform finds none on Windows. The test run now uses Windows' own fonts.
- A GITT's Gamry log lines said "PITT".
- **The head-charge upper estimate (Charge tab, Q_head_max) could read 0 for a step
  whose first samples were nearly flat**: their fit gave a tiny negative decay rate,
  and exp(x) − 1 lost every digit. It now uses expm1. Found by the test suite on the
  PGSTAT302N rig PC (2026-12-18), whose rounding differs from the Mac's.
- The live plot's two-row status readout touched its title on that PC by 0.7 px (its
  monospace text draws taller than on the Mac); the title now rises 14 pt per extra
  row, not 12.
- The Autolab GITT's start line read "the first step's +0 A for 0 s" when a rest at 0 A
  came first; it now names the rest.

### Added — Save and Load on the Test (sample) tab (2026-12-16)
- **A Test scan can be saved and loaded**, as the dark and reference can: for a film's
  spectrum before a set of experiments and after, to look for degradation. Save writes
  `test_spectra/{date}_test_NNN.txt` under the data root: wavelength, counts,
  absorbance, dark and reference, tab-separated (NaN where there was no dark or
  reference). Load shows the scan with the absorbance it was saved with, and never
  changes the current dark or reference; a counts-only file takes its absorbance from
  the current ones.

### Changed — docs: the downstream reader is `rajgiriUW/specechem_processing` (2026-12-16)
- The spec-echem readers moved there from `rajgiriUW/OECT_processing` on 2026-11-10.
  `docs/data-format.md` checked against real PITT and GITT files: it now documents
  `cutoff_unresolved` and the Autolab GITT's 0 A start, and no longer says the GITT
  analysis is unbuilt. The manual no longer lists the PITT D, the impedance film
  models and the cross-technique comparison as unbuilt.

### Fixed — Autolab GITT: no current before the trigger; a cell left on says so (2026-12-16)
- **The first pulse waited on nothing.** While spectrum 0 waits for its trigger,
  nothing reads E, so a first pulse started at cell-on ran its whole length (and
  ~1 s more if the trigger never came) with no potential window. The cell now opens
  at **0 A**, and the first pulse starts once spectrum 0 is back. A missing trigger
  costs a cell at 0 A and the "No trigger" warning, never a current. Spectrum 0 is
  now a 0 A spectrum, and the first pulse starts at its step's t = 0.
- **A failed cell-off now says whether current may still flow**: at 0 A (that write
  succeeded) or, if the 0 A write also failed, "CURRENT MAY STILL BE FLOWING".
  The next PITT or GITT on that connection refuses to start until `Ei` reads the
  cell off (switch it off in NOVA or at the instrument; or Disconnect and Connect).
  Whether `Ei.CellOnOff` reads the relay or echoes the last write is unchecked on
  the rig.

### Changed — every CV plot: a fixed colour per cycle, reducing dashed (2026-12-16)
- **Cycle N is the same colour in every run and on every CV plot** (I vs E, the
  CV's absorbance vs time, A vs E, dA/dE): black, purple, green, ochre, pink,
  repeating from cycle 6 (`gui.styles.CYCLE_COLORS`). The colours had been spread
  over each run's own cycle count, so cycle 2 of a 3-cycle and a 6-cycle run
  differed. Five colours keep every pair apart for colour-blind readers; a sixth
  did not. A one-cycle CV is now black, not blue.
- **Reducing sweeps are dashed on I vs E and the absorbance vs time trace too**, as
  on A vs E (`cv_optics.cv_rising`, a wobble at a vertex does not flicker the
  style). The legend names each cycle once, on a solid line.

### Fixed — the CV DOS equilibrium check and the spectra x-axis (2026-12-15)
- **The CV DOS "peak N mV apart" concern took the window's edge for a peak.** A
  sweep still rising at the vertex (side current) has its largest value there; on a
  real 2 mV/s CV that gave "784 mV apart" for waves ~260 mV apart. Each direction's
  peak is now its highest interior maximum. A sweep with no peak inside the window
  is reported as "at least N mV" from the edge, so the concern stays.
- **The spectra plot's x-axis read "Time (s)"** when the same canvas had last drawn a
  time trace, in the app and in exports. It now always reads wavelength.

### Changed — Abort keeps what the segment recorded (2026-12-15)
- **Abort** used to discard the whole segment it interrupted, so a CV lost its
  finished cycles with the one in progress. Now everything recorded up to the abort
  is written as usual (spectra, echem .txt and HDF5), the HDF5 group is marked
  `ended = "aborted"`, and the run log says how many spectra it got. The cell still
  goes off at once; a segment aborted before its first spectrum writes nothing.
- The echem comes from the instrument's own record (Gamry `acq_data()`, Autolab
  `.Signals`); if that cannot be read after the stop, from the live plot's copy
  (Gamry) or the per-spectrum readings (Autolab), and the log says which. Unproven
  on hardware: a dummy-cell check per rig is in TODO.

### Added — a Cursor box on the Data tab (2026-12-15)
- **Cursor (read x, y)**, the hover readout the Analysis tabs have, on the Kinetics
  trace and the electrochemistry plot. Never on the spectra view, where a click picks
  the wavelength. Off by default; never in an export.

### Fixed — a typed wavelength's footnote named a band (2026-12-14)
- On **A vs E** and **dA/dE**, a typed wavelength is footnoted as "495 nm (typed)".
  It used to take the Band box's name ("polaron (chosen)" at 495 nm), but that box
  only steers the automatic pick. Auto picks still name their band.

### Changed — folder dialogs open where the last run came from (2026-12-14)
- The first folder dialog of a session on the Mac sometimes returned nothing, and
  only a second open worked; the log caught it returning ''. Every folder picker
  (Load Run, Add run, copy a film size, the data folder) now goes through
  `gui/widgets/folder_dialog.py`. Qt's own dialog was tried on macOS and reverted
  the same day at the user's request (the native one is far more useful), so every
  platform keeps its native dialog and the bug is mitigated, not fixed.
- Load Run and Add run open where the last run came from, remembered between
  sessions (the run's parent folder, in the user's Qt settings; tests use a
  throwaway store via `tests/conftest.py`).

### Added — a CV's absorbance and dA/dE against potential; a colour per cycle (2026-12-14)
- **Analysis › CV › Plot** now offers **Absorbance vs potential** and **dA/dE vs
  potential (optical DOS)** beside the density of states. Choose the band (polaron
  or π–π*): its wavelength is found automatically or typed. Set the dA/dE smoothing
  window (60 mV by default). Each spectrum's potential comes from the path swept at
  the measured scan rate (`spec_echem/cv_optics.py`).
- **A colour per cycle** (dark = first) on those views, on the Data tab's I vs E
  plot, and on a CV's absorbance vs time. A cycle ends where the trace passes back
  through its starting potential, moving the way it first moved.
- **The legend's first row is the sweep-direction key**, "── E ↑  - - E ↓", on one
  row, so solid vs dashed reads without the footnote and a 3-cycle legend stays at
  four rows. The legend sits in the emptiest corner (a polaron's A leaves the upper
  left free, a bleach's the upper right); on the Data tab's I vs E it is fixed at
  the upper left.
- **Exports of A vs E and dA/dE carry the wavelength** in the file name
  (`cv_a_e_770nm`, `cv_dade_495nm`), so two bands saved from one run no longer
  overwrite each other.

### Added — Analysis: log / linear on every log-axis plot (2026-12-13)
- **PITT:** a **D axis** choice for D vs potential. The one-step current view takes
  the three-way **Current axis** choice (log |I − I_ss|, signed log, signed linear);
  on the signed axes a return step's current shows below zero.
- **GITT:** a **D axis** choice for D per pulse.
- **Impedance:** an **Axis** choice for the |Z| (Bode) and C (C′) views; frequency
  stays log.
- **Film:** an **Axis** choice for D and R.

The Ladder, Band and CV plots already had one. Each choice shows only on the views it
applies to.

### Changed — Analysis › CV: the DOS says what is not validated (2026-12-13)
The plot title no longer says "under development". The manual's status note now
names the three open items instead: no CV shown at quasi-equilibrium (the plot
flags each one that is not), no baseline subtracted, and a relative energy axis.
The README says the same.

### Fixed — Analysis › CV: a one-cycle CV lost its reducing curve (2026-12-12)
A CV of one cycle that starts at 0 V returns only from the top vertex to 0 V, short
of a full sweep, and the DOS dropped that direction without saying so. Now a
direction with no full sweep uses its longest partial one. Its legend entry gives the
range it covers, and the footnote says it is partial.

### Added — Analysis › Fits and Ladder: an Experiment filter (2026-12-11)
A run with a doping ladder and a PITT listed every step of both together. An
**Experiment** dropdown (All / Doping ladder / PITT, GITT when present), shown only
when a run has more than one, picks which. It is one choice shared by Fits and
Ladder: the Segment list, the Ladder plot and Fit all follow it, and the Ladder's
footnote says when steps are filtered out. The pre-dedope stays under every choice.

### Added — Analysis › CV: Fit curves and Footnote boxes (2026-12-11)
- **Fit curves** turns the Gaussian (or exponential-tail) model curves on and off; the
  fitted widths stay in the legend.
- **Footnote** turns the text under the plot on and off. Off, a NOT AT EQUILIBRIUM
  warning moves to the line above the plot rather than disappearing.

### Fixed — Export: the stamp no longer restyles a warning footnote (2026-12-11)
Ticking **Stamp run and build on the figure** redrew a red, bold warning footnote in the
plain grey style, so the box looked as if it toggled the text. The footnote keeps its
style; the stamp is appended to it.

### Added — Analysis › CV: the density of states, a scan-rate series and the PITT beside it (2026-12-10)
Phase 3 of the reorganization. The CV's density of states moves from the Data tab's
Optical views to Analysis › **CV**, which was a placeholder. New with it:
- **DOS axis: log / linear.** Log stays the default; linear shows the peak's shape and
  draws the non-positive points a log axis leaves out.
- **Add run…** puts other runs' CVs on the same plot, each labelled with its scan rate: a
  scan-rate series, the test of whether i/v is a DOS at all.
- **PITT**: when a run has a PITT, each step's g(E) is drawn as a square beside the CV's
  DOS (hollow on the return leg): the two DOS compared directly.
- The Film tab's **C** now includes the CV's i/v per 50 mV and direction, ringed with the
  reason when the two directions disagree.

### Changed — a short fit legend by default (2026-12-09)
The fit legend ran to 14 lines for a biexp under review and covered the plot. The Fits tab's **Legend** is now **short** by default: each τ with its amplitude, β, ⟨τ⟩, the review in a few words (the whole reason in amber under the plot), and y(0) only when it disagrees with the data. **full** is unchanged. **Export…** offers short, full or no legend. Every number stays in the table and All fits. Plan: `docs/fit-legend-plan.md`.

### Fixed — a long NEEDS REVIEW reason squeezed the fit plot (2026-12-09)
The fit legend's lines were never wrapped, so a ~150-character review reason made it ~1100 px wide; it moved outside the axes and the plot got a quarter of the figure. Its lines now wrap at 60 characters.

### Added — PITT: the every-step current can be drawn signed (2026-12-09)
PITT > Steps' current views drew |I| on a log axis, so a current that crossed zero dipped sharply there and a tail flowing the other way looked like the charging current. A **Current axis** choice now offers **signed, log** (symmetric log: log either side of zero, linear in a band at zero set from the data) and **signed, linear**, beside the default **log |I|**.

### Changed — Analysis: one figure per sub-tab; Results is now Data (2026-12-09)
Phase 2 of the reorganization. The Analysis tab always showed two figures, the step
fit on top and a sub-tab below, though most sub-tabs never used the top one. Its
sub-tabs are now **Fits | Ladder | PITT | GITT | CV | Film**, one figure each:
- **Fits**: one step's trace and fit, and under it τ against wavelength for the same
  step, with the same model and window (**Fit band**). Its buttons are on one row
  under the controls and table, so the tab is ~730 px wide, not ~1000.
- **Ladder**: Kinetics, Charge, **Modulation** (moved from Results) and **Band**
  (every step's band fits). Clicking a Kinetics point opens that step's fit on Fits.
- **PITT**: Steps and Impedance (a tab of its own before).
- **CV**: a placeholder; the DOS stays on Data until Phase 3 moves it.
- **Film**: what was Compare.

The top-level **Band Fits** tab is gone (its two halves are in Fits and Ladder ›
Band), and **Results** is renamed **Data**: a viewer of spectra, one-wavelength
kinetics and the echem. The GITT's **R_off** is renamed **Rs (switch-off)**, which it
is (it read as an offset); its CSV column is now `Rs_switch_off_ohm`.

### Changed — the film bar: film size and series R at the top of Analysis (2026-12-08)
Phase 1 of the reorganization. The film size (with Edit… and Copy from run…) was on
the Charge tab and the series R on the PITT tab, and every other tab read them from
there. Both are now on one row across the top of the Analysis tab, in view on every
sub-tab. The series R is now **saved with the run**, in `{folder}_film.json` beside the
film size, as its own history (it reset when the app restarted); loading a run brings
its R back, in tenths of an ohm. Copying a film size from another run keeps this run's R. Messages that
said "Charge tab" for the film size now name the film bar.

### Changed — Kinetics tau shows both biexp time constants (2026-12-08)
The tau view drew only the slower of a biexp's two time constants, which could be a
~1% component while the fast one carried the rise. Both are now drawn: *tau1 fast*
filled, *tau2 slow* hollow on a thinner line. A single-τ fit sits on the fast series.
Hovering over any Kinetics point reads it off, and for a biexp tau gives that
component's share of the amplitude (|B| over the sum, the weighting mean tau uses).
Markers are larger, and a PITT's lines heavier than a ladder's, so series do not
rest on marker shape alone. The cursor never reads the end of an error bar as a point.

### Changed — Kinetics colours, one per trace (2026-12-08)
Absorbance, current and charge were three shades of one blue (and of one green for a
PITT), too close to tell apart. Each trace now has its own colour: absorbance purple,
current green, charge ochre. Ladder and PITT are told apart by line and marker, as
before (solid/dashed with circles and squares; dash-dot/dotted with triangles).

### Changed — every Analysis selector lists its views under headings (2026-12-07)

Phase 0, last part. Kinetics (Plot), Charge, Impedance and Compare now use the grouped
list the PITT and GITT tabs already had: greyed headings with the views under them
(Charge: Charge / Density / Optical; Impedance: One sweep / All sweeps; Kinetics:
Relaxation time / Shape / Absorbance vs current). A heading selected in code or
stepped onto moves to the next view, so no panel draws "no view". The Results tab's
list is left for Phase 2, which splits it.

### Changed — Analysis sub-tabs with nothing for the run are greyed out (2026-12-07)

Phase 0, third part. Kinetics, Charge, PITT, GITT and Impedance are disabled, never
removed, when the run has nothing for them, with a tooltip saying what would fill each.
They follow the run's segments, registered at Start, so a running PITT's tab is open
before its first step is saved. Compare, which works across runs, is always open.

### Changed — one style table, and a PITT step's interval no longer looks like an x error (2026-12-07)

Phase 0 of `docs/analysis-organization.md`, first part. Every Analysis panel now
draws from `gui/styles.py`: one "needs review" ring (it was defined six times), one
pair of direction styles, the Kinetics, GITT band, Compare and Impedance encodings.
Red and blue now mean direction only (doping/forward, dedoping/return, decided 2026-12-07): a GITT's
bands are purple (rise) and ochre (fall), with up and down triangles, where they were red and
blue the other way round; the impedance models are purple, ochre, green and gray. On PITT dQ/dE the interval a step averages over is now a faint line
in the series' color with no caps: with caps it read as an x error bar. Its CSV column
is `x_half_interval` (it was `x_err`, which said the same wrong thing).

### Changed — the save location is set in a bar above the tabs (2026-12-07)

The save location moved from the Parameters tab to a bar above every tab. The dark and
reference saves on the Instrument tab write under it, so it is needed first, and it was
two tabs away. The data folder name stays on Parameters, with the run. Same settings
keys, same hierarchy; Load Settings still fills it.

### Fixed — the Analysis tab scrolled sideways on a laptop (2026-12-07)

The PITT sub-tab put every control on one row, about 1500 px wide, and a tab widget is
as wide as its widest page: the whole Analysis tab scrolled sideways on a laptop with
its plots cut off at the right, whichever sub-tab was showing. Its view options (the
dQ/dE checkboxes, R) now sit on a second row, and the tab needs about 1000 px. The Mac
style's larger controls made it worse there than on Win11.

### Fixed — a ladder and a PITT on one Kinetics plot (2026-12-07)

- With doping rungs and PITT steps both fitted, each series was padded onto the
  union of their measured potentials, so it was empty at the other's points and its
  line broke at nearly every one; doping and PITT forward were also drawn alike.
  Each series now joins only its own points, and the PITT's legs have their own
  marker and dash pattern (forward: dash-dot, up triangles; return: dotted, down
  triangles) and their own color: blue for the ladder, green for the PITT, darker
  for current and lighter for charge. The exported CSV still has one row per
  potential.

### Added — the scan rate on every CV title (2026-12-07)

- A CV's title and its place in the segment lists now carry the run's set scan rate
  beside its swept range (`CV  (-0.500 to +0.900 V, 20 mV/s)`), as does the live CV
  plot, so CVs at different rates can be told apart. A run that recorded no scan
  rate shows none. The Results tab's echem plot of a CV uses the same title.

### Added — the absorbance through each GITT pulse (2026-12-07)

- The GITT tab's plots gain an **Absorbance** group: per pulse, each band's ΔA per
  charge (the coloration efficiency, with the film area), the share of ΔA that
  arrives after the current stops, and one step's bands against time. The bands are
  the run's own largest rise and fall (`spec_echem/gitt_absorbance.py`); the table
  gains the matching columns and `A_concerns`. *Spectra at each step's end* and
  *Bands vs charge* moved into the group.

### Fixed — a sweep not at its step's potential is named (2026-12-06)

- The analysis now reads each sweep's `vdc`. A sweep that strayed more than 10 mV
  from the step's potential is flagged in the Impedance tab, the Compare tab and the
  PITT table, and its R is not used for the PITT D. The 2026-12-04 sweeps taken
  before the driver fix (below) sat at about 0 V after their first frequency and are
  flagged; their failed Kramers–Kronig checks follow from the film dedoping during
  the sweep (the absorbance falls through each one, by more at higher potential).

### Added — PITT D, impedance film models, and all techniques on one plot (2026-12-05)

Prototyped on the 2026-12-04 film (each method first checked on a simulated film),
then built into the Analysis tab.

- **PITT D** from each step's long-time decay (I = A e^(−kt) + I_bg over the last
  three quarters of the hold), corrected for the series resistance (Montella:
  b tan b = L²/(DRC)). R comes from the step's own impedance sweep (Rs + Rct of the
  CPE Randles fit) when it determines Rct, else a typed **R for steps without a
  sweep**, else none, and then D is the uncorrected value and is said to be a
  lower bound (on that film the correction raised D up to 2.3×). New PITT columns
  tau_long, I_bg_long, R_used, R_source, D_uncorr, D, D_u, b_ratio, D_concerns,
  Z_best, Z_KK_worst_pct, D_TL. New views: **D vs potential**; the step current
  now shows the long-time fit.
- **Impedance tab** (the PITT's sweeps, moved off the PITT tab): every sweep fitted
  with **CPE alone**, **CPE Randles**, **CPE + transmission line** and the ideal
  **Randles**, compared by AICc; each fit drawn with its residuals above the data,
  as Nyquist or Bode; a **Kramers–Kronig self-consistency check** on every sweep
  (worst point beyond 5% of |Z| fails, and says no fit below there can be trusted);
  C′ vs frequency; every sweep on one Nyquist plot; a table of every model's
  parameters and SDs. On the 2026-12-04 film no ideal-capacitor model fitted (6–20%
  misfit in a pattern); a CPE with n ≈ 0.8 took it to 2.5–5.5%, and the PITT2 runs'
  sweeps at 0.4 V and up fail the self-consistency check.
- **Compare tab**: D, C and R against potential from GITT, PITT and impedance on
  one plot, for the loaded run and any added with **Add run…**, each point with
  its concerns.
- The PITT and GITT **Plot** lists are grouped (*Charge*, *Transport*, *One step*,
  *All steps*); the GITT tab gains **D vs potential**.

### Changed — GITT analysis checked against a simulated film (2026-12-05)

- **D** now takes dE_t from the √t line carried back to switch-on (dE/d√t × √τ,
  the fit leaving out the first sample) instead of E(last) − E(first sample). The
  old dE_t missed the steepest part of the transient, before the first 0.1 s
  sample, and read D 1.2–1.6× high on a simulated film; the new one recovers the
  simulated D. On the 2026-12-04 film the 10 s and 2 s runs now agree within
  15–20% (they were 1.5–1.9× apart).
- **The leak columns are gone** (i_leak, q_leak, C_leak and the C_leak curve). As
  in standard GITT practice, E at the end of each relaxation is the
  quasi-equilibrium value and its drift is reported and flagged, not corrected
  for. On the 2026-12-04 film the absorbance kept moving in the doping direction
  while E drifted down, so the drift was not charge leaving the film.
- Manual: R_off is Rs plus the film's fast interfacial arc (it matched the
  impedance sweep's Rs + Rct), not the solution resistance.

### Added — GITT analysis (2026-11-20)

- `spec_echem/gitt_analysis.py` reads a `_gitt.h5` and gives, per pulse: the measured
  and set charge, the relaxed potential and its drift, R from the switch-off IR step,
  C = q/dE_s, the leak (-C dE/dt) and a leak-corrected C beside it, dE/dsqrt(t) and
  its linearity, and the Weppner-Huggins D with a check that the pulse is short
  against L^2/D. Concerns are flagged per step, never hidden.
- Analysis → **GITT** tab (beside PITT): relaxed E vs charge (with E at each
  pulse's end), C per pulse with the leak-corrected estimate beside it, one step's
  potential, the table and its CSV. The film thickness for D is the Charge tab's.
- **Every step on one plot**, on both the PITT and GITT tabs: the run as
  one timeline (current or potential on the run's clock), every step overlaid from
  its own start, the absorbance change at each step's end, and the two bands that
  changed most (found from the data) against potential or charge. Steps are coloured
  dark to light in run order; the legend names at most five.

### Fixed — PITT impedance sweeps ran at the first step's potential (2026-12-04)

- On the Gamry, every sweep's first frequency was at the step's potential and every
  later one at the run's FIRST step potential: ReadZ holds the potentiostat's
  `set_voltage`, which was left at that value (its `set_vdc` is only an estimate). On a
  film the DC current during the sweeps went to −12, −35 and −93 µA at +0.4, +0.6 and
  +0.8 V and the absorbance went back toward the start: each sweep dedoped the film.
  The driver now sets the step's potential before each sweep and warns if `vdc`
  strays more than 10 mV from it. The data-format doc had read these `vdc` values as
  "residuals"; corrected. Impedance in earlier files, after the first frequency of
  each sweep, is at the first step's potential.

### Added — PITT and GITT steps are saved as the run goes (2026-12-04)

- Each step goes into `{folder}_pitt.h5` / `_gitt.h5` once the step after it has
  ended (the root says `*_in_progress`), so the Analysis tab's PITT and GITT views
  and the upper panel's current and charge fill in during the run, and a crash loses
  at most the step in hand. On the Gamry the instrument's own points are saved, as at
  the end. The end-of-run write still rebuilds the whole file, now under a temporary
  name that is swapped in, so the finished file is unchanged. A write that finds the
  file busy (the tab reading it) is retried at the next step.

### Fixed — Nyquist plots fit each axis to the data (2026-12-04)

- During a PITT impedance sweep, Z′ spanned about −2 to +5.5 kΩ for data from 0.2 to
  3.2 kΩ: equal ohm scales were kept by widening Z′ to the canvas's shape. Equal
  scales are dropped: the live and the Analysis-tab Nyquist plots keep the canvas's
  shape and fit each axis to its own data with a small margin. A semicircle no longer
  looks round unless the two spans happen to match; read the axes.

### Fixed — A swept PITT step is analysed over its hold only (2026-12-04)

- A step swept for impedance goes on recording after its hold: spectra through the
  sweep, and a few current samples after it. The Analysis tab's current, charge and
  absorbance traces and fits, the Charge tab, and the PITT tab's timeline, overlay,
  end spectra and band views all took those as the step's response; the charge
  integrated straight across the sweep, and the "end" spectrum was the one after the
  sweep. They now stop at the step's `hold_s`. The data in the file is unchanged.

### Added — dQ/dE shows the interval each step averages over (2026-12-04)

- A PITT dQ/dE point sits at the midpoint of its step, half a step from either
  setpoint, which read as an offset. **show each step's interval** (on by default)
  draws a horizontal bar from the step's starting to its ending measured E.

### Fixed — Fit all segments said a PITT run had no usable data (2026-12-04)

- It fits only segments with a place on the Kinetics plot, and no PITT step had
  one, so on a PITT run it fitted nothing. PITT steps are now fitted, and have a
  place: the Kinetics plot draws them at their setpoints, the forward and return
  legs as separate series ("PITT forward", "PITT return", also in All fits). The
  end dedope has no place, is named as left out, and is not fitted by Fit all. The two dQ/dE checkboxes on
  the PITT tab now show on the dQ/dE view only.

### Changed — The baseline and a PITT's end dedope are listed last (2026-12-04)

- In the Analysis tab's segment list, the pre-dedope ("— baseline") and a PITT's
  end dedope ("— end dedope") now come after the steps. They are still there to
  look at and to fit on their own; Fit all leaves both out.

### Added — A cursor on the PITT and GITT tabs (2026-12-04)

- The same "Cursor (read x, y)" box as on the fit plot above, for every view.

### Fixed — Gamry holds longer than 100 s kept only their first 100 s (2026-12-04)

- MEASURED on the Reference 600: a Gamry curve returns at most 1000 points. A PITT
  with a 120 s hold at 0.1 s recorded exactly 1000 samples per step, all ending at
  100.0 s, while the hold ran on for 20 s unrecorded. Every Gamry curve is now
  capped at 900 points (`GAMRY_CURVE_MAX_POINTS`), and a longer hold or relaxation
  runs as curves chained at the same setpoint, cell on. A GITT relaxation over the
  limit would have read as the potential-window stop and switched the cell off; a
  pulse longer than one curve is refused with a message.
- The PITT analysis ends a step's hold at a gap only on a step swept for impedance;
  elsewhere a gap is a chained curve and the samples after it still count.

### Changed — Mid-run, the PITT and GITT views say when they fill in (2026-12-04)

- During a run the PITT tab read "This run has no PITT staircase", and the upper
  panel "No current data", because a staircase's file is written only when it ends.
  While the run is going they now say so (GITT likewise).

### Fixed — A long CV no longer loses its spectra at the save (2026-12-04)

- The spectra writer grew one table with a `pd.concat` per spectrum: quadratic
  copying. A 3301-spectrum CV (2 mV steps at 20 mV/s) ran the 32-bit `SpecEchem32`
  process out of memory at the save, and since the spectra file is written first,
  the echem file and HDF5 were never written either; only the instrument's `.dta`
  survived. It now writes in blocks of 100 spectra (3301 x 1137 px in 28 s on the
  rig, memory flat). The file is byte-for-byte what the old writer produced, checked
  by a test against the old code, and goes to `….partial` until complete, so a
  failed write leaves no truncated file.
- Each segment's files are now written independently, the HDF5 first: one failing
  writer no longer costs the others. A failed ascii write still ends the segment in
  error, after the rest are saved, and the error names what was saved. A failed
  HDF5 alone stays a warning, as before.

### Fixed — Exported footnotes stay inside the figure (2026-11-21)

- The bold red concern line under a plot ran off both edges of an exported figure
  (17 px each side on the 6.5 in preset). Its wrap guessed a character width too
  narrow for bold text; it now measures the text as drawn and narrows the wrap until
  it fits. A test checks every export preset.

### Docs — The manual as a PDF; the SOP on Load Settings (2026-11-21)

- `sh docs/build_manual_pdf.sh [out.pdf]` builds the manual into a standalone PDF
  (pandoc plus headless Chrome; no LaTeX). The contents page names the build it came
  from. The PDF itself is not tracked.
- `docs/sop.md` §3.7: a loaded settings file keeps this rig's own settings.

### Docs — The manual covers every analysis method (2026-11-21)

- Part 2 opens with a table of every number the program reports: its method, the
  `spec_echem` function that computes it, and the section that explains it.
- New: the GITT tab, the Band Fits tab, the PITT tab's every-step views, and Part 2
  sections giving the PITT, GITT, every-step and impedance formulas with every
  threshold behind a concern.
- Corrected: the film size's source (the run's film record, editable from Charge or
  Results), and that a loaded settings file keeps this rig's bench keys.

### Fixed — The Results DOS now uses the film size edited on the Charge tab (2026-11-20)

- The DOS read only the run's recorded size, then the Parameters tab, so a measured
  size entered with Charge → Edit… never reached it. It now reads the same per-run
  film file as the Analysis tabs, says under the plot which size it used and where
  from, and redraws when the size is edited.
- **Edit film…** beside the Results DOS opens the same dialog and writes the same
  record as Charge → Edit… (2026-11-21). Both places, and the dialog, now say the size
  sets every per-volume number: carrier and charge density, the DOS, and GITT's D.

### Fixed — Current-range advice in the run log (2026-11-20)

- A peak at 80-90% of the Autolab range printed "~0x finer resolution"; it now says
  the range leaves little headroom and names the coarser one.
- Past full scale, the warning says so ("the first samples may be clipped") and names
  the range that fits, instead of "A healthier film draws more, so raise the range".

### Changed — A loaded settings file no longer overrides this rig's settings (2026-11-20)

- Parameters → Load keeps every rig key from `config/bench.ini`: the `[bench]` keys
  (`data_root`, `potentiostat_mode`, `trigger`, `save_dta`) and all `[autolab]` keys,
  `autolab_current_range` included. A settings file saves every key, so an old one could
  quietly restore an old rig setup: on 2026-11-20 one put the Autolab back in procedure
  mode with the stock 5 s wait while bench.ini said Ei and 0. Spectrometer and linearity
  values still load from the file.
- When the file disagrees, a popup lists each rig value it did not load (file vs kept),
  and the app log records the same. Change a rig setting with Instrument → Save as defaults.

### Changed — Autolab chrono holds default to Ei with no template wait (2026-11-20)

- `autolab_ca_mode` now defaults to `ei` and `autolab_wait_s` to `0`. The old defaults
  ran the stock NOVA template, which holds the cell at the segment's potential for 5 s
  before recording or triggering. The fix lived only in one rig's `bench.ini`; a re-clone
  deleted it, and every doping/dedoping hold switched the film before its first
  spectrum. The CV's trigger delay is derived from the wait, so it follows. Set
  `autolab_ca_mode = procedure` and a blank `autolab_wait_s` to get the old behaviour.
- **`config/bench.example.ini`** (tracked, never read by the app): a starting
  `bench.ini` with the Autolab SDK paths, the trigger pin and the safe hold settings, and
  how to rebuild a lost one from a run's metadata. The "autolab_sdk is not set" error
  points to it.

### Added — PITT analysis and its tab (2026-11-17)

- **`spec_echem/pitt_analysis.py`** reads a `{folder}_pitt.h5` (never writes it). Per
  step: dQ with the step's own tail current as the background and a ramp from the
  previous step's as the far bound; the charge before the first sample (Q_head) as
  its own number; C = dQ/dE at the midpoint of the measured potentials, sampled and
  with Q_head; C per volume and g(E) with the film size; R_dc. A step swept for
  impedance carries `impedance.analyse_sweep`. Across the staircase: Q(E) per leg,
  closure, the largest forward/return gap and the Gaussian centre shift.
  Every number is kept; concerns name the reason (maximum hold, cut short, current
  still changing beyond its noise, large head or background, wrong sign, E off the
  setpoint). An impedance sweep's concerns are kept apart from the step's charge.
- **Analysis → PITT tab** (named Titration until 2026-11-21), beside Kinetics and Charge: dQ/dE (or g(E)) vs
  potential, Q(E), one step's current on a log axis, a swept step's Nyquist or
  C′(ω); the per-step table with `?` on flagged values; Save table (CSV) with the
  run, film and method as `#` lines. The film size is the Charge tab's.
- Manual: the PITT tab, and the PITT, GITT and impedance-box settings.
- Not yet: the step-current (transmission-line) fit for diffusion time and D, the
  impedance film models, the PITT/impedance/CV cross-check, GITT analysis.

### Fixed — second review of the hardware error paths (2026-11-15)

An independent review of the 2026-11-14 fixes, on fakes. Every failure path it traced
already ended with the cell switched off and the measured steps written; these are the
gaps it found around them.

- **The Connect popup could open and close the Gamry toolkit under a stuck curve
  thread** (the only thing able to switch that cell off). Listing the instruments,
  Identify and the ladder read now refuse while one lives, as every run start already
  did. A CV or chrono thread that outlives its join is now registered as stuck too, and
  the run stops as for a lost instrument.
- **A step change the instrument refused wrote a phantom step**: a row for the new step
  with the previous step's hold time and peak, and no samples. The loop now moves to
  the new step only after the instrument has taken it.
- **An Abort that a slow impedance point outlasted ended the run as "aborted"**, with
  only a log line saying the cell may still be on. A lost or stuck instrument is now
  checked first and ends the run as an error.
- **The per-step summary ran between the staircase and the file write**, so a fault in
  it could have skipped the only copy of the data. It can no longer stop the write.
- **Teardown switches the cell off first**, then the trigger line low, then stops the
  curve: on a failing link each call can cost a timeout, and none now stands before the
  cell-off.
- The spectrometer leaves hardware-trigger mode even when spectrum 0 fails; a run of
  unreadable Autolab samples from one staircase no longer counts towards the next.

### Added — impedance sweep analysis, first part (2026-11-14)

- `spec_echem/impedance.py`: per sweep, the model-free series resistance (an upper
  bound, flagged, when the sweep stops before the high-frequency limit), the parallel
  capacitance C'(w) = Im[1/(Z - Rs)]/w with its uncertainty from the instrument's
  accuracy, the low-frequency plateau test (C' there is a lower bound until the
  plateau is reached, and says so), a model-free Cdl, and a complex least-squares
  Randles fit that marks any parameter the sweep cannot determine. -1/(w Z'') is not
  used: with any DC path it diverges (3150 uF at 1 Hz for a 1 uF capacitor). On the
  2026-11-13 Randles dummy: Rs 200.5, Rct 3007 ohm, Cdl 1.003 uF against nominal
  200, 3010, 1 uF. Not yet in the GUI.

### Fixed — check of the analysis maths (2026-11-14)

A second-model check of `charge.py` and `analysis.py`, each item derived independently
and verified numerically. The charge, density, bleach, reversibility and DOS maths were
confirmed correct.

- **Kinetics fits now measure time from the trigger (segment t = 0), whatever window is
  fitted.** The model was anchored at the window's first point, so a biexponential or
  stretched fit with a raised start (as the Start box suggests, to skip the capacitive
  spike) gave a <tau> that moved with the start: +30% at 1 s, with a CI under 1%. The
  window now only chooses which points are fitted. A single exponential's tau is
  unchanged; amplitudes are now values at t = 0. **Refit any biexp or stretched result
  made with a start above 0 before this change.**
- **A biexponential whose fast tau is below the sampling interval passed every check.**
  The checks read only the slow tau, so a one-sample spike fitted as a "fast component"
  dragged the mean tau down: 3 s data read 0.31 s, unflagged, and the Charge tab's 5 tau
  check then passed too easily. The fast tau now gets the sampling-interval and
  uncertainty checks too, and such a fit is marked NEEDS REVIEW (numbers kept).
- **The noise part of Q's uncertainty was overstated on short steps** (1.9x at 10 s,
  ~1.0x at 200 s): the tail samples sit in both the integral and the leak mean with
  opposite signs, and the two had been added in quadrature. It is now exact, and matches
  a Monte Carlo within 2%.
- **The DOS width is given twice:** as measured, and with the thermal smearing fitted out
  ("without kT broadening", 298 K). A CV reads the DOS convolved with the Fermi
  derivative, so a measured 74 meV is 59 meV intrinsic. The convolution is fitted
  directly; subtracting variances would be 3-10% low.
- **The tau(abs)/tau(current) view now plots a ratio whose fit needs review, ringed**, as
  the Kinetics ladder does, instead of leaving a gap. "Hide flagged points" works there.
- "5 tau = 99.3% complete" now says that holds for a single exponential (about 96% for a
  stretched one with beta = 0.5); the design doc's biexp mean now shows |B|, as the code
  computes it.

### Fixed — review of the hardware paths before v0.4.0 (2026-11-14)

A second-model review of the potentiostat runners, `acquire_pitt` and the worker. Each
fix has a test on the fakes that fails without it. None has run on hardware yet.

- **An error mid-PITT or mid-GITT wrote no file.** The h5 is the only copy, so an error
  at step 40 (a lost instrument, a failed ER-EIS range restore) lost steps 0–39. Now the
  step in hand is closed as `end_reason = "error"` (a sweep as `sweep_end = "error"`),
  everything is written with a root `pitt_error` / `gitt_error`, and the error is then
  reported as before.
- **Autolab GITT: a spectrometer wait left the pulse running unwatched.** Python ends an
  Autolab pulse and checks the E window between spectra; with no trigger reaching the
  Avantes, it waited forever with the pulse current on. The wait is now cut 1 s (plus a
  few exposures) past the pulse's end, and the run stops with the cell off.
- **Autolab GITT: unreadable samples skipped the E window without limit.** Ten in a row
  during a pulse now stop the run.
- **Autolab: a failed cell-off was followed by a switch to potentiostatic**, which would
  have put the last Setpoint, read as volts, on the film. Now 0 A is written first, and
  the instrument stays galvanostatic if the cell cannot be switched off.
- **Gamry: Abort during a slow impedance point could end the run with the cell on.** The
  stop wait was 15 s; one 0.1 Hz ReadZ is ~28 s. The wait now covers the slowest
  frequency, and a thread that still will not stop is reported as lost, with every
  later Gamry start refused until it ends.
- **A setup that failed part-way skipped the cleanup** (`prepare` sat outside the
  `try`): the Autolab could be left galvanostatic, and a Gamry thread parked forever.
- **Gamry teardown:** a failed DIGOUT-low write skipped the cell-off.
- **Gamry GITT `pulse_s_applied`** was the planned pulse even when the potential stop or
  Stop cut it short, overstating the charge. It is now the time actually applied.
- **No wait for the display after a PITT** before a following GITT started.
- A lost Gamry during a PITT or GITT now stops the run, as it does after a segment.

### Fixed — the Gamry current range was never set (2026-09-25)

- **Every Python-mode run sat on the instrument's power-up I/E range — `IERange 11`,
  600 mA — while measuring microamps.** `initialize_pstat()` configured nine hardware
  parameters and not the current range. On a 10 kΩ dummy that is a +35 µA offset at
  0.000 V and 2,879 nA of noise on a ±50 µA sweep; on the 20260709/20260710 film runs it
  is 1.0–2.0 µA of point-to-point noise against settled currents of 1–26 µA, i.e.
  40–200% of the signal. **No overload flag fires** — nothing was overloaded, the range
  was four decades too coarse. **Treat settled currents from Python-mode runs before
  2026-09-25 as not quantitatively trustworthy.** External mode was never affected.
  Confirmed fixed the same evening: R = 9,900.3 Ω (the Autolab reads 9,899–9,901 Ω on
  the same dummy), CV intercept +35.1 → +0.133 µA, chrono hold noise 2,567 → 1.8 nA.
  Evidence: [`docs/gamry-current-range-2026-09-25.md`](docs/gamry-current-range-2026-09-25.md).

### Added

- **ER-EIS: an impedance sweep after a PITT step's hold (2026-11-12, Gamry only for
  now).** A box in the PITT group, **Sweep impedance after each step's hold**: once a
  step's hold has ended (fixed, cutoff or max hold), a frequency sweep from high to low
  (ReadZ, one frequency at a time) runs at the same DC potential with the cell left on
  and spectra carrying on. One run then gives the PITT's dQ/dE and the impedance at the
  same potentials on the same film; the return leg sweeps the same potentials again.
  Options: frequency range, points per decade, AC amplitude, and sweep every Nth
  potential (never the end dedope). Saved in the PITT's own file, an `impedance/` group
  inside each swept step ([`docs/data-format.md`](docs/data-format.md) §8), every
  column the instrument reports. After each sweep the current range and filters are put
  back and the range read back; the run stops if they cannot be (ReadZ leaves the range
  lower, and a hold then clips with no error). Stop lets the frequency in hand finish.
  The PITT estimate adds the sweeps' time, from the Reference 600's measured seconds
  per frequency; Results shows a swept step's Nyquist plot, and during a sweep the Run
  tab's live plot shows it growing, one dot per frequency, then goes back to the current
  when the next hold begins. The Autolab refuses the box at Start until its FRA32M is
  repaired. First Randles-dummy runs on the Reference 600 (2026-11-12): 202 Ohm at
  10 kHz to 3.21 kOhm at 1 Hz at every step, as the dummy's values give; the rest of the
  dummy check is in TODO.
- **Film size measured after the run (2026-11-11).** Parameters: **Film size is: an
  estimate / measured** (default estimate), recorded at Start and in the run log.
  Charge tab: a Film size box (orange = estimate, green = measured), **Edit…** and
  **Copy from another run…**. Edits go into `{folder}_film.json`, an append-only
  history whose latest entry is used; the run metadata is never changed. Every density
  plot and CSV names its film size and flags an estimate as provisional.
  `docs/data-format.md` §7.
- **Saved CSVs say how their numbers were made (2026-11-11).** Fit exports carry the
  wavelength (and auto or typed), model, fitted window and point count, status and every
  parameter. The ladder carries one line per segment. The All-fits table gains
  `lambda pick` and `window (s)` columns plus a run/build header. The Band Fits CSV,
  which had no header, gets model, wavelength range and window. The Charge notes add
  the equilibrium-check settings and now reach its figure CSVs. The lines are read from
  the fits, not the controls.
- **Data set label (2026-11-08)** beside the Manual button: a bold coloured pill naming
  the run on screen (Running green / Last run, Loaded blue; full path on hover), and
  the folder name in the window title. Tabs 4-6 never said which run they showed.
  Checked on the Mac and the Win11 rig 2026-11-09.
- **Manual button (2026-11-08)** at the top right of every tab: `docs/manual.md`
  rendered in a window (Qt's own Markdown; offline). Band-fit ladder: tick labels use
  one decimal on a 0.1 V ladder and slant past 7 rungs (11 rungs collided). Charge tab
  footnote gives the largest error bar; error bars are dark and drawn over the
  symbols, so short ones still show. Every Charge-table column has a header tooltip;
  the legend says "corrected (midpoint)"; the tail-span tooltip describes the midpoint
  and the fixed 5% "still changing" check.
- **Charge tab: uncertainties (2026-11-08).** Every step's corrected charge now has a
  ± (`Q_u_mC`, drawn as error bars): the background model, the integration check
  (every sample vs every other) and 2σ tail noise, in quadrature, with each part in its
  own column. The **corrected charge is now the midpoint** of "the end-of-step current
  flowed all along" and "it grew from zero" (Q_raw − ¾ × leak × duration, was − 1 ×);
  values move by a quarter of the leak correction, ~0.1–2% on most steps. New
  `Q_head_max_mC`: the charge before the first current sample, from the run log's
  cell-ON timing, as an upper bound — **not added to Q**. Densities and Q out / Q in
  carry Q's ±; bleach carries a block-averaged ± and the footnote gives the dedoping
  steps' residual bleach as a floor. New check: a step whose current is still changing
  at the end by more than 5% of Q over the step is ringed. Parameters tab: **Thickness
  ±** and **Area ±** (0 = two significant figures), saved with the run and in the run
  log; the film size is one ±% in the footnote, not in the bars. Plot footnotes are now
  short; the full notes go with the CSV.
- **Analysis: Kinetics and Charge tabs under the fit plot (2026-11-06).**
  - The ladder moves into a **Kinetics** tab and gains a **Plot** dropdown: mean tau,
    raw tau, **beta** (stretched fits; it was not plottable before) and the
    tau(abs)/tau(current) ratio, all with 95% intervals.
  - A new **Charge** tab (`spec_echem/charge.py`, `gui/tabs/charge_panel.py`): charge
    per step, raw and leak-corrected; carrier density (cm^-3) and charge density
    (C/cm^3) from the run's own film size;
    bleach (A0 - A)/A0 at the neutral peak against either density, A0 from
    pre-dedoping; and Q out / Q in.
    A step is ringed, never removed, if it lasted under 5 tau or its absorbance or
    current still moved over its last 5 s (both thresholds editable). Table saves as
    CSV. Documented in `docs/manual.md`.
- **Usability changes from the first sessions with students (2026-11-06).**
  - Results tab: a **show cursor** box next to the wavelength. Unticked, the red wavelength
    cursor is left off the spectra plot and off its exported figure; the wavelength is
    still followed.
    The Export window has the same choice as a **Cursor** box, so the cursor can
    be dropped from a figure without closing it.
  - Every **Save figure…** button under a plot is now **Export…**. The same dialog always
    offered the data as CSV and Igor, and users read the old label as "picture only".
  - Analysis tab: a **Cursor (read x, y)** box under the trace plot. It marks the data
    point at the mouse's time and shows its time and value. Measured points win over
    the fit curve drawn through them. Drawn on screen only, never exported.
  - Saved file names say which fit they hold: an Analysis absorbance fit names its
    wavelength (`Doping0_absorbance_850nm_exp`), and band figures and band CSVs name
    their wavelength range and model (`Doping0_band_831-931nm_biexp`).
    The Export button under the Analysis fit plot now names the trace on screen;
    it used to name every trace `..._fit_...`, so absorbance, current and charge
    overwrote each other.
  - Band Fits ladder: a potential where no fit passed review is still drawn. The
    axis was scaled to the passed fits only, so a biexp ladder with 3 of 2160 passing
    showed nothing at 4 of 6 dedoping potentials. Such a rung now counts in the
    scaling through the median of its flagged values.
  - A biexp fit that found only one process now says so: "the two taus are the
    same ... the data looks single-exponential - try exp", or, when one component
    carries under 5% of the change and its tau is undetermined, "one component
    carries N% of the change ... try exp". Before, both read only "uncertainty too
    large". A small slow component that is well determined still passes.
  - The run log names the film: "Film: thickness N nm, immersed area N cm2", beside
    the instruments at the top. It was only in the metadata JSON.
  - Parameters tab: the **run time** of everything selected, at the top, updated as
    values change (a range when a PITT or GITT step can end early; setup between
    segments not counted).
- **GITT, a galvanostatic titration beside the PITT (2026-10-29).** Current pulses, each
  followed by a relaxation at 0 A with the cell left on. It runs after the PITT, on the
  Gamry or the Autolab, through the PITT's loop, with one HDF5 group per step in
  `{folder}_gitt.h5` (data type 6, `docs/data-format.md` §6).
  - **Safety:** a potential window ends the run; the Gamry also stops the pulse in the
    instrument (`CiivCurve`). A charge cap, checked at Start, catches a units slip.
  - **Current range:** chosen from the pulse on both instruments.
  - **Relaxation end:** an opt-in dE/dt rule, off by default.
  - **Warnings:** Start warns when the Autolab's 0 A offset is large next to the pulse.
  - **Live plot:** shows the potential, not the current.

  Tested on fakes only; dummy-cell tests are in TODO. No analysis yet. PITT behaviour
  and its file are unchanged.
- **PITT: the current-based step end is now a choice, OFF by default (2026-10-19).**
  "End each step when the current has decayed to [10] % of its peak" -- one sentence
  with the number in it. Unticked, every step holds for the hold time ("Hold each step
  for:"), ends as `fixed`, and the %, minimum hold and settled-sample box grey out. Saved
  settings without the key load with it off. Ticked, nothing changes.
- **PITT: the peak counts only once the potential has settled (2026-10-19).** On the
  PGSTAT302N, with a two-capacitor dummy (5.2 kOhm in series with 1 uF and with
  1 MOhm || 1 uF) on CR13_1uA, the first sample after each setpoint change sat ~1 mV short
  of the setpoint and read 75-78 nA, the tail of the charging spike, against a 29 nA,
  tau ~2.2 s decay. Taken as the step's peak, it ended steps 2-4 at ~25% of the decay
  rather than the 10% asked for. Samples before the potential reaches the setpoint
  (within 0.5 mV, or stopped moving within 0.3 mV) no longer set the peak; they are still
  saved, and each step records `n_unsettled`, `peak_all_A` and `settle_fallback`. A
  checkbox, "Peak from settled samples only" (on by default), turns it off.
  Replaying `20261019_test2` through both rules reproduces the rig's step ends exactly
  with it off. **Same run: the first cutoff-ended steps on hardware** -- the cutoff
  rule had only ever been seen ending steps in simulation; every fit gave tau 2.0-2.45 s
  against ~2 s designed.
- **A long PITT now shows its progress (2026-10-17).** Each step's spectra are drawn
  as the step ends; the staircase holds that setpoint until the drawing is done (a few
  hundred ms, at most 5 s), still sampling current on every tick but taking no spectra,
  so the step's charge has no gap and no spectrum is delayed. The hold is logged and
  saved as the step's `display_wait_s`. The live plot shows the running step's current
  against time with "Step n of N", and the PITT row counts "step n of N done". Before,
  nothing was drawn until the whole staircase ended.
- **Choose the Gamry at Connect (2026-10-09)** when more than one is on USB: a popup
  lists each as `section (name)`, the choice survives loading settings, and a run with
  several connected and none chosen stops with an error instead of taking the default.
- **"No trigger after 10 s" warning** in Python-driven runs, asking whether the trigger
  cable is on the potentiostat driving the run.
- **Live plot readout (2026-10-07):** the newest point carries a blue dot, and a line
  under the title gives cycle n of N with sweep direction, E and I for a CV (time, E
  and I for a hold), updated every tick. Requested after a 1 mV/s CV, where a point
  every 20 s left it unclear whether the run was moving.
- **Reference reminder at Start (2026-10-07):** the confirmation says how and when the
  reference spectrum was taken, reminds the user to retake it for a new sample or
  cell, and raises a concern when the sample name has changed since it was taken.
- **`notebooks/pitt_review.ipynb`:** a first look at a PITT run's HDF5 — the step
  table, the staircase, transients, end-of-step spectra, absorbance vs potential.
- **PITT — an equilibrium potential staircase segment (2026-10-04/05).** Data type 5,
  its own Parameters section. One continuous waveform with the cell held ON from the
  first step to the last; each step ends when |I| stays below a user-set fraction of
  that step's peak (default 1%, 5 consecutive samples, after a minimum hold) or at a
  maximum hold, and records which. Optional return leg and optional end dedope at its
  own potential (default -0.5 V). Spectra at full rate for the first seconds of a step,
  then slower. **HDF5 only** (`{folder}_pitt.h5`, one group per step) — a text file
  would be misread as doping by the downstream reader's filename sort. See
  `docs/data-format.md` §5. Runs on both drivers, confirmed on hardware 2026-10-05:
  the Autolab steps its Ei setpoint with the cell on; the Gamry runs one curve per
  step (neither built-in toolkitpy staircase can end a step early). A cutoff below one
  count of the Autolab range is never judged met. Analysis of the steps is not built.
- **HDF5 output, written IN ADDITION to the ascii.** Four files per run, one per
  segment type, cycles inside keyed by cycle number. Carries everything the 8-column
  format does and more: raw counts, the dark and the reference (which no reader had
  ever read back), both time axes, the echem trace, and the run's metadata JSON
  verbatim. Measured on a real CV: **83.6 MB of ascii becomes 7.3 MB of HDF5**, and a
  backfilled run agrees with the text it came from to 7.5e-08 across 900,000 values.
  The ascii format is **unchanged and still authoritative** — `docs/data-format.md` §4
  documents the new files. `h5py` is optional (`pip install -e .[h5]`; 32-bit
  SpecEchem32 must pin `h5py==2.10.0`), and when it is missing the run log says so
  rather than silently writing nothing.
- **`examples/ascii_to_h5.py`** — rebuild the HDF5 for any run recorded before this
  existed, so nothing already on disk is stranded. One axis cannot be recovered and
  the file says which.
- **`examples/bench_h5_size.py`** — bytes and write time per segment at several gzip
  levels, on the machine's own disk.
- **`spec_echem.oect_export` and an "Export for OECT analysis" button** — a derived
  view in the downstream pipeline's layout, verified by running that pipeline's own
  reader against the output.

- **`gamry_current_range`** — a deliberate fixed range (default 6 mA), chosen from a
  Parameters-tab dropdown, with auto-ranging offered but marked (Gamry documents it as
  unsuitable above 1 point/s; every segment here samples at 10). **Every segment logs
  the range it used, the peak current it saw, and a finer range if one would fit**, so
  one test run tells you what a sample wants. An overload warns and never stops a run or
  discards a point.
- **The I/E ladder is read from the instrument**, not from one model's table: `IERange 8`
  is 600 µA on a Reference 600/620 and 100 µA on an Interface 1010. The driver reads it
  before setting a range, and the GUI rebuilds the dropdown on Connect and names the
  source. Everything falls back to the documented table when an instrument cannot answer.
- **`examples/probe_gamry_ladder.py`** — prints the ladder an instrument reports beside
  the documented table, for taking to a model nobody has tested against. Read-only and
  cell-safe; needs no spectrometer and no dummy cell.
- **`TOOLKITPY_IMPORT_ERROR`** — a failed `import toolkitpy` greys out the "Python — drive
  the Gamry" radio, which reads as a dead instrument but is nearly always the wrong conda
  env (toolkitpy is 32-bit only). The reason now appears in the launch banner and the
  radio's tooltip.

- **`SPECECHEM_LIVE_DUMP=1` writes the live echem stream beside the data.**
  `{folder}/{label}_live_samples.csv` holds the `(t, potential, current)` samples the Run
  tab's live plot actually draws — which are otherwise never persisted and are lost when
  the run ends, so a glitch seen on screen leaves no evidence behind. Off by default, and
  it changes no existing output format.

### Fixed

- **The Gamry's current and voltage filters were never set (2026-10-17)**, so both
  instruments ran at 200 kHz bandwidth. On the Interface 1010E that let pickup alias
  into a 3.36 Hz, +-80-114 nA wave on the current; on the Reference 600 it showed as
  28-43 nA of random noise. Gamry Framework sets each filter to suit the sample
  period (1 kHz at 10-100 points/s -- index 2 on the Reference 600, 3 on the 1010E),
  and spec-echem now does the same, from each segment's own sample period, and logs
  the filter with the current range. Framework read the same 2 kOhm and 3.2 kOhm holds
  at ~4-5 nA sd in its Noise Reject mode. CONFIRMED the same day: the 1010E's hold
  noise fell from 80.9 to 3.8 nA sd and the wave vanished (a 2026-10-17 run); the
  Reference 600 on its 6 mA range went 34 -> 28 nA, about the same fraction of full
  scale; cadence, triggering and R unchanged.
- **A PITT on the GUI (2026-10-17):** its row in the sequence list never got its ✓,
  because the steps report as "PITT 0", "PITT 1", ... and the row is "PITT"; and tab 5
  showed a step's absorbance with no current or charge, because it read echem from the
  text files only and a PITT is saved to HDF5 only. Tab 5 now falls back to the .h5,
  as tab 4 already did.
- **Scrolling the page could change a setting under the pointer** (2026-10-17). Qt
  gives a wheel or two-finger trackpad scroll to whatever dropdown or number box is
  under the pointer, clicked or not. A 1 mA current range was saved and run as 10 nA,
  the top of the 1010E's list, almost certainly by a swipe up to Save Settings; a
  potential could change the same way. On the Instrument and Parameters tabs scrolling
  over a dropdown or number box now always scrolls the page and never changes the field,
  clicked into or not; values are set by clicking, typing or the arrows.
- **Settings were overwritten by half-filled tabs at every launch and Load Settings**
  (2026-10-09): filling the integration time collected every field before the rest
  were filled, so linearity start came up as 1e-05 ms and scan averages as 1.
- **Abort while the Avantes waited for its trigger left the measurement pending**, and
  the next run failed with `AVS_Measure failed (code -5)`. Now cancelled on abort, and
  a pending one is stopped and re-armed. (Not yet seen on hardware.)
- **The live CV cycle count** ran vertex to vertex; a cycle now ends back through the
  start potential.
- **Gamry range advice** used the Reference 600 table on other models.
- **The spectrometer detail line was always red**; now grey, amber for a changed value,
  red only for a failure.
- **Load Settings put the Gamry current range on 60 pA**, the first item, whatever the
  file held: the dropdown was matched by text, and a miss fell back to index 0 — the
  finest range, which clips. Now matched as a number; an off-list value takes the
  nearest range at or above it.
- **PITT spectra were 0.20 s apart on every other tick** on the Reference 600: a
  spectrum starting a few ms late left the next tick "not due". Half a tick of slack.
- **The Gamry PITT warned OVERLOAD on a flag the current did not bear out** — the same
  spurious acq_data field the chrono driver already guards; now only when the current
  is above 90% of full scale.
- **`examples/bench_live_cv.py` addressed the CV staircase parameters in the wrong order.**
  `FHCyclicVoltammetry2` puts **step at `[3]` and stop at `[5]`**, swapped relative to the
  order the NOVA manual prints them, so the script wrote `step = 0.0`. A zero-step
  staircase records 0 points and stops early **while otherwise looking like a clean
  successful run**. Two bench runs were invalid before this was caught. The driver was
  never affected — its `CV_IDX_*` constants were already correct and it verifies them
  against `IdNames`.

### Investigated

- **The live-CV wedge is a LAG, not a straddle** — see
  [`docs/live-cv-findings-2026-09-24.md`](docs/live-cv-findings-2026-09-24.md). Measured on
  a 10 kOhm dummy: seven mid-sweep points displaced by ~31 mV each (about three staircase
  steps), the potential running ~0.31 s behind the current. The `_read_ei_pair` guard is
  structurally blind to it and logged zero drops through nine glitches. `.Signals` was also
  shown to fill *during* a run (0 → 1040 points), which makes the recorder a viable live
  source and is now the recommended fix. Neither fix is implemented yet.
- **GITT and ER-EIS on dummy cells (2026-10-23), probes only, nothing built.**
  `examples/probe_gamry_gitt_eis.py` and `examples/probe_autolab_gitt_eis.py` test what the
  two planned PITT-like methods would need. On both Gamrys, galvanostatic pulses applied
  the current within 0.2% and gave E = I x R within ~1%. `CiivCurve` can stop a pulse on
  E; the PITT's `ChronoCurve` cannot. `ReadZ` impedance matched a Randles dummy within
  0.7% and 0.1 deg. **`ReadZ` leaves the I/E range where it autoranged**, two rungs
  down, so a potential hold after a sweep clips at about 109% of that range with no
  error; restoring the range fixes it. On the Autolab, part 1 confirmed the FRA module
  and a manual single-frequency `Instrument.Fra`; its energized tests are still to run.

---

## [0.3.1] — 2026-09-18

### Fixed

- **The linearity plot's labels no longer run off the canvas or cover each other.**
  On the Win11 rig's canvas, "limit" ran off the right edge and the ADC full-scale line
  struck through "recommended". The reference lines (ADC full scale, max fill, linear
  limit, suggested) are now named in the legend, which sits in the lower-right, inside
  the plot and clear of the ramp. Data and fit share its first row ("● , – – data, fit")
  to keep it short, and "recommended" became "suggested" on the plot for the same
  reason. Checked on the Win11 rig at its own canvas size.

---

## [0.3.0] — 2026-09-18

Theme: **analysis in the GUI, a second potentiostat, and provenance.** Fitting and a
kinetics ladder on a new Analysis tab, a density-of-states view (under development),
Metrohm Autolab support validated on real films, detector floors read from the
hardware, and every run recording what produced it. Gated on a full Python-mode run
on the Gamry Reference 600 rig and a connect-plus-linearity check on its detector,
both 2026-09-18.

### Added — analysis

- **Analysis tab (Tab 5): fitting doping and dedoping transients.** Absorbance, current and
  charge are fitted per segment with `exp`, `biexp` or `stretched`. The data, fitted curve and
  residual panel (drawn above the data) are always shown, with an adjustable fit window.
  Reports the mean relaxation time ⟨τ⟩ with a delta-method 95% CI on the full covariance, and
  splits the residual into noise and systematic parts to help rank models. The auto
  wavelength picks the band that grows or bleaches, and the probe wavelength is shown on
  every plot.
- **Flag, never hide.** A fit that converged but failed a check (τ beyond 10× the window,
  SD over 50%, β outside (0, 1], mixed-sign prefactors) keeps every number, is drawn dashed
  in amber and is ringed on the ladder. Only a fit that did not converge shows no value.
- **Kinetics-vs-potential ladder**, plotted against the potential each step was doped
  *to*. It has per-trace Show toggles, log y, the τ(abs)/τ(current) ratio with its CI,
  and opt-in **hide flagged points** and **potential range** filters. Whenever those
  filters remove something, the plot says what in a footnote.
- **All fits…** — every fit in the run in one table with every parameter and its SD,
  y(0), ⟨τ⟩ and its CI, the point count and the residual split. Copy or save as CSV.
- **Density of states from the CV — under development.** g(E) = i/(v·e·V_film) is computed
  from the last complete cycle, with the two sweep directions kept separate. The scan
  rate is measured from the data, one potential window applies to both directions, and
  the y-axis is logarithmic, with an energy-on-Y option. Reports a Gaussian σ or an
  exponential-tail E₀, each with its quality measure. A red warning appears when the two
  directions peak more than 150 mV apart (quasi-equilibrium not reached). Not yet
  validated against a scan-rate series, and no capacitive baseline is subtracted.
- **Loading a saved run** into the Results tab, with a progress dialog. Segment
  potentials are measured from each run's own echem files, never taken from the live
  Parameters tab.
- **User manual**, `docs/manual.md`: the tabs, plus the mathematics behind the fitting
  models, ⟨τ⟩, error propagation and the density of states.

### Fixed — run safety

- **The doping ladder could pass its end potential.** The step count was rounded to the
  nearest integer, so start 0.05 V, step 0.1 V, end 0.2 V ran three steps and held the film
  at **+0.25 V**, 50 mV past the limit the user set (found on the bench, 2026-09-18). The
  count now rounds down, so no step exceeds the end; a ladder that lands exactly on its end
  still includes it.
- **The run log now records each step's potential** as it starts, from the same function
  the driver applies it with. In external mode it says the sequence sets it.

### Fixed — analysis

- Loading a second run on the 32-bit build no longer runs out of memory: peak memory
  stays at 246 MiB instead of 476.
- A plot footnote no longer runs off the canvas or prints over the x-axis label.
- The GUI no longer crashes at startup on matplotlib older than 3.6 (`set_layout_engine`).

### Fixed

- **A detector's minimum integration time is now read from the hardware**, not assumed.
  MEASURED: the two detectors in this project differ by ~100x — 0.009033 ms on a
  SensorType 22 part, **1.048 ms** on the `AvaSpec-ULS2048L` (SensorType 10). The code
  defaults (`integration_time_ms` and `lin_start_ms` at 0.022 ms, `lin_stop_ms` at
  0.15 ms) sit entirely below the slower detector's floor, where `AVS_PrepareMeasure`
  **rejects** the request outright (code -11) rather than clamping — so the linearity
  check could not run at all there, and a fresh checkout raised inside Connect. Connect
  now probes the floor (~70 ms, bit-reproducible) and **raises** any exposure below it,
  never lowering one already above: a working integration time chosen from a linearity
  check is a scientific choice, while the floor is a hardware constraint.
- **The probe's own boundary value is accepted but NOT honored, on the ULS2048L.**
  MEASURED: at exactly 1.04803466796875 ms — the smallest exposure `AVS_PrepareMeasure`
  accepts — the detector integrates ~2.1 ms, roughly double the request. One step up, at
  1.05 ms, counts are linear in exposure to within 1% out to 5 ms. Reproducible across
  repeated scans and on a revisit after longer exposures, so not a first-scan artifact —
  and confirmed at two light levels differing ~17x, where the equivalent exposure came
  out 2.11 ms and 2.085 ms against a request of 1.048 ms. Exactly double, both times, so
  it is a firmware timing behavior rather than anything optical.
  `init()` therefore rounds the probed floor UP to three significant figures before
  exposing it, which steps off that exposure; the raw value is still recorded.
- **`set_integration_time()` refuses a sub-floor exposure** with a message naming the
  request, the floor and the serial. Previously the rejected `AVS_PrepareMeasure` was
  ignored, the measurement never arrived, and the symptom was a poll loop timing out —
  which names nothing and reads like a dead instrument.
- **"Save as defaults" no longer deletes every comment in `config/bench.ini`.** The file
  was rewritten through `configparser`, which parses to a dict and re-emits; each write
  silently dropped the hand-written notes that record why a value was chosen. An existing
  file is now edited as text, in place, so comments and layout survive.
- **`examples/probe_min_integration.py` ran on a different ADC scale than the
  application** (14-bit, missing `AVS_UseHighResAdc`), and reported only the mean across
  all 2048 pixels — which cannot distinguish a bright band clipped at full scale from
  dark current alone. It now matches the application's ADC, reports **peak** beside the
  mean, and says outright when the beam is saturated. It also crashed on a cp1252 console
  before reaching its third stage, because it printed non-ASCII characters.

### Added

- **Per-detector records in `config/bench.ini`**, as `[detector.<serial>]` sections,
  holding what was MEASURED from one physical detector rather than how a rig is
  configured. Kept out of `BENCH_SCHEMA` on purpose — that list is a closed contract for
  hand-editable preferences. The hardware is still asked at every Connect; the stored
  value is only a fallback, because a stale floor fails silently in exactly the way the
  probe exists to prevent.
- **The detector's floor travels into each run's metadata JSON**, so a data folder
  records what its detector could do, not only what was asked of it.

### Changed

- **Default `data_root` is now `~/specechem_data`**, expanded at every write, instead of a path
  naming one lab's Windows account. Each rig sets its own in `config/bench.ini`, so this only
  affects a fresh clone — but the old default was wrong for anyone who was not that account, and
  put a username in a public repository. `Path()` does not expand `~` on its own, so
  `data.resolve_data_root()` does it for the spectra, echem and `.dta` paths, and the app log
  does the same; without that, writes would land in a literal directory called `~`.

### Added

- **Metrohm Autolab support.** Bench-validated on real films on 2026-09-11 (Autolab
  PGSTAT302N + AvaSpec-ULS2048L): four film runs, every one `Run finished: done`, with the
  timing measured on a dummy resistor holding unchanged. See `docs/bench-2026-09-11.md`.
  A third potentiostat mode, `autolab`, alongside
  `external` and `python`. `AutolabPotentiostat` drives a Metrohm Autolab through its SDK, running
  NOVA's standard CV/CA procedures with the parameters written from settings — the same approach the
  Gamry driver takes with toolkitpy's own signal constructors. Simpler than the Gamry path because
  `Measure()` is non-blocking: no dedicated per-segment thread.

  The Instrument tab gains an **Autolab** radio (disabled, with the reason shown, where pythonnet is
  absent), and **Connect Potentiostat** now probes whichever instrument the selected mode names —
  read-only in both cases, and cell-safe for the Autolab. The spectrometer's status line now also
  reports pixel count and calibrated span, since a serial number alone doesn't tell you which
  2048-pixel Avantes answered.

  **Chronoamperometry works, by either of two routes**, selected with `autolab_ca_mode`.
  `procedure` (the default) runs the `.nox` template for every segment, with the parameter
  indices MEASURED on the rig 2026-09-03 and the names independently confirmed 2026-09-09;
  `ei` drives the hold from Python and leaves CV on the procedure, and exists because the
  `.nox` spends ~0.93 s reaching its recorder (MEASURED) with nothing configurable to shorten
  it. The four films of 2026-09-11 ran on `ei`. Existing External and Python (Gamry) behavior is
  unchanged: External remains the default, and a saved `autolab` mode falls back to External on a
  machine without the SDK rather than selecting a mode it cannot honor.

- **Build identity.** `spec_echem.build_id()` reports `0.2.0` at a tag and `0.2.0+5.gaadf15a`
  between tags (`.dirty` if the tree has uncommitted changes). It now appears in three places:
  the **run metadata JSON** (`spec_echem_version`), the **first line of every run log**, and the
  **GUI title bar**.

  The gap it closes: a run folder recorded every *setting* it used but nothing about the code that
  applied them — so two runs a release apart looked identical on disk even though one of them could
  crop the wavelength axis and the other couldn't. Most runs happen on commits *between* tags, which
  is why a bare version string wouldn't have been enough. `build_info.py` is also now the single
  source of the version: `setup.py` reads it out rather than keeping a second copy that can drift.

- **App log — logging now starts at launch, not at Start.** `{data_root}/logs/spec-echem.log`,
  rotated nightly and kept indefinitely, opened before the window appears. There is an
  **Open Log Folder** button on the Run tab.

  Each launch writes a banner carrying the build id, the **Python version, bitness and conda env**,
  and whether `avaspec` / `toolkitpy` imported. That last part earns its place: "Python mode is
  grayed out" looks like a dead potentiostat but is nearly always the wrong environment, since
  `toolkitpy` is 32-bit only. A pasted log now answers that without anyone having to ask.

  Until now the only logging began when you pressed Start, so everything before a run — connecting
  the spectrometer, collecting a dark, a *failed* connect — went nowhere but the shell, if anywhere.
  The Run tab's status pane looks like a log but is per-run and cleared at Start, so a student
  looking there after a bad connect saw nothing at all. The handler sits on the `spec_echem` package
  logger, so every module reaches it, and the run logger propagates up: a run appears in both logs.

  The **per-run log is unchanged** and still written inside the data folder, so it travels with the
  data. The two answer different questions — "how was this folder produced?" versus "what did I do
  this afternoon, and where did it go wrong?"

- **Instrument identity is recorded.** A run folder named its code (the build id) and every setting
  but never its *hardware*. The run log and the metadata JSON (`instruments`) now carry the
  spectrometer and potentiostat as reported at Connect — e.g. `Avantes serial 1234567SP` /
  `Gamry <label> (serial …)`. Simulated runs self-label as `simulated`, so they can't later be
  mistaken for real data. In External mode the potentiostat is recorded as not queried rather than
  guessed at, since Python never opens it there.

- `examples/identify_hardware.py` — read-only script that prints the attached instruments' identity.
- `examples/query_avantes.py` + `query_avantes_setup.md` — standalone, zero-dependency "can this PC
  talk to the Avantes from Python?" self-check (plus a read-only Metrohm/Autolab USB-presence scan),
  for anyone setting up the repo on new hardware.
- `examples/query_autolab.py` + `query_autolab_setup.md` — the Metrohm counterpart: a standalone,
  read-only, **cell-safe** Autolab connect probe (our own `pythonnet`/`clr`, not a dependency on the
  stale pyMetrohmAUTOLAB). Connects, reports `IsConnected`, disconnects — never touches the cell.
- README and SOP now name the **exact tested hardware**: Avantes AvaSpec-VRS2048CL-EVO
  (2048 px, 300–1100 nm optical configuration, 50 µm slit) and a Gamry Reference 600 — with an
  explicit note on what else *should* work (any Gamry `EchemToolkitPy` supports, e.g. the Interface
  1010 series) but has not been exercised. Models only; no serial numbers.

### Fixed

A cross-model code review (GUI + concurrency) surfaced ten issues; all are fixed and, where
possible, covered by new headless tests. Timing-critical paths (arm-then-fire ordering, the Gamry
poll loop, the live-plot timer) were deliberately left untouched.

- **Gamry no longer runs the waveform blind on the sample after a spectrometer failure.** If the
  spectrometer failed to arm (or any early error occurred) in Python mode, `finish()` still released
  the Gamry thread and it applied the full CV/hold with zero spectra collected. `finish()` now
  cancels a segment that never fired. *(the headline; new test)*
- **Setup failures surface instead of hanging.** A Gamry open/build failure now raises from
  `prepare()` rather than arming the spectrometer for a trigger that never comes; and potentiostat
  errors now go to the **run log + status pane** (they were logged to a sibling logger that no
  handler watched, so they were silent). *(new test for the raise)*
- **Stop no longer disables Abort** — pressing Stop while a segment waits for its trigger used to
  strand the app with no way out; Abort now stays live.
- **Pre-dedoping "Duration" now works.** The field was collected but ignored; pre-dedoping used the
  doping/dedoping step time. It now drives the pre-dedoping duration (spectra count and Python-mode
  hold). *(new test)*
- **Spectra count off-by-one.** `int(x + 1)` truncated exact ratios that land at `N−ε` in binary
  float (e.g. 1.2 s / 0.1 s → 12 instead of 13); now `round`. Clean ratios are unchanged. *(new test)*
- **A run is frozen at Start** — the potentiostat read the live settings dict, so a mid-run "Save
  Settings" could change the potentials applied to later segments; it now gets a snapshot.
- **Results tab shows only the current run** — `win.results` is cleared on Start (stale segments from
  a longer prior run no longer linger), and its segment selector keeps your selection across updates.
- **Instrument-tab hygiene** — Connect can no longer be re-enabled mid-run by toggling the mode
  radios; the acquisition worker/thread now tear down with the safe `deleteLater` pattern.
- **The spectrometer no longer prints to the shell.** Ten `print()` calls left over from the
  notebook era became log records, so their content is kept (timestamped, in the app log) instead of
  scrolling past in a terminal nobody keeps. The per-segment trigger-mode line is `debug`, file-only.
- **"Invalid index" is now a real error message** — `No Avantes spectrometer found. Check the USB
  cable, and close AvaSoft or any other program using the spectrometer.` The old text named an
  internal condition, which tells a student nothing about what to do. The connect-failure text now
  lives in a **wrapping** label under the button rather than inline beside it: a `QLabel` in a layout
  asks for its full text width and the layout grants it, so the longer message dragged the whole
  window past its half-column width. This is also the **first automated test coverage of `gui/`**.
- **The run log no longer claims a segment is armed before it is.** The line was written before the
  Gamry setup that precedes arming, so a setup failure read as though the spectrometer had already
  armed into a trigger that would never come.
- **A Gamry that disappears mid-segment is no longer silent.** Pulling the instrument's USB during a
  step ended the Gamry poll loop early — which was indistinguishable from the step *finishing*. The
  segment was written and marked complete, with a **truncated echem file beside a full spectra
  file**, and the only sign of trouble arrived one segment later as a setup failure naming the wrong
  segment. The poll loop now reports why it ended: a lost instrument (or a run hitting the safety
  time limit) logs a warning naming the segment, how far into the step it stopped, and how many
  echem points were actually captured — **and the run now stops at that segment** instead of failing
  at the next one's setup and blaming it. The interrupted segment is written first: its spectra are
  complete and its partial echem is real data. *(bench-reproduced; new tests)*
- **The blind-run safety net now says so.** When a segment that never fired is cancelled, the log
  records that the waveform was not applied — previously it acted silently, so a log showing only
  the upstream spectrometer error left the Gamry's behavior unaccounted for.

---

## [0.2.0] — 2026-07-14

The instrument-setup release. 0.1.0 could run an experiment; 0.2.0 helps you set the instrument up
*correctly* before you do, and remembers how your rig is configured.

### Added

- **Spectrometer linearity check** (Instrument tab). Ramps the integration time with the reference
  in the beam, fits the linear region, and recommends a working integration time.

  The detector turned out to stay linear to within ~1 % right up to where it hard-clips, so a
  deviation-from-fit criterion alone leaves almost no headroom (it lands at ~94 % of full scale).
  The recommendation therefore takes the **tighter** of *5 % below the linearity limit* or a
  **max fill fraction of full scale** (default 85 %) — and in practice the fill cap is what binds.
  **Find saturation** brackets the clip point by doubling, then bisects it, so it reports a real
  number rather than a power of two. Hardware-validated 2026-07-13.

- **Wavelength window** (opt-in). Crop the noisy lamp edges (below ~400 nm, above ~1050 nm) so they
  aren't written into every file. Includes a data-driven suggestion from the noise floor of a blank
  test-absorbance. Off by default: the full range remains the default output.

- **Test (sample) view** — take a single spectrum of whatever is in the beam **without overwriting
  the dark or the reference**. This closes a real hole in the workflow: the reference is taken with
  a blank FTO insert, and once you swap in the actual sample, a plain "Collect New" would have
  silently destroyed the reference by recording the sample as 100 %T.

- **Bench defaults** (`config/`). A hand-editable INI layer for the settings that describe *the rig*
  (lamp, detector, machine paths) as opposed to *the experiment*. `config/defaults.ini` is tracked
  and lab-wide; `config/bench.ini` is per-machine and gitignored, written by **Save as defaults**.
  Precedence: code defaults → lab defaults → this machine → a loaded experiment JSON. The reader is
  deliberately forgiving — a typo in a hand-edited file warns and is skipped rather than taking the
  app down on launch. See [`config/README.md`](config/README.md).

- **Pre-dedoping: "Run it, but discard the data."** Runs the step normally (the film is still
  conditioned) but writes nothing for it — no spectra `.txt`, no echem `.txt`, no `.DTA` — and keeps
  it out of the Results tab, since there's no saved data to review.

### Changed

- **Instrument tab reorganized.** Spectrometer Settings and Linearity Check share the left column;
  Dark / Reference / Test (sample) are tabs on the right. The wavelength range moved in with the
  integration time, where it belongs. The tab no longer sprawls compared to the other three.
- **Integration time now shows 4 decimal places** — at a ~0.02–0.11 ms working range, 3 decimals was
  rounding the recommendation to two significant figures.
- **`docs/sop.md` rewritten around the GUI.** The notebook workflow is preserved as an appendix.

### Fixed

- Applying a narrowed wavelength window now re-slices the test-absorbance too, and redraws it —
  previously the plot you were looking at when you clicked Apply was the one that didn't update.
- Widening the window (or changing it to an unrelated range) now **drops** the dark/reference rather
  than leaving stale arrays behind, and the status labels no longer claim data that is gone.
- Dark/reference can no longer be loaded before the spectrometer is connected, which used to accept
  a spectrum with no wavelength axis to match it against.
- Instrument-tab plots no longer expand without bound.

### Notes

- `EchemToolkitPy` (Python Gamry mode) remains **32-bit only** until Gamry ships 64-bit support,
  targeted ~Sept 2026. In a 64-bit environment the app automatically falls back to External mode.
- The `gui/` package still has no automated test coverage; the core package has 143 tests.

---

## [0.1.0] — 2026-07-10

First release of the unified package + GUI line.

### Added

- **PyQt5 GUI** (`python -m gui`) — four tabs (Instrument, Parameters, Run, Results) replacing the
  Jupyter-notebook workflow as the primary way to run an experiment.
- **Modular `spec_echem` package** — the acquisition, orchestration, data-writing, and settings code
  moved out of notebooks into an importable, testable package with no Qt and no hardware imports.
- **Python Gamry control** via `EchemToolkitPy` (`ToolkitPotentiostat`), selectable alongside the
  original External (`.GSequence`) mode. Both drive the same segment recipe; they differ only in who
  starts the Gamry. DIGOUT0 → Avantes hardware trigger sync is preserved in both.
- **Echem capture** (Python mode) — potential/current written next to the spectra, plus native
  Gamry `.DTA` files.
- **Results tab** with per-segment review and **Load Run…** for reopening previous runs.
- Run metadata JSON and a per-run log file written into every data folder.

### Notes

- Output format unchanged from the notebook era and verified against `OECT_processing`.
