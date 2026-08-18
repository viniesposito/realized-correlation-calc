# realized-correlation-calc

Compute the **realized** counterpart of the Cboe S&P 500 Implied Correlation
Index (COR3M) from free data — daily, from 2015 to today.

Implied correlation indices are readily available (Cboe publishes COR3M
history), but there is surprisingly little public material on computing the
realized correlation it should be compared against. This repo does exactly
that, following the basket construction and formula from the
[Cboe Implied Correlation white paper](https://cdn.cboe.com/resources/indices/documents/Implied_Correlation-WhitePaper-v1.0.5.pdf),
with realized volatilities in place of implied ones.

![SPX 3-month realized correlation](output/realized_correlation.png)

![Implied vs realized correlation](output/implied_vs_realized.png)

![Correlation risk premium](output/correlation_premium.png)

## Time direction: regime view vs premium view

The two implied-vs-realized charts answer different questions, and the
distinction is easy to blur:

- **Regime view** (second chart): both series plotted as of date *t*. COR3M
  looks *forward* three months; the realized series looks *back* 63 trading
  days. Useful for reading the correlation regime, but it compares two
  different time windows, so it cannot show what selling implied correlation
  actually earned.
- **Premium view** (third chart): implied at *t* against realized over the
  *following* 63 trading days — matched horizons, the comparison a seller of
  implied correlation actually faces. The shaded gap is the gross carry: mint
  when the premium was earned, aqua when subsequently-realized correlation
  overshot what was implied (Volmageddon, COVID, the 2025 tariff shock). The
  premium series necessarily stops 63 trading days before the present.

## Methodology

For a portfolio with weights $w_i$, index variance decomposes as

$$\sigma_{idx}^2 = \sum_i w_i^2\sigma_i^2 + \sum_{i \neq j} w_i w_j \sigma_i \sigma_j \rho_{ij}$$

Replacing every pairwise $\rho_{ij}$ with one average $\rho$ and solving:

$$\rho = \frac{\sigma_{idx}^2 - \sum_i w_i^2\sigma_i^2}{\left(\sum_i w_i\sigma_i\right)^2 - \sum_i w_i^2\sigma_i^2}$$

The denominator equals $2\sum_{i<j} w_i w_j \sigma_i \sigma_j$ (the sum of
pairwise vol products), so the whole thing is three weighted sums per day — no
pairwise correlation matrix needed. This $\rho$ is the vol- and weight-weighted
average pairwise correlation, which is what COR3M quotes in implied space.

Construction details, matching Cboe:

- **Basket**: top 50 S&P 500 components by market cap, weights renormalized to
  100% across the 50. Cboe reconstitutes daily; this repo re-picks membership
  at each month-end from a ~110-name candidate pool (weights still float daily
  with market caps). Stocks carry weight only after their actual S&P 500
  inclusion date (TSLA had a top-10-sized cap for half of 2020 before joining).
- **Volatilities**: rolling 63-trading-day standard deviation of daily log
  returns ("3-month"). Annualization cancels in the ratio.
- **Index vol**: two variants are computed. The headline `realized_corr` uses
  actual SPX (^GSPC) vol, which is what Cboe's and practitioner charts
  reference; `realized_corr_basket` uses the constructed 50-stock basket's own
  vol, which makes the formula internally exact. The SPX-based series runs
  lower because the full 500-name index diversifies more than its top-heavy
  top-50 subset.

## Usage

```bash
pip install -r requirements.txt
python download_data.py          # prices, share counts, splits, Cboe COR3M history
python compute_realized_corr.py  # writes output/realized_correlation.csv
python plot_charts.py            # writes the two PNGs
```

`download_data.py` caches everything under `data/`, so the compute and plot
steps re-run offline.

## Data quality

Free data makes this a careful-approximation exercise. The non-obvious issues
this repo handles:

- **Split basis mismatch**: Yahoo prices are split-adjusted but its share
  counts are point-in-time. Without restating share counts onto the adjusted
  basis, NVDA's pre-2024 market cap is understated 10x and it drops out of the
  2023 basket entirely. The restatement boundary is taken from the step in the
  share series itself, not the official ex-date — Yahoo prints that step
  anywhere from weeks early (ISRG) to weeks late (AAPL's 2020 4:1), and some
  series are already restated and must not be scaled at all (NKE).
- **Alphabet dual-class double count**: Yahoo reports the company's *total*
  share count under both GOOGL and GOOG, which would give Alphabet twice its
  weight. Shares are split ~49%/44% across the two listed classes.
- **Delistings**: a name whose price history ends (an acquisition closing)
  exits the basket at its last trade rather than being forward-filled at stale
  prices forever.
- **One-off bad prints**: isolated share-count observations that revert on the
  next print are dropped; genuine step changes (buybacks, splits) survive.
- **Rate limits**: Yahoo throttles yfinance's threaded bulk download past ~50
  tickers, returning empty frames that look like delistings. Prices are
  fetched in small sequential batches with a retry pass.

Known approximations, accepted and worth stating alongside any published
numbers:

- Share counts are total rather than S&P's float-adjusted counts, and
  membership is re-picked monthly rather than daily.
- Market caps are built from dividend-and-split-adjusted closes, which
  understates cap *levels* increasingly with lookback (~35% for a 4%-yielder
  by 2015) and tilts early-era relative weights toward non-dividend payers.
  Basket membership is unaffected — the bias only reshuffles weights among
  names that are deep inside the top 50 either way.
- Yahoo no longer serves data for a few acquired 2015–2019 top-50 names at
  all (Celgene, Allergan, Walgreens Boots), so the next-ranked candidates
  fill those slots in the early baskets.

All of these perturb *weights*, and the correlation estimate — a weighted
average across 50 names — is second-order in weight noise; the validation
below is the evidence that none of it distorts the result materially.

## Validation

The series was checked against practitioner references: it matches a Citadel
Securities chart of SPX 3-month realized correlation to within ~0.005 at the
overlapping spot values (e.g. 0.058 vs their 0.059 in August 2026, ~0.45 at
the April 2025 tariff shock), and is consistent with S&P DJI's published
monthly realized dispersion/correlation dashboard readings after accounting
for definitional differences (tenor, all-500 vs top-50 basket, variance-ratio
vs pairwise construction).

Every major correlation episode of the past decade lands where the record
says it should: the Aug 2015 China-devaluation spike (~0.54), the late-2017
vol drought (0.04–0.14), Volmageddon's aftermath (~0.46), Dec 2018 (~0.45),
the COVID peak (0.87 in April 2020), the sustained ~0.4–0.55 regime of 2022,
and the record-low ~0.06 prints of mid-2026.

## Output

`output/realized_correlation.csv` — daily since 2015-01-01:

| column | description |
|---|---|
| `realized_corr` | headline series, SPX index vol in the numerator |
| `realized_corr_basket` | variant using the constructed basket's own vol |

## License

MIT
