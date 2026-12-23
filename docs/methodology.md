# Methodology

This page explains how `aht` turns monthly index releases into the numbers on screen. See the [model](../src/aht/model.py) and [replay](../src/aht/replay.py) implementations.

## 1. One revised path from many releases

Each monthly Home Value Index release publishes, for every region and property type, the change over the month, the quarter and the year. Dwelling results also give the change from the last peak and the month of that peak. Later releases revise earlier months, so the same month can appear with several different values.

The model finds the single path of monthly growth rates that agrees best with every published figure at once. Growth is handled in logs, so a quarter's change is the sum of its three monthly log changes and a year's change is the sum of twelve.

For monthly log growth values $g_t$ the model minimises

$$
\sum_{\text{figures}} w \Big(\sum_{t \in \text{span}} g_t - \ln(1 + x/100)\Big)^2 \;+\; \lambda \sum_t (g_t - g_{t-1})^2
$$

where each published figure $x$ covers a span of months (one, three, twelve, or the months since the peak).

| Setting | Value | Why |
| --- | --- | --- |
| Weight $w$ | $0.5^{\,\text{age}/4}$, where age is the number of months since the release | Newer releases carry revisions, so they count for more. A release four months old counts half as much as the latest one. |
| Smoothness $\lambda$ | 0.004 | Small enough that published figures dominate, large enough to keep the path stable where only annual figures cover a month. |

The path starts eleven months before the first release so the first annual change can be used. The index level is the running total of the path, with the month before the path starts set to 100.

## 2. Gradient and acceleration

For each month the model fits a quadratic by least squares to the last six months of the log index level.

* **Gradient** is the slope of that quadratic at the latest month, times 100. It reads as the trend rate of change in % a month.
* **Acceleration** is the second derivative of the quadratic, times 100. It is the change in the gradient each month, in percentage points.

A six-month window removes most month-to-month noise while still reacting within a season.

## 3. Phases

| Phase | Gradient | Acceleration |
| --- | --- | --- |
| Rising | 0 or above | above −0.03 |
| Top forming | 0 or above | −0.03 or below |
| Falling | below 0 | below +0.03 |
| Bottom forming | below 0 | +0.03 or above |

The ±0.03 dead-band stops tiny wobbles in acceleration from flipping the phase. Markets usually move through the phases in order: rising, top forming, falling, bottom forming, then rising again.

On the revised City chart, a **two-month warning** is raised the first time a region spends a second month in a forming phase. Each past warning is marked as followed by a turn (a turning point of the same kind within nine months), not followed by one, or too recent to judge.

A **turning point** is a month whose index level is the highest or lowest within four months either side, with a move of at least 1% in the next four months.

## 4. Months to the turn

When the gradient and acceleration have opposite signs and the acceleration is outside the dead-band, the trend is fading. If the acceleration stays as it is, the gradient reaches zero after

$$
\text{months to turn} = -\frac{\text{gradient}}{\text{acceleration}}
$$

and prices move a further $\text{gradient} \times \text{months} / 2$ percent before the turn, which is the area of the triangle under a gradient falling in a straight line to zero. Projections longer than 24 months are not shown. This is a projection of the current curvature, not a forecast.

## 5. Residuals

* **Momentum surprise** is the latest monthly change minus what last month's gradient plus acceleration implied. It is shown in standard deviations of that region's own surprises. A large positive surprise in a falling market can be an early sign of a floor, and a large negative one in a rising market can be an early sign of a top.
* **Revision** is the revised monthly change minus the figure first published for that month. **Rev. 3m** is the average over the last three months. A negative average means first prints have been overstating the market.
* **From high** is the latest index level against the highest level in the reconstructed series.

## 6. Valuation

| Column | Calculation |
| --- | --- |
| Yield % | Latest gross rental yield for dwellings. |
| Yield Δ 12m | Change in the gross yield over twelve releases. Yields rise when values fall against rents. |
| Rent growth % | Annual change in the weekly dwelling rent. Where SQM Research covers the region, its latest asking rent against the same week a year earlier; elsewhere, the latest rental review. |
| Value − rent | Annual value growth minus annual rent growth, in percentage points. A deeply negative gap means rents are outpacing values, which pushes yields up. |
| House − unit grad. | House gradient minus unit gradient. It shows which segment is leading. |
| Unit/house vs avg | Median unit value as a share of the median house value, compared with its own average across the releases on file. |
| Vacancy % | Latest rental vacancy rate: SQM Research's monthly rate where it covers the region, else the latest rental review. |
| Vacancy Δ 12m | Change in the vacancy rate over twelve months, in percentage points. Rising vacancy usually means less pressure on rents. |

A figure from an older rental review is labelled with its quarter, for example `+4.2 (Mar)`. SQM Research's figures are always the latest available, so they carry no label.

## 7. Checks

The Python model was checked against the original JavaScript version of the dashboard it was ported from. On the same inputs every value matched to the last published decimal place. Rounding follows JavaScript's `toFixed`, which rounds halves away from zero. The tests in [`tests/test_model.py`](../tests/test_model.py) pin results for the demo data so that any change to the model is deliberate.

## 8. Publication-time replay

### What could have been seen

A vintage is the set of dated releases available by the end of a publication day. The [date rules](data-format.md#release-files) use the recorded publication day. A March result published on 2 April has reference month March and signal date 2 April. All files published on a day enter together. A late backfill enters later fits but cannot reissue a signal for an old reference month.

For each new reference month, Replay calls the same reconciliation and signal model on that vintage alone. It keeps only the latest signal for each eligible region and property type. Eligibility requires eight consecutive actual monthly changes ending at that month. This supplies six index levels for each of the three phases checked by the warning rule. Annual figures, the initial reconstructed year and interpolated gaps cannot by themselves qualify a signal.

The phase must be forming for exactly two months in that fit. Replay suppresses repeat warnings while consecutive publication-time signals remain in the same forming phase, even if revisions move its onset. It never imports older markers from a new fit. Surprise uses the existing scale computed inside that vintage alone, including the current observation and reconstructed history. It describes departure from the previous month's trend as estimated in that fit.

### How warnings are judged

Scoring is a separate pass over the revised path from all dated releases on file. Only outcome fields and scores can change when later publications arrive. The reference data can be revised again.

1. Let P be the **publication month**. Look for a same-kind turn in the same region and type at reference months P+1 through P+9 inclusive. A turn in April gets no credit for a warning published in April, even if it concerned March.
2. Use the model's revised index rounded to two decimals. A top is a maximum within four months either side, at least 1.01 times the subsequent four-month low. A bottom is a minimum with a subsequent four-month high at least 1.01 times that minimum.
3. Require monthly prints from P−3 through P+13 inclusive. This covers the full neighbourhood of every possible turn. Any gap or insufficient follow-up censors the whole window, even if an early turn looks promising. For an April 2025 publication, the last candidate is January 2026 and confirmation requires May 2026 data.
4. Process mature warnings in publication order. Match each to the earliest still-unmatched qualifying turn. Each region and turn month gets at most one hit. A mature warning without a match counts as a false alarm, including a separate warning for a turn already credited.

**Hit rate** divides hits by judged warnings (hits plus false alarms). **Lead** is the calendar-month difference from publication to the matched turn, summarised by median and counts for each observed lead. **Turn coverage** divides hits by unique region and turn months inside any mature eligible window, including windows with no warning. **Signal coverage** reports eligible rows against all region and publication-day pairs for the selected scope. Warm-up periods, unavailable types, backfills and gaps can reduce it. Rates in JSON are fractions. A zero denominator gives `null`, as does median lead with no hits.

This reconstructs what the current model could have shown from the archived files. It relies on accurate article dates and preserved first releases. A replaced PDF, a missing historic release, or a backdated correction can change reconstructed vintages. Summary results pool overlapping regions and windows, so observations are dependent. Small samples and synthetic demo rates provide no evidence of investment performance.
