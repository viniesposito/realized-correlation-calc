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

plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["font.sans-serif"] = ["Helvetica Neue", "Arial", "DejaVu Sans"]

# brand palette: dark teal carries ink and the headline series, rosy taupe is
# the contrast series, aqua/mint stay as accents, light cyan tints the chrome
INK = "#023c40"           # Dark Teal
TAUPE = "#c3979f"         # Rosy Taupe
AQUA = "#0ad3ff"          # Sky Aqua
MINT = "#78ffd6"          # Aquamarine
SURFACE = "#f7fdfc"       # Light Cyan, diluted toward white
INK_SECONDARY = "#3d6266"
MUTED = "#6b8a8b"
GRID = "#d7edea"
BASELINE = "#a8c6c4"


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
    # blog variant: 2x resolution, transparent background (assumes a light page)
    hires = path.with_name(path.stem + "_transparent.png")
    fig.savefig(hires, dpi=300, transparent=True)
    plt.close(fig)
    print(f"wrote {path.relative_to(ROOT)} + {hires.name}")


def chart_realized(realized: pd.Series):
    fig, ax = base_axes(
        "SPX 3-Month Realized Correlation",
        "Top-50 S&P 500 basket (COR3M constituents), 63-day rolling window, daily",
    )
    ax.fill_between(realized.index, realized.values, color=MINT, alpha=0.30)
    ax.plot(realized.index, realized.values, color=INK, linewidth=1.9)

    last_date, last_val = realized.index[-1], realized.iloc[-1]
    ax.axhline(last_val, color=MUTED, linewidth=0.9, linestyle=(0, (5, 4)))
    ax.plot([last_date], [last_val], "o", markerfacecolor=AQUA, markeredgecolor=INK,
            markeredgewidth=1.2, markersize=6.5, zorder=5)
    ax.annotate(f"{last_val:.3f}", (last_date, last_val), xytext=(10, -4),
                textcoords="offset points", fontsize=11, fontweight="bold",
                color=INK, annotation_clip=False)

    ax.set_ylim(0, max(0.6, realized.max() * 1.12))
    finish(fig, ax, OUT_DIR / "realized_correlation.png",
           "Realized correlation computed from daily returns and market-cap weights "
           "(Yahoo Finance data), Cboe COR3M basket methodology.")


def chart_overlay(realized: pd.Series, implied: pd.Series):
    fig, ax = base_axes(
        "Implied vs Realized Correlation: Regime View",
        "Both series as of date t: COR3M looks forward 3 months, realized looks back "
        "63 trading days — a coincident regime picture, not a premium measure",
    )
    ax.plot(implied.index, implied.values, color=TAUPE, linewidth=1.8,
            label="Implied (COR3M, forward 3M)")
    ax.plot(realized.index, realized.values, color=INK, linewidth=2.0,
            label="Realized (trailing 63d)")

    # identity comes from the adjacent line end; label text stays in ink so the
    # low-contrast taupe series still reads (relief rule)
    for series, label in ((implied, "Implied"), (realized, "Realized")):
        ax.annotate(label, (series.index[-1], series.iloc[-1]), xytext=(8, -3),
                    textcoords="offset points", fontsize=10, color=INK,
                    fontweight="bold", annotation_clip=False)

    ax.legend(loc="upper right", frameon=False, fontsize=10, labelcolor=INK_SECONDARY)
    ax.set_ylim(0, max(0.6, implied.max() * 1.12, realized.max() * 1.12))
    finish(fig, ax, OUT_DIR / "implied_vs_realized.png",
           "Implied: Cboe COR3M index; realized: from daily returns and market-cap "
           "weights (Yahoo Finance), COR3M basket methodology.")


def chart_premium(realized: pd.Series, implied: pd.Series):
    """Implied at t vs realized over the FOLLOWING 63 trading days.

    realized is indexed by window end, so shift(-63) puts the window covering
    (t, t+63] at date t -- the correlation a seller of implied at t went on to
    experience. The series necessarily stops 63 trading days before today.
    """
    fwd = realized.shift(-63)
    df = pd.DataFrame({"implied": implied, "fwd": fwd}).dropna()
    gap = df["implied"] - df["fwd"]

    fig, ax = base_axes(
        "Correlation Risk Premium",
        "COR3M implied at t vs realized over the following 63 trading days "
        f"(matched horizons) · mean gap {gap.mean():+.3f}",
    )
    ax.fill_between(df.index, df["implied"], df["fwd"], where=df["implied"] >= df["fwd"],
                    color=MINT, alpha=0.45, interpolate=True, linewidth=0)
    ax.fill_between(df.index, df["implied"], df["fwd"], where=df["implied"] < df["fwd"],
                    color=AQUA, alpha=0.40, interpolate=True, linewidth=0)
    ax.plot(df.index, df["implied"], color=TAUPE, linewidth=1.8,
            label="Implied (COR3M at t)")
    ax.plot(df.index, df["fwd"], color=INK, linewidth=2.0,
            label="Subsequent realized (next 63d)")

    for col, label in (("implied", "Implied"), ("fwd", "Realized")):
        ax.annotate(label, (df.index[-1], df[col].iloc[-1]), xytext=(8, -3),
                    textcoords="offset points", fontsize=10, color=INK,
                    fontweight="bold", annotation_clip=False)

    ax.legend(loc="upper right", frameon=False, fontsize=10, labelcolor=INK_SECONDARY)
    ax.set_ylim(0, max(0.6, df.max().max() * 1.12))
    finish(fig, ax, OUT_DIR / "correlation_premium.png",
           "Shaded: implied minus subsequently realized — gross carry of selling "
           "correlation at t (mint: premium earned; aqua: realized overshot).")


if __name__ == "__main__":
    realized = pd.read_csv(OUT_DIR / "realized_correlation.csv",
                           parse_dates=["date"], index_col="date")["realized_corr"]
    cor3m = pd.read_csv(ROOT / "data" / "cor3m_history.csv",
                        parse_dates=["DATE"], index_col="DATE")["CLOSE"] / 100.0
    implied = cor3m.loc[realized.index[0]:]
    chart_realized(realized)
    chart_overlay(realized, implied)
    chart_premium(realized, implied)
