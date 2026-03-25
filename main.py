"""
Main orchestrator — ties everything together.
Runs price monitoring, crash detection, AI analysis, and Telegram bot.
"""

import asyncio
import logging
import signal
import sys
import time
from datetime import datetime

from config import (
    PRICE_CHECK_INTERVAL, DAILY_SUMMARY_HOUR,
    DAILY_SUMMARY_MINUTE, TRENDING_CHECK_HOURS
)
from database import Database
from coingecko import CoinGeckoClient
from analyzer import Analyzer
from ai_analyzer import AIAnalyzer
from telegram_bot import TelegramBot
from whale_tracker import WhaleTracker
from smart_alerts import SmartAlerts
from risk_manager import RiskManager

# ─── Logging Setup ───────────────────────────────────────────
# Force logging to stdout with immediate flush
handler = logging.StreamHandler(sys.stdout)
handler.setLevel(logging.INFO)
handler.setFormatter(logging.Formatter(
    "%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
))
logging.basicConfig(level=logging.INFO, handlers=[handler])
logger = logging.getLogger("crypto.main")

def log(msg):
    """Print + flush for immediate output visibility."""
    print(msg, flush=True)


class CryptoMonitor:

    def __init__(self):
        self.db = Database()
        self.coingecko = CoinGeckoClient()
        self.analyzer = Analyzer(self.db)
        self.ai_analyzer = AIAnalyzer()
        self.telegram = TelegramBot(
            analyzer=self.analyzer,
            db=self.db,
            coingecko=self.coingecko,
            ai_analyzer=self.ai_analyzer
        )
        self.whale_tracker = WhaleTracker(self.telegram)
        self.smart_alerts = SmartAlerts(
            self.db, self.coingecko, self.telegram, self.analyzer
        )
        self.risk_manager = RiskManager(self.db)
        self.telegram.risk_manager = self.risk_manager
        self.telegram.smart_alerts_engine = self.smart_alerts
        self.running = False
        self.last_volume_alert = {}       # coin_id -> timestamp
        self.last_crash_alert = 0         # timestamp
        self.last_buy_scan = 0            # timestamp
        self.last_trending_check = 0      # timestamp
        self.last_daily_summary = ""      # date string
        self.last_cleanup = 0             # timestamp

    async def start(self):
        """Initialize and start all components."""
        log("=" * 50)
        log("  CRYPTO ANALYZER STARTING")
        log("=" * 50)

        # Init database
        await self.db.connect()
        log("✅ Database connected")

        # Init Telegram bot (start polling in background)
        await self.telegram.app.initialize()
        await self.telegram.app.start()
        await self.telegram.app.updater.start_polling(drop_pending_updates=True)
        log("✅ Telegram bot started")

        # Start whale tracker
        asyncio.create_task(self.whale_tracker.start())
        log("✅ Whale tracker started")

        # Send startup message
        try:
            await self.telegram.send_startup_message()
            log("✅ Startup message sent")
        except Exception as e:
            log(f"⚠️  Failed to send startup message: {e}")

        # AI status
        if self.ai_analyzer.is_configured():
            log("✅ AI Analysis enabled (Groq)")
        else:
            log("⚠️  AI Analysis disabled — set GROQ_API_KEY in config.py")

        self.running = True

        # Start monitoring loop
        try:
            await self._main_loop()
        except asyncio.CancelledError:
            logger.info("Monitor cancelled")
        finally:
            await self.shutdown()

    async def shutdown(self):
        """Graceful shutdown."""
        logger.info("Shutting down...")
        self.running = False

        try:
            await self.telegram.send_message("🔴 <b>Crypto Analyzer stopped.</b>")
        except Exception:
            pass

        await self.telegram.app.updater.stop()
        await self.telegram.app.stop()
        await self.telegram.app.shutdown()
        await self.coingecko.close()
        await self.ai_analyzer.close()
        await self.whale_tracker.stop()
        await self.db.close()
        logger.info("Shutdown complete")

    # ─── Main Monitoring Loop ────────────────────────────────

    async def _main_loop(self):
        """Core monitoring loop — runs every PRICE_CHECK_INTERVAL seconds."""
        cycle = 0

        while self.running:
            cycle += 1
            start_time = time.time()

            try:
                log(f"─── Cycle {cycle} ───")

                # 1. Fetch market data
                market_data = await self.coingecko.get_prices()
                if not market_data:
                    log("⚠️ Failed to fetch market data, skipping cycle")
                    await asyncio.sleep(PRICE_CHECK_INTERVAL)
                    continue

                log(f"✅ Fetched {len(market_data)} coins")

                # 2. Save price snapshots
                for coin in market_data:
                    if coin.get("current_price"):
                        await self.db.save_price_snapshot(
                            coin["id"], coin["current_price"]
                        )
                        await self.db.save_price(
                            coin["id"],
                            coin["current_price"],
                            coin.get("market_cap"),
                            coin.get("total_volume"),
                            coin.get("price_change_percentage_24h_in_currency")
                        )

                # 3. Check price changes (1% threshold)
                alerts = self.analyzer.detect_price_changes(market_data)
                for alert in alerts:
                    log(f"🔔 ALERT: {alert['symbol']} {alert['direction']} {alert['pct_change']}%")
                    await self.telegram.send_price_alert(alert)

                # 4. Fetch global data & check crash
                global_data = await self.coingecko.get_global_data()
                if global_data:
                    mcap = global_data.get("total_market_cap", {}).get("usd", 0)
                    btc_dom = global_data.get("market_cap_percentage", {}).get("btc", 0)
                    if mcap:
                        await self.db.save_market_snapshot(mcap, btc_dom)

                # 5. Crash detection (cooldown: 30 min)
                now = time.time()
                if now - self.last_crash_alert > 1800:
                    crash_signals = await self.analyzer.detect_crash(market_data, global_data)
                    if crash_signals:
                        logger.warning("🚨 CRASH DETECTED!")
                        self.last_crash_alert = now

                        fear_greed = await self.coingecko.get_fear_greed_index()
                        ai_analysis = None
                        if self.ai_analyzer.is_configured():
                            ai_analysis = await self.ai_analyzer.analyze_crash(
                                crash_signals, market_data, fear_greed
                            )
                        await self.telegram.send_crash_alert(
                            crash_signals, market_data, fear_greed, ai_analysis
                        )

                # 6. Volume spike detection (cooldown: 1h per coin)
                spikes = self.analyzer.detect_volume_spikes(market_data)
                for spike in spikes:
                    last = self.last_volume_alert.get(spike["coin_id"], 0)
                    if now - last > 3600:
                        logger.info(f"🐋 Volume spike: {spike['symbol']}")
                        await self.telegram.send_volume_spike_alert(spike)
                        self.last_volume_alert[spike["coin_id"]] = now

                # 7. Check custom price alerts
                triggered = await self.analyzer.check_price_alerts(market_data)
                for t in triggered:
                    await self.telegram.send_price_target_hit(t)

                # 8. Buy opportunity scan (every 30 min)
                if now - self.last_buy_scan > 1800:
                    self.last_buy_scan = now
                    opps = await self.analyzer.find_buy_opportunities(
                        market_data, self.coingecko
                    )
                    for opp in opps[:3]:  # Top 3 opportunities
                        ai_analysis = None
                        is_buy = False
                        if self.ai_analyzer.is_configured():
                            ai_analysis = await self.ai_analyzer.analyze_buy_opportunity(opp)
                            if ai_analysis:
                                import re
                                match = re.search(r"Verdict:.*?\bBUY\b", ai_analysis[:200], re.IGNORECASE)
                                if match:
                                    is_buy = True
                        
                        await self.telegram.send_buy_suggestion(opp, ai_analysis)

                        from config import AUTO_TRADE_ENABLED
                        if AUTO_TRADE_ENABLED and is_buy:
                            await self._execute_auto_trade(opp)

                # 9. Daily summary
                today = datetime.now().strftime("%Y-%m-%d")
                current_hour = datetime.now().hour
                current_min = datetime.now().minute
                if (today != self.last_daily_summary and
                    current_hour == DAILY_SUMMARY_HOUR and
                    current_min >= DAILY_SUMMARY_MINUTE):
                    self.last_daily_summary = today
                    await self._send_daily_summary(market_data, global_data)

                # 10. Trending check (every N hours)
                if now - self.last_trending_check > TRENDING_CHECK_HOURS * 3600:
                    self.last_trending_check = now
                    await self._send_trending_update()

                # 11. DB cleanup (daily)
                if now - self.last_cleanup > 86400:
                    self.last_cleanup = now
                    await self.db.cleanup_old_data(days=7)
                    logger.info("🧹 Database cleaned up")

                # 12. Trade position monitoring
                await self._monitor_trades(market_data)

                # 13. Smart alerts check
                try:
                    await self.smart_alerts.check_all_alerts(market_data)
                except Exception as e:
                    logger.error(f"Smart alerts error: {e}")

                # 14. SL/TP auto-close
                try:
                    triggered = await self.risk_manager.check_sl_tp(market_data)
                    for t in triggered:
                        await self.telegram.send_message(t["msg"])
                except Exception as e:
                    logger.error(f"SL/TP check error: {e}")

            except Exception as e:
                logger.error(f"Error in monitoring cycle: {e}", exc_info=True)

            # Wait for next cycle
            elapsed = time.time() - start_time
            wait = max(1, PRICE_CHECK_INTERVAL - elapsed)
            log(f"Cycle {cycle} done in {elapsed:.1f}s, next in {wait:.0f}s")
            await asyncio.sleep(wait)

    # ─── Daily Summary ───────────────────────────────────────

    async def _send_daily_summary(self, market_data, global_data):
        logger.info("📊 Sending daily summary...")
        fear_greed = await self.coingecko.get_fear_greed_index()

        msg = "☀️ <b>Good Morning! Daily Crypto Summary</b>\n"
        msg += f"📅 {datetime.now().strftime('%B %d, %Y')}\n\n"

        btc = next((c for c in market_data if c["id"] == "bitcoin"), None)
        eth = next((c for c in market_data if c["id"] == "ethereum"), None)

        if btc:
            from telegram_bot import format_number
            msg += f"₿ BTC: {format_number(btc['current_price'])} ({btc.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}% 24h)\n"
        if eth:
            msg += f"Ξ ETH: {format_number(eth['current_price'])} ({eth.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}% 24h)\n"

        if global_data:
            mcap = global_data.get("total_market_cap", {}).get("usd", 0)
            msg += f"\n🌍 Total MCap: {format_number(mcap)}\n"

        if fear_greed:
            msg += f"😶 Fear & Greed: <b>{fear_greed['value']}</b> ({fear_greed['classification']})\n"

        # Top movers
        sorted_data = sorted(market_data, key=lambda x: x.get("price_change_percentage_24h_in_currency", 0) or 0, reverse=True)
        msg += "\n🏆 <b>Top Gainers:</b>\n"
        for c in sorted_data[:5]:
            msg += f"  🟢 {c.get('symbol','').upper()}: {c.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}%\n"
        msg += "\n💀 <b>Top Losers:</b>\n"
        for c in sorted_data[-5:]:
            msg += f"  🔴 {c.get('symbol','').upper()}: {c.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}%\n"

        await self.telegram.send_message(msg)

        # AI daily analysis
        if self.ai_analyzer.is_configured():
            ai = await self.ai_analyzer.analyze_market_overview(
                market_data, global_data, fear_greed
            )
            if ai:
                await self.telegram.send_message(f"🤖 <b>AI Daily Analysis:</b>\n\n{ai}")

    # ─── Trade Monitoring ─────────────────────────────────────

    async def _monitor_trades(self, market_data):
        """Monitor active trades and send P&L alerts."""
        trades = await self.db.get_active_trades()
        if not trades:
            return

        # Build price map from market data
        price_map = {c["id"]: c for c in market_data if c.get("current_price")}
        now = time.time()

        for trade in trades:
            coin_id = trade["coin_id"]
            symbol = trade["symbol"].upper()
            entry = trade["entry_price"]
            rng = trade["price_range"]
            trade_type = trade.get("trade_type", "spot")
            last_alert = trade.get("last_alert_time", 0)

            # Skip if cooldown (2 minutes between alerts per trade)
            if now - last_alert < 120:
                continue

            # Get current price
            coin_data = price_map.get(coin_id)
            if not coin_data:
                # Coin not in tracked list, fetch individually
                fetched = await self.coingecko.get_prices([coin_id])
                if fetched:
                    coin_data = fetched[0]
                else:
                    continue

            current_price = coin_data.get("current_price", 0)
            if not current_price:
                continue

            # --- Trailing Stop Logic ---
            highest_price = trade.get("highest_price", 0)
            if highest_price < entry:
                highest_price = entry

            if current_price > highest_price:
                highest_price = current_price
                await self.db.update_highest_price(trade["id"], highest_price)
                
            peak_pnl_pct = (highest_price - entry) / entry * 100 if entry else 0
            trailing_drop_pct = (highest_price - current_price) / highest_price * 100 if highest_price else 0
            is_trailing_stop = (peak_pnl_pct >= 2.0 and trailing_drop_pct >= 2.0)
            # ---------------------------

            pnl_dollars = current_price - entry
            pnl_pct = (pnl_dollars / entry * 100) if entry else 0

            leverage = trade.get("leverage", 1)
            label = f"⚡ FUTURES ({leverage}x)" if trade_type == "futures" else "📈 SPOT"

            if trade_type == "futures":
                pnl_pct *= leverage

            # Investment-based P&L
            invested = trade.get("investment_amount", 0)
            if invested and invested > 0:
                invest_pnl = invested * (pnl_pct / 100)
                current_value = invested + invest_pnl
                invest_line = (
                    f"\n💵 Invested: ${invested:,.2f}\n"
                    f"💰 Now worth: <b>${current_value:,.2f}</b>\n"
                )
                pnl_str_fmt = f" (${invest_pnl:+,.2f})"
            else:
                invest_pnl = None
                invest_line = ""
                pnl_str_fmt = ""

            # Standard alert throttle (1% integer milestones)
            last_alert_price = trade.get("last_alert_price") or entry
            last_pnl_pct = ((last_alert_price - entry) / entry * 100) if entry else 0
            if trade_type == "futures":
                last_pnl_pct *= leverage

            loss = abs(pnl_dollars) if pnl_dollars < 0 else 0
            
            last_pnl_dollars = last_alert_price - entry
            was_max_loss = (last_pnl_dollars < 0 and abs(last_pnl_dollars) >= rng)
            was_target_hit = (last_pnl_dollars > 0 and last_pnl_dollars >= rng)

            is_max_loss = (pnl_dollars < 0 and loss >= rng) and not was_max_loss
            is_target_hit = (pnl_dollars > 0 and pnl_dollars >= rng) and not was_target_hit
            
            is_milestone = (int(pnl_pct) != int(last_pnl_pct))

            # Only alert on milestones, target hit, max loss, or trailing stop
            if not (is_milestone or is_target_hit or is_max_loss or is_trailing_stop):
                continue

            # Loss alert: price dropped below entry
            if pnl_dollars < 0:
                if is_max_loss:
                    msg = (
                        f"🔴🔴 <b>{label} LOSS — {symbol}</b>\n\n"
                        f"💰 Entry: ${entry:,.4f}\n"
                        f"📉 Now: ${current_price:,.4f}\n"
                        f"❌ <b>Loss: {pnl_pct:+.1f}%{pnl_str_fmt}</b>\n"
                        f"{invest_line}"
                    )
                    msg += (
                        f"⚠️ Range ${rng:,.4f} — <b>MAX LOSS HIT!</b>\n"
                        f"🔔 Consider closing this trade!\n\n"
                        f"Use /sell {coin_id} to close"
                    )
                else:
                    msg = (
                        f"🔴 <b>{label} LOSS — {symbol}</b>\n\n"
                        f"💰 Entry: ${entry:,.4f}\n"
                        f"📉 Now: ${current_price:,.4f}\n"
                        f"❌ <b>Loss: {pnl_pct:+.1f}%{pnl_str_fmt}</b>\n"
                        f"{invest_line}"
                    )
                    msg += f"📊 Range left: ${rng - loss:,.4f} / ${rng:,.4f}\n"
                    
                    if is_trailing_stop:
                        msg += f"\n⚠️ <b>TRAILING STOP WARNING</b>\nPrice dropped -{trailing_drop_pct:.1f}% from peak (${highest_price:,.4f})."
                await self.telegram.send_message(msg)
                await self.db.update_trade_alert(trade["id"], current_price)
                log(f"📉 Trade loss: {symbol} {pnl_pct:+.1f}%{f' (${invest_pnl:+.2f})' if invest_pnl is not None else ''}")

            # Profit alert: price above entry
            elif pnl_dollars > 0:
                if is_target_hit:
                    # AI quick consensus
                    ai_prediction = ""
                    if self.ai_analyzer and self.ai_analyzer.is_configured():
                        pred = await self.ai_analyzer.analyze_quick_direction(coin_data)
                        if pred:
                            ai_prediction = f"\n\n🤖 <b>AI Prediction:</b>\n{pred}"

                    msg = (
                        f"🟢🟢 <b>{label} TARGET HIT — {symbol}</b> 🎯\n\n"
                        f"💰 Entry: ${entry:,.4f}\n"
                        f"📈 Now: ${current_price:,.4f}\n"
                        f"✅ <b>Profit: {pnl_pct:+.1f}%{pnl_str_fmt}</b>\n"
                        f"{invest_line}"
                    )
                    msg += (
                        f"🎯 Target REACHED!\n"
                        f"💡 Consider taking profits!{ai_prediction}\n\n"
                        f"Use /sell {coin_id} to close"
                    )
                else:
                    msg = (
                        f"🟢 <b>{label} PROFIT — {symbol}</b>\n\n"
                        f"💰 Entry: ${entry:,.4f}\n"
                        f"📈 Now: ${current_price:,.4f}\n"
                        f"✅ <b>Profit: {pnl_pct:+.1f}%{pnl_str_fmt}</b>\n"
                        f"{invest_line}"
                    )
                    msg += f"📊 To target: ${rng - pnl_dollars:,.4f} / ${rng:,.4f}\n"

                    if is_trailing_stop:
                        msg += f"\n⚠️ <b>TRAILING STOP WARNING</b>\nPrice dropped -{trailing_drop_pct:.1f}% from peak (${highest_price:,.4f}). Consider taking profit!"
                await self.telegram.send_message(msg)
                await self.db.update_trade_alert(trade["id"], current_price)
                log(f"📈 Trade profit: {symbol} {pnl_pct:+.1f}%{f' (+${invest_pnl:.2f})' if invest_pnl is not None else ''}")

    async def _execute_auto_trade(self, opp):
        from config import AUTO_TRADE_AMOUNT
        coin_id = opp["coin_id"]
        symbol = opp["symbol"]
        price = opp["price"]
        
        # Prevent opening duplicate auto-trades on the same coin
        active = await self.db.get_active_trades()
        if any(t["coin_id"] == coin_id for t in active):
            await self.telegram.send_message(f"⚠️ Auto-buy for {symbol} skipped: already in an active trade.")
            return

        amount = AUTO_TRADE_AMOUNT
        sl_price, tp_price = self.risk_manager.calculate_sl_tp(price)
        
        await self.db.open_trade(
            coin_id=coin_id,
            symbol=symbol,
            entry_price=price,
            price_range=price * 0.1,  # arbitrary visual range 10%
            trade_type="spot",
            leverage=1,
            investment_amount=amount,
            stop_loss=sl_price,
            take_profit=tp_price
        )
        
        await self.telegram.send_message(
            f"⚡ <b>AUTO-BUY EXECUTED</b> ⚡\n\n"
            f"🪙 <b>{symbol}</b>\n"
            f"💵 Invested: ${amount:,.2f}\n"
            f"💰 Entry: ${price:,.6f}\n"
            f"🛑 SL: ${sl_price:,.6f}\n"
            f"🎯 TP: ${tp_price:,.6f}\n\n"
            "<i>🤖 AI detected Strong BUY. System autonomously opened position.</i>"
        )
        log(f"🤖 Auto-Buy triggered for {symbol} at ${price}")

    # ─── Trending Update ─────────────────────────────────────

    async def _send_trending_update(self):
        trending = await self.coingecko.get_trending()
        if not trending:
            return

        msg = "🔥 <b>Trending Coins Update</b>\n\n"
        for i, coin in enumerate(trending[:7], 1):
            item = coin.get("item", {})
            name = item.get("name", "Unknown")
            symbol = item.get("symbol", "???")
            msg += f"{i}. <b>{name}</b> ({symbol})\n"

        await self.telegram.send_message(msg)


async def main():
    monitor = CryptoMonitor()

    # Handle Ctrl+C
    loop = asyncio.get_event_loop()

    def handle_signal():
        monitor.running = False

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, handle_signal)

    await monitor.start()


if __name__ == "__main__":
    asyncio.run(main())
