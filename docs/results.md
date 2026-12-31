# Online Retail II research results

I used the public Online Retail II transaction archive to measure the value of a
forecast in two simulated operating policies. The UCI extract produced 504,844
daily SKU observations after aggregation and filtering. The replay covers 80
UK merchandise SKUs fixed from the first 26 complete weeks. The final 16 weeks
contain 293,875 recorded units for that assortment.

| Stage | Dates inclusive |
| --- | --- |
| Fit | 7 Dec 2009 – 27 Feb 2011 |
| Calibrate uncertainty | 28 Feb 2011 – 22 May 2011 |
| Select decision rules | 23 May 2011 – 14 Aug 2011 |
| Holdout replay | 15 Aug 2011 – 4 Dec 2011 |
| First next-plan issue | 5 Dec 2011 |

## What the decisions improved

| Decision | Model and policy | Simulated cost | Service | Short units |
| --- | --- | ---: | ---: | ---: |
| Inventory | Raw seasonal naive | £425,121.40 | 71.06% | 85,039 |
| Inventory | Tuned naive · q85 | £327,014.85 | 85.90% | 41,448 |
| Inventory | Tuned ML · q85 | £306,229.90 | 83.15% | 49,528 |
| Staffing | Raw seasonal naive | £363,914.25 | 78.54% | 63,073 |
| Staffing | Tuned naive · q65 | £356,019.75 | 85.90% | 41,431 |
| Staffing | Tuned ML · q50 | £354,786.00 | 78.07% | 64,456 |

Inventory service is the share of observed units covered by on-hand stock.
Staffing service is the share of observed workload covered by scheduled
regular capacity. Staffing short units incur modeled flex cost.

Calibrating the seasonal baseline reduced inventory cost by **£98,106.55
(23.08%)** and reduced simulated stockout units by **43,591**. Staffing saved
**£7,894.50 (2.17%)** while reducing flex workload by **21,642 units**. This
isolates the effect of changing the decision rule while keeping the same
point forecaster.

The ML policy would save an additional **£20,784.95 (6.36%)** on inventory
at the assumed prices, with a **2.75 percentage point** drop in fill.
The ML staffing policy would save **£1,233.75 (0.35%)** and lower regular
workload coverage by **7.83 points**. On validation, ML missed the service
guardrail for both decisions, so the tuned naive policy was selected for
both. The model choice was fixed before the holdout.

## Forecast accuracy and uncertainty

| Grain and model | WAPE | Signed bias | MAE in units | 80% band coverage |
| --- | ---: | ---: | ---: | ---: |
| SKU-week · naive | 71.70% | −2.07% | 164.62 | 79.45% |
| SKU-week · ML | 54.15% | −26.50% | 124.33 | 79.77% |
| Warehouse-day · naive | 43.50% | −2.07% | 1,141.38 | 81.25% |
| Warehouse-day · ML | 38.82% | −3.43% | 1,018.62 | 82.14% |

WAPE is total absolute error divided by total actual units. Bias is the signed
forecast-minus-actual total divided by the same units. For inventory, the
absolute-error model handled much of the variation but underforecast total
volume. The service results show the operational importance of that bias.

The paired four-week moving-block bootstrap gave a descriptive 95% range of
**+2.42% to +9.58%** for ML inventory savings and **−4.85% to +5.62%** for
staffing. These ranges resample realized weekly cost pairs conditional on the
replay. There are 16 weeks, one historical assortment and one price schedule,
so they describe limited within-window variation.

## Where the result changes

- At 1.5× the default inventory shortage price, ML saves about £4,625. At
  2×, the tuned baseline saves about £11,535. Staffing flips to the tuned
  baseline by 1.25×. Repricing holds the realized decisions fixed.
- Among the higher-volume half of the SKUs, ML fill fell 3.46 points versus
  the tuned baseline. The lower-volume half fell 0.97 points. The largest
  weekly inventory cost setback was 28 Nov 2011, about £3,991.
- In the staffing weekend slice, ML increased cost by £2,406 and reduced
  regular coverage by 6.18 points. Weekday cost fell by £3,639.75 while regular
  coverage fell by 7.98 points.

Recorded unit sales serve as the demand proxy. The extract has no measured
stockouts, supplier lead times, queue visibility or shift records. The selected
assortment represents a scope-limited study. Simulated inventory starts at
zero at the beginning of each evidence window. I would test a bias-corrected
inventory model under the same service constraint after obtaining stockout and
on-hand observations, and validate the staffing cost curve with measured
throughput before choosing a staffing candidate for a pilot.

Source: Daqing Chen, *Online Retail II* (2019), UCI Machine Learning Repository,
CC BY 4.0. Preparation selects UK positive merchandise sales, removes cancelled
invoices and returns, then aggregates by date and SKU. [Dataset and license](https://archive.ics.uci.edu/dataset/502/online+retail+ii)

[Machine-readable evidence](results.json) · [Research protocol](protocol.md)
