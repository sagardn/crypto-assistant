"""
Backtesting engine — test trading strategies against historical price data.
Strategies: RSI reversal, MA crossover, volume breakout.
Data: CoinGecko historical prices.
"""

import logging
import math
from config import BACKTEST_DEFAULT_DAYS, BACKTEST_MAX_DAYS

logger = logging.getLogger("crypto.backtest")


class Backtester:

    STRATEGIES = {
        "rsi": "RSI Reversal — Buy when RSI < oversold, sell when RSI > overbought",
        "ma": "MA Crossover — Buy when fast MA crosses above slow MA, sell on cross below",
        "volume": "Volume Breakout — Buy on volume spike + price rise, sell on trailing stop",
    }

    # ── RSI Strategy ──────────────────────────────────────────

    def run_rsi_strategy(self, prices, rsi_buy=30, rsi_sell=70, period=14):
        """
        RSI reversal strategy.
        Buy when RSI drops below rsi_buy, sell when RSI rises above rsi_sell.

        Args:
            prices: list of float prices (chronological)
            rsi_buy: RSI threshold to buy (default 30)
            rsi_sell: RSI threshold to sell (default 70)
            period: RSI period (default 14)

        Returns:
            dict with strategy results
        """
        if len(prices) < period + 5:
            return {"error": "Not enough data for RSI calculation"}

        # Calculate RSI series
        rsi_values = self._rsi_series(prices, period)
        trade_prices = prices[period + 1:]  # Aligned with RSI values

        trades = []
        position = None  # None=no position, dict=active trade

        for i, (rsi, price) in enumerate(zip(rsi_values, trade_prices)):
            if position is None and rsi < rsi_buy:
                # Buy signal
                position = {"entry_price": price, "entry_idx": i, "entry_rsi": rsi}
            elif position is not None and rsi > rsi_sell:
                # Sell signal
                pnl_pct = (price - position["entry_price"]) / position["entry_price"] * 100
                trades.append({
                    "entry": position["entry_price"],
                    "exit": price,
                    "pnl_pct": round(pnl_pct, 2),
                    "hold_bars": i - position["entry_idx"],
                })
                position = None

        # Close any open position at last price
        if position is not None:
            price = trade_prices[-1]
            pnl_pct = (price - position["entry_price"]) / position["entry_price"] * 100
            trades.append({
                "entry": position["entry_price"],
                "exit": price,
                "pnl_pct": round(pnl_pct, 2),
                "hold_bars": len(trade_prices) - 1 - position["entry_idx"],
                "open": True,
            })

        return self._compile_results(trades, prices, f"RSI({period}) Buy<{rsi_buy} Sell>{rsi_sell}")

    # ── MA Crossover Strategy ────────────────────────────────

    def run_ma_strategy(self, prices, fast_period=10, slow_period=50):
        """
        Moving Average crossover strategy.
        Buy when fast MA crosses above slow MA, sell when it crosses below.
        """
        if len(prices) < slow_period + 5:
            return {"error": "Not enough data for MA calculation"}

        fast_ma = self._sma(prices, fast_period)
        slow_ma = self._sma(prices, slow_period)

        # Align — both start at slow_period-1
        offset = slow_period - fast_period
        fast_aligned = fast_ma[offset:]
        slow_aligned = slow_ma
        trade_prices = prices[slow_period - 1:]

        min_len = min(len(fast_aligned), len(slow_aligned), len(trade_prices))
        fast_aligned = fast_aligned[:min_len]
        slow_aligned = slow_aligned[:min_len]
        trade_prices = trade_prices[:min_len]

        trades = []
        position = None

        for i in range(1, min_len):
            # Golden cross (fast crosses above slow)
            if position is None and fast_aligned[i] > slow_aligned[i] and fast_aligned[i-1] <= slow_aligned[i-1]:
                position = {"entry_price": trade_prices[i], "entry_idx": i}

            # Death cross (fast crosses below slow)
            elif position is not None and fast_aligned[i] < slow_aligned[i] and fast_aligned[i-1] >= slow_aligned[i-1]:
                pnl_pct = (trade_prices[i] - position["entry_price"]) / position["entry_price"] * 100
                trades.append({
                    "entry": position["entry_price"],
                    "exit": trade_prices[i],
                    "pnl_pct": round(pnl_pct, 2),
                    "hold_bars": i - position["entry_idx"],
                })
                position = None

        if position is not None:
            price = trade_prices[-1]
            pnl_pct = (price - position["entry_price"]) / position["entry_price"] * 100
            trades.append({
                "entry": position["entry_price"],
                "exit": price,
                "pnl_pct": round(pnl_pct, 2),
                "hold_bars": len(trade_prices) - 1 - position["entry_idx"],
                "open": True,
            })

        return self._compile_results(trades, prices, f"MA Cross ({fast_period}/{slow_period})")

    # ── Volume Breakout Strategy ─────────────────────────────

    def run_volume_strategy(self, prices, volumes, vol_multiplier=2.0, trail_pct=3.0):
        """
        Volume breakout strategy.
        Buy when volume > vol_multiplier * avg and price is rising.
        Sell on trailing stop of trail_pct%.
        """
        if len(prices) < 20 or len(volumes) < 20:
            return {"error": "Not enough data for volume strategy"}

        min_len = min(len(prices), len(volumes))
        prices = prices[:min_len]
        volumes = volumes[:min_len]

        trades = []
        position = None

        for i in range(20, min_len):
            avg_vol = sum(volumes[i-20:i]) / 20

            if position is None:
                # Buy: volume spike + price increase
                if volumes[i] > avg_vol * vol_multiplier and prices[i] > prices[i-1]:
                    position = {
                        "entry_price": prices[i],
                        "entry_idx": i,
                        "highest": prices[i],
                    }
            else:
                # Track highest price
                if prices[i] > position["highest"]:
                    position["highest"] = prices[i]

                # Trailing stop: sell if price drops trail_pct% from peak
                drop_pct = (position["highest"] - prices[i]) / position["highest"] * 100
                if drop_pct >= trail_pct:
                    pnl_pct = (prices[i] - position["entry_price"]) / position["entry_price"] * 100
                    trades.append({
                        "entry": position["entry_price"],
                        "exit": prices[i],
                        "pnl_pct": round(pnl_pct, 2),
                        "hold_bars": i - position["entry_idx"],
                    })
                    position = None

        if position is not None:
            price = prices[-1]
            pnl_pct = (price - position["entry_price"]) / position["entry_price"] * 100
            trades.append({
                "entry": position["entry_price"],
                "exit": price,
                "pnl_pct": round(pnl_pct, 2),
                "hold_bars": len(prices) - 1 - position["entry_idx"],
                "open": True,
            })

        return self._compile_results(trades, prices, f"Volume Breakout (>{vol_multiplier}x, trail={trail_pct}%)")

    # ── Result Compilation ───────────────────────────────────

    def _compile_results(self, trades, prices, strategy_name):
        """Compile trade list into a summary result dict."""
        if not trades:
            return {
                "strategy": strategy_name,
                "total_trades": 0,
                "total_return": 0,
                "win_rate": 0,
                "max_drawdown": 0,
                "sharpe_ratio": 0,
                "avg_trade_pnl": 0,
                "best_trade": 0,
                "worst_trade": 0,
                "buy_hold_return": 0,
                "trades": [],
                "verdict": "NO TRADES — conditions never met in this period",
            }

        wins = [t for t in trades if t["pnl_pct"] > 0]
        losses = [t for t in trades if t["pnl_pct"] <= 0]

        total_return = 1.0
        for t in trades:
            total_return *= (1 + t["pnl_pct"] / 100)
        total_return = (total_return - 1) * 100

        returns = [t["pnl_pct"] for t in trades]
        avg_return = sum(returns) / len(returns)
        std_return = math.sqrt(sum((r - avg_return) ** 2 for r in returns) / len(returns)) if len(returns) > 1 else 1
        sharpe = avg_return / std_return if std_return > 0 else 0

        # Max drawdown from equity curve
        equity = [1.0]
        for t in trades:
            equity.append(equity[-1] * (1 + t["pnl_pct"] / 100))
        peak = equity[0]
        max_dd = 0
        for e in equity:
            if e > peak:
                peak = e
            dd = (peak - e) / peak * 100
            if dd > max_dd:
                max_dd = dd

        buy_hold = (prices[-1] - prices[0]) / prices[0] * 100 if prices[0] else 0

        # Verdict
        if total_return > buy_hold and len(wins) > len(losses):
            verdict = "🟢 PROFITABLE — beats buy & hold"
        elif total_return > 0:
            verdict = "🟡 POSITIVE — but consider buy & hold"
        else:
            verdict = "🔴 UNPROFITABLE — strategy lost money in this period"

        return {
            "strategy": strategy_name,
            "total_trades": len(trades),
            "total_return": round(total_return, 2),
            "win_rate": round(len(wins) / len(trades) * 100, 1),
            "max_drawdown": round(max_dd, 2),
            "sharpe_ratio": round(sharpe, 2),
            "avg_trade_pnl": round(avg_return, 2),
            "best_trade": round(max(returns), 2),
            "worst_trade": round(min(returns), 2),
            "buy_hold_return": round(buy_hold, 2),
            "trades": trades[-10:],  # Last 10 trades for display
            "verdict": verdict,
        }

    # ── Helper: RSI series ───────────────────────────────────

    @staticmethod
    def _rsi_series(prices, period=14):
        """Calculate RSI for every point after initial period."""
        gains = []
        losses = []
        for i in range(1, len(prices)):
            change = prices[i] - prices[i - 1]
            gains.append(max(0, change))
            losses.append(max(0, -change))

        rsi_values = []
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

    # ── Helper: SMA ──────────────────────────────────────────

    @staticmethod
    def _sma(prices, period):
        """Calculate Simple Moving Average."""
        result = []
        for i in range(period - 1, len(prices)):
            avg = sum(prices[i - period + 1:i + 1]) / period
            result.append(avg)
        return result

    # ── Format Results for Telegram ──────────────────────────

    @staticmethod
    def format_result(result, coin_name="", symbol="", days=0):
        """Format backtest results for Telegram HTML message."""
        if "error" in result:
            return f"❌ Backtest error: {result['error']}"

        s = result
        msg = (
            f"📊 <b>Backtest Results</b>\n"
            f"🪙 {coin_name} ({symbol.upper()}) — {days} days\n"
            f"📋 Strategy: <b>{s['strategy']}</b>\n\n"
            f"📈 <b>Performance:</b>\n"
            f"  💰 Total Return: <b>{s['total_return']:+.2f}%</b>\n"
            f"  🏠 Buy & Hold: {s['buy_hold_return']:+.2f}%\n"
            f"  📊 Win Rate: <b>{s['win_rate']:.0f}%</b> ({s['total_trades']} trades)\n"
            f"  📉 Max Drawdown: {s['max_drawdown']:.1f}%\n"
            f"  📐 Sharpe Ratio: {s['sharpe_ratio']:.2f}\n\n"
            f"  🟢 Best Trade: {s['best_trade']:+.2f}%\n"
            f"  🔴 Worst Trade: {s['worst_trade']:+.2f}%\n"
            f"  📊 Avg Trade: {s['avg_trade_pnl']:+.2f}%\n\n"
            f"🎯 <b>Verdict:</b> {s['verdict']}\n\n"
            f"⚠️ <i>Past performance ≠ future results. DYOR.</i>"
        )
        return msg
