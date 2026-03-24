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

    # ─── Price Change Detection ──────────────────────────────

    def detect_price_changes(self, market_data):
        """Check each coin for significant price movements."""
        alerts = []
        now = time.time()

        for coin in market_data:
            coin_id = coin["id"]
            symbol = coin.get("symbol", "???").upper()
            current_price = coin.get("current_price", 0)
            name = coin.get("name", coin_id)

            if not current_price:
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
                        "volume": coin.get("total_volume", 0),
                        "market_cap": coin.get("market_cap", 0),
                    })
                    self.last_alert_time[coin_id] = now

            # Update last price
            self.last_prices[coin_id] = current_price

        return alerts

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
                    "coin_id": coin["id"],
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
        if change_24h < -3:
            score += 2
            reasons.append(f"📉 24h drop: {change_24h:.1f}%")
        elif change_24h < -5:
            score += 3
            reasons.append(f"📉 Major 24h drop: {change_24h:.1f}%")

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

    async def find_buy_opportunities(self, market_data, coingecko_client):
        """Find coins that dropped significantly and might be good buys."""
        opportunities = []

        for coin in market_data:
            change_24h = coin.get("price_change_percentage_24h_in_currency", 0) or 0
            if change_24h > -3:  # Only look at drops > 3%
                continue

            # Get RSI
            chart_data = await coingecko_client.get_coin_chart(coin["id"], days=14)
            rsi = self.calculate_rsi(chart_data) if chart_data else None

            score, reasons = self.score_buy_opportunity(coin, rsi)

            if score >= 5:  # Only suggest if score is decent
                opportunities.append({
                    "coin_id": coin["id"],
                    "name": coin.get("name", ""),
                    "symbol": coin.get("symbol", "").upper(),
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
        return opportunities[:5]  # Top 5 opportunities

    # ─── Check Custom Price Alerts ───────────────────────────

    async def check_price_alerts(self, market_data):
        """Check if any custom price targets have been hit."""
        triggered = []
        active_alerts = await self.db.get_active_alerts()

        price_map = {c["id"]: c["current_price"] for c in market_data if c.get("current_price")}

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
