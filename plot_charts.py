"""Render the two blog charts from the computed series.

  1. output/realized_correlation.png  -- Citadel-style filled area chart of the
     63-day realized correlation since Jan 2023, latest value annotated
  2. output/implied_vs_realized.png   -- COR3M implied vs realized overlay
"""

from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).parent
OUT_DIR = ROOT / "output"

# chart chrome (light mode)
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
BASELINE = "#c3c2b7"
BLUE = "#2a78d6"       # categorical slot 1
ORANGE = "#eb6834"     # categorical slot 2
BLUE_DARK = "#1c5cab"  # sequential blue 550
BLUE_FILL = "#cde2fb"  # sequential blue 100


def base_axes(title: str, subtitle: str):
    fig, ax = plt.subplots(figsize=(10.8, 5.2), dpi=150)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(BASELINE)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors=MUTED, labelsize=10, length=0)
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.xaxis.set_minor_locator(mdates.MonthLocator((4, 7, 10)))
    fig.text(0.07, 0.955, title, fontsize=15, fontweight="bold", color=INK)
    fig.text(0.07, 0.905, subtitle, fontsize=10.5, color=INK_SECONDARY)
    return fig, ax


def finish(fig, ax, path: Path, source: str):
    ax.margins(x=0.01)
    fig.text(0.07, 0.02, source, fontsize=8.5, color=MUTED)
    fig.subplots_adjust(left=0.07, right=0.93, top=0.84, bottom=0.13)
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    print(f"wrote {path.relative_to(ROOT)}")


def chart_realized(realized: pd.Series):
    fig, ax = base_axes(
        "SPX 3-Month Realized Correlation",
        "Top-50 S&P 500 basket (COR3M constituents), 63-day rolling window, daily",
    )
    ax.fill_between(realized.index, realized.values, color=BLUE_FILL, alpha=0.75)
    ax.plot(realized.index, realized.values, color=BLUE_DARK, linewidth=1.8)

    last_date, last_val = realized.index[-1], realized.iloc[-1]
    ax.axhline(last_val, color=MUTED, linewidth=0.9, linestyle=(0, (5, 4)))
    ax.plot([last_date], [last_val], "o", color=INK, markersize=5, zorder=5)
    ax.annotate(f"{last_val:.3f}", (last_date, last_val), xytext=(10, -4),
                textcoords="offset points", fontsize=11, fontweight="bold",
                color=INK, annotation_clip=False)

    ax.set_ylim(0, max(0.6, realized.max() * 1.12))
    finish(fig, ax, OUT_DIR / "realized_correlation.png",
           "Realized correlation computed from daily returns and market-cap weights "
           "(Yahoo Finance data), Cboe COR3M basket methodology.")


def chart_overlay(realized: pd.Series, implied: pd.Series):
    fig, ax = base_axes(
        "Implied vs Realized Correlation",
        "Cboe COR3M implied correlation vs 63-day realized, top-50 S&P 500 basket, daily",
    )
    ax.plot(implied.index, implied.values, color=BLUE, linewidth=1.8, label="Implied (COR3M)")
    ax.plot(realized.index, realized.values, color=ORANGE, linewidth=1.8, label="Realized (63d)")

    for series, color, label in ((implied, BLUE, "Implied"),
                                 (realized, ORANGE, "Realized")):
        ax.annotate(label, (series.index[-1], series.iloc[-1]), xytext=(8, -3),
                    textcoords="offset points", fontsize=10, color=color,
                    fontweight="bold", annotation_clip=False)

    ax.legend(loc="upper right", frameon=False, fontsize=10, labelcolor=INK_SECONDARY)
    ax.set_ylim(0, max(0.6, implied.max() * 1.12, realized.max() * 1.12))
    finish(fig, ax, OUT_DIR / "implied_vs_realized.png",
           "Implied: Cboe COR3M index. Realized: computed from daily returns and "
           "market-cap weights (Yahoo Finance data), Cboe COR3M basket methodology.")


if __name__ == "__main__":
    realized = pd.read_csv(OUT_DIR / "realized_correlation.csv",
                           parse_dates=["date"], index_col="date")["realized_corr"]
    cor3m = pd.read_csv(ROOT / "data" / "cor3m_history.csv",
                        parse_dates=["DATE"], index_col="DATE")["CLOSE"] / 100.0
    implied = cor3m.loc[realized.index[0]:]
    chart_realized(realized)
    chart_overlay(realized, implied)
