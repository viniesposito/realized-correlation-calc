"""Download the raw data needed to compute COR3M-style realized correlation.

Fetches, and caches under data/:
  - daily adjusted closes for a candidate pool of large-cap SPX names + ^GSPC (yfinance)
  - the split ratios those closes were adjusted by
  - historical shares outstanding per ticker (yfinance get_shares_full)
  - Cboe's published COR3M implied correlation history (daily OHLC CSV)

The candidate pool is intentionally wider (~90 names) than the 50-stock basket:
membership in the top 50 by market cap is decided later, month by month, in
compute_realized_corr.py.
"""

import io
import time
import urllib.request
from pathlib import Path

import pandas as pd
import yfinance as yf

START = "2014-09-01"  # ~63 trading days of warmup before Jan 2015
DATA_DIR = Path(__file__).parent / "data"

# Large-cap SPX names that were plausibly in the top 50 by market cap at some
# point in 2015-2026. Extra names are harmless: the monthly top-50 selection
# happens downstream. GOOGL/GOOG are separate lines, as in Cboe's basket.
# CELG and AGN were acquired (2019, 2020) but were top-50 names before that;
# Yahoo may or may not still serve their history, so they are dropped with a
# warning rather than failing the download.
CANDIDATE_POOL = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "GOOG", "META", "TSLA", "BRK-B",
    "AVGO", "LLY", "JPM", "V", "MA", "UNH", "XOM", "JNJ", "WMT", "PG", "HD",
    "COST", "ORCL", "ABBV", "CVX", "MRK", "KO", "PEP", "BAC", "CRM", "NFLX",
    "AMD", "TMO", "ADBE", "WFC", "CSCO", "ACN", "QCOM", "MCD", "LIN", "GE",
    "IBM", "CAT", "TXN", "INTU", "DIS", "CMCSA", "VZ", "ABT", "PFE", "INTC",
    "NKE", "DHR", "NEE", "PM", "RTX", "HON", "UNP", "AMGN", "T", "LOW",
    "GS", "MS", "SPGI", "ISRG", "BLK", "UBER", "AXP", "BKNG", "PLTR", "NOW",
    "TJX", "ETN", "PGR", "SYK", "VRTX", "C", "SCHW", "BSX", "ANET", "MU",
    "GILD", "BMY", "TMUS", "COP", "UPS", "BA", "MDT", "SBUX", "PLD", "LMT",
    "DE", "CRWD",
    # 2015-2022 era top-50 candidates
    "MMM", "MO", "SLB", "USB", "CVS", "WBA", "KHC", "TGT", "FDX", "MDLZ",
    "AIG", "KMI", "BIIB", "PYPL", "MRNA", "CHTR", "AMAT",
    "CELG", "AGN",
]

COR3M_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/COR3M_History.csv"


CHUNK = 20  # tickers per request; larger batches get rate-limited


def _fetch(tickers: list[str]) -> pd.DataFrame:
    return yf.download(tickers, start=START, auto_adjust=True, actions=True,
                       progress=False, threads=False)


def _empty_cols(raw: pd.DataFrame, tickers: list[str]) -> list[str]:
    close = raw["Close"]
    return [t for t in tickers if t not in close.columns or close[t].dropna().empty]


def fetch_prices(tickers: list[str]) -> pd.DataFrame:
    """Fetch OHLC + corporate actions in small sequential batches.

    Yahoo rate-limits yfinance's default threaded fetch once the pool passes
    ~50 names: whole batches come back empty and are indistinguishable from
    delistings. Small batches with threads=False, plus a retry pass over
    whatever came back empty, leave genuine delistings as the only gaps.
    """
    frames = []
    for i in range(0, len(tickers), CHUNK):
        part = tickers[i:i + CHUNK]
        raw = _fetch(part)
        for attempt in range(3):
            gone = _empty_cols(raw, part)
            if not gone:
                break
            print(f"  retrying {len(gone)} empty: {gone}")
            time.sleep(5 * (attempt + 1))
            raw = _fetch(gone).combine_first(raw)
        frames.append(raw)
        print(f"  fetched {min(i + CHUNK, len(tickers))}/{len(tickers)} tickers")
    return pd.concat(frames, axis=1)


def download_prices() -> list[str]:
    tickers = CANDIDATE_POOL + ["^GSPC"]
    raw = fetch_prices(tickers)
    px = raw["Close"]
    missing = [t for t in tickers if t not in px.columns or px[t].dropna().empty]
    if "^GSPC" in missing:
        raise RuntimeError("no price data for ^GSPC")
    if missing:
        print(f"  WARNING: no price data for {missing}, dropping from pool")
    kept = [t for t in CANDIDATE_POOL if t not in missing]
    px = px[kept + ["^GSPC"]]
    # Yahoo occasionally drops a single day for a single ticker. Left as NaN it
    # would blank that name's 63-day rolling vol for a whole quarter afterwards.
    # Only interior gaps are filled: trailing NaNs mark a delisting (CELG, AGN)
    # and filling them would keep a dead name in the basket at a stale price.
    interior = px.bfill().notna()
    gaps = int((px.isna() & interior).sum().sum())
    px = px.ffill().where(interior)
    px.to_parquet(DATA_DIR / "prices.parquet")
    print(f"prices: {px.shape[0]} days x {px.shape[1]} tickers "
          f"({px.index[0].date()} .. {px.index[-1].date()}), {gaps} gaps filled")

    # Closes above are adjusted for splits; the share counts fetched below are
    # not, so compute_realized_corr.py needs the ratios to line the two up.
    # Yahoo encodes spinoff price adjustments as splits too, which is what we
    # want: it makes price x shares the cap the line actually traded at.
    splits = raw["Stock Splits"][kept].fillna(0.0)
    splits = splits.loc[(splits != 0).any(axis=1)]
    splits.to_parquet(DATA_DIR / "splits.parquet")
    print(f"splits: {int((splits != 0).sum().sum())} events across "
          f"{int((splits != 0).any().sum())} tickers")
    return kept


# Approximate constant share counts for names Yahoo serves prices but no
# shares data for (delisted before its shares history begins). Each carried
# ~1% basket weight, so a rough constant is enough.
FALLBACK_SHARES = {"CELG": 750e6, "AGN": 340e6}


def download_shares(pool: list[str]) -> None:
    """Historical shares outstanding, one column per ticker, forward-fillable."""
    frames = {}
    for t in pool:
        # an empty result is usually a rate limit rather than a name with no
        # share history, so retry that case too before falling back
        for attempt in range(3):
            try:
                s = yf.Ticker(t).get_shares_full(start=START)
            except Exception:
                s = None
            if s is not None and not s.empty:
                break
            time.sleep(2 * (attempt + 1))
        if s is None or s.empty:
            n = FALLBACK_SHARES.get(t)
            if n is None:
                try:
                    n = yf.Ticker(t).info.get("sharesOutstanding")
                except Exception:
                    n = None
            if n is None:
                print(f"  WARNING: no shares data at all for {t}, skipping")
                continue
            print(f"  WARNING: no shares history for {t}, using constant {n:.3g}")
            s = pd.Series([float(n)], index=pd.DatetimeIndex([START]))
        s.index = s.index.tz_localize(None).normalize()
        frames[t] = s[~s.index.duplicated(keep="last")]
    shares = pd.DataFrame(frames).sort_index()
    shares.to_parquet(DATA_DIR / "shares.parquet")
    print(f"shares: {shares.shape[0]} observation dates x {shares.shape[1]} tickers")


def download_cor3m() -> None:
    with urllib.request.urlopen(COR3M_URL) as r:
        raw = r.read().decode()
    cor = pd.read_csv(io.StringIO(raw), parse_dates=["DATE"], index_col="DATE")
    cor.to_csv(DATA_DIR / "cor3m_history.csv")
    print(f"COR3M: {cor.index[0].date()} .. {cor.index[-1].date()}, last close {cor['CLOSE'].iloc[-1]:.2f}")


if __name__ == "__main__":
    DATA_DIR.mkdir(exist_ok=True)
    kept = download_prices()
    download_shares(kept)
    download_cor3m()
