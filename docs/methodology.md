# Methodology

This page explains how `aht` turns monthly index releases into the numbers on screen. Everything here is in [`src/aht/model.py`](../src/aht/model.py).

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

A **two-month warning** is raised the first time a region spends a second month in a forming phase. Each past warning is marked as followed by a turn (a turning point of the same kind within nine months), not followed by one, or too recent to judge.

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
