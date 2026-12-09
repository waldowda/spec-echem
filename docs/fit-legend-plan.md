# Plan: a shorter fit legend (2026-12-09, BUILT)

The user, 2026-12-09: the information in the fit legends can overwhelm the plots;
plan a way to condense it. This is the plan only. Decisions for the user are in §4.

## 1. What is there now

The Analysis > Fits legend for a biexp that needs review runs to 14 lines (the
2026-11-20 run, the +0.699 V doping step):

```
data
biexp   (+/- = 1 SD)   [NEEDS REVIEW — see below]
A = 0.2721 +/- 0.0024
B1 = -0.2773 +/- 0.0034
tau1 = 1.041 +/- 0.026 s
B2 = -0.01366 +/- 0.0017
tau2 = 13.62 +/- 7.5 s
y(0) = -0.01893   (A + sum of prefactors)  vs data 0.01777
mean tau = 1.632 +/- 0.72 s (95% CI)
301 pts
NEEDS REVIEW: one component carries 4.7% of the change (tau
    = 13.62 +/- 7.54): the data looks single-exponential -
    try exp
resid: noise 0.0021, model-miss 0.0044 (1.7% of swing)
```

On a wide window it fits beside the plateau. On a laptop, or in a figure exported
at column width, it covers part of the plot. Wrapping (`3aea17c`) stopped one long
line from squeezing the plot. It did not make the legend shorter.

## 2. Where each line already lives

| Line | Also shown in | Only in the legend? |
|---|---|---|
| model, +/- = 1 SD | Fits table header, All fits "model" | no |
| A, B1, tau1, B2, tau2 +/- SD | Fits table row, All fits | no |
| mean tau +/- 95% CI | Fits table, All fits, Ladder > Kinetics | no |
| y(0) vs data | All fits "y(0)" (not the data value) | **the comparison, yes** |
| n pts | All fits "n pts" | no |
| NEEDS REVIEW reason | All fits "status" | no, but it belongs beside the curve |
| resid noise / model-miss | All fits, three columns | no |

So most of the legend repeats the table directly beside it. Only the y(0)-vs-data
comparison exists nowhere else. The user asked for it as a check that the
model's start matches the first data point.

## 3. Proposal

**A. A short legend by default, with the full one a click away.** A "Legend: short /
full" choice on the Fits tab (remembered per user). Full is today's legend, unchanged.
Short is:

```
data
biexp — NEEDS REVIEW: minor component (4.7%) — try exp
tau1 = 1.04 +/- 0.03 s   (B1 -0.277)
tau2 = 13.6 +/- 7.5 s    (B2 -0.0137)
mean tau = 1.63 +/- 0.72 s (95% CI)
! y(0) -0.0189 vs data 0.0178
```

- **The time constants and mean tau stay.** They are what the plot is looked at for,
  each with its prefactor in brackets, because the prefactor's sign says rising or
  decaying (the reason y(0) and A were added in the first place).
- **A, n pts and the residual split move out** to the table and All fits, where they
  already are. Nothing is withheld; it is one click (Full) or one glance (the table)
  away.
- **The review reason gets a short form in the legend** ("minor component (4.7%) — try
  exp"). The full sentence goes in an amber line under the plot, the band the
  footnote already uses, and stays in All fits. That needs a short form for each
  reason `analysis.py` can give. There are nine (`_rejected` calls), so this is a
  fixed table, not free text cut short.
- **y(0) vs data appears only when it disagrees**, marked "!". "Disagrees" means more
  than 3 x the residual noise apart (here 0.037 vs 0.0021: shown). When they agree,
  which is the usual case, the line is left out. A software check deciding whether a
  line appears needs the user's yes (§4, question 2).
- **Numbers go to 3 significant figures in short, 4 in full.** With a 1 SD of 0.03,
  the fourth figure means nothing.

**B. Export follows the screen**, with the figure dialog's own choice of short,
full or **no legend** (the user, 2026-12-09: a figure for a paper or talk often
carries its numbers in the caption).
Whichever is chosen, the export's context file (`_fit_context`) carries every
number, as it does now.

**C. The same rule for the other legends that carry notes**: the Band fit status, the
Kinetics/Charge ladder footnotes, and PITT/GITT notes. Look at each one after A is in
use. They are shorter today, so A comes first.

Not proposed: shrinking the font (it bottoms out at an unreadable 5 pt, which was
tried in 2026-10), or moving the legend permanently outside the axes (that costs
the plot width on a laptop, which is the original problem).

## 4. Decisions (the user, 2026-12-09)

1. **Short by default**, since the table beside it has the full numbers. Full is the
   option.
2. **y(0) vs data only when it disagrees** (3 x the residual noise), for now.
3. **Prefactors stay**, in brackets beside each tau.
4. A and the residual split leave the short legend (not objected to; follows
   from 1).
5. **Export: short, full or no legend.**

## 5. Build size

Small to medium: a `describe(short=True)` in `analysis.py` with the short reasons
table and tests for each reason; a combo on the Fits tab; the amber line under the
plot; the export dialog choice. Mutation checks on the y(0) threshold and the short
reasons table.

## 6. As built (2026-12-09)

- `FitResult.describe(short=True)` and `short_reason`, one per `_rejected` call (a
  test fails if a new one has none).
- y(0) appears when it differs from the first data point by more than
  `Y0_NOISE_MULTIPLE` (3) x the residual noise AND at the 3 figures printed.
- For `exp`, mean tau is not repeated (it is tau).
- The short/full choice is not remembered between launches (there is no app-wide
  settings store yet); it starts at short.
