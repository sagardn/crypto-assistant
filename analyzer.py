"""
Analysis engine — price change detection, RSI, volume spikes,
crash detection, and buy opportunity scoring.
"""

import logging
import time
from config import (
    PRICE_CHANGE_THRESHOLD, CRASH_THRESHOLD,
    VOLUME_SPIKE_MULTIPLIER, RSI_OVERSOLD, RSI_OVERBOUGHT
)

logger = logging.getLogger("crypto.analyzer")


class Analyzer:

    def __init__(self, db):
        self.db = db
        self.last_prices = {}       # coin_id -> last known price
        self.last_alert_time = {}   # coin_id -> timestamp of last alert (cooldown)
        self.alert_cooldown = 300   # 5 min cooldown between same-coin alerts
        self.momentum_history = {}  # coin_id -> list of recent direction changes
        self.last_momentum_alert = {}  # coin_id -> timestamp

    # ─── Price Change Detection ──────────────────────────────

    def detect_price_changes(self, market_data):
        """Check each coin for significant price movements."""
        alerts = []
        now = time.time()

        for coin in market_data:
            coin_id = coin.get("id", coin.get("symbol", ""))
            symbol = coin.get("symbol", "???").upper()
            current_price = coin.get("current_price", 0)
            name = coin.get("name", coin_id)

            if not current_price:
                continue

            # Skip coins with no market cap (junk/dead coins)
            market_cap = coin.get("market_cap", 0) or 0
            volume = coin.get("total_volume", 0) or 0
            if market_cap <= 0 and volume < 10000:
                continue

            # Check against last known price
            if coin_id in self.last_prices:
                old_price = self.last_prices[coin_id]
                if old_price == 0:
                    continue

                pct_change = ((current_price - old_price) / old_price) * 100

                if abs(pct_change) >= PRICE_CHANGE_THRESHOLD:
                    # Cooldown check
                    last_alert = self.last_alert_time.get(coin_id, 0)
                    if now - last_alert < self.alert_cooldown:
                        continue

                    direction = "UP" if pct_change > 0 else "DOWN"
                    alerts.append({
                        "type": "price_change",
                        "coin_id": coin_id,
                        "name": name,
                        "symbol": symbol,
                        "direction": direction,
                        "pct_change": round(pct_change, 2),
                        "old_price": old_price,
                        "new_price": current_price,
                        "price_change_24h": coin.get("price_change_percentage_24h_in_currency", 0) or 0,
                        "volume": volume,
                        "market_cap": market_cap,
                    })
                    self.last_alert_time[coin_id] = now

            # Update last price
            self.last_prices[coin_id] = current_price

        return alerts

    # ─── Momentum Detection ──────────────────────────────────

    def detect_momentum(self, market_data):
        """
        Track coins that are consistently going up or down.
        Returns alerts for coins with 5+ consecutive cycles in same direction.
        """
        momentum_alerts = []
        now = time.time()

        for coin in market_data:
            coin_id = coin.get("id", coin.get("symbol", ""))
            symbol = coin.get("symbol", "???").upper()
            current_price = coin.get("current_price", 0)
            volume = coin.get("total_volume", 0) or 0

            if not current_price or volume < 10000:
                continue

            # Track price direction changes
            if coin_id in self.last_prices:
                old = self.last_prices.get(coin_id, current_price)
                if old > 0:
                    change = ((current_price - old) / old) * 100
                    direction = 1 if change > 0.1 else (-1 if change < -0.1 else 0)

                    if direction != 0:
                        history = self.momentum_history.get(coin_id, [])
                        history.append(direction)
                        # Keep last 10 cycles
                        self.momentum_history[coin_id] = history[-10:]

                        # Check for 5+ consecutive same-direction moves
                        if len(history) >= 5:
                            last_5 = history[-5:]
                            if all(d == 1 for d in last_5):
                                # Cooldown: 1 hour per coin
                                if now - self.last_momentum_alert.get(coin_id, 0) > 3600:
                                    self.last_momentum_alert[coin_id] = now
                                    change_24h = coin.get("price_change_percentage_24h_in_currency", 0) or 0
                                    momentum_alerts.append({
                                        "coin_id": coin_id,
                                        "symbol": symbol,
                                        "name": coin.get("name", coin.get("symbol_display", symbol)),
                                        "price": current_price,
                                        "direction": "PUMPING 🚀",
                                        "streak": len([d for d in history if d == 1]),
                                        "change_24h": change_24h,
                                        "volume": volume,
                                    })
                            elif all(d == -1 for d in last_5):
                                if now - self.last_momentum_alert.get(coin_id, 0) > 3600:
                                    self.last_momentum_alert[coin_id] = now
                                    change_24h = coin.get("price_change_percentage_24h_in_currency", 0) or 0
                                    momentum_alerts.append({
                                        "coin_id": coin_id,
                                        "symbol": symbol,
                                        "name": coin.get("name", coin.get("symbol_display", symbol)),
                                        "price": current_price,
                                        "direction": "DUMPING 📉",
                                        "streak": len([d for d in history if d == -1]),
                                        "change_24h": change_24h,
                                        "volume": volume,
                                    })

        return momentum_alerts

    # ─── RSI Calculation ─────────────────────────────────────

    @staticmethod
    def calculate_rsi(prices, period=14):
        """Calculate Relative Strength Index from price list."""
        if not prices or len(prices) < period + 1:
            return None

        gains = []
        losses = []
        for i in range(1, len(prices)):
            change = prices[i] - prices[i - 1]
            gains.append(max(0, change))
            losses.append(max(0, -change))

        if len(gains) < period:
            return None

        avg_gain = sum(gains[:period]) / period
        avg_loss = sum(losses[:period]) / period

        # Smooth RSI using Wilder's method
        for i in range(period, len(gains)):
            avg_gain = (avg_gain * (period - 1) + gains[i]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i]) / period

        if avg_loss == 0:
            return 100.0

        rs = avg_gain / avg_loss
        rsi = 100.0 - (100.0 / (1.0 + rs))
        return round(rsi, 1)

    # ─── Profit Label Scoring ────────────────────────────────

    @staticmethod
    def calculate_profit_label(coin_data, rsi=None, ma_20=None, ma_50=None, chart_prices=None):
        """
        Calculate profit opportunity label using multi-signal scoring.

        Scoring (0-10):
          +3  RSI < 30 (oversold bounce)
          +2  Price > 20MA AND 20MA > 50MA (confirmed uptrend)
          +2  Volume > 2x average (momentum confirmation)
          +1  7d trend positive
          +1  24h dip > 3% in uptrend (buy-the-dip)
          -2  RSI > 75 (overbought, risky entry)
          -1  Volume declining (weak momentum)
          -2  Price below 50MA (downtrend)

        Labels:
          8-10 → 🟢 HIGH PROFIT
          5-7  → 🟡 MODERATE
          3-4  → 🟠 LOW
          0-2  → 🔴 AVOID

        Args:
            coin_data: dict with price_change_percentage_24h_in_currency, etc.
            rsi: RSI(14) value or None
            ma_20: 20-period MA relative to price (ma/price ratio) or None
            ma_50: 50-period MA relative to price (ma/price ratio) or None
            chart_prices: list of prices for MA calculation

        Returns:
            (label_text, score, reasons_list)
        """
        score = 5  # Start neutral
        reasons = []

        change_24h = coin_data.get("price_change_percentage_24h_in_currency", 0) or 0
        change_7d = coin_data.get("price_change_percentage_7d_in_currency", 0) or 0
        volume = coin_data.get("total_volume", 0)
        mcap = coin_data.get("market_cap", 0)

        # Calculate MAs from chart data if not provided
        if chart_prices and len(chart_prices) >= 50:
            ma_20_val = sum(chart_prices[-20:]) / 20
            ma_50_val = sum(chart_prices[-50:]) / 50
            current = chart_prices[-1]
            if current > 0:
                ma_20 = ma_20_val / current
                ma_50 = ma_50_val / current

        # ── RSI signals ──
        if rsi is not None:
            if rsi < 30:
                score += 3
                reasons.append(f"⚡ RSI {rsi:.0f} — OVERSOLD (bounce likely)")
            elif rsi < 40:
                score += 1
                reasons.append(f"📊 RSI {rsi:.0f} — approaching oversold")
            elif rsi > 75:
                score -= 2
                reasons.append(f"🔥 RSI {rsi:.0f} — OVERBOUGHT (risky entry)")
            elif rsi > 65:
                score -= 1
                reasons.append(f"📊 RSI {rsi:.0f} — elevated")

        # ── MA trend signals ──
        if ma_20 is not None and ma_50 is not None:
            if ma_20 < 1.0 and ma_50 < 1.0:
                # ma/price < 1 means price is ABOVE the MA
                if ma_20 < ma_50:
                    score -= 2  # 20MA further below price than 50MA — bearish crossover
                    reasons.append("📉 Below both MAs — downtrend")
                else:
                    score += 2
                    reasons.append("📈 Above 20MA & 50MA — confirmed uptrend")
            elif ma_20 >= 1.0 and ma_50 >= 1.0:
                score -= 2
                reasons.append("📉 Price below both MAs — downtrend")
            if ma_50 is not None and ma_50 > 1.05:
                score -= 2
                reasons.append("📉 Well below 50MA — strong downtrend")

        # ── Volume momentum ──
        if mcap and volume:
            vol_ratio = volume / mcap
            if vol_ratio > 0.10:  # > 2x typical
                score += 2
                reasons.append(f"🐋 Volume {vol_ratio/0.05:.1f}x average — strong momentum")
            elif vol_ratio > 0.06:
                score += 1
                reasons.append(f"📦 Above-average volume ({vol_ratio/0.05:.1f}x)")
            elif vol_ratio < 0.02:
                score -= 1
                reasons.append("📦 Low volume — weak momentum")

        # ── Trend signals ──
        if change_7d > 5:
            score += 1
            reasons.append(f"📈 7d trend: +{change_7d:.1f}% (positive)")
        elif change_7d < -10:
            score -= 1
            reasons.append(f"📉 7d trend: {change_7d:.1f}% (bleeding)")

        # ── Buy-the-dip in uptrend ──
        if change_24h < -3 and change_7d > 0:
            score += 1
            reasons.append(f"🔄 24h dip ({change_24h:.1f}%) in positive 7d trend — dip buy signal")

        # Clamp score
        score = max(0, min(10, score))

        # Label
        if score >= 8:
            label = "🟢 HIGH PROFIT"
        elif score >= 5:
            label = "🟡 MODERATE"
        elif score >= 3:
            label = "🟠 LOW"
        else:
            label = "🔴 AVOID"

        return label, score, reasons

    # ─── Volume Spike Detection ──────────────────────────────

    @staticmethod
    def detect_volume_spikes(market_data):
        """Find coins with unusual volume activity."""
        spikes = []
        for coin in market_data:
            volume = coin.get("total_volume", 0)
            market_cap = coin.get("market_cap", 0)
            if not market_cap or not volume:
                continue

            # Volume/Market Cap ratio — higher = more unusual
            vol_ratio = volume / market_cap
            # Typical ratio is ~0.03-0.05. Spikes go above 0.15
            if vol_ratio > 0.15:
                spikes.append({
                    "coin_id": coin.get("id", coin.get("symbol", "")),
                    "name": coin.get("name", ""),
                    "symbol": coin.get("symbol", "").upper(),
                    "volume": volume,
                    "market_cap": market_cap,
                    "vol_ratio": round(vol_ratio, 4),
                    "price": coin.get("current_price", 0),
                    "price_change_24h": coin.get("price_change_percentage_24h_in_currency", 0) or 0,
                })
        return spikes

    # ─── Crash Detection ─────────────────────────────────────

    async def detect_crash(self, market_data, global_data):
        """Detect market crash based on multiple signals."""
        signals = []

        # Signal 1: Total market cap drop
        if global_data:
            current_mcap = global_data.get("total_market_cap", {}).get("usd", 0)
            if current_mcap:
                old_mcap = await self.db.get_market_cap_at(3600)  # 1 hour ago
                if old_mcap and old_mcap > 0:
                    mcap_change = ((current_mcap - old_mcap) / old_mcap) * 100
                    if mcap_change < -CRASH_THRESHOLD:
                        signals.append({
                            "signal": "market_cap_drop",
                            "change_pct": round(mcap_change, 2),
                            "current": current_mcap,
                            "previous": old_mcap,
                        })

        # Signal 2: Multiple top coins dropping
        red_coins = 0
        top_drops = []
        for coin in market_data[:10]:  # top 10 by market cap
            change = coin.get("price_change_percentage_1h_in_currency", 0) or 0
            if change < -1.0:
                red_coins += 1
                top_drops.append({
                    "symbol": coin.get("symbol", "").upper(),
                    "change": round(change, 2),
                })

        if red_coins >= 6:  # 6+ out of top 10 are red
            signals.append({
                "signal": "cascading_drops",
                "red_count": red_coins,
                "total": 10,
                "top_drops": top_drops,
            })

        return signals if signals else None

    # ─── Buy Opportunity Scoring ─────────────────────────────

    def score_buy_opportunity(self, coin, rsi=None):
        """Score a dropped coin for potential buy opportunity (0-10)."""
        score = 0
        reasons = []

        # Price drop in 24h
        change_24h = coin.get("price_change_percentage_24h_in_currency", 0) or 0
        if change_24h < -5:
            score += 3
            reasons.append(f"📉 Major 24h drop: {change_24h:.1f}%")
        elif change_24h < -3:
            score += 2
            reasons.append(f"📉 24h drop: {change_24h:.1f}%")

        # RSI oversold
        if rsi and rsi < RSI_OVERSOLD:
            score += 3
            reasons.append(f"📊 RSI: {rsi} (Oversold)")
        elif rsi and rsi < 40:
            score += 1
            reasons.append(f"📊 RSI: {rsi} (Low)")

        # Volume spike (whale buying?)
        volume = coin.get("total_volume", 0)
        market_cap = coin.get("market_cap", 0)
        if market_cap and volume:
            vol_ratio = volume / market_cap
            if vol_ratio > VOLUME_SPIKE_MULTIPLIER * 0.05:
                score += 2
                reasons.append(f"📈 Volume: {vol_ratio/0.05:.1f}x average")

        # 7-day trend
        change_7d = coin.get("price_change_percentage_7d_in_currency", 0) or 0
        if change_7d > 0 and change_24h < -3:
            # Short-term dip in longer uptrend — good signal
            score += 2
            reasons.append(f"🔄 7d trend still positive: +{change_7d:.1f}%")

        # Market cap (larger = safer)
        if market_cap and market_cap > 10_000_000_000:
            score += 1
            reasons.append("🏦 Large cap (safer)")

        return min(10, score), reasons

    # ─── Analyze Dropped Coins ───────────────────────────────

    async def find_buy_opportunities(self, market_data, coingecko_client, force_scan=False):
        """Find coins that dropped significantly and might be good buys.
        Works with both CoinGecko and Binance data formats."""
        opportunities = []

        for coin in market_data:
            change_24h = coin.get("price_change_percentage_24h_in_currency", 0) or 0
            if not force_scan and change_24h > -3:  # Only look at drops > 3% unless forced
                continue

            coin_id = coin.get("id", "")
            symbol = coin.get("symbol", "???")
            is_binance = coin.get("source") == "binance"

            # Get RSI only if we have a CoinGecko ID (skip for Binance data)
            rsi = None
            if coin_id and not is_binance:
                import asyncio
                await asyncio.sleep(1.5)
                chart_data = await coingecko_client.get_coin_chart(coin_id, days=14)
                rsi = self.calculate_rsi(chart_data) if chart_data else None

            score, reasons = self.score_buy_opportunity(coin, rsi)

            # If forced scan, accept score >= 3. Otherwise strictly 5+
            min_score = 3 if force_scan else 5
            
            if score >= min_score:
                opportunities.append({
                    "coin_id": coin_id or symbol,
                    "name": coin.get("name", coin.get("symbol_display", symbol.upper())),
                    "symbol": symbol.upper(),
                    "price": coin.get("current_price", 0),
                    "change_24h": change_24h,
                    "rsi": rsi,
                    "score": score,
                    "reasons": reasons,
                    "volume": coin.get("total_volume", 0),
                    "market_cap": coin.get("market_cap", 0),
                })

        # Sort by score (highest first)
        opportunities.sort(key=lambda x: x["score"], reverse=True)
        return opportunities[:10]  # Top 10 opportunities

    def get_fallback_opportunities(self, market_data):
        """Get top coins with momentum to force AI analysis on."""
        fallback = []
        for coin in market_data:
            volume = coin.get("total_volume", 0)
            market_cap = coin.get("market_cap", 0)
            
            if not volume:
                continue
                
            if market_cap == 0:
                if volume < 15_000_000:  # Require 15M+ daily volume if from Binance
                    continue
                vol_ratio = 0.1  # Virtual vol ratio to pass filters
            else:
                if market_cap < 50_000_000:
                    continue
                vol_ratio = volume / market_cap
                
            change_24h = coin.get("price_change_percentage_24h_in_currency", 0) or 0
            
            # Look for high volume coins that are moving
            if vol_ratio > 0.05 and change_24h != 0:
                symbol = coin.get("symbol", "???").upper()
                fallback.append({
                    "coin_id": coin.get("id", ""),
                    "name": coin.get("name", coin.get("symbol_display", symbol)),
                    "symbol": symbol,
                    "price": coin.get("current_price", 0),
                    "change_24h": change_24h,
                    "rsi": "N/A",
                    "score": 0,
                    "reasons": [f"Fallback: High Volume ({vol_ratio/0.05:.1f}x avg)", f"24h change: {change_24h:.1f}%"],
                    "volume": volume,
                    "market_cap": market_cap,
                })
        
        # Sort by absolute price change to get most volatile, high volume coins
        fallback.sort(key=lambda x: abs(x["change_24h"]), reverse=True)
        return fallback[:3]

    # ─── Check Custom Price Alerts ───────────────────────────

    async def check_price_alerts(self, market_data):
        """Check if any custom price targets have been hit."""
        triggered = []
        active_alerts = await self.db.get_active_alerts()

        price_map = {c.get("id", c.get("symbol", "")): c["current_price"] for c in market_data if c.get("current_price")}

        for alert in active_alerts:
            coin_id = alert["coin_id"]
            if coin_id not in price_map:
                continue

            current = price_map[coin_id]
            target = alert["target_price"]
            alert_type = alert["alert_type"]

            if (alert_type == "above" and current >= target) or \
               (alert_type == "below" and current <= target):
                triggered.append({
                    "alert_id": alert["id"],
                    "coin_id": coin_id,
                    "alert_type": alert_type,
                    "target_price": target,
                    "current_price": current,
                })
                await self.db.deactivate_alert(alert["id"])

        return triggered

    # ─── Algorithmic Direction Predictor ──────────────────────

    @staticmethod
    def predict_direction(prices, coin_data=None):
        """
        Pure code-based UP/DOWN predictor using technical indicators.

        Signals used (weighted voting):
          1. RSI(14)        — oversold=UP, overbought=DOWN        (weight 2)
          2. EMA 9/21 cross — 9 > 21 = UP, 9 < 21 = DOWN         (weight 2)
          3. MACD histogram — rising = UP, falling = DOWN          (weight 2)
          4. Price vs SMA50 — above = UP, below = DOWN             (weight 1)
          5. Momentum       — last 5 closes trending               (weight 1)
          6. 24h/7d align   — both positive=UP, both neg=DOWN      (weight 1)

        Args:
            prices: list of price floats (at least 50 points for best results)
            coin_data: optional dict with 24h/7d change percentages

        Returns:
            dict: {"direction": "UP"/"DOWN"/"NEUTRAL",
                   "confidence": 0-100,
                   "signals": {"rsi": ..., "ema": ..., ...},
                   "label": "⬆️ UP (73%)"}
        """
        if not prices or len(prices) < 15:
            return {"direction": "NEUTRAL", "confidence": 0,
                    "signals": {}, "label": "➡️ NEUTRAL (insufficient data)"}

        score = 0  # positive = UP, negative = DOWN
        max_score = 0
        signals = {}

        # ── 1. RSI(14) ──
        rsi = Analyzer.calculate_rsi(prices)
        if rsi is not None:
            max_score += 2
            if rsi < 30:
                score += 2
                signals["rsi"] = f"⬆️ {rsi:.0f} (oversold)"
            elif rsi < 40:
                score += 1
                signals["rsi"] = f"⬆️ {rsi:.0f} (near oversold)"
            elif rsi > 70:
                score -= 2
                signals["rsi"] = f"⬇️ {rsi:.0f} (overbought)"
            elif rsi > 60:
                score -= 1
                signals["rsi"] = f"⬇️ {rsi:.0f} (near overbought)"
            else:
                signals["rsi"] = f"➡️ {rsi:.0f} (neutral)"

        # ── 2. EMA 9/21 Crossover ──
        if len(prices) >= 21:
            max_score += 2
            ema9 = Analyzer._calc_ema(prices, 9)
            ema21 = Analyzer._calc_ema(prices, 21)
            if ema9 > ema21:
                gap_pct = (ema9 - ema21) / ema21 * 100
                score += 2
                signals["ema"] = f"⬆️ EMA9 > EMA21 (+{gap_pct:.2f}%)"
            else:
                gap_pct = (ema21 - ema9) / ema21 * 100
                score -= 2
                signals["ema"] = f"⬇️ EMA9 < EMA21 (-{gap_pct:.2f}%)"

        # ── 3. MACD Histogram Slope ──
        if len(prices) >= 35:
            max_score += 2
            macd_line, signal_line, histogram = Analyzer._calc_macd(prices)
            if len(histogram) >= 3:
                h_slope = histogram[-1] - histogram[-3]
                if histogram[-1] > 0 and h_slope > 0:
                    score += 2
                    signals["macd"] = f"⬆️ Bullish (hist rising)"
                elif histogram[-1] > 0 and h_slope <= 0:
                    score += 1
                    signals["macd"] = f"⬆️ Bullish (hist fading)"
                elif histogram[-1] < 0 and h_slope > 0:
                    score -= 1
                    signals["macd"] = f"⬇️ Bearish (hist recovering)"
                else:
                    score -= 2
                    signals["macd"] = f"⬇️ Bearish (hist falling)"

        # ── 4. Price vs SMA50 ──
        if len(prices) >= 50:
            max_score += 1
            sma50 = sum(prices[-50:]) / 50
            current = prices[-1]
            if current > sma50:
                score += 1
                signals["sma50"] = f"⬆️ Price above SMA50"
            else:
                score -= 1
                signals["sma50"] = f"⬇️ Price below SMA50"

        # ── 5. Recent Candle Momentum (last 5 closes) ──
        if len(prices) >= 6:
            max_score += 1
            recent = prices[-5:]
            ups = sum(1 for i in range(1, len(recent)) if recent[i] > recent[i-1])
            downs = sum(1 for i in range(1, len(recent)) if recent[i] < recent[i-1])
            if ups >= 4:
                score += 1
                signals["momentum"] = f"⬆️ {ups}/4 candles up"
            elif downs >= 4:
                score -= 1
                signals["momentum"] = f"⬇️ {downs}/4 candles down"
            else:
                signals["momentum"] = f"➡️ Mixed ({ups} up, {downs} down)"

        # ── 6. 24h/7d Change Alignment ──
        if coin_data:
            max_score += 1
            c24 = coin_data.get("price_change_percentage_24h_in_currency", 0) or 0
            c7d = coin_data.get("price_change_percentage_7d_in_currency", 0) or 0
            if c24 > 0 and c7d > 0:
                score += 1
                signals["trend"] = f"⬆️ 24h +{c24:.1f}%, 7d +{c7d:.1f}%"
            elif c24 < 0 and c7d < 0:
                score -= 1
                signals["trend"] = f"⬇️ 24h {c24:.1f}%, 7d {c7d:.1f}%"
            else:
                signals["trend"] = f"➡️ Mixed 24h {c24:+.1f}%, 7d {c7d:+.1f}%"

        # ── Final Verdict ──
        if max_score == 0:
            return {"direction": "NEUTRAL", "confidence": 0,
                    "signals": signals, "label": "➡️ NEUTRAL"}

        confidence = abs(score) / max_score * 100
        if score > 0:
            direction = "UP"
            emoji = "⬆️"
        elif score < 0:
            direction = "DOWN"
            emoji = "⬇️"
        else:
            direction = "NEUTRAL"
            emoji = "➡️"

        label = f"{emoji} {direction} ({confidence:.0f}%)"

        return {
            "direction": direction,
            "confidence": round(confidence),
            "signals": signals,
            "label": label,
            "score": score,
            "max_score": max_score,
        }

    @staticmethod
    def _calc_ema(prices, period):
        """Calculate Exponential Moving Average."""
        multiplier = 2 / (period + 1)
        ema = sum(prices[:period]) / period  # seed with SMA
        for price in prices[period:]:
            ema = (price - ema) * multiplier + ema
        return ema

    @staticmethod
    def _calc_macd(prices, fast=12, slow=26, signal=9):
        """Calculate MACD line, signal line, and histogram."""
        ema_fast = []
        ema_slow = []

        # Calculate EMAs
        f_mult = 2 / (fast + 1)
        s_mult = 2 / (slow + 1)

        f_ema = sum(prices[:fast]) / fast
        s_ema = sum(prices[:slow]) / slow

        for i in range(slow, len(prices)):
            f_ema = (prices[i] - f_ema) * f_mult + f_ema
            s_ema = (prices[i] - s_ema) * s_mult + s_ema
            ema_fast.append(f_ema)
            ema_slow.append(s_ema)

        macd_line = [f - s for f, s in zip(ema_fast, ema_slow)]

        if len(macd_line) < signal:
            return macd_line, [], []

        sig_mult = 2 / (signal + 1)
        sig_ema = sum(macd_line[:signal]) / signal
        signal_line = []
        for val in macd_line[signal:]:
            sig_ema = (val - sig_ema) * sig_mult + sig_ema
            signal_line.append(sig_ema)

        histogram = [m - s for m, s in zip(macd_line[-len(signal_line):], signal_line)]

        return macd_line, signal_line, histogram

