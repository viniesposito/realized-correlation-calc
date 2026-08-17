"""Compute COR3M-style 3-month (63 trading day) realized correlation.

Methodology, following the Cboe Implied Correlation white paper:
  - basket = top 50 SPX components by market cap, weights renormalized to 100%
    (Cboe reconstitutes daily; we re-pick membership monthly, but weights float
    daily with market caps within the month)
  - rho = (sigma_idx^2 - sum(w_i^2 s_i^2)) / ((sum(w_i s_i))^2 - sum(w_i^2 s_i^2))
    where the denominator equals 2 * sum_{i<j} w_i w_j s_i s_j
  - vols are 63-day rolling std of daily log returns (annualization cancels)

Two variants of the index vol in the numerator:
  - realized_corr:        actual SPX (^GSPC) vol -- comparable to COR3M/Citadel
  - realized_corr_basket: vol of the constructed 50-stock basket itself
"""

from pathlib import Path

import numpy as np
import pandas as pd

WINDOW = 63
N_BASKET = 50
OUTPUT_START = "2015-01-01"

ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data"
OUT_DIR = ROOT / "output"

# Yahoo reports Alphabet's *total* share count under both listings, so taking it
# at face value counts the company twice. Split it across the two listed classes
# (~49% Class A / ~44% Class C); the remaining ~7% is Class B, which is unlisted
# and carries no index weight.
SHARE_CLASS_FRACTIONS = {"GOOGL": 0.49, "GOOG": 0.44}

# Candidates whose market cap reached top-50 size before the stock joined the
# S&P 500 (TSLA spent half of 2020 as a would-be top-10 name). A stock carries
# index weight only from its inclusion date.
SPX_ENTRY_DATES = {
    "KHC": "2015-07-06", "PYPL": "2015-07-20", "CHTR": "2016-09-08",
    "ANET": "2018-08-28", "TMUS": "2019-07-15", "NOW": "2019-11-21",
    "TSLA": "2020-12-21", "MRNA": "2021-07-21", "UBER": "2023-12-18",
    "CRWD": "2024-06-24", "PLTR": "2024-09-23",
}


def drop_share_outliers(shares: pd.DataFrame) -> pd.DataFrame:
    """Blank isolated bad share counts.

    Yahoo prints the occasional one-off that is out by ~2x and reverts on the
    next observation (GOOGL, June 2023). Only single reverting points are
    dropped, so genuine step changes -- splits, buybacks -- survive.
    """
    out = shares.copy()
    for tkr in shares.columns:
        s = shares[tkr].dropna()
        prv, nxt = s.shift(1), s.shift(-1)
        bad = ((s / prv - 1).abs() > 0.2) & ((s / nxt - 1).abs() > 0.2) & ((nxt / prv - 1).abs() < 0.2)
        out.loc[s.index[bad.fillna(False)], tkr] = np.nan
    return out


def split_adjust(shares: pd.DataFrame, splits: pd.DataFrame) -> pd.DataFrame:
    """Restate share counts onto the same split-adjusted basis as the prices.

    Prices are split-adjusted but get_shares_full returns point-in-time actual
    counts, so price x shares understates every pre-split cap by the split
    factor -- NVDA would look like a $100bn company through 2023 and drop out of
    the basket entirely. Each historical count is therefore scaled by the
    product of the split ratios that come after it.

    Where that boundary sits depends on the kind of event:

    - A genuine split steps the share count itself, and Yahoo can print that
      step weeks either side of the official ex-date (AAPL's 4:1 shows up 52
      days late, ISRG's 3:1 39 days early). The step in the share series, not
      the ex-date, is the real boundary; using the ex-date leaves AAPL at a
      quarter of its cap for all of Sep-Oct 2020 and ISRG at triple its cap
      from Aug 2017 to Nov 2018.
    - Some series are already restated onto the post-split basis throughout and
      never step at all (NKE's 2:1). Scaling those would double count.
    - Spinoffs and large special dividends, which Yahoo also encodes as split
      ratios, adjust the price without changing the share count, so no step
      exists and every observation before the ex-date does need scaling.

    Ratios below 1.5 are always the third kind: real splits are 2:1 or wider.
    """
    out = shares.copy()
    for tkr in shares.columns:
        s = shares[tkr].dropna()
        jump = s / s.shift(1)
        for ex_date, ratio in splits[tkr][splits[tkr] != 0].items():
            boundary = ex_date
            if ratio >= 1.5 or ratio <= 1 / 1.5:
                near = jump.loc[ex_date - pd.Timedelta(days=365):ex_date + pd.Timedelta(days=365)]
                hit = near[(near / ratio - 1).abs() < 0.1]
                if len(hit):
                    boundary = min(hit.index, key=lambda d: abs(d - ex_date))
                elif spans_split_unchanged(s, ex_date):
                    continue  # already on the post-split basis
            out.loc[out.index < boundary, tkr] *= ratio
    return out


def spans_split_unchanged(s: pd.Series, ex_date: pd.Timestamp) -> bool:
    """True if s has observations either side of ex_date at the same level."""
    before, after = s.loc[:ex_date - pd.Timedelta(days=1)], s.loc[ex_date:]
    return bool(len(before)) and bool(len(after)) and abs(after.iloc[0] / before.iloc[-1] - 1) < 0.1


def load_market_caps(prices: pd.DataFrame) -> pd.DataFrame:
    shares = drop_share_outliers(pd.read_parquet(DATA_DIR / "shares.parquet"))
    shares = split_adjust(shares, pd.read_parquet(DATA_DIR / "splits.parquet"))
    for tkr, frac in SHARE_CLASS_FRACTIONS.items():
        shares[tkr] *= frac
    idx = shares.index.union(prices.index)
    shares = shares.reindex(idx).ffill().bfill().reindex(prices.index)
    caps = prices[shares.columns] * shares
    for tkr, entry in SPX_ENTRY_DATES.items():
        if tkr in caps.columns:
            caps.loc[caps.index < entry, tkr] = np.nan
    return caps


def monthly_top50(caps: pd.DataFrame) -> pd.Series:
    """Membership per month: top 50 by cap at the prior month-end.

    Returns a Series indexed by trading day whose values are frozen lists of
    tickers. The first month uses its own first trading day's caps.
    """
    month = caps.index.to_period("M")
    membership = {}
    prev_rank_day = caps.index[0]
    for m in month.unique():
        days = caps.index[month == m]
        ranked = caps.loc[prev_rank_day].dropna().sort_values(ascending=False)
        top = list(ranked.head(N_BASKET).index)
        for d in days:
            membership[d] = top
        prev_rank_day = days[-1]
    return pd.Series(membership)


def main() -> None:
    prices = pd.read_parquet(DATA_DIR / "prices.parquet")
    spx = prices.pop("^GSPC")
    caps = load_market_caps(prices)

    rets = np.log(prices / prices.shift(1))
    spx_ret = np.log(spx / spx.shift(1))

    vols = rets.rolling(WINDOW).std()
    spx_vol = spx_ret.rolling(WINDOW).std()

    membership = monthly_top50(caps)

    # membership turnover diagnostics
    prev, changes = None, []
    for m in caps.index.to_period("M").unique():
        first_day = caps.index[caps.index.to_period("M") == m][0]
        cur = set(membership[first_day])
        if prev is not None and cur != prev:
            changes.append((str(m), sorted(cur - prev), sorted(prev - cur)))
        prev = cur
    print(f"membership changes across {len(caps.index.to_period('M').unique())} months: {len(changes)}")
    for m, added, dropped in changes:
        print(f"  {m}: +{added} -{dropped}")

    rows = []
    clipped = 0
    for t in caps.index:
        if pd.isna(spx_vol.loc[t]):
            continue
        names = membership[t]
        w = caps.loc[t, names]
        s = vols.loc[t, names]
        # a mid-month delisting (acquisition closing) leaves NaNs until the
        # next monthly re-pick; carry on with the surviving names renormalized
        valid = w.notna() & s.notna()
        if valid.sum() < N_BASKET - 5:
            continue
        w, s = w[valid], s[valid]
        w = w / w.sum()
        sum_ws = (w * s).sum()
        sum_w2s2 = (w**2 * s**2).sum()
        den = sum_ws**2 - sum_w2s2

        # basket built from the same names/daily weights, for the variant
        rho_spx = (spx_vol.loc[t] ** 2 - sum_w2s2) / den
        rows.append((t, rho_spx, sum_ws, den, sum_w2s2))

    df = pd.DataFrame(rows, columns=["date", "realized_corr", "avg_vol", "den", "sum_w2s2"])
    df = df.set_index("date")

    # variant: vol of the constructed basket (needs the basket return series)
    w_daily = pd.DataFrame(0.0, index=caps.index, columns=caps.columns)
    for t in caps.index:
        names = membership[t]
        w = caps.loc[t, names]
        w_daily.loc[t, names] = (w / w.sum()).fillna(0.0)
    basket_ret = (w_daily.shift(1) * rets).sum(axis=1)  # yesterday's weights on today's returns
    basket_vol = basket_ret.rolling(WINDOW).std()
    df["realized_corr_basket"] = (basket_vol**2 - df["sum_w2s2"]) / df["den"]

    out_of_bounds = ((df["realized_corr"] < 0) | (df["realized_corr"] > 1)).sum()
    if out_of_bounds:
        print(f"WARNING: {out_of_bounds} days outside [0,1], clipping")
    df["realized_corr"] = df["realized_corr"].clip(0, 1)
    df["realized_corr_basket"] = df["realized_corr_basket"].clip(0, 1)

    out = df.loc[OUTPUT_START:, ["realized_corr", "realized_corr_basket"]].round(4)
    OUT_DIR.mkdir(exist_ok=True)
    out.to_csv(OUT_DIR / "realized_correlation.csv")
    print(f"\nwrote {len(out)} rows to output/realized_correlation.csv")

    print(f"\nlatest ({out.index[-1].date()}): "
          f"spx-based {out['realized_corr'].iloc[-1]:.3f} | "
          f"basket-based {out['realized_corr_basket'].iloc[-1]:.3f}")
    anchors = ["2015-09-30", "2016-02-11", "2016-12-30", "2017-12-29",
               "2018-03-29", "2018-12-31", "2020-04-30", "2020-12-31",
               "2021-06-30", "2022-06-30", "2022-12-30",
               "2023-03-31", "2023-06-30", "2023-12-29", "2024-06-28",
               "2024-09-13", "2024-12-31", "2025-04-30", "2025-06-30", "2025-12-31"]
    print("\nanchor dates (spx-based / basket-based):")
    for a in anchors:
        try:
            row = out.loc[:a].iloc[-1]
            print(f"  {a}: {row['realized_corr']:.3f} / {row['realized_corr_basket']:.3f}")
        except IndexError:
            pass

    last = caps.index[-1]
    w = caps.loc[last, membership[last]]
    w = (w / w.sum()).sort_values(ascending=False)
    print(f"\ntop 10 basket weights on {last.date()}:")
    for tkr, wt in w.head(10).items():
        print(f"  {tkr:6s} {wt:6.2%}")


if __name__ == "__main__":
    main()
