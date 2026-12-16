# Analysis organization: review and plan

Written 2026-12-07, after the PITT, GITT, Impedance, Compare and GITT Absorbance
views were added in quick succession. Each was built where it was easiest to put it
at the time; together they no longer have one organizing idea. This note reviews the
layout as it stands and proposes a reorganization in phases. Nothing here is built.
§6 adds one change on the setup side (the run folder), agreed with the user.

## 1. What is where today

| Top-level tab | Part | What it shows | Selector |
|---|---|---|---|
| 4. Results | upper plot | per segment: spectra; kinetics at one wavelength; modulation across the ladder; CV density of states (in development) | view dropdown |
| | lower plot | per segment: echem (CV, chrono, GITT potential, a swept step's Nyquist) | follows the segment |
| 5. Analysis | upper area | per segment: transient fit (model, window, wavelength or trace) and its plot | segment dropdown |
| | Kinetics | τ, ⟨τ⟩, β, ratio vs potential: ladder and PITT steps | Plot dropdown + trace boxes |
| | Charge | charge, carrier and charge density, bleach vs density, Q out/in (doping ladder); **the film size is edited here** | view dropdown |
| | PITT | dQ/dE, Q(E), D, a step's current, all steps, spectra, bands; **the typed R is here** | grouped views |
| | GITT | relaxed E, C, D, absorbance (η, after-pulse), a step, all steps | grouped views |
| | Impedance | Nyquist, Bode, Kramers–Kronig, C′, all sweeps | view + model + step |
| | Compare | D, C, R vs potential from GITT, PITT and impedance, across runs | Plot dropdown + Add run |
| 6. Band Fits | | τ at every wavelength in a band, one segment or the ladder | its own model and range |

Code: `gui/tabs/analysis_tab.py` is 1722 lines; the six panels add about 2700 more.

## 2. What has gone wrong

**Two organizing ideas at once.** The Analysis sub-tabs are partly by *quantity*
(Kinetics, Charge, Compare) and partly by *experiment* (PITT, GITT, Impedance).
So the same quantity lives in several tabs, and a reader has to know which:

| Quantity | Where it appears |
|---|---|
| Capacitance / DOS | Results (CV DOS), PITT (dQ/dE), GITT (C), Compare (C) |
| D | PITT, GITT, Compare (and the impedance transmission line, not built) |
| Spectra at each step's end, band traces | PITT, GITT |
| Kinetics at one wavelength | Results (view), Analysis (the fit) |
| Film size | edited on Charge, used by PITT, GITT, Compare, the DOS |
| Series R | typed on PITT, used by PITT D and Compare |

**Every tab shows for every run.** A CV and ladder run shows empty PITT, GITT and
Impedance tabs; a GITT run shows Charge and Kinetics, which have nothing to say
about it. Each empty tab explains itself in a message, but the reader still has to
click through to find where the run's analysis is.

**The upper fit area takes half the Analysis tab whatever you are looking at.** It
is the per-segment transient fit. That is the main tool for a doping ladder, but on
the GITT or Impedance tab it is unrelated to what is below it.

**Hidden dependencies between tabs.** The film size is edited on the Charge tab and
changes the PITT, GITT and Compare numbers; the R typed on the PITT tab changes
Compare. Neither is visible from where its effect shows.

**Encodings disagree from tab to tab.** Doping/forward is blue and dedoping/return
red on Charge and PITT; on Kinetics the ladder is blue and the PITT green; GITT's
rise is red and fall blue; Impedance colors by model; Compare uses markers by method.
Each choice is reasonable alone; together the same color means different things on
neighbouring tabs. Each panel also carries its own copy of the "needs review" ring.

**Selectors differ for no reason.** Grouped view lists (PITT, GITT), flat view lists
(Results, Charge, Impedance), a Plot dropdown with checkboxes (Kinetics), a Plot
dropdown (Compare).

**Results is half viewer, half analysis.** Spectra and echem are a data viewer;
modulation and the DOS are analysis and have their nearest relatives elsewhere.

## 3. The proposal

Organize by **the experiment that produced the data**, then bring the film's
properties together in one place for comparison. A reader opens a run and finds its
experiments; the film's D, C/DOS and R across experiments are in one summary.

```
4. Data        spectra and echem for any segment (today's Results, viewer only)
5. Analysis
   ├─ film bar  film size (measured/estimate) · series R · reference   ← always visible
   ├─ CV        I–E, DOS (from Results), scan rate, the window
   ├─ Ladder    transient fit (today's upper area) · Kinetics · Charge · Modulation
   ├─ PITT      dQ/dE, Q(E), D, steps, spectra/bands, + its impedance sweeps
   ├─ GITT      E, C, D, absorbance, steps
   └─ Film      D, C (CV DOS, PITT dQ/dE, GITT C), R, τ vs E; across runs (today's Compare)
6. Band Fits   unchanged (it is a ladder tool; could become a Ladder sub-tab later)
```

The rules behind it:

1. **A run shows only the tabs it has data for.** The others are disabled with a
   tooltip saying what would fill them, not removed, so the layout never jumps.
2. **The film bar holds every cross-tab input**: film size, series R, and (later) the
   reference electrode and its Fc/Fc⁺ offset. One place to set them, visible
   wherever they are used.
3. **One quantity, one definition, one home for comparison.** Each experiment tab
   shows its own estimate; the Film tab puts them side by side. The CV DOS joins
   PITT dQ/dE and GITT C there; that is the CV cross-check already in TODO.
4. **One style table** (`gui/styles.py`) for experiment, direction, trace and the
   review ring, used by every panel, so a color means the same thing everywhere.
5. **One view selector**: the grouped list (heading, then views), on every tab.
6. **The transient fit belongs to the ladder**, not to the Analysis tab as a whole.
   PITT and GITT steps can still be fitted, from their own tab.

## 4. Phases

Each phase ships on its own, keeps every existing view and export, and is checked on
the rig PC at the Win11 canvas size before the next starts.

**Phase 0: consistency, no moves (small). BUILT 2026-12-07; checked by the user.**
- `gui/styles.py`: one table for experiment/direction/trace colors, dash, markers and
  the ring; every panel reads it. Red and blue mean direction only (the user's choice):
  GITT bands purple/ochre, impedance models purple/ochre/green/gray.
- The same grouped view selector on Kinetics, Charge, Impedance and Compare. Results
  is left for Phase 2, which splits its views between Data, Ladder and CV.
- Lower tabs with nothing for this run: disabled, with the reason as a tooltip.
- Also: a PITT step's interval is drawn as a faint line, not an x error bar.

**Phase 1: the film bar (small–medium). BUILT 2026-12-08; checked by the user the same day.**
- Move the film-size editor and the series R out of Charge and PITT into a bar
  across the top of Analysis. Same files, same behaviour (`{folder}_film.json`, the
  typed R); only the place changes.

  *Detailed plan (2026-12-08):*
  1. **One owner.** A new `gui/tabs/film_bar.py` holds what the Charge panel holds
     today: the film-size label (green measured, amber estimate, red unreadable file;
     history in its tooltip), Edit…, Copy from another run…, the `FilmDialog`, and
     the lookup (film file, else the run's metadata, else Parameters). It also holds
     the series R field, moved from the PITT tab with its tooltip and range.
  2. **Every reader asks the bar.** PITT, GITT, Compare and the Results DOS read
     `film_bar.film()` instead of `charge_panel._film()`; Compare reads
     `film_bar.r_typed()` instead of the PITT tab's. Results keeps its Edit film
     button, now opening the bar's dialog.
  3. **One refresh.** An edit, a copy or a new R redraws every panel that uses it
     (today's `_add_film` fan-out; R also redraws PITT, Impedance and Compare).
  4. **Place.** One row at the very top of Analysis, above the fit controls, so it
     shows whichever sub-tab is open. A long film description is elided, with the
     full text in its tooltip, to keep the tab within ~900 px.
  5. **Leaves.** The film row and its "Sets every per-volume number…" line come off
     Charge; the R field comes off PITT, which keeps a note naming the R used.
  6. **Tests.** The existing film and R tests move to the bar. New tests: the bar is
     above the sub-tabs and visible on each; an edit reaches every reader; R reaches
     PITT and Compare; the width test still passes. Mutation-checked.
  7. **Docs.** Manual (Analysis section), CHANGELOG, this section marked BUILT.

  *Decided (the user, 2026-12-08):* the typed R is SAVED in `{folder}_film.json`
  beside the film size, as part of the same history (it was a widget value that reset
  when the app restarted). It describes the same film and cell, so it is per-run like
  the film.

**Phase 2: one figure per sub-tab (medium–large). PROPOSED 2026-12-08; BUILT 2026-12-09, all five steps at once; checked and liked by the user 2026-12-09.**

The user's observation (2026-12-08): the Analysis tab always has two figures, the
transient fit on top and a sub-tab below, though most sub-tabs (GITT, Impedance,
Compare) never use the top one. Their suggestion: the absorbance-fitting work in the
first sub-tab, perhaps with Band Fits, and the lower area's views in the others.

*The rule this gives:* **fitting one step's response in time lives in one place,
Fits; everything drawn across steps lives in its experiment's tab.** Fits is shared,
like the film bar, because ladder steps and PITT steps are both fitted there (and GITT
relaxations could be later); putting it inside Ladder would mean a second copy for the
PITT. Each sub-tab then has one figure (Fits two, both about the same step), which
gives every plot the full height on a laptop.

```
Analysis   [film bar: film size, Edit…, Copy from run…, Series R]
  Fits    | Ladder | PITT | GITT | CV | Film
  Fits:   segment, model, window, wavelength; one row of buttons above the fit table
          top:    the step's trace and its fit (absorbance, current, charge) - today's
                  upper area
          bottom: tau vs wavelength for the SAME step (today's Band Fits, one segment)
  Ladder: Kinetics (tau, mean tau, beta, ratio) | Charge | Optical (bleach,
          modulation from Results) | Band (tau vs wavelength, every step)
  PITT:   today's PITT views + Impedance (one sweep / all sweeps)
  GITT:   unchanged
  CV:     placeholder until Phase 3 moves the DOS here
  Film:   today's Compare
Data (was Results): spectra, one-wavelength kinetics, echem; nothing derived
Band Fits top-level tab: gone (its two halves are in Fits and Ladder)
```

Navigation between the two halves of what used to be on one screen: clicking a point
on Ladder's Kinetics opens Fits on that step and trace; Fits says which Ladder point
the selected fit is.

*Steps, each shipped and checked on its own:*
- **2a. Fits.** The upper area becomes the first sub-tab; the others become siblings
  of it. Its five buttons move from beside the table to one row above it, which is
  what holds the tab at ~1000 px today. Kinetics-point click → Fits.
- **2b. Band fits in.** One segment's tau vs wavelength under the fit in Fits; the
  whole-ladder strip as Ladder's Band view; the top-level Band Fits tab removed. This
  pulls Phase 4's "Band Fits into Ladder" forward.
- **2c. Ladder.** Kinetics and Charge become one Ladder tab with a grouped selector;
  Modulation moves in from Results.
- **2d. PITT absorbs Impedance; Compare becomes Film; R_off is renamed** (it reads as
  "offset"; it is the jump at switch-off, the series R).
- **2e. Results becomes Data**, a viewer: spectra, one-wavelength kinetics, echem.
  The DOS stays there, marked, until Phase 3 moves it to CV.

*Decisions for the user before 2a:*
1. Fits as a shared first sub-tab (recommended), or inside Ladder.
2. In Fits, one step's band fit as a second plot under the trace fit (recommended:
   the band fit was moved to a tab so both could be seen at once), or a switch
   between the two.
3. R_off's new name: **Rs (switch-off)** (recommended: it is the series R, and the
   impedance tab already calls the same thing Rs), or another.

*Decided (the user, 2026-12-09):* all three as recommended.

*As built (2026-12-09):*
- The Ladder's band view is the former Band Fits tab, moved whole (`win.band_tab`
  still names it). Its own segment selector and Fit this segment stay, for looking at
  one rung after Fit all segments; the Fits band shows that rung's band too, saying so.
  One drawing function (`band_tab.draw_band`) serves both.
- Ladder's views are Kinetics | Charge | **Modulation** | Band. The bleach views stay
  in Charge, beside the densities they are plotted against, so there is no separate
  Optical view.
- Kinetics stays in Ladder although it also draws a PITT's steps, so Ladder is open
  for a PITT-only run (with Charge and Modulation greyed).
- R_off's CSV column is renamed too (`Rs_switch_off_ohm`); the code's `r_off`
  attribute is unchanged.

**Phase 3: the CV analysis and the cross-check (medium). BUILT 2026-12-10.**
- The DOS moves from Results into CV, with its scan-rate series.
- A log/linear toggle on the DOS's y axis (the user, 2026-12-09). Log stays the
  default (a DOS spans orders of magnitude and a Gaussian is a parabola there);
  linear shows the shape near the peak and keeps the non-positive points that the
  log axis drops (today it only counts them).
- The Film tab adds the CV DOS beside PITT dQ/dE and GITT C (the cross-check).

*As built (2026-12-10):*
- `spec_echem/cv_run.py` reads a run's CV and its scan rate (measured from the
  spectra, else the recorded rate) for both tabs. `gui/tabs/cv_panel.py` is the CV
  tab; the Data tab's DOS view and its Edit film… are gone (the film bar is above
  the CV tab).
- The scan-rate series is **Add run…** on the CV tab, as on Film. Each run is a
  color (never red or blue), solid oxidizing and dashed reducing; model curves are
  drawn for one run only.
- Added at the user's request (2026-12-10): **the PITT's g(E) on the CV DOS**, a
  square per step (hollow on the return), whenever the run or an added run has a
  PITT. The direct comparison of the two DOS on one axis.
- On Film, C has the CV's i/v per 50 mV and direction. When the directions disagree
  (`dos_equilibrium_check`) every CV point is ringed with that reason, not hidden.
- Added 2026-12-11 (the user): **Fit curves** and **Footnote** boxes on the CV tab
  (off, a NOT AT EQUILIBRIUM warning moves above the plot), and an **Experiment**
  filter (All / Doping ladder / PITT / GITT) shared by Fits and Ladder, shown only
  when a run has more than one experiment; the pre-dedope stays under every choice.
- Added 2026-12-14 (the user): **Absorbance vs potential** and **dA/dE vs potential
  (optical DOS)** on the CV tab's Plot combo, one band at a time (auto or typed
  wavelength), a colour per cycle (also on I vs E and the CV's A vs t; since
  2026-12-16 a FIXED colour per cycle number, `gui.styles.CYCLE_COLORS`, and reducing
  dashed on I vs E and A vs t too). The legend's
  first row is the direction key "── E ↑  - - E ↓", in the emptiest corner; exports
  carry the wavelength (`cv_a_e_770nm`); a typed wavelength is footnoted without a
  band. These views draw the loaded run only.
- Fixed 2026-12-15: the DOS **equilibrium check** compares each direction's highest
  interior peak, never the window's edge, and says "at least N mV" when one sweep has
  no peak in the window (it had read a vertex's side current as a peak).

**Phase 4 (later, optional):** Band Fits as a Ladder sub-tab; a run overview (what
the run contains, its film, its concerns) as the first thing the Analysis tab shows.

## 5. Decisions for the user before building

1. **Experiment-first (above) or quantity-first** (Kinetics, Charge/DOS, Transport,
   Impedance, each covering every experiment)? Experiment-first matches how runs are
   made and checked; quantity-first matches how a paper's figures are built. The Film
   tab is the quantity-first view inside the experiment-first layout.
2. **Results → Data, viewer only:** agreed, or keep modulation and the DOS there?
3. **Band Fits:** stay top-level, or become part of Ladder?
4. **Phase order:** Phase 0 and 1 are low-risk and useful on their own; is the full
   restructure (Phase 2) wanted before the v0.4.0 release, or after it?

Recommendation: Phases 0 and 1 before v0.4.0 (they fix real confusion without
moving much); Phases 2–3 after the release, once the new film's data has shown which
views get used.

**Decided (the user, 2026-12-07):**
1. **Experiment-first**, for now: it suits analysing each segment or set as soon as it
   is done, while data is still being taken.
2. **Results → Data, viewer only.** Agreed.
3. **Band Fits becomes part of Ladder** (it is a ladder tool and not used much).
4. **Phases 0 and 1 first**, then a check by the user on the rig and the laptop, then
   Phases 2 and 3 (expected to follow quickly). Band Fits moves into Ladder (Phase 4's
   first part). v0.4.0 can wait for all of it.

## 6. The setup side: the save location first (BUILT 2026-12-07)

**The problem.** The save location was on the Parameters tab, but
the Instrument tab needs it first: Save Dark and Save Reference write into `darks/`
and `refs/` under the save location. The user's order at the bench is connect the
spectrometer, connect the potentiostat, then go to Parameters to set the day's folder,
then back to Instrument for the dark and reference.

**The change.** Move the **save location** out of the Parameters tab into a bar above
all the tabs, set first and visible on every tab. It is the setup side's version of the
Analysis film bar (rule 2 of §3): one setting several tabs depend on, in one visible
place. The run folder's **name** (and Today, and the full path) stays on Parameters:
it belongs with the run's parameters (the user, 2026-12-07).

**What stays the same:**
- The folder hierarchy. The folder is usually one per day (sometimes one per film);
  `darks/` and `refs/` stay under the save location, beside the run folders, and Save
  Dark/Reference keep their per-day serial names.
- Opening a saved reference, which saves taking the sample out for the blank and
  putting it back.
- The settings keys (`data_root`, `data_folder`) and the run metadata. Load Settings
  still fills the bar from a file.
- Every run still records its own dark and reference (spectra columns 3 and 4, and the
  `.h5`), so the saved copies are for reuse, not the record.

**When.** Small and independent of the Analysis phases; it can go before v0.4.0. Check
it at the Win11 canvas size and a laptop width, like the rest.

