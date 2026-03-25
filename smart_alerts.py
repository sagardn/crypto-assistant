"""
Smart alert engine — advanced alerts beyond simple price targets.
Supports: price threshold, RSI oversold/overbought, volume spikes, MA crossover.
Checks are run every monitoring cycle by main.py.
"""

import logging
import time

logger = logging.getLogger("crypto.smart_alerts")

# Alert type constants
ALERT_PRICE_ABOVE = "price_above"
ALERT_PRICE_BELOW = "price_below"
ALERT_RSI_OVERSOLD = "rsi_oversold"
ALERT_RSI_OVERBOUGHT = "rsi_overbought"
ALERT_VOLUME_SPIKE = "volume_spike"
ALERT_MA_CROSS = "ma_cross"

VALID_ALERT_TYPES = [
    ALERT_PRICE_ABOVE, ALERT_PRICE_BELOW,
    ALERT_RSI_OVERSOLD, ALERT_RSI_OVERBOUGHT,
    ALERT_VOLUME_SPIKE, ALERT_MA_CROSS,
]


class SmartAlerts:
    """Processes smart alerts against live market data each cycle."""

    def __init__(self, db, coingecko, telegram, analyzer=None):
        self.db = db
        self.coingecko = coingecko
        self.telegram = telegram
        self.analyzer = analyzer
        self._cooldowns = {}  # alert_id -> last_trigger_time

    async def check_all_alerts(self, market_data):
        """
        Check all active smart alerts against current market data.
        Called every monitoring cycle by main.py.

        Args:
            market_data: list of coin dicts from CoinGecko
        """
        alerts = await self.db.get_active_smart_alerts()
        if not alerts:
            return

        # Build price map
        price_map = {}
        for coin in market_data:
            if coin.get("current_price"):
                price_map[coin.get("id", coin.get("symbol", ""))] = coin

        for alert in alerts:
            alert_id = alert["id"]
            coin_id = alert["coin_id"]
            alert_type = alert["alert_type"]
            threshold = alert["threshold"]

            # Cooldown: don't re-trigger same alert within 5 min
            now = time.time()
            if now - self._cooldowns.get(alert_id, 0) < 300:
                continue

            triggered = False
            msg = ""

            try:
                if alert_type in (ALERT_PRICE_ABOVE, ALERT_PRICE_BELOW):
                    triggered, msg = await self._check_price_alert(
                        coin_id, alert_type, threshold, price_map
                    )

                elif alert_type in (ALERT_RSI_OVERSOLD, ALERT_RSI_OVERBOUGHT):
                    triggered, msg = await self._check_rsi_alert(
                        coin_id, alert_type, threshold
                    )

                elif alert_type == ALERT_VOLUME_SPIKE:
                    triggered, msg = await self._check_volume_alert(
                        coin_id, threshold, price_map
                    )

                elif alert_type == ALERT_MA_CROSS:
                    triggered, msg = await self._check_ma_cross_alert(
                        coin_id, threshold, alert.get("extra_param", "")
                    )

            except Exception as e:
                logger.error(f"Error checking alert {alert_id}: {e}")
                continue

            if triggered:
                self._cooldowns[alert_id] = now
                await self.db.deactivate_smart_alert(alert_id)
                await self.telegram.send_message(msg)
                logger.info(f"Smart alert triggered: {alert_type} for {coin_id}")

    # ── Price Alert ──────────────────────────────────────────

    async def _check_price_alert(self, coin_id, alert_type, threshold, price_map):
        coin = price_map.get(coin_id)
        if not coin:
            return False, ""

        price = coin["current_price"]
        symbol = coin.get("symbol", "???").upper()
        name = coin.get("name", coin_id)

        if alert_type == ALERT_PRICE_ABOVE and price >= threshold:
            msg = (
                f"🔔 <b>SMART ALERT: {name} ({symbol})</b>\n\n"
                f"⬆️ Price is <b>ABOVE</b> ${threshold:,.4f}\n"
                f"💰 Current: <b>${price:,.4f}</b>\n\n"
                f"📊 Your target has been hit!"
            )
            return True, msg

        elif alert_type == ALERT_PRICE_BELOW and price <= threshold:
            msg = (
                f"🔔 <b>SMART ALERT: {name} ({symbol})</b>\n\n"
                f"⬇️ Price is <b>BELOW</b> ${threshold:,.4f}\n"
                f"💰 Current: <b>${price:,.4f}</b>\n\n"
                f"📊 Your target has been hit!"
            )
            return True, msg

        return False, ""

    # ── RSI Alert ────────────────────────────────────────────

    async def _check_rsi_alert(self, coin_id, alert_type, threshold):
        # Fetch chart data for RSI
        chart_data = await self.coingecko.get_coin_chart(coin_id, days=14)
        if not chart_data or len(chart_data) < 15:
            return False, ""

        from analyzer import Analyzer
        rsi = Analyzer.calculate_rsi(chart_data)
        if rsi is None:
            return False, ""

        # Get current price
        data = await self.coingecko.get_prices([coin_id])
        price = data[0].get("current_price", 0) if data else 0
        symbol = data[0].get("symbol", "???").upper() if data else coin_id.upper()
        name = data[0].get("name", coin_id) if data else coin_id

        if alert_type == ALERT_RSI_OVERSOLD and rsi <= threshold:
            msg = (
                f"🔔 <b>SMART ALERT: {name} ({symbol})</b>\n\n"
                f"📊 RSI is <b>OVERSOLD</b> at <b>{rsi:.1f}</b> (threshold: {threshold})\n"
                f"💰 Price: <b>${price:,.4f}</b>\n\n"
                f"⚡ Potential bounce opportunity!"
            )
            return True, msg

        elif alert_type == ALERT_RSI_OVERBOUGHT and rsi >= threshold:
            msg = (
                f"🔔 <b>SMART ALERT: {name} ({symbol})</b>\n\n"
                f"📊 RSI is <b>OVERBOUGHT</b> at <b>{rsi:.1f}</b> (threshold: {threshold})\n"
                f"💰 Price: <b>${price:,.4f}</b>\n\n"
                f"🔥 Consider taking profits!"
            )
            return True, msg

        return False, ""

    # ── Volume Spike Alert ───────────────────────────────────

    async def _check_volume_alert(self, coin_id, multiplier, price_map):
        coin = price_map.get(coin_id)
        if not coin:
            return False, ""

        volume = coin.get("total_volume", 0)
        mcap = coin.get("market_cap", 0)
        if not volume or not mcap:
            return False, ""

        vol_ratio = volume / mcap
        # Average vol/mcap is ~0.03-0.05
        if vol_ratio > 0.05 * multiplier:
            symbol = coin.get("symbol", "???").upper()
            name = coin.get("name", coin_id)
            price = coin.get("current_price", 0)
            change_24h = coin.get("price_change_percentage_24h_in_currency", 0) or 0
            from telegram_bot import get_coin_icon
            icon = get_coin_icon(coin_id, symbol)

            msg = (
                f"🔔 <b>SMART ALERT: {name} ({symbol})</b>\n\n"
                f"{icon} <b>VOLUME SPIKE</b> detected!\n"
                f"📦 Volume: ${volume/1e6:.1f}M ({vol_ratio/0.05:.1f}x average)\n"
                f"💰 Price: ${price:,.4f} ({change_24h:+.1f}% 24h)\n\n"
                f"⚡ Unusual trading activity — investigate!"
            )
            return True, msg

        return False, ""

    # ── MA Cross Alert ───────────────────────────────────────

    async def _check_ma_cross_alert(self, coin_id, fast_period, slow_param):
        slow_period = int(slow_param) if slow_param else 50
        fast_period = int(fast_period)

        chart_data = await self.coingecko.get_coin_chart(coin_id, days=max(slow_period * 2, 90))
        if not chart_data or len(chart_data) < slow_period + 2:
            return False, ""

        # Calculate MAs
        prices = chart_data
        fast_ma = self._sma(prices, fast_period)
        slow_ma = self._sma(prices, slow_period)

        offset = slow_period - fast_period
        if offset < 0 or len(fast_ma) < offset + 2:
            return False, ""

        fast_recent = fast_ma[offset:]
        slow_recent = slow_ma

        min_len = min(len(fast_recent), len(slow_recent))
        if min_len < 2:
            return False, ""

        # Check last two points for crossover
        prev_fast = fast_recent[-2]
        prev_slow = slow_recent[-2]
        curr_fast = fast_recent[-1]
        curr_slow = slow_recent[-1]

        # Get coin info
        data = await self.coingecko.get_prices([coin_id])
        price = data[0].get("current_price", 0) if data else 0
        symbol = data[0].get("symbol", "???").upper() if data else coin_id.upper()
        name = data[0].get("name", coin_id) if data else coin_id

        # Golden cross
        if prev_fast <= prev_slow and curr_fast > curr_slow:
            msg = (
                f"🔔 <b>SMART ALERT: {name} ({symbol})</b>\n\n"
                f"✨ <b>GOLDEN CROSS!</b> {fast_period}MA crossed above {slow_period}MA\n"
                f"💰 Price: <b>${price:,.4f}</b>\n\n"
                f"📈 Bullish signal — potential uptrend starting!"
            )
            return True, msg

        # Death cross
        if prev_fast >= prev_slow and curr_fast < curr_slow:
            msg = (
                f"🔔 <b>SMART ALERT: {name} ({symbol})</b>\n\n"
                f"💀 <b>DEATH CROSS!</b> {fast_period}MA crossed below {slow_period}MA\n"
                f"💰 Price: <b>${price:,.4f}</b>\n\n"
                f"📉 Bearish signal — potential downtrend starting!"
            )
            return True, msg

        return False, ""

    @staticmethod
    def _sma(prices, period):
        result = []
        for i in range(period - 1, len(prices)):
            avg = sum(prices[i - period + 1:i + 1]) / period
            result.append(avg)
        return result

    # ── Validation ───────────────────────────────────────────

    @staticmethod
    def validate_alert_type(alert_type):
        """Validate alert type string."""
        return alert_type in VALID_ALERT_TYPES

    @staticmethod
    def format_alert_list(alerts):
        """Format active alerts for Telegram display."""
        if not alerts:
            return "📭 No active alerts.\n\nUse /setalert to create one."

        msg = "🔔 <b>Your Smart Alerts:</b>\n\n"
        type_emojis = {
            ALERT_PRICE_ABOVE: "⬆️",
            ALERT_PRICE_BELOW: "⬇️",
            ALERT_RSI_OVERSOLD: "📊⚡",
            ALERT_RSI_OVERBOUGHT: "📊🔥",
            ALERT_VOLUME_SPIKE: "🐋",
            ALERT_MA_CROSS: "✨",
        }

        for a in alerts:
            emoji = type_emojis.get(a["alert_type"], "🔔")
            coin = a["coin_id"].upper()
            atype = a["alert_type"].replace("_", " ").title()
            threshold = a["threshold"]

            if a["alert_type"] in (ALERT_PRICE_ABOVE, ALERT_PRICE_BELOW):
                thresh_text = f"${threshold:,.4f}"
            elif a["alert_type"] == ALERT_VOLUME_SPIKE:
                thresh_text = f"{threshold}x"
            elif a["alert_type"] == ALERT_MA_CROSS:
                slow = a.get("extra_param", "50")
                thresh_text = f"{int(threshold)}/{slow} MA"
            else:
                thresh_text = f"{threshold}"

            msg += f"{emoji} <b>#{a['id']}</b> {coin} — {atype}: {thresh_text}\n"

        msg += "\n💡 Use /delalert <id> to remove"
        return msg
