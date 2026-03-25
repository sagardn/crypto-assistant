"""
Risk management module — position sizing, stop-loss/take-profit,
max trade guards, and drawdown alerts.
"""

import logging
from config import (
    MAX_RISK_PER_TRADE, DEFAULT_STOP_LOSS_PCT, DEFAULT_TAKE_PROFIT_PCT,
    MAX_CONCURRENT_TRADES, MAX_DRAWDOWN_ALERT_PCT
)

logger = logging.getLogger("crypto.risk")


class RiskManager:

    def __init__(self, db):
        self.db = db

    # ── Position Sizing (Fixed Fractional) ───────────────────

    @staticmethod
    def calculate_position_size(portfolio_value, entry_price, stop_loss_price,
                                 risk_pct=None):
        """
        Calculate position size based on risk percentage.
        Uses Fixed Fractional method: risk_amount = portfolio * risk_pct
        Position = risk_amount / (entry - stop_loss)

        Args:
            portfolio_value: total portfolio value in USD
            entry_price: planned entry price
            stop_loss_price: planned stop-loss price
            risk_pct: fraction of portfolio to risk (default from config)

        Returns:
            dict with position details
        """
        if risk_pct is None:
            risk_pct = MAX_RISK_PER_TRADE

        if entry_price <= 0 or stop_loss_price <= 0:
            return {"error": "Invalid prices"}

        risk_amount = portfolio_value * risk_pct
        price_risk = abs(entry_price - stop_loss_price)

        if price_risk == 0:
            return {"error": "Entry and stop-loss are the same"}

        position_size_usd = risk_amount / price_risk * entry_price
        quantity = position_size_usd / entry_price

        return {
            "portfolio_value": portfolio_value,
            "risk_pct": risk_pct * 100,
            "risk_amount": round(risk_amount, 2),
            "entry_price": entry_price,
            "stop_loss": stop_loss_price,
            "position_size_usd": round(position_size_usd, 2),
            "quantity": round(quantity, 6),
            "max_loss": round(risk_amount, 2),
        }

    # ── Auto Stop-Loss / Take-Profit ─────────────────────────

    @staticmethod
    def calculate_sl_tp(entry_price, sl_pct=None, tp_pct=None):
        """
        Calculate stop-loss and take-profit prices from entry.

        Returns:
            (stop_loss_price, take_profit_price)
        """
        if sl_pct is None:
            sl_pct = DEFAULT_STOP_LOSS_PCT
        if tp_pct is None:
            tp_pct = DEFAULT_TAKE_PROFIT_PCT

        stop_loss = entry_price * (1 - sl_pct / 100)
        take_profit = entry_price * (1 + tp_pct / 100)

        return round(stop_loss, 6), round(take_profit, 6)

    # ── Trade Guard: Max Concurrent Trades ───────────────────

    async def can_open_trade(self):
        """Check if user can open a new trade (max limit)."""
        count = await self.db.count_active_trades()
        if count >= MAX_CONCURRENT_TRADES:
            return False, f"❌ Max {MAX_CONCURRENT_TRADES} concurrent trades. Close one first."
        return True, ""

    # ── Risk Score ───────────────────────────────────────────

    @staticmethod
    def calculate_risk_score(coin_data, rsi=None):
        """
        Calculate risk score (1-10, higher = riskier) for a coin.

        Factors:
        - Market cap (smaller = riskier)
        - 24h volatility
        - Volume/MCap ratio
        - RSI extremes (overbought = risky to buy)
        - ATH distance
        """
        score = 5  # Start at medium risk
        reasons = []

        mcap = coin_data.get("market_cap", 0)
        change_24h = abs(coin_data.get("price_change_percentage_24h_in_currency", 0) or 0)
        change_7d = abs(coin_data.get("price_change_percentage_7d_in_currency", 0) or 0)
        volume = coin_data.get("total_volume", 0)
        ath_change = abs(coin_data.get("ath_change_percentage", 0) or 0)

        # Market cap risk
        if mcap and mcap < 500_000_000:
            score += 2
            reasons.append("⚠️ Small cap (< $500M) — higher volatility")
        elif mcap and mcap < 2_000_000_000:
            score += 1
            reasons.append("⚠️ Mid cap (< $2B)")
        elif mcap and mcap > 50_000_000_000:
            score -= 1
            reasons.append("✅ Large cap (> $50B) — more stable")

        # Volatility
        if change_24h > 10:
            score += 2
            reasons.append(f"⚠️ High 24h volatility: ±{change_24h:.1f}%")
        elif change_24h > 5:
            score += 1
            reasons.append(f"⚠️ Moderate volatility: ±{change_24h:.1f}%")

        if change_7d > 20:
            score += 1
            reasons.append(f"⚠️ 7d swing: ±{change_7d:.1f}%")

        # Volume health
        if mcap and volume:
            vol_ratio = volume / mcap
            if vol_ratio < 0.01:
                score += 1
                reasons.append("⚠️ Low liquidity (vol/mcap < 1%)")

        # RSI
        if rsi:
            if rsi > 80:
                score += 2
                reasons.append(f"🔥 RSI {rsi} — extremely overbought")
            elif rsi > 70:
                score += 1
                reasons.append(f"🔥 RSI {rsi} — overbought")
            elif rsi < 20:
                score += 1
                reasons.append(f"⚡ RSI {rsi} — extremely oversold (risky catch)")

        # ATH distance
        if ath_change > 80:
            score += 1
            reasons.append(f"📉 {ath_change:.0f}% below ATH — deep decline")

        # Clamp to 1-10
        score = max(1, min(10, score))

        # Risk level label
        if score <= 3:
            level = "🟢 LOW RISK"
        elif score <= 5:
            level = "🟡 MODERATE RISK"
        elif score <= 7:
            level = "🟠 HIGH RISK"
        else:
            level = "🔴 VERY HIGH RISK"

        return {
            "score": score,
            "level": level,
            "reasons": reasons,
        }

    # ── Check SL/TP Hits on Active Trades ────────────────────

    async def check_sl_tp(self, market_data):
        """
        Check active trades for stop-loss and take-profit hits.
        Returns list of triggered trades.
        """
        trades = await self.db.get_active_trades()
        if not trades:
            return []

        price_map = {c.get("id", c.get("symbol", "")): c.get("current_price", 0) for c in market_data if c.get("current_price")}
        triggered = []

        for trade in trades:
            coin_id = trade["coin_id"]
            current = price_map.get(coin_id, 0)
            if not current:
                continue

            sl = trade.get("stop_loss", 0)
            tp = trade.get("take_profit", 0)
            symbol = trade["symbol"].upper()
            entry = trade["entry_price"]
            direction = trade.get("direction", "long")
            
            # SL condition: for long, price drops below SL. For short, price rises above SL.
            sl_hit = (direction == "long" and sl > 0 and current <= sl) or \
                     (direction == "short" and sl > 0 and current >= sl)
                     
            if sl_hit:
                pnl_dollars = (entry - current) if direction == "short" else (current - entry)
                pnl_pct = (pnl_dollars / entry * 100)
                if trade.get("trade_type", "spot") == "futures":
                    pnl_pct *= trade.get("leverage", 1)

                invest_amt = trade.get("amount_invested")
                if invest_amt:
                    pnl_str = f"${invest_amt * (pnl_pct / 100):+,.2f}"
                else:
                    pnl_str = f"${current - entry:+.4f}/c"

                triggered.append({
                    "type": "STOP_LOSS",
                    "trade": trade,
                    "current_price": current,
                    "pnl_pct": pnl_pct,
                    "msg": (
                        f"🛑 <b>STOP-LOSS HIT — {symbol}</b>\n\n"
                        f"💰 Entry: ${entry:,.4f}\n"
                        f"🛑 SL: ${sl:,.4f}\n"
                        f"📉 Current: ${current:,.4f}\n"
                        f"❌ Loss: <b>{pnl_pct:+.1f}% ({pnl_str})</b>\n\n"
                        f"Trade auto-closed. Use /trades to review."
                    ),
                })
                await self.db.close_trade(coin_id, exit_price=current)

            # TP condition: for long, price rises above TP. For short, price drops below TP.
            elif (direction == "long" and tp > 0 and current >= tp) or \
                 (direction == "short" and tp > 0 and current <= tp):
                pnl_dollars = (entry - current) if direction == "short" else (current - entry)
                pnl_pct = (pnl_dollars / entry * 100)
                if trade.get("trade_type", "spot") == "futures":
                    pnl_pct *= trade.get("leverage", 1)

                invest_amt = trade.get("amount_invested")
                if invest_amt:
                    pnl_str = f"${invest_amt * (pnl_pct / 100):+,.2f}"
                else:
                    pnl_str = f"${current - entry:+.4f}/c"

                triggered.append({
                    "type": "TAKE_PROFIT",
                    "trade": trade,
                    "current_price": current,
                    "pnl_pct": pnl_pct,
                    "msg": (
                        f"🎯 <b>TAKE-PROFIT HIT — {symbol}</b> 🎉\n\n"
                        f"💰 Entry: ${entry:,.4f}\n"
                        f"🎯 TP: ${tp:,.4f}\n"
                        f"📈 Current: ${current:,.4f}\n"
                        f"✅ Profit: <b>{pnl_pct:+.1f}% ({pnl_str})</b>\n\n"
                        f"Trade auto-closed. Profits secured! 💰"
                    ),
                })
                await self.db.close_trade(coin_id, exit_price=current)

        return triggered

    # ── Format Risk Analysis for Telegram ────────────────────

    @staticmethod
    def format_risk_analysis(coin_data, risk_result, position_info=None):
        """Format risk analysis for Telegram HTML message."""
        name = coin_data.get("name", "Unknown")
        symbol = coin_data.get("symbol", "???").upper()
        price = coin_data.get("current_price", 0)

        msg = (
            f"🛡️ <b>Risk Analysis: {name} ({symbol})</b>\n\n"
            f"💰 Price: ${price:,.4f}\n"
            f"📊 Risk Score: <b>{risk_result['score']}/10</b>\n"
            f"🏷️ Level: <b>{risk_result['level']}</b>\n\n"
            f"<b>Risk Factors:</b>\n"
        )
        for reason in risk_result["reasons"]:
            msg += f"  {reason}\n"

        if position_info and "error" not in position_info:
            msg += (
                f"\n<b>💼 Suggested Position Size:</b>\n"
                f"  📊 Portfolio: ${position_info['portfolio_value']:,.2f}\n"
                f"  ⚠️ Risk: {position_info['risk_pct']:.1f}% (${position_info['risk_amount']:,.2f})\n"
                f"  💰 Position: ${position_info['position_size_usd']:,.2f}\n"
                f"  🛑 Stop-Loss: ${position_info['stop_loss']:,.4f}\n"
                f"  📦 Quantity: {position_info['quantity']:.6f} {symbol}\n"
            )

        msg += "\n⚠️ <i>Risk assessment only. Not financial advice.</i>"
        return msg
