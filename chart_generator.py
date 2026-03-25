"""
Chart generator — creates candlestick charts with indicators as PNG images.
Uses matplotlib + mplfinance for dark-themed trading terminal style charts.
"""

import os
import time
import logging
import tempfile
import matplotlib
matplotlib.use('Agg')  # Non-interactive backend
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import matplotlib.ticker as mticker
from datetime import datetime, timedelta

from config import CHART_STYLE, CHART_WIDTH, CHART_HEIGHT

logger = logging.getLogger("crypto.chart")

# Dark theme colors
DARK_BG = "#0d1117"
DARK_PANEL = "#161b22"
DARK_GRID = "#21262d"
GREEN = "#00d26a"
RED = "#ff4757"
BLUE = "#58a6ff"
ORANGE = "#f0883e"
YELLOW = "#e3b341"
WHITE = "#c9d1d9"
GRAY = "#8b949e"


class ChartGenerator:

    def __init__(self):
        self.output_dir = os.path.join(tempfile.gettempdir(), "crypto_charts")
        os.makedirs(self.output_dir, exist_ok=True)

    def _apply_dark_theme(self):
        """Apply dark trading terminal theme to matplotlib."""
        plt.rcParams.update({
            'figure.facecolor': DARK_BG,
            'axes.facecolor': DARK_PANEL,
            'axes.edgecolor': DARK_GRID,
            'axes.labelcolor': WHITE,
            'text.color': WHITE,
            'xtick.color': GRAY,
            'ytick.color': GRAY,
            'grid.color': DARK_GRID,
            'grid.alpha': 0.5,
            'font.size': 10,
            'font.family': 'monospace',
        })

    def generate_candlestick(self, ohlcv_data, symbol, coin_name="", days=7,
                              sma_periods=None, rsi_data=None):
        """
        Generate a candlestick chart with optional indicators.

        Args:
            ohlcv_data: list of (timestamp_ms, open, high, low, close, volume)
            symbol: coin symbol (e.g. "BTC")
            coin_name: full coin name
            days: timeframe label
            sma_periods: list of SMA periods to overlay, e.g. [20, 50]
            rsi_data: list of RSI values (same length as ohlcv_data) or None

        Returns:
            path to generated PNG file
        """
        if not ohlcv_data or len(ohlcv_data) < 5:
            return None

        self._apply_dark_theme()

        # Parse data
        dates = []
        opens = []
        highs = []
        lows = []
        closes = []
        volumes = []

        for entry in ohlcv_data:
            ts, o, h, l, c = entry[0], entry[1], entry[2], entry[3], entry[4]
            vol = entry[5] if len(entry) > 5 else 0
            dt = datetime.fromtimestamp(ts / 1000) if ts > 1e10 else datetime.fromtimestamp(ts)
            dates.append(dt)
            opens.append(o)
            highs.append(h)
            lows.append(l)
            closes.append(c)
            volumes.append(vol)

        # Determine subplot layout
        has_rsi = rsi_data is not None and len(rsi_data) > 0
        has_volume = any(v > 0 for v in volumes)

        n_subplots = 1 + (1 if has_volume else 0) + (1 if has_rsi else 0)
        height_ratios = [4]
        if has_volume:
            height_ratios.append(1)
        if has_rsi:
            height_ratios.append(1.5)

        fig, axes = plt.subplots(
            n_subplots, 1, figsize=(CHART_WIDTH, CHART_HEIGHT),
            gridspec_kw={'height_ratios': height_ratios},
            sharex=True
        )
        if n_subplots == 1:
            axes = [axes]

        ax_main = axes[0]
        ax_idx = 1

        # ── Candlestick chart ──
        candle_width = 0.6 * (dates[1] - dates[0]).total_seconds() / 86400 if len(dates) > 1 else 0.02
        for i in range(len(dates)):
            color = GREEN if closes[i] >= opens[i] else RED
            # Wick
            ax_main.plot([dates[i], dates[i]], [lows[i], highs[i]],
                         color=color, linewidth=0.8)
            # Body
            body_bottom = min(opens[i], closes[i])
            body_height = abs(closes[i] - opens[i])
            if body_height < (highs[i] - lows[i]) * 0.01:
                body_height = (highs[i] - lows[i]) * 0.01  # Minimum body height
            ax_main.bar(dates[i], body_height, bottom=body_bottom,
                        width=candle_width, color=color, alpha=0.9, edgecolor=color)

        # ── SMA overlays ──
        if sma_periods:
            sma_colors = [BLUE, ORANGE, YELLOW]
            for idx, period in enumerate(sma_periods):
                if len(closes) >= period:
                    sma = self._calculate_sma(closes, period)
                    color = sma_colors[idx % len(sma_colors)]
                    ax_main.plot(dates[period-1:], sma,
                                color=color, linewidth=1.5, alpha=0.8,
                                label=f"SMA {period}")

        # ── Support / Resistance lines ──
        recent_closes = closes[-min(20, len(closes)):]
        support = min(recent_closes)
        resistance = max(recent_closes)
        ax_main.axhline(support, color=GREEN, linestyle='--', alpha=0.4, linewidth=0.8)
        ax_main.axhline(resistance, color=RED, linestyle='--', alpha=0.4, linewidth=0.8)
        ax_main.text(dates[-1], support, f" S: ${support:,.2f}", color=GREEN,
                     fontsize=8, va='top', alpha=0.7)
        ax_main.text(dates[-1], resistance, f" R: ${resistance:,.2f}", color=RED,
                     fontsize=8, va='bottom', alpha=0.7)

        # Main chart formatting
        title = f"📊 {coin_name} ({symbol.upper()}) — {days}D Chart"
        ax_main.set_title(title, fontsize=14, fontweight='bold', pad=10)
        ax_main.grid(True, alpha=0.3)
        ax_main.yaxis.set_major_formatter(mticker.FormatStrFormatter('$%.2f'))
        if sma_periods:
            ax_main.legend(loc='upper left', fontsize=9, framealpha=0.3,
                           facecolor=DARK_PANEL, edgecolor=DARK_GRID)

        # ── Volume bars ──
        if has_volume:
            ax_vol = axes[ax_idx]
            ax_idx += 1
            vol_colors = [GREEN if closes[i] >= opens[i] else RED for i in range(len(volumes))]
            ax_vol.bar(dates, volumes, width=candle_width, color=vol_colors, alpha=0.6)
            ax_vol.set_ylabel("Volume", fontsize=9)
            ax_vol.grid(True, alpha=0.2)
            # Format volume axis
            ax_vol.yaxis.set_major_formatter(
                mticker.FuncFormatter(lambda x, p: f"${x/1e6:.0f}M" if x >= 1e6 else f"${x/1e3:.0f}K")
            )

        # ── RSI subplot ──
        if has_rsi:
            ax_rsi = axes[ax_idx]
            rsi_dates = dates[-len(rsi_data):]
            ax_rsi.plot(rsi_dates, rsi_data, color=BLUE, linewidth=1.5)
            ax_rsi.axhline(70, color=RED, linestyle='--', alpha=0.5, linewidth=0.8)
            ax_rsi.axhline(30, color=GREEN, linestyle='--', alpha=0.5, linewidth=0.8)
            ax_rsi.fill_between(rsi_dates, 30, 70, alpha=0.05, color=BLUE)
            ax_rsi.set_ylabel("RSI(14)", fontsize=9)
            ax_rsi.set_ylim(0, 100)
            ax_rsi.grid(True, alpha=0.2)

        # X-axis formatting
        axes[-1].xaxis.set_major_formatter(mdates.DateFormatter('%b %d'))
        axes[-1].tick_params(axis='x', rotation=30)

        plt.tight_layout()

        # Save
        filename = f"{symbol.lower()}_{days}d_{int(time.time())}.png"
        filepath = os.path.join(self.output_dir, filename)
        fig.savefig(filepath, dpi=150, bbox_inches='tight',
                    facecolor=DARK_BG, edgecolor='none')
        plt.close(fig)

        logger.info(f"Chart saved: {filepath}")
        return filepath

    def generate_simple_price_chart(self, prices, symbol, coin_name="", days=7):
        """
        Generate a simple line chart from a list of prices.

        Args:
            prices: list of (timestamp_ms, price) tuples, or list of prices
            symbol: coin symbol
            coin_name: full coin name
            days: timeframe label

        Returns:
            path to generated PNG file
        """
        if not prices or len(prices) < 3:
            return None

        self._apply_dark_theme()

        fig, ax = plt.subplots(figsize=(CHART_WIDTH, CHART_HEIGHT * 0.6))

        if isinstance(prices[0], (list, tuple)):
            dates = [datetime.fromtimestamp(p[0] / 1000 if p[0] > 1e10 else p[0]) for p in prices]
            values = [p[1] for p in prices]
        else:
            dates = [datetime.now() - timedelta(hours=len(prices) - i) for i in range(len(prices))]
            values = prices

        # Price line with gradient fill
        ax.plot(dates, values, color=BLUE, linewidth=2)
        ax.fill_between(dates, values, min(values), alpha=0.1, color=BLUE)

        # Current price annotation
        current = values[-1]
        ax.annotate(f"${current:,.4f}", xy=(dates[-1], current),
                    fontsize=11, fontweight='bold', color=WHITE,
                    bbox=dict(boxstyle='round,pad=0.3', facecolor=DARK_PANEL,
                              edgecolor=BLUE, alpha=0.8))

        ax.set_title(f"📈 {coin_name} ({symbol.upper()}) — {days}D Price",
                     fontsize=14, fontweight='bold', pad=10)
        ax.grid(True, alpha=0.3)
        ax.yaxis.set_major_formatter(mticker.FormatStrFormatter('$%.4f'))
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%b %d'))
        plt.xticks(rotation=30)
        plt.tight_layout()

        filename = f"{symbol.lower()}_line_{days}d_{int(time.time())}.png"
        filepath = os.path.join(self.output_dir, filename)
        fig.savefig(filepath, dpi=150, bbox_inches='tight',
                    facecolor=DARK_BG, edgecolor='none')
        plt.close(fig)

        logger.info(f"Simple chart saved: {filepath}")
        return filepath

    @staticmethod
    def _calculate_sma(prices, period):
        """Calculate Simple Moving Average."""
        sma = []
        for i in range(period - 1, len(prices)):
            avg = sum(prices[i - period + 1:i + 1]) / period
            sma.append(avg)
        return sma

    @staticmethod
    def calculate_rsi_series(prices, period=14):
        """Calculate RSI for every point (returns list of RSI values)."""
        if len(prices) < period + 1:
            return []

        rsi_values = []
        gains = []
        losses = []

        for i in range(1, len(prices)):
            change = prices[i] - prices[i - 1]
            gains.append(max(0, change))
            losses.append(max(0, -change))

        # Initial averages
        avg_gain = sum(gains[:period]) / period
        avg_loss = sum(losses[:period]) / period

        for i in range(period, len(gains)):
            avg_gain = (avg_gain * (period - 1) + gains[i]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i]) / period

            if avg_loss == 0:
                rsi_values.append(100.0)
            else:
                rs = avg_gain / avg_loss
                rsi_values.append(100.0 - (100.0 / (1.0 + rs)))

        return rsi_values

    def cleanup_old_charts(self, max_age_hours=2):
        """Remove chart images older than max_age_hours."""
        cutoff = time.time() - (max_age_hours * 3600)
        for f in os.listdir(self.output_dir):
            filepath = os.path.join(self.output_dir, f)
            if os.path.isfile(filepath) and os.path.getmtime(filepath) < cutoff:
                os.remove(filepath)
