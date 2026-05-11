"""
Telegram bot — sends alerts, handles commands, interactive menu.
"""

import logging
import json
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)
from config import (
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID,
    DEFAULT_STOP_LOSS_PCT, DEFAULT_TAKE_PROFIT_PCT,
    BACKTEST_DEFAULT_DAYS, BACKTEST_MAX_DAYS,
    MAX_CONCURRENT_TRADES,
)

logger = logging.getLogger("crypto.telegram")


def format_number(n):
    """Format large numbers nicely."""
    if n is None:
        return "N/A"
    if n >= 1_000_000_000_000:
        return f"${n/1e12:.2f}T"
    if n >= 1_000_000_000:
        return f"${n/1e9:.2f}B"
    if n >= 1_000_000:
        return f"${n/1e6:.1f}M"
    if n >= 1:
        return f"${n:,.2f}"
    if n >= 0.01:
        return f"${n:.4f}"
    if n >= 0.0001:
        return f"${n:.6f}"
    if n > 0:
        # Ultra-small prices: find first non-zero digit and show 2 significant digits
        s = f"{n:.15f}".rstrip('0')
        after_dot = s.split('.')[1] if '.' in s else ''
        leading_zeros = len(after_dot) - len(after_dot.lstrip('0'))
        return f"${n:.{leading_zeros + 2}f}"
    return "$0"


# ─── Coin Icons ──────────────────────────────────────────────
COIN_ICONS = {
    "bitcoin": "₿", "ethereum": "Ξ", "binancecoin": "🔶",
    "solana": "◎", "ripple": "✕", "cardano": "🔵",
    "dogecoin": "🐕", "polkadot": "⬡", "avalanche-2": "🔺",
    "chainlink": "⬡", "polygon-pos": "🟣", "tron": "🔴",
    "litecoin": "Ł", "uniswap": "🦄", "stellar": "✦",
    "near": "Ⓝ", "aptos": "🅰️", "sui": "💧",
    "arbitrum": "🔵", "optimism": "🔴", "injective-protocol": "💉",
    "render-token": "🎨", "fetch-ai": "🤖", "pepe": "🐸",
    "shiba-inu": "🐕‍🦺", "bonk1": "🐶", "floki": "⚡",
    "worldcoin-wld": "🌐", "sei-network": "🌊", "celestia": "🟣",
    "jupiter-exchange-solana": "🪐", "jito-governance-token": "⚡",
    "ondo-finance": "🏦", "ethena": "💎", "mantra-dao": "🕉️",
    "kaspa": "💠", "hedera-hashgraph": "ℏ", "internet-computer": "∞",
    "vechain": "♦️", "filecoin": "📁", "aave": "👻",
    "maker": "Ⓜ️", "thorchain": "⚡", "the-graph": "📊",
    "lido-dao": "🏔️", "rocket-pool": "🚀", "pendle": "📈",
    "matic-network": "🟣", "immutable-x": "🎮", "gala": "🎮",
}


def get_coin_icon(coin_id, symbol=""):
    """Get icon for a coin by ID or symbol."""
    if coin_id in COIN_ICONS:
        return COIN_ICONS[coin_id]
    # Fallback: try matching by common symbol
    sym_map = {"btc": "₿", "eth": "Ξ", "sol": "◎", "xrp": "✕",
               "doge": "🐕", "ada": "🔵", "dot": "⬡", "ltc": "Ł",
               "bnb": "🔶", "link": "⬡", "uni": "🦄", "pepe": "🐸",
               "shib": "🐕‍🦺", "avax": "🔺", "matic": "🟣"}
    return sym_map.get(symbol.lower(), "🪙")


class TelegramBot:

    def __init__(self, analyzer=None, db=None, coingecko=None, ai_analyzer=None, binance=None):
        self.app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
        self.chat_id = TELEGRAM_CHAT_ID
        self.analyzer = analyzer
        self.db = db
        self.coingecko = coingecko
        self.ai_analyzer = ai_analyzer
        self.binance = binance
        self.chart_generator = None
        self.backtester = None
        self.risk_manager = None
        self.smart_alerts_engine = None
        # Alert toggle settings (all ON by default)
        self.alert_settings = {
            "price_alerts": True,
            "volume_alerts": True,
            "momentum_alerts": True,
            "buy_scan": True,
            "whale_alerts": True,
            "trade_monitor": True,  # Always tracks YOUR bought coins
        }
        from config import TRADE_UP_ALERT_INTERVAL_MIN
        self.up_alert_interval = TRADE_UP_ALERT_INTERVAL_MIN  # 0=OFF, else minutes
        self.chat_history = []  # AI chat conversation history
        self._init_new_modules()
        self._setup_handlers()

    def _init_new_modules(self):
        try:
            from chart_generator import ChartGenerator
            self.chart_generator = ChartGenerator()
        except ImportError:
            logger.warning("chart_generator not available")
        try:
            from backtester import Backtester
            self.backtester = Backtester()
        except ImportError:
            logger.warning("backtester not available")
        try:
            from risk_manager import RiskManager
            self.risk_manager = RiskManager(self.db) if self.db else None
        except ImportError:
            logger.warning("risk_manager not available")

    def _setup_handlers(self):
        self.app.add_handler(CommandHandler("start", self.cmd_start))
        self.app.add_handler(CommandHandler("status", self.cmd_status))
        self.app.add_handler(CommandHandler("summary", self.cmd_summary))
        self.app.add_handler(CommandHandler("portfolio", self.cmd_portfolio))
        self.app.add_handler(CommandHandler("add", self.cmd_add))
        self.app.add_handler(CommandHandler("remove", self.cmd_remove))
        self.app.add_handler(CommandHandler("alert", self.cmd_alert))
        self.app.add_handler(CommandHandler("top", self.cmd_top))
        self.app.add_handler(CommandHandler("trending", self.cmd_trending))
        self.app.add_handler(CommandHandler("fear", self.cmd_fear))
        self.app.add_handler(CommandHandler("help", self.cmd_help))
        self.app.add_handler(CommandHandler("ai", self.cmd_ai_analysis))
        self.app.add_handler(CommandHandler("analyze", self.cmd_analyze_coin))
        self.app.add_handler(CommandHandler("scan", self.cmd_scan))
        self.app.add_handler(CommandHandler("buy", self.cmd_buy))
        self.app.add_handler(CommandHandler("short", self.cmd_buy))
        self.app.add_handler(CommandHandler("sell", self.cmd_sell))
        self.app.add_handler(CommandHandler("trades", self.cmd_trades))
        self.app.add_handler(CommandHandler("chart", self.cmd_chart))
        self.app.add_handler(CommandHandler("backtest", self.cmd_backtest))
        self.app.add_handler(CommandHandler("setalert", self.cmd_setalert))
        self.app.add_handler(CommandHandler("myalerts", self.cmd_myalerts))
        self.app.add_handler(CommandHandler("delalert", self.cmd_delalert))
        self.app.add_handler(CommandHandler("risk", self.cmd_risk))
        self.app.add_handler(CommandHandler("pnl", self.cmd_pnl))
        self.app.add_handler(CommandHandler("closeall", self.cmd_closeall))
        self.app.add_handler(CommandHandler("history", self.cmd_history))
        self.app.add_handler(CommandHandler("settings", self.cmd_settings))
        self.app.add_handler(CommandHandler("ai", self.cmd_ai))
        self.app.add_handler(CommandHandler("clear", self.cmd_clear))
        # Inline button callbacks
        self.app.add_handler(CallbackQueryHandler(self.handle_buy_callback, pattern=r"^quickbuy:"))
        self.app.add_handler(CallbackQueryHandler(self.handle_settings_toggle, pattern=r"^toggle:"))
        self.app.add_handler(CallbackQueryHandler(self.handle_up_alert_interval, pattern=r"^upalert:"))
        self.app.add_handler(CallbackQueryHandler(self.handle_action_callback, pattern=r"^(sell|remove):"))
        self.app.add_handler(CallbackQueryHandler(self.handle_cancel_screenshot_trade, pattern=r"^cancel_ss_trade:"))
        # Photo handler — auto-detect trades from screenshots
        self.app.add_handler(MessageHandler(filters.PHOTO, self.handle_photo_message))
        # Text message handler — must be last (catches all non-command text)
        self.app.add_handler(MessageHandler(
            filters.TEXT & ~filters.COMMAND, self.handle_text_message
        ))

    def _auth_check(self, update: Update) -> bool:
        """Return True if the sender is authorized."""
        return update.effective_chat.id == self.chat_id

    # ─── Send Message Helper ────────────────────────────────

    async def send_message(self, text, parse_mode="HTML", reply_markup=None):
        """Send a message to the configured chat."""
        try:
            # Split long messages (Telegram limit: 4096 chars)
            if len(text) > 4000:
                parts = [text[i:i+4000] for i in range(0, len(text), 4000)]
                for i, part in enumerate(parts):
                    markup = reply_markup if i == len(parts) - 1 else None
                    await self.app.bot.send_message(
                        chat_id=self.chat_id,
                        text=part,
                        parse_mode=parse_mode,
                        reply_markup=markup
                    )
            else:
                await self.app.bot.send_message(
                    chat_id=self.chat_id,
                    text=text,
                    parse_mode=parse_mode,
                    reply_markup=reply_markup
                )
        except Exception as e:
            logger.error(f"Failed to send Telegram message: {e}")

    # ─── Alert Message Formatters ────────────────────────────

    async def send_price_alert(self, alert):
        emoji = "🟢" if alert["direction"] == "UP" else "🔴"
        sym = alert['symbol'].upper()
        
        # Format strings directly according to new specs
        change_pct_str = f"{alert.get('pct_change', 0):+.1f}%"
        current_fmt = format_number(alert['new_price'])
        old_fmt = format_number(alert['old_price'])
        chg_24h = f"{alert.get('price_change_24h', 0):+.1f}%"
        vol_fmt = format_number(alert.get('volume', 0))

        # If MCap is 0, try to get it from CoinGecko
        mcap = alert.get('market_cap', 0) or 0
        if mcap <= 0 and self.coingecko:
            try:
                cg_data = await self.coingecko.get_prices([sym.lower()])
                if cg_data:
                    mcap = cg_data[0].get("market_cap", 0) or 0
            except Exception:
                pass

        # Always show MCap
        mcap_fmt = format_number(mcap) if mcap > 0 else "N/A"
        msg = f"{emoji} <b>{sym}/USDT</b> {change_pct_str} | {old_fmt} → {current_fmt} | 📈 24h: {chg_24h} | Vol: {vol_fmt} | MCap: {mcap_fmt}"
        await self.send_message(msg)

    async def send_momentum_alert(self, m):
        """Send compact momentum alert for consistent movers."""
        emoji = "🟢🚀" if "PUMP" in m["direction"] else "🔴📉"
        sym = m["symbol"]
        price_fmt = format_number(m["price"])
        vol_fmt = format_number(m["volume"])
        chg_24h = f"{m.get('change_24h', 0):+.1f}%"
        msg = f"{emoji} <b>{sym}/USDT</b> {m['direction']} | {price_fmt} | Streak: {m['streak']} cycles | 24h: {chg_24h} | Vol: {vol_fmt}"
        await self.send_message(msg)

    async def send_crash_alert(self, crash_signals, market_data, fear_greed, ai_analysis=None):
        msg = "🚨🚨🚨 <b>MARKET CRASH DETECTED!</b> 🚨🚨🚨\n\n"

        for signal in crash_signals:
            if signal["signal"] == "market_cap_drop":
                msg += f"📉 Total Market Cap: <b>{signal['change_pct']:+.1f}%</b> (1h)\n"
            elif signal["signal"] == "cascading_drops":
                msg += f"🔻 <b>{signal['red_count']}/{signal['total']}</b> top coins are RED\n"
                for drop in signal.get("top_drops", []):
                    msg += f"   • {drop['symbol']}: {drop['change']:+.1f}%\n"

        if fear_greed:
            fg_emoji = "😱" if fear_greed["value"] < 25 else "😰" if fear_greed["value"] < 50 else "😐"
            msg += f"\n{fg_emoji} Fear & Greed: <b>{fear_greed['value']}</b> ({fear_greed['classification']})\n"

        msg += "\n⚠️ <i>Stay calm. Don't panic sell. Review positions carefully.</i>"

        if ai_analysis:
            msg += f"\n\n🤖 <b>AI Analysis:</b>\n{ai_analysis}"

        await self.send_message(msg)

    async def send_buy_suggestion(self, opp, ai_analysis=None):
        icon = get_coin_icon(opp.get('coin_id', ''), opp['symbol'])
        msg = (
            f"{icon} 💡 <b>BUY OPPORTUNITY: {opp['name']} ({opp['symbol']}/USDT)</b>\n\n"
            f"💰 Price: {format_number(opp['price'])}\n"
            f"📉 24h Drop: {opp['change_24h']:.1f}%\n"
            f"📊 RSI: {opp.get('rsi', 'N/A')}\n"
            f"📦 Volume: {format_number(opp['volume'])}\n"
            f"🏦 MCap: {format_number(opp['market_cap'])}\n"
            f"⭐ Score: <b>{opp['score']}/10</b>\n\n"
            f"<b>Signals:</b>\n"
        )
        for reason in opp.get("reasons", []):
            msg += f"  {reason}\n"

        if "ai_data" in opp:
            a = opp["ai_data"]
            dir_emoji = "📈" if str(a.get("direction", "LONG")).upper() == "LONG" else "📉"
            msg += (
                f"\n🤖 <b>AI Verdict: {a.get('trade', 'NO')}</b> ({a.get('confidence', '0')} Conf)\n"
                f"{dir_emoji} Direction: {a.get('direction', 'LONG')}\n"
                f"📥 Entry: {a.get('entry', 'N/A')}\n"
                f"🛑 SL: {a.get('stop_loss', 'N/A')} | 🎯 TP: {a.get('tp1', 'N/A')}\n"
                f"👀 Track: {a.get('track', 'NO')}\n"
            )
        elif ai_analysis:
            msg += f"\n🤖 <b>AI Verdict:</b>\n{ai_analysis}\n"

        msg += "\n\n💵 <b>Quick Buy — tap amount to track:</b>"
        msg += "\n⚠️ <i>Not financial advice. DYOR.</i>"

        # Inline buttons for quick buy
        coin_id = opp['coin_id']
        buttons = [
            [
                InlineKeyboardButton("$1", callback_data=f"quickbuy:{coin_id}:1"),
                InlineKeyboardButton("$5", callback_data=f"quickbuy:{coin_id}:5"),
                InlineKeyboardButton("$10", callback_data=f"quickbuy:{coin_id}:10"),
                InlineKeyboardButton("$25", callback_data=f"quickbuy:{coin_id}:25"),
                InlineKeyboardButton("$50", callback_data=f"quickbuy:{coin_id}:50"),
            ]
        ]
        keyboard = InlineKeyboardMarkup(buttons)

        try:
            await self.app.bot.send_message(
                chat_id=self.chat_id,
                text=msg,
                parse_mode="HTML",
                reply_markup=keyboard
            )
        except Exception as e:
            logger.error(f"Failed to send buy suggestion: {e}")
            await self.send_message(msg)

    async def send_volume_spike_alert(self, spike):
        # Determine emoji: 🐸 for meme, 🪙 for normal
        sym = spike.get('symbol', '').upper()
        meme_coins = ["PEPE", "DOGE", "SHIB", "BONK", "FLOKI", "WIF", "BOME", "MEME"]
        coin_emoji = "🐸" if sym in meme_coins else "🪙"
        
        # 🟢 [emoji] SYMBOL (PRICE) | Vol: VALUE | V/M: % | 📈 CHANGE%
        price_fmt = format_number(spike.get('price', 0))
        vol_fmt = format_number(spike.get('volume', 0))
        vm_pct = spike.get('vol_ratio', 0) * 100
        change_24h = f"{spike.get('price_change_24h', 0):+.1f}%"

        msg = f"🟢 {coin_emoji} <b>{sym}/USDT</b> ({price_fmt}) | Vol: {vol_fmt} | V/M: {vm_pct:.2f}% | 📈 {change_24h}"
        await self.send_message(msg)

    async def send_price_target_hit(self, alert_data):
        direction = "⬆️ ABOVE" if alert_data["alert_type"] == "above" else "⬇️ BELOW"
        msg = (
            f"🎯 <b>PRICE TARGET HIT!</b>\n\n"
            f"Coin: {alert_data['coin_id'].upper()}\n"
            f"Direction: {direction}\n"
            f"Target: {format_number(alert_data['target_price'])}\n"
            f"Current: {format_number(alert_data['current_price'])}"
        )
        await self.send_message(msg)

    def get_main_keyboard(self):
        """Return the persistent main menu keyboard."""
        keyboard = [
            [KeyboardButton("📊 Status"), KeyboardButton("📈 Trades")],
            [KeyboardButton("🔍 Scan Market"), KeyboardButton("🤖 AI Overview")],
            [KeyboardButton("⚙️ Settings"), KeyboardButton("ℹ️ Help")]
        ]
        return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, is_persistent=True)

    async def send_startup_message(self):
        msg = (
            "🟢 <b>Assistant Online!</b>\n\n"
            "🤖 AI Chat — just type anything\n"
            "📸 Photo Analysis — send any image\n"
            "📊 Crypto Monitoring — 24/7 active\n"
            f"🧠 AI: {'✅ Ready' if self.ai_analyzer and self.ai_analyzer.is_configured() else '❌ No API keys'}\n\n"
            "📝 /help for all commands"
        )
        await self.send_message(msg, reply_markup=self.get_main_keyboard())

    # ─── Bot Commands ────────────────────────────────────────

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._auth_check(update): return
        await update.message.reply_html(
            "🟢 <b>Hey! I'm your AI Assistant</b>\n\n"
            "I can help you with:\n"
            "• 💬 Chat about anything — just type!\n"
            "• 📸 Analyze photos — send an image\n"
            "• 📊 Crypto monitoring 24/7\n"
            "• 📈 Trade tracking & P&L alerts\n"
            "• 🤖 AI market analysis\n\n"
            "Type /help for all commands",
            reply_markup=self.get_main_keyboard()
        )

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._auth_check(update): return
        msg = (
            "📝 <b>Commands</b>\n\n"
            "💬 <b>Chat:</b>\n"
            "Just type anything — I'll respond!\n"
            "Send a photo — I'll analyze it\n"
            "/clear — Reset chat history\n\n"
            "🔍 <b>Crypto Analysis:</b>\n"
            "/analyze &lt;coin&gt; — Deep analysis + chart\n"
            "/scan — Market scan for opportunities\n"
            "/chart &lt;coin&gt; [days] — Candlestick chart\n"
            "/risk &lt;coin&gt; — Risk score + sizing\n\n"
            "📊 <b>Market:</b>\n"
            "/status /summary /top /trending /fear /ai\n\n"
            "📈 <b>Trades:</b>\n"
            "/buy &lt;coin&gt; &lt;price&gt; [f l10 $amount]\n"
            "/sell &lt;coin&gt; — Close trade\n"
            "/trades — View open trades\n\n"
            "🔔 <b>Smart Alerts:</b>\n"
            "/setalert &lt;coin&gt; &lt;type&gt; &lt;value&gt;\n"
            "/myalerts — View alerts | /delalert &lt;id&gt;\n\n"
            "📊 /backtest &lt;coin&gt; &lt;strategy&gt; [days]\n"
            "/portfolio /add /remove /alert\n\n"
            "💰 <b>P&L:</b>\n"
            "/pnl — Realized P&L | /history\n"
            "/closeall — Close all trades\n\n"
            "⚙️ /settings — Toggle alert types"
        )
        await update.message.reply_html(msg, reply_markup=self.get_main_keyboard())

    async def cmd_settings(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Show alert settings with toggle buttons."""
        if not self._auth_check(update): return
        await update.message.reply_html(
            self._build_settings_message(),
            reply_markup=self._build_settings_keyboard()
        )

    def _build_settings_message(self):
        labels = {
            "price_alerts": "📊 Price Alerts",
            "volume_alerts": "🐋 Volume Spikes",
            "momentum_alerts": "🚀 Momentum Alerts",
            "buy_scan": "💡 Buy Opportunities",
            "whale_alerts": "🐳 Whale Tracker",
            "trade_monitor": "📈 Trade Monitor (your buys)",
        }
        msg = "⚙️ <b>Alert Settings</b>\n\nTap to toggle on/off:\n\n"
        for key, label in labels.items():
            status = "✅ ON" if self.alert_settings.get(key, True) else "❌ OFF"
            msg += f"{label}: <b>{status}</b>\n"

        # UP alert interval display
        if self.up_alert_interval == 0:
            up_str = "❌ OFF"
        else:
            up_str = f"✅ Every {self.up_alert_interval} min"
        msg += f"\n📈 <b>UP Alerts (recovery):</b> {up_str}\n"
        msg += "<i>DOWN alerts always send every 2 min.\nUP alerts = when P&L is improving.</i>"
        return msg

    def _build_settings_keyboard(self):
        labels = {
            "price_alerts": "📊 Price",
            "volume_alerts": "🐋 Volume",
            "momentum_alerts": "🚀 Momentum",
            "buy_scan": "💡 Buy Scan",
            "whale_alerts": "🐳 Whales",
        }
        buttons = []
        row = []
        for key, label in labels.items():
            status = "✅" if self.alert_settings.get(key, True) else "❌"
            row.append(InlineKeyboardButton(f"{status} {label}", callback_data=f"toggle:{key}"))
            if len(row) == 2:
                buttons.append(row)
                row = []
        if row:
            buttons.append(row)

        # UP alert interval row
        intervals = [(0, "OFF"), (2, "2m"), (15, "15m"), (30, "30m"), (60, "60m")]
        up_row = []
        for mins, lbl in intervals:
            sel = "✅" if self.up_alert_interval == mins else "⬜"
            up_row.append(InlineKeyboardButton(f"{sel} {lbl}", callback_data=f"upalert:{mins}"))
        buttons.append([InlineKeyboardButton("── 📈 UP Alert Interval ──", callback_data="noop")])
        buttons.append(up_row)

        return InlineKeyboardMarkup(buttons)

    async def handle_settings_toggle(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle inline button press to toggle an alert setting."""
        query = update.callback_query
        await query.answer()
        key = query.data.replace("toggle:", "")
        if key in self.alert_settings:
            self.alert_settings[key] = not self.alert_settings[key]
            status = "ON ✅" if self.alert_settings[key] else "OFF ❌"
            # Update the message with new settings
            await query.edit_message_text(
                self._build_settings_message(),
                parse_mode="HTML",
                reply_markup=self._build_settings_keyboard()
            )

    async def handle_up_alert_interval(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle UP alert interval button press."""
        query = update.callback_query
        try:
            mins = int(query.data.replace("upalert:", ""))
        except ValueError:
            await query.answer("Invalid")
            return
        self.up_alert_interval = mins
        label = "OFF" if mins == 0 else f"{mins} min"
        await query.answer(f"UP alerts: {label}")
        await query.edit_message_text(
            self._build_settings_message(),
            parse_mode="HTML",
            reply_markup=self._build_settings_keyboard()
        )

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._auth_check(update): return
        await update.message.reply_text("⏳ Fetching prices...")

        data = await self.coingecko.get_prices(
            ["bitcoin", "ethereum", "binancecoin", "solana", "ripple",
             "cardano", "dogecoin", "polkadot", "avalanche-2", "chainlink"]
        )

        if not data:
            await update.message.reply_text("❌ Failed to fetch prices")
            return

        msg = "📊 <b>Market Status</b>\n\n"
        for coin in data:
            symbol = coin.get("symbol", "???").upper()
            coin_id = coin.get("id", "")
            price = coin.get("current_price", 0)
            change = coin.get("price_change_percentage_24h_in_currency", 0) or 0
            icon = get_coin_icon(coin_id, symbol)
            emoji = "🟢" if change >= 0 else "🔴"
            msg += f"{icon} {emoji} <b>{symbol}</b>: {format_number(price)} ({change:+.1f}%)\n"

        await update.message.reply_html(msg)

    async def cmd_summary(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._auth_check(update): return
        await update.message.reply_text("⏳ Generating market summary...")

        data = await self.coingecko.get_prices()
        global_data = await self.coingecko.get_global_data()
        fear_greed = await self.coingecko.get_fear_greed_index()

        if not data:
            await update.message.reply_text("❌ Failed to fetch market data")
            return

        # Basic summary
        btc = next((c for c in data if c["id"] == "bitcoin"), None)
        eth = next((c for c in data if c["id"] == "ethereum"), None)

        msg = "📊 <b>Market Summary</b>\n\n"
        if btc:
            icon_btc = get_coin_icon(btc.get("id", ""), btc.get("symbol", ""))
            msg += f"{icon_btc} BTC: {format_number(btc['current_price'])} ({btc.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}%)\n"
        if eth:
            icon_eth = get_coin_icon(eth.get("id", ""), eth.get("symbol", ""))
            msg += f"{icon_eth} ETH: {format_number(eth['current_price'])} ({eth.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}%)\n"

        if global_data:
            mcap = global_data.get("total_market_cap", {}).get("usd", 0)
            btc_dom = global_data.get("market_cap_percentage", {}).get("btc", 0)
            msg += f"\n🌍 Total MCap: {format_number(mcap)}\n"
            msg += f"₿ BTC Dominance: {btc_dom:.1f}%\n"

        if fear_greed:
            fg_emoji = "😱" if fear_greed["value"] < 25 else "😰" if fear_greed["value"] < 50 else "😐" if fear_greed["value"] < 60 else "😊" if fear_greed["value"] < 75 else "🤑"
            msg += f"\n{fg_emoji} Fear & Greed: <b>{fear_greed['value']}</b> ({fear_greed['classification']})\n"

        # Top gainers/losers
        sorted_data = sorted(data, key=lambda x: x.get("price_change_percentage_24h_in_currency", 0) or 0, reverse=True)
        msg += "\n🏆 <b>Top Gainers (24h):</b>\n"
        for c in sorted_data[:3]:
            icon = get_coin_icon(c.get("id", ""), c.get("symbol", ""))
            msg += f"  {icon} 🟢 {c.get('symbol','').upper()}: {c.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}%\n"

        msg += "\n💀 <b>Top Losers (24h):</b>\n"
        for c in sorted_data[-3:]:
            icon = get_coin_icon(c.get("id", ""), c.get("symbol", ""))
            msg += f"  {icon} 🔴 {c.get('symbol','').upper()}: {c.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}%\n"

        await update.message.reply_html(msg)

        # AI analysis
        if self.ai_analyzer and self.ai_analyzer.is_configured():
            ai = await self.ai_analyzer.analyze_market_overview(data, global_data, fear_greed)
            if ai:
                import html
                await update.message.reply_html(f"🤖 <b>AI Analysis:</b>\n\n{html.escape(ai)}")
            else:
                await update.message.reply_text("❌ AI Analysis failed (Rate limited or API error). Please check console logs.")

    async def cmd_top(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._auth_check(update): return
        data = await self.coingecko.get_prices()
        if not data:
            await update.message.reply_text("❌ Failed to fetch data")
            return

        sorted_data = sorted(data, key=lambda x: x.get("price_change_percentage_24h_in_currency", 0) or 0, reverse=True)

        msg = "🏆 <b>Top 10 Gainers (24h):</b>\n\n"
        for c in sorted_data[:10]:
            change = c.get("price_change_percentage_24h_in_currency", 0) or 0
            icon = get_coin_icon(c.get("id", ""), c.get("symbol", ""))
            msg += f"{icon} 🟢 <b>{c.get('symbol','').upper()}</b>: {format_number(c['current_price'])} ({change:+.1f}%)\n"

        msg += "\n💀 <b>Top 10 Losers (24h):</b>\n\n"
        for c in sorted_data[-10:]:
            change = c.get("price_change_percentage_24h_in_currency", 0) or 0
            icon = get_coin_icon(c.get("id", ""), c.get("symbol", ""))
            msg += f"{icon} 🔴 <b>{c.get('symbol','').upper()}</b>: {format_number(c['current_price'])} ({change:+.1f}%)\n"

        await update.message.reply_html(msg)

    async def cmd_trending(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._auth_check(update): return
        trending = await self.coingecko.get_trending()
        if not trending:
            await update.message.reply_text("❌ Failed to fetch trending")
            return

        msg = "📈 <b>Market Trending</b>\n\n"
        for idx, item in enumerate(trending.get("coins", [])[:10]):
            coin = item["item"]
            symbol = coin["symbol"].upper()
            coin_id = coin.get("id", "")
            icon = get_coin_icon(coin_id, symbol)
            rank = coin.get("market_cap_rank", "?")
            msg += f"{idx+1}. {icon} <b>{symbol}</b> (Rank #{rank})\n"

        await update.message.reply_html(msg)

    async def cmd_fear(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self._auth_check(update): return
        fg = await self.coingecko.get_fear_greed_index()
        if not fg:
            await update.message.reply_text("❌ Failed to fetch Fear & Greed")
            return

        val = fg["value"]
        bar = "█" * (val // 5) + "░" * (20 - val // 5)

        emoji = "😱" if val < 25 else "😰" if val < 50 else "😐" if val < 60 else "😊" if val < 75 else "🤑"

        msg = (
            f"{emoji} <b>Fear & Greed Index</b>\n\n"
            f"Value: <b>{val}</b> ({fg['classification']})\n"
            f"[{bar}]\n\n"
            f"0(Extreme Fear) ←→ 100(Extreme Greed)"
        )
        await update.message.reply_html(msg)

    async def cmd_portfolio(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        portfolio = await self.db.get_portfolio()
        if not portfolio:
            await update.message.reply_html(
                "📂 Portfolio is empty.\n\nUse /add &lt;coin_id&gt; &lt;amount&gt; &lt;buy_price&gt; to add coins."
            )
            return

        coin_ids = [p["coin_id"] for p in portfolio]
        prices_data = await self.coingecko.get_prices(coin_ids)
        price_map = {c["id"]: c["current_price"] for c in (prices_data or []) if c.get("current_price")}

        msg = "📂 <b>Your Portfolio</b>\n\n"
        total_value = 0
        total_invested = 0

        for item in portfolio:
            symbol = item["symbol"].upper()
            amount = item["amount"]
            buy = item.get("buy_price", 0)
            current = price_map.get(item["coin_id"], 0)
            value = amount * current
            invested = amount * buy if buy else 0
            pnl = value - invested
            pnl_pct = (pnl / invested * 100) if invested > 0 else 0

            total_value += value
            total_invested += invested

            emoji = "🟢" if pnl >= 0 else "🔴"
            msg += (
                f"{emoji} <b>{symbol}</b>: {amount:.4f}\n"
                f"   Buy: {format_number(buy)} → Now: {format_number(current)}\n"
                f"   Value: {format_number(value)} (P&L: ${pnl:,.2f} / {pnl_pct:+.1f}%)\n\n"
            )

        total_pnl = total_value - total_invested
        total_pnl_pct = (total_pnl / total_invested * 100) if total_invested > 0 else 0
        msg += (
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"💰 Total Value: <b>{format_number(total_value)}</b>\n"
            f"📊 Total P&L: ${total_pnl:,.2f} ({total_pnl_pct:+.1f}%)"
        )

        await update.message.reply_html(msg)

        # AI portfolio analysis
        if self.ai_analyzer and self.ai_analyzer.is_configured() and portfolio:
            ai = await self.ai_analyzer.analyze_portfolio(portfolio, price_map)
            if ai:
                await update.message.reply_html(f"\n🤖 <b>AI Portfolio Analysis:</b>\n\n{ai}")

    async def cmd_add(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        args = context.args
        if len(args) < 2:
            await update.message.reply_html(
                "Usage: /add &lt;coin_id&gt; &lt;amount&gt; [buy_price]\n"
                "Example: /add bitcoin 0.5 67000"
            )
            return

        coin_id = args[0].lower()
        try:
            amount = float(args[1])
            buy_price = float(args[2]) if len(args) > 2 else 0
        except ValueError:
            await update.message.reply_text("❌ Invalid number format")
            return

        # Verify coin exists
        data = await self.coingecko.get_prices([coin_id])
        if not data:
            await update.message.reply_text(f"❌ Coin '{coin_id}' not found on CoinGecko")
            return

        symbol = data[0].get("symbol", coin_id)
        current_price = data[0].get("current_price", 0)
        if buy_price == 0:
            buy_price = current_price

        await self.db.add_to_portfolio(coin_id, symbol, amount, buy_price)
        await update.message.reply_html(
            f"✅ Added to portfolio:\n"
            f"Coin: <b>{symbol.upper()}</b>\n"
            f"Amount: {amount}\n"
            f"Buy Price: {format_number(buy_price)}\n"
            f"Current: {format_number(current_price)}"
        )

    async def cmd_remove(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not context.args:
            portfolio = await self.db.get_portfolio()
            if not portfolio:
                await update.effective_message.reply_html("📭 Portfolio is empty.")
                return
            buttons = [[InlineKeyboardButton(f"🗑️ Remove {p['symbol'].upper()}", callback_data=f"remove:{p['coin_id']}")] for p in portfolio]
            await update.effective_message.reply_html("Select a coin to remove:", reply_markup=InlineKeyboardMarkup(buttons))
            return

        coin_id = context.args[0].lower()
        await self.db.remove_from_portfolio(coin_id)
        await update.effective_message.reply_text(f"✅ Removed {coin_id} from portfolio")

    async def cmd_alert(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        args = context.args
        if len(args) < 3:
            await update.message.reply_html(
                "Usage: /alert &lt;coin_id&gt; &lt;above/below&gt; &lt;price&gt;\n"
                "Example: /alert bitcoin above 70000"
            )
            return

        coin_id = args[0].lower()
        alert_type = args[1].lower()
        if alert_type not in ("above", "below"):
            await update.message.reply_text("❌ Type must be 'above' or 'below'")
            return

        try:
            target = float(args[2])
        except ValueError:
            await update.message.reply_text("❌ Invalid price")
            return

        await self.db.add_alert(coin_id, alert_type, target)
        emoji = "⬆️" if alert_type == "above" else "⬇️"
        await update.message.reply_html(
            f"✅ Alert set!\n"
            f"{emoji} {coin_id.upper()} goes {alert_type} {format_number(target)}"
        )

    async def cmd_ai_analysis(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.ai_analyzer or not self.ai_analyzer.is_configured():
            await update.message.reply_html(
                "❌ AI not configured.\nSet <code>GROQ_API_KEY</code> in config.py\n"
                "Get free key: https://console.groq.com/keys"
            )
            return

        await update.message.reply_text("🤖 Running AI analysis...")

        data = await self.coingecko.get_prices()
        global_data = await self.coingecko.get_global_data()
        fear_greed = await self.coingecko.get_fear_greed_index()

        ai = await self.ai_analyzer.analyze_market_overview(data, global_data, fear_greed)
        if ai:
            await update.message.reply_html(f"🤖 <b>AI Market Analysis:</b>\n\n{ai}")
        else:
            await update.message.reply_text("❌ AI analysis failed. Try again later.")

    # ─── Quick Buy Callback ──────────────────────────────────

    async def handle_buy_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle inline button press for quick buy from opportunities."""
        query = update.callback_query
        await query.answer()

        if update.effective_chat.id != self.chat_id:
            return

        # Parse callback data: quickbuy:coin_id:amount
        parts = query.data.split(":")
        if len(parts) != 3:
            return

        coin_id = parts[1]
        try:
            amount = float(parts[2])
        except ValueError:
            return

        # Get current price
        data = await self.coingecko.get_prices([coin_id])
        if not data:
            await query.edit_message_text("❌ Failed to get price. Try /buy manually.")
            return

        coin = data[0]
        current_price = coin.get("current_price", 0)
        symbol = coin.get("symbol", "???").upper()
        name = coin.get("name", coin_id)

        if not current_price:
            await query.edit_message_text("❌ Price unavailable. Try /buy manually.")
            return

        # Calculate quantity from investment
        quantity = amount / current_price

        await self.db.open_trade(
            coin_id, coin.get("symbol", coin_id),
            current_price, 0,
            trade_type="spot", investment_amount=amount
        )

        msg = (
            f"✅ <b>Invested ${amount:.0f} in {name} ({symbol})</b>\n\n"
            f"💰 Entry Price: {format_number(current_price)}\n"
            f"📊 Quantity: {quantity:.6f} {symbol}\n"
            f"💵 Invested: <b>${amount:.2f}</b>\n\n"
            f"🔔 You'll get P&L alerts:\n"
            f"  🟢 Profit → shows how much you made\n"
            f"  🔴 Loss → shows how much you lost\n\n"
            f"Use /sell {coin_id} to stop tracking\n"
            f"Use /trades to see all open trades"
        )
        await query.edit_message_text(msg, parse_mode="HTML")

    async def handle_action_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle inline button press for sell / remove."""
        query = update.callback_query
        await query.answer()

        if update.effective_chat.id != self.chat_id:
            return

        parts = query.data.split(":", 1)
        if len(parts) != 2:
            return
        action, coin_id = parts
        
        context.args = [coin_id]
        await query.edit_message_reply_markup(reply_markup=None)
        
        if action == "sell":
            await self.cmd_sell(update, context)
        elif action == "remove":
            await self.cmd_remove(update, context)

    # ─── Trade Commands ──────────────────────────────────────

    async def cmd_buy(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Open a trade: /buy <coin> <entry_price> [futures] [l<leverage>] [$amount]"""
        args = context.args
        if len(args) < 2:
            await update.message.reply_html(
                "📈 <b>Open a Trade:</b>\n\n"
                "<b>Spot trade:</b>\n"
                "/buy &lt;coin&gt; &lt;price&gt;\n\n"
                "<b>Futures trade:</b>\n"
                "/buy &lt;coin&gt; &lt;price&gt; f l10 $6.28\n\n"
                "<b>Examples:</b>\n"
                "/buy eth 2142 — Spot ETH\n"
                "/buy btc 67000 f l20 $50 — 20x Long, $50 margin\n"
                "/short sol 150 l10 $10 — 10x Short, $10 margin\n\n"
                "💡 $amount = your margin to track dollar P&L"
            )
            return

        coin_query = args[0].lower()
        try:
            entry_price = float(args[1])
        except ValueError:
            await update.message.reply_text("❌ Invalid price format")
            return

        trade_type = "spot"
        leverage = None
        direction = "long"
        
        # If command was /short, default to short
        if update.message.text.split()[0].lower() == "/short":
            direction = "short"
            trade_type = "futures"  # shorts are usually futures
            
        extra_args = args[2:]
        for i, arg in enumerate(extra_args):
            arg_lower = arg.lower()
            if arg_lower in ("futures", "future", "f"):
                trade_type = "futures"
                # Support "f 10" or "f l10" implicitly
                if i + 1 < len(extra_args) and extra_args[i+1].isdigit():
                    leverage = int(extra_args[i+1])
            elif arg_lower in ("short", "down"):
                direction = "short"
                trade_type = "futures"
                if i + 1 < len(extra_args) and extra_args[i+1].isdigit():
                    leverage = int(extra_args[i+1])
            elif arg_lower.startswith("l") and len(arg_lower) > 1 and arg_lower[1:].isdigit():
                leverage = int(arg_lower[1:])
                trade_type = "futures"
            elif arg_lower == "l" and i + 1 < len(extra_args) and extra_args[i+1].isdigit():
                leverage = int(extra_args[i+1])
                trade_type = "futures"

        # Parse optional investment/margin amount ($X or bare X as last arg)
        investment_amount = 0
        for arg in reversed(extra_args):
            cleaned = arg.lstrip("$")
            try:
                val = float(cleaned)
                # Skip if this was already consumed as leverage
                if val == leverage:
                    continue
                investment_amount = val
                break
            except ValueError:
                continue

        if trade_type == "futures" and leverage is None:
            from config import FUTURES_LEVERAGE
            leverage = FUTURES_LEVERAGE
        elif leverage is None:
            leverage = 1

        # Search for the coin
        search = await self.coingecko.search_coin(coin_query)
        if not search:
            await update.message.reply_text(f"❌ Coin '{coin_query}' not found")
            return

        coin_id = search["id"]
        symbol = search.get("symbol", coin_query).upper()
        name = search.get("name", coin_query)

        # Get current price
        data = await self.coingecko.get_prices([coin_id])
        current_price = data[0].get("current_price", 0) if data else 0

        # Fat-Finger Warning (soft check — prices move, trades can be registered late)
        if current_price > 0 and abs(current_price - entry_price) / current_price > 0.5:
            await update.message.reply_html(
                f"⚠️ <b>Warning:</b> Your entry price (${entry_price}) is >50% away from the current market price (${current_price}).\n"
                f"<i>Make sure you entered the correct price.</i>\n\n"
                f"✅ Trade will still be registered with your entry price."
            )

        # Open trade
        await self.db.open_trade(
            coin_id, search.get("symbol", coin_query), entry_price, 0,
            trade_type, leverage=leverage, direction=direction,
            investment_amount=investment_amount
        )

        dir_label = "⬇️ SHORT" if direction == "short" else "⬆️ LONG"
        label = f"⚡ FUTURES ({leverage}x) {dir_label}" if trade_type == "futures" else "📈 SPOT"
        
        pnl_pct = 0
        if current_price and entry_price:
            pnl_raw = (entry_price - current_price) if direction == "short" else (current_price - entry_price)
            pnl_pct = (pnl_raw / entry_price * 100)
            if trade_type == "futures":
                pnl_pct *= leverage
        
        pnl_emoji = "🟢" if pnl_pct >= 0 else "🔴"

        dir_short = "S" if direction == "short" else "L"
        compact_label = f"⚡F({leverage}x){dir_short}" if trade_type == "futures" else "📈S"

        msg = (
            f"✅ <b>{compact_label} Trade Opened — {name} ({symbol}/USDT)</b>\n\n"
            f"   Entry: <b>${entry_price:,.2f}</b>\n"
        )
        if current_price:
            msg += f"   {pnl_emoji} Now: ${current_price:,.2f} | P&L: <b>{pnl_pct:+.1f}%</b>\n"

        msg += (
            f"\n🔔 You'll get live P&L alerts every 2 min\n"
            f"💡 Use /sell {coin_id} when you close the trade"
        )

        await update.message.reply_html(msg)

        # AI direction prediction
        if self.ai_analyzer and self.ai_analyzer.is_configured() and data:
            chart_data = await self.coingecko.get_coin_chart(coin_id, days=1)
            from analyzer import Analyzer
            rsi = Analyzer.calculate_rsi(chart_data) if chart_data else None
            ai = await self.ai_analyzer.analyze_specific_coin(data[0], chart_data, rsi)
            if ai:
                await update.message.reply_html(f"🤖 <b>AI Direction — {symbol}:</b>\n\n{ai}")

    async def cmd_sell(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Close a trade: /sell <coin>"""
        if not context.args:
            trades = await self.db.get_active_trades()
            if not trades:
                await update.effective_message.reply_html("📭 No active trades to sell.")
                return
            buttons = [[InlineKeyboardButton(f"🛑 Close {t['symbol'].upper()}", callback_data=f"sell:{t['coin_id']}")] for t in trades]
            await update.effective_message.reply_html("Select a trade to close:", reply_markup=InlineKeyboardMarkup(buttons))
            return

        coin_query = context.args[0].lower()

        # Search for the coin
        search = await self.coingecko.search_coin(coin_query)
        coin_id = search["id"] if search else coin_query
        symbol = search.get("symbol", coin_query).upper() if search else coin_query.upper()

        # Get current price for final P&L
        trades = await self.db.get_active_trades()
        trade = next((t for t in trades if t["coin_id"] == coin_id), None)

        if not trade:
            await update.effective_message.reply_text(f"❌ No active trade found for {symbol}")
            return

        # Get final price
        data = await self.coingecko.get_prices([coin_id])
        current_price = data[0].get("current_price", 0) if data else 0
        entry = trade["entry_price"]
        direction = trade.get("direction", "long")
        
        pnl = (entry - current_price) if direction == "short" else (current_price - entry) if current_price else 0
        pnl_pct = (pnl / entry * 100) if entry else 0
        
        trade_type = trade.get("trade_type", "spot")
        leverage = trade.get("leverage", 1)
        dir_label = "⬇️ SHORT" if direction == "short" else "⬆️ LONG"
        label = f"⚡ FUTURES ({leverage}x) {dir_label}" if trade_type == "futures" else "📈 SPOT"

        if trade_type == "futures":
            pnl_pct *= leverage

        invest_amt = trade.get("amount_invested")
        if invest_amt:
            pnl_dollars = invest_amt * (pnl_pct / 100)
            pnl_str = f"${abs(pnl_dollars):,.2f}"
        else:
            pnl_dollars = pnl
            pnl_str = f"${abs(pnl_dollars):,.4f} per coin"

        # Close trade
        await self.db.close_trade(coin_id, exit_price=current_price)

        if pnl >= 0:
            emoji = "🟢"
            result = "PROFIT"
        else:
            emoji = "🔴"
            result = "LOSS"

        msg = (
            f"✅ <b>{label} Trade Closed — {symbol}</b>\n\n"
            f"💰 Entry: ${entry:,.4f}\n"
            f"💰 Exit: ${current_price:,.4f}\n"
            f"{emoji} <b>Result: {result} {pnl_str} ({pnl_pct:+.1f}%)</b>\n\n"
            f"🔕 Alerts stopped for this trade."
        )
        await update.effective_message.reply_html(msg)

    async def cmd_trades(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Show all open trades with current P&L."""
        trades = await self.db.get_active_trades()
        if not trades:
            await update.message.reply_html(
                "📈 No active trades.\n\n"
                "Open one with:\n"
                "/buy &lt;coin&gt; &lt;price&gt;\n"
                "/buy &lt;coin&gt; &lt;price&gt; f l10 $amount"
            )
            return

        # Fetch current prices for all traded coins
        coin_ids = list(set(t["coin_id"] for t in trades))
        prices_data = await self.coingecko.get_prices(coin_ids)
        price_map = {c["id"]: c["current_price"] for c in (prices_data or []) if c.get("current_price")}

        msg = "📈 <b>Active Trades</b>\n\n"
        total_pnl = 0

        for trade in trades:
            coin_id = trade["coin_id"]
            symbol = trade["symbol"].upper()
            entry = trade["entry_price"]
            direction = trade.get("direction", "long")
            trade_type = trade.get("trade_type", "spot")
            current = price_map.get(coin_id, 0)

            if current:
                pnl = (entry - current) if direction == "short" else (current - entry)
                pnl_pct = (pnl / entry * 100) if entry else 0
                trade_type = trade.get("trade_type", "spot")
                leverage = trade.get("leverage", 1)

                if trade_type == "futures":
                    pnl_pct *= leverage

                invest_amt = trade.get("amount_invested")
                if invest_amt:
                    pnl_dollars = invest_amt * (pnl_pct / 100)
                    total_pnl += pnl_dollars
                    pnl_text = f"{pnl_pct:+.1f}% (${pnl_dollars:+,.2f})"
                else:
                    total_pnl += 0  # Cannot reliably track total without investments
                    pnl_text = f"{pnl_pct:+.1f}%"
                emoji = "🟢" if pnl >= 0 else "🔴"
            else:
                emoji = "❓"
                pnl_text = "N/A"

            dir_label = "S" if direction == "short" else "L"
            label = f"⚡F({leverage}x){dir_label}" if trade_type == "futures" else "📈S"
            
            # Fetch AI from shared memory cache
            ai_str = ""
            if hasattr(self, "trade_ai_cache"):
                cache = self.trade_ai_cache.get(coin_id)
                if cache and cache.get("pred"):
                    ai_str = f" | 🤖 AI: {cache['pred']}"

            msg += (
                f"{emoji} {label} <b>{symbol}/USDT</b>\n"
                f"   Entry: ${entry:,.4f} | Now: ${current:,.4f}\n"
                f"   P&L: <b>{pnl_text}</b>{ai_str}\n\n"
            )

        total_emoji = "🟢" if total_pnl >= 0 else "🔴"
        msg += (
            f"────────────────────\n"
            f"{total_emoji} Total Tracked P&L: <b>${total_pnl:+,.2f}</b>\n"
            f"<i>(Only includes trades with an investment amount)</i>"
        )
        await update.message.reply_html(msg)

    # ─── Coin Analysis (message + command) ───────────────────

    async def _analyze_coin(self, coin_query, reply_func):
        """Core coin analysis logic — used by both /analyze and text messages."""
        await reply_func(f"🔍 Analyzing <b>{coin_query}</b>...")

        # 1. Search for the coin on CoinGecko
        search_result = await self.coingecko.search_coin(coin_query)
        if not search_result:
            await reply_func(
                f"❌ Coin '<b>{coin_query}</b>' not found.\n\n"
                "💡 Try the full name (e.g. 'solana') or symbol (e.g. 'SOL').",
            )
            return

        coin_id = search_result["id"]
        coin_name = search_result["name"]
        coin_symbol = search_result.get("symbol", "???").upper()

        # 2. Fetch market data
        market_data = await self.coingecko.get_prices([coin_id])
        if not market_data:
            await reply_func(f"❌ Could not fetch data for {coin_name}. Try again later.")
            return

        coin = market_data[0]
        price = coin.get("current_price", 0)
        change_1h = coin.get("price_change_percentage_1h_in_currency", 0) or 0
        change_24h = coin.get("price_change_percentage_24h_in_currency", 0) or 0
        change_7d = coin.get("price_change_percentage_7d_in_currency", 0) or 0
        high_24h = coin.get("high_24h", 0)
        low_24h = coin.get("low_24h", 0)
        volume = coin.get("total_volume", 0)
        mcap = coin.get("market_cap", 0)
        ath = coin.get("ath", 0)
        ath_change = coin.get("ath_change_percentage", 0) or 0
        rank = coin.get("market_cap_rank", "N/A")

        # 3. Fetch chart data & calculate RSI
        chart_data = await self.coingecko.get_coin_chart(coin_id, days=14)
        rsi = None
        if chart_data:
            from analyzer import Analyzer
            rsi = Analyzer.calculate_rsi(chart_data)

        # 4. Build data summary message
        trend_1h = "🟢" if change_1h >= 0 else "🔴"
        trend_24h = "🟢" if change_24h >= 0 else "🔴"
        trend_7d = "🟢" if change_7d >= 0 else "🔴"

        rsi_text = "N/A"
        rsi_signal = ""
        if rsi is not None:
            if rsi < 30:
                rsi_text = f"<b>{rsi}</b>"
                rsi_signal = " (⚡ OVERSOLD)"
            elif rsi > 70:
                rsi_text = f"<b>{rsi}</b>"
                rsi_signal = " (🔥 OVERBOUGHT)"
            else:
                rsi_text = f"{rsi}"
                rsi_signal = " (Neutral)"

        icon = get_coin_icon(coin_id, coin_symbol)
        msg = (
            f"🔎 <b>Deep Analysis: {icon} {coin_name} ({coin_symbol})</b>\n"
            f"📊 Rank: #{rank}\n\n"
            f"💰 <b>Price: {format_number(price)}</b>\n"
            f"{trend_1h} 1h: {change_1h:+.2f}%\n"
            f"{trend_24h} 24h: {change_24h:+.2f}%\n"
            f"{trend_7d} 7d: {change_7d:+.2f}%\n\n"
            f"🔝 24h High: {format_number(high_24h)}\n"
            f"🔻 24h Low: {format_number(low_24h)}\n"
            f"🏆 ATH: {format_number(ath)} ({ath_change:+.1f}%)\n\n"
            f"🏦 Market Cap: {format_number(mcap)}\n"
            f"📦 Volume (24h): {format_number(volume)}\n"
            f"📊 Vol/MCap: {(volume/mcap*100) if mcap else 0:.2f}%\n\n"
            f"📊 <b>RSI(14): {rsi_text}{rsi_signal}</b>"
        )

        # 4b. Profit label
        label, score, label_reasons = Analyzer.calculate_profit_label(
            coin, rsi=rsi, chart_prices=chart_data
        )
        msg += f"\n\n🏷️ <b>Profit Signal: {label} ({score}/10)</b>"
        if label_reasons:
            for r in label_reasons[:4]:
                msg += f"\n  {r}"

        await reply_func(msg)

        # 5. Send chart image
        if self.chart_generator and chart_data:
            try:
                ohlcv = await self.coingecko.get_coin_ohlc(coin_id, days=14)
                if ohlcv:
                    rsi_series = self.chart_generator.calculate_rsi_series(
                        [p[4] for p in ohlcv] if ohlcv else []
                    )
                    chart_path = self.chart_generator.generate_candlestick(
                        ohlcv, coin_symbol, coin_name, days=14,
                        sma_periods=[20, 50], rsi_data=rsi_series
                    )
                    if chart_path:
                        await self._send_photo(chart_path)
            except Exception as e:
                logger.error(f"Chart generation failed: {e}")

        # 6. AI deep analysis
        if self.ai_analyzer and self.ai_analyzer.is_configured():
            ai = await self.ai_analyzer.analyze_specific_coin(coin, chart_data, rsi)
            if ai:
                import html
                await reply_func(f"🤖 <b>AI Analysis — {coin_symbol}:</b>\n\n{html.escape(ai)}")
            else:
                await reply_func("❌ AI Analysis failed (Model not found, rate limit, or API error). Please check the console logs.")
        else:
            await reply_func(
                "💡 Set GROQ_API_KEY in config.py for AI-powered insights!\n"
                "Get free key: https://console.groq.com/keys"
            )

    async def cmd_scan(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/scan — Force an immediate market scan for buy opportunities."""
        if not self._auth_check(update): return
        
        # Use Binance for speed (all coins in 1 request), fallback to CoinGecko
        if self.binance:
            await update.message.reply_text("🔎 Scanning ALL")
            market_data = await self.binance.get_top_coins(500)
        else:
            await update.message.reply_text("🔎 Scanning top 250 coins for Buy Opportunities...")
            market_data = await self.coingecko.get_top_coins(250)
        from analyzer import Analyzer
        analyzer = Analyzer(self.db)
        
        opps = await analyzer.find_buy_opportunities(
            market_data, self.coingecko, force_scan=True
        )
        
        is_fallback = False
        if not opps:
            # Fallback to high volume movers to force AI analysis
            opps = analyzer.get_fallback_opportunities(market_data)
            is_fallback = True
            
        if not opps:
            await update.message.reply_text(
                "❌ No algorithmic buy opportunities found right now.\n\n"
                "<i>(No coins meet the strict volatility, volume, and momentum thresholds for a safe entry.)</i>",
                parse_mode="HTML"
            )
            return
            
        active_trades = await self.db.get_active_trades()
        active_symbols = [t.get("symbol", "").lower() for t in active_trades]
        
        if not hasattr(self, 'scan_history'):
            self.scan_history = {}
            
        now = __import__('time').time()
        
        best_opp = None
        for opp in opps:
            sym = opp['symbol'].lower()
            if sym in active_symbols:
                continue
                
            # 4 hour cooldown per scanned coin to prevent spam
            if now - self.scan_history.get(sym, 0) < 14400:
                continue
                
            best_opp = opp
            self.scan_history[sym] = now
            break
            
        if not best_opp:
            await update.message.reply_text(
                "❌ All top opportunities are already in active trades or were recently scanned.",
                parse_mode="HTML"
            )
            return

        symbol = best_opp['symbol']
        reasons = ", ".join(best_opp['reasons'])
        
        await update.message.reply_html(
            f"🎯 <b>TOP OPPORTUNITY FOUND: {symbol.upper()}/USDT</b>\n"
            f"<i>Reasons: {reasons}</i>\n\n"
            f"🚀 Initiating ONE-BY-ONE deep consensus analysis across ALL AI models (with Google Search enabled)..."
        )
        
        # Directly leverage the deep consensus command
        async def reply(text):
            await update.message.reply_html(text)
            
        await self._analyze_coin(symbol, reply)

    async def cmd_analyze_coin(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /analyze <coin> command."""
        if not context.args:
            await update.message.reply_html(
                "Usage: /analyze &lt;coin&gt;\n"
                "Example: /analyze solana\n\n"
                "💡 Or just type the coin name directly!"
            )
            return

        query = " ".join(context.args).strip()
        async def reply(text):
            await update.message.reply_html(text)
        await self._analyze_coin(query, reply)

    async def handle_text_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle any text message — default to AI chat, keyboard buttons still work."""
        if not self._auth_check(update):
            return
        text = update.message.text.strip()
        if not text:
            return
            
        # Handle persistent keyboard buttons
        if text == "📊 Status":
            await self.cmd_status(update, context)
            return
        elif text == "📈 Trades":
            await self.cmd_trades(update, context)
            return
        elif text == "🔍 Scan Market":
            await self.cmd_scan(update, context)
            return
        elif text == "🤖 AI Overview":
            await self.cmd_summary(update, context)
            return
        elif text == "ℹ️ Help":
            await self.cmd_help(update, context)
            return
        elif text == "⚙️ Settings":
            await self.cmd_settings(update, context)
            return

        # Everything else goes to AI chat
        if not self.ai_analyzer or not self.ai_analyzer.is_configured():
            await update.message.reply_text(
                "❌ No AI API keys configured.\n"
                "Set GROQ_API_KEY or other AI keys in .env"
            )
            return

        await update.message.reply_text("🤖 Thinking...")

        # Add user message to history
        self.chat_history.append({"role": "user", "content": text})

        # Keep history to last 20 messages
        if len(self.chat_history) > 20:
            self.chat_history = self.chat_history[-20:]

        # Query AI with conversation history
        response = await self.ai_analyzer.chat(self.chat_history)

        if response:
            self.chat_history.append({"role": "assistant", "content": response})
            if len(response) > 4000:
                for i in range(0, len(response), 4000):
                    await update.message.reply_text(response[i:i+4000])
            else:
                await update.message.reply_text(f"🤖 {response}")
        else:
            self.chat_history.pop()
            await update.message.reply_text(
                "❌ AI is unavailable right now. Try again in a minute."
            )

    # ─── Photo Sending Helper ────────────────────────────────

    async def _send_photo(self, photo_path, caption=None):
        """Send a photo to the configured chat."""
        try:
            with open(photo_path, 'rb') as photo:
                await self.app.bot.send_photo(
                    chat_id=self.chat_id, photo=photo,
                    caption=caption, parse_mode="HTML"
                )
        except Exception as e:
            logger.error(f"Failed to send photo: {e}")

    # ─── AI Chat Commands ────────────────────────────────────

    async def cmd_ai(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/ai <message> — Chat with AI about crypto or anything."""
        if not self._auth_check(update):
            return

        if not context.args:
            await update.message.reply_html(
                "🤖 <b>AI Chat</b>\n\n"
                "<b>Usage:</b>\n"
                "/ai <your question>\n"
                "Or just type: <code>ai your question</code>\n\n"
                "<b>Examples:</b>\n"
                "/ai is ETH a good buy right now?\n"
                "/ai explain RSI in simple terms\n"
                "/ai what's the best DCA strategy?\n\n"
                "💬 Conversation memory is kept until /clear\n"
                "🗑️ Use /clear to reset chat history"
            )
            return

        if not self.ai_analyzer or not self.ai_analyzer.is_configured():
            await update.message.reply_text(
                "❌ No AI API keys configured.\n"
                "Set GROQ_API_KEY or other AI keys in .env"
            )
            return

        user_msg = " ".join(context.args).strip()
        await update.message.reply_text("🤖 Thinking...")

        # Add user message to history
        self.chat_history.append({"role": "user", "content": user_msg})

        # Keep history to last 20 messages to stay within token limits
        if len(self.chat_history) > 20:
            self.chat_history = self.chat_history[-20:]

        # Query AI with full conversation history
        response = await self.ai_analyzer.chat(self.chat_history)

        if response:
            # Add assistant response to history
            self.chat_history.append({"role": "assistant", "content": response})

            # Telegram max message is 4096 chars
            if len(response) > 4000:
                # Split into chunks
                for i in range(0, len(response), 4000):
                    chunk = response[i:i+4000]
                    await update.message.reply_text(chunk)
            else:
                await update.message.reply_text(f"🤖 {response}")
        else:
            # Remove the failed user message from history
            self.chat_history.pop()
            await update.message.reply_text(
                "❌ AI is unavailable right now (all providers failed or rate limited).\n"
                "Try again in a minute."
            )

    async def cmd_clear(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/clear — Clear AI chat history."""
        if not self._auth_check(update):
            return
        self.chat_history.clear()
        await update.message.reply_text("🗑️ Chat history cleared. Starting fresh!")

    # ─── /chart Command ──────────────────────────────────────

    async def cmd_chart(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/chart <coin> [days] — Send candlestick chart with indicators."""
        if not self.chart_generator:
            await update.message.reply_text("❌ Chart module not available.")
            return
        if not context.args:
            await update.message.reply_html(
                "Usage: /chart &lt;coin&gt; [days]\nExample: /chart bitcoin 7"
            )
            return

        coin_query = context.args[0].lower()
        days = int(context.args[1]) if len(context.args) > 1 else 7
        days = max(1, min(365, days))

        await update.message.reply_text(f"📊 Generating {days}-day chart...")

        search = await self.coingecko.search_coin(coin_query)
        if not search:
            await update.message.reply_text(f"❌ Coin '{coin_query}' not found")
            return

        coin_id = search["id"]
        symbol = search.get("symbol", coin_query).upper()
        name = search.get("name", coin_query)

        ohlcv = await self.coingecko.get_coin_ohlc(coin_id, days=days)
        if not ohlcv or len(ohlcv) < 5:
            await update.message.reply_text("❌ Not enough data for chart")
            return

        closes = [p[4] for p in ohlcv]
        rsi_series = self.chart_generator.calculate_rsi_series(closes)

        chart_path = self.chart_generator.generate_candlestick(
            ohlcv, symbol, name, days=days,
            sma_periods=[20, 50] if len(ohlcv) >= 50 else [20] if len(ohlcv) >= 20 else None,
            rsi_data=rsi_series if rsi_series else None,
        )

        if chart_path:
            with open(chart_path, 'rb') as photo:
                await update.message.reply_photo(photo=photo)
        else:
            await update.message.reply_text("❌ Chart generation failed")

    # ─── /backtest Command ───────────────────────────────────

    async def cmd_backtest(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/backtest <coin> <strategy> [days] — Backtest a strategy."""
        if not self.backtester:
            await update.message.reply_text("❌ Backtest module not available.")
            return
        if len(context.args) < 2:
            strategies = "\n".join(f"  <b>{k}</b>: {v}" for k, v in self.backtester.STRATEGIES.items())
            await update.message.reply_html(
                f"Usage: /backtest &lt;coin&gt; &lt;strategy&gt; [days]\n\n"
                f"<b>Strategies:</b>\n{strategies}\n\n"
                f"Example: /backtest bitcoin rsi 30"
            )
            return

        coin_query = context.args[0].lower()
        strategy = context.args[1].lower()
        days = int(context.args[2]) if len(context.args) > 2 else BACKTEST_DEFAULT_DAYS
        days = max(7, min(BACKTEST_MAX_DAYS, days))

        if strategy not in self.backtester.STRATEGIES:
            await update.message.reply_text(f"❌ Unknown strategy. Use: {', '.join(self.backtester.STRATEGIES.keys())}")
            return

        await update.message.reply_text(f"📊 Backtesting {strategy} on {coin_query} ({days} days)...")

        search = await self.coingecko.search_coin(coin_query)
        if not search:
            await update.message.reply_text(f"❌ Coin '{coin_query}' not found")
            return

        coin_id = search["id"]
        symbol = search.get("symbol", coin_query).upper()
        name = search.get("name", coin_query)

        chart_data = await self.coingecko.get_coin_chart(coin_id, days=days)
        if not chart_data or len(chart_data) < 20:
            await update.message.reply_text("❌ Not enough historical data")
            return

        if strategy == "rsi":
            result = self.backtester.run_rsi_strategy(chart_data)
        elif strategy == "ma":
            result = self.backtester.run_ma_strategy(chart_data)
        elif strategy == "volume":
            ohlcv = await self.coingecko.get_coin_ohlc(coin_id, days=days)
            volumes = [p[5] for p in ohlcv] if ohlcv and len(ohlcv[0]) > 5 else []
            if not volumes:
                await update.message.reply_text("❌ No volume data for this strategy")
                return
            result = self.backtester.run_volume_strategy(chart_data[:len(volumes)], volumes)
        else:
            result = {"error": "Unknown strategy"}

        msg = self.backtester.format_result(result, name, symbol, days)
        await update.message.reply_html(msg)

        if self.db and "error" not in result:
            await self.db.save_backtest(coin_id, strategy, days, json.dumps(result))

    # ─── /setalert Command ───────────────────────────────────

    async def cmd_setalert(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/setalert <coin> <type> <value> — Set a smart alert."""
        if len(context.args) < 3:
            await update.message.reply_html(
                "🔔 <b>Set Smart Alert:</b>\n\n"
                "<b>Types:</b>\n"
                "  price_above / price_below — Price threshold\n"
                "  rsi_oversold / rsi_overbought — RSI level\n"
                "  volume_spike — Volume multiplier (e.g. 3 = 3x avg)\n"
                "  ma_cross — MA crossover (fast,slow periods)\n\n"
                "<b>Examples:</b>\n"
                "/setalert bitcoin price_above 70000\n"
                "/setalert solana rsi_oversold 25\n"
                "/setalert ethereum volume_spike 3"
            )
            return

        coin_query = context.args[0].lower()
        alert_type = context.args[1].lower()
        try:
            threshold = float(context.args[2])
        except ValueError:
            await update.message.reply_text("❌ Invalid threshold value")
            return

        from smart_alerts import SmartAlerts, VALID_ALERT_TYPES
        if alert_type not in VALID_ALERT_TYPES:
            await update.message.reply_text(f"❌ Invalid type. Use: {', '.join(VALID_ALERT_TYPES)}")
            return

        search = await self.coingecko.search_coin(coin_query)
        if not search:
            await update.message.reply_text(f"❌ Coin '{coin_query}' not found")
            return

        coin_id = search["id"]
        symbol = search.get("symbol", coin_query).upper()
        extra = context.args[3] if len(context.args) > 3 else ""

        await self.db.add_smart_alert(coin_id, alert_type, threshold, extra)
        await update.message.reply_html(
            f"✅ Alert set!\n"
            f"🪙 {symbol} — {alert_type.replace('_', ' ').title()}: {threshold}\n"
            f"Use /myalerts to view all alerts"
        )

    # ─── /myalerts Command ───────────────────────────────────

    async def cmd_myalerts(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/myalerts — View active smart alerts."""
        alerts = await self.db.get_active_smart_alerts()
        from smart_alerts import SmartAlerts
        msg = SmartAlerts.format_alert_list(alerts)
        await update.message.reply_html(msg)

    # ─── /delalert Command ───────────────────────────────────

    async def cmd_delalert(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/delalert <id> — Delete a smart alert."""
        if not context.args:
            await update.message.reply_html("Usage: /delalert &lt;id&gt;")
            return
        try:
            alert_id = int(context.args[0])
        except ValueError:
            await update.message.reply_text("❌ Invalid alert ID")
            return
        await self.db.delete_smart_alert(alert_id)
        await update.message.reply_text(f"✅ Alert #{alert_id} deleted")

    # ─── /risk Command ───────────────────────────────────────

    async def cmd_risk(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/risk <coin> — Risk analysis + position sizing."""
        if not self._auth_check(update): return
        if not self.risk_manager:
            await update.message.reply_text("❌ Risk module not available.")
            return
        if not context.args:
            await update.message.reply_html("Usage: /risk &lt;coin&gt;\nExample: /risk solana")
            return

        coin_query = context.args[0].lower()
        await update.message.reply_text(f"🛡️ Analyzing risk for {coin_query}...")

        search = await self.coingecko.search_coin(coin_query)
        if not search:
            await update.message.reply_text(f"❌ Coin '{coin_query}' not found")
            return

        coin_id = search["id"]
        data = await self.coingecko.get_prices([coin_id])
        if not data:
            await update.message.reply_text("❌ Failed to fetch data")
            return

        coin = data[0]
        chart_data = await self.coingecko.get_coin_chart(coin_id, days=14)
        from analyzer import Analyzer
        rsi = Analyzer.calculate_rsi(chart_data) if chart_data else None

        risk_result = self.risk_manager.calculate_risk_score(coin, rsi)

        # Position sizing based on portfolio value
        portfolio = await self.db.get_portfolio() if self.db else []
        portfolio_value = 1000  # default
        if portfolio:
            price_map = {c["id"]: c.get("current_price", 0) for c in data}
            portfolio_value = sum(
                p["amount"] * price_map.get(p["coin_id"], 0) for p in portfolio
            ) or 1000

        price = coin.get("current_price", 0)
        sl_price, tp_price = self.risk_manager.calculate_sl_tp(price)
        position_info = self.risk_manager.calculate_position_size(
            portfolio_value, price, sl_price
        )

        msg = self.risk_manager.format_risk_analysis(coin, risk_result, position_info)
        await update.message.reply_html(msg)

    # ─── /pnl Command ────────────────────────────────────────

    async def cmd_pnl(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/pnl — Show total realized P&L from all closed trades."""
        if not self._auth_check(update): return
        if not self.db:
            await update.message.reply_text("❌ Database not available.")
            return

        closed = await self.db.get_closed_trades()
        if not closed:
            await update.message.reply_text("📭 No closed trades yet.")
            return

        total_pnl = 0
        wins = 0
        losses = 0
        details = []
        for t in closed:
            entry = t.get("entry_price", 0)
            exit_p = t.get("exit_price", 0)
            direction = t.get("direction", "long")
            leverage = t.get("leverage", 1)
            invest = t.get("amount_invested")

            if direction == "short":
                pnl_pct = (entry - exit_p) / entry * 100 * leverage if entry else 0
            else:
                pnl_pct = (exit_p - entry) / entry * 100 * leverage if entry else 0

            pnl_dollar = invest * (pnl_pct / 100) if invest else 0
            total_pnl += pnl_dollar
            if pnl_pct > 0:
                wins += 1
            else:
                losses += 1

            sym = t.get("symbol", "???").upper()
            dir_icon = "⬇️" if direction == "short" else "⬆️"
            pnl_icon = "🟢" if pnl_pct > 0 else "🔴"
            details.append(f"{pnl_icon} {dir_icon} {sym}: {pnl_pct:+.1f}% (${pnl_dollar:+,.2f})")

        total_trades = wins + losses
        win_rate = (wins / total_trades * 100) if total_trades else 0
        pnl_emoji = "🟢" if total_pnl >= 0 else "🔴"

        msg = (
            f"💰 <b>Realized P&L Summary</b>\n\n"
            f"{pnl_emoji} Total P&L: <b>${total_pnl:+,.2f}</b>\n"
            f"📊 Win Rate: <b>{win_rate:.0f}%</b> ({wins}W / {losses}L)\n"
            f"📈 Total Trades: {total_trades}\n\n"
            f"<b>Recent Trades:</b>\n"
        )
        for d in details[-10:]:
            msg += f"  {d}\n"

        await update.message.reply_html(msg)

    # ─── /closeall Command ───────────────────────────────────

    async def cmd_closeall(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/closeall — Close ALL active trades immediately."""
        if not self._auth_check(update): return
        if not self.db:
            await update.message.reply_text("❌ Database not available.")
            return

        active = await self.db.get_active_trades()
        if not active:
            await update.message.reply_text("📭 No active trades to close.")
            return

        closed_count = 0
        for trade in active:
            coin_id = trade.get("coin_id", "")
            await self.db.close_trade(coin_id)
            closed_count += 1

        await update.message.reply_html(
            f"🛑 <b>Closed {closed_count} trade(s)</b>\n\n"
            f"All positions have been closed.\n"
            f"Use /pnl to review your realized P&L."
        )

    # ─── /history Command ────────────────────────────────────

    async def cmd_history(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """/history — Show trade history."""
        if not self._auth_check(update): return
        if not self.db:
            await update.message.reply_text("❌ Database not available.")
            return

        closed = await self.db.get_closed_trades()
        if not closed:
            await update.message.reply_text("📭 No trade history yet.")
            return

        msg = "📜 <b>Trade History</b>\n\n"
        for t in closed[-15:]:  # Last 15 trades
            sym = t.get("symbol", "???").upper()
            entry = t.get("entry_price", 0)
            exit_p = t.get("exit_price", 0)
            direction = t.get("direction", "long")
            leverage = t.get("leverage", 1)
            invest = t.get("amount_invested")

            if direction == "short":
                pnl_pct = (entry - exit_p) / entry * 100 * leverage if entry else 0
            else:
                pnl_pct = (exit_p - entry) / entry * 100 * leverage if entry else 0

            pnl_dollar = invest * (pnl_pct / 100) if invest else 0
            dir_icon = "⬇️" if direction == "short" else "⬆️"
            pnl_icon = "🟢" if pnl_pct > 0 else "🔴"

            msg += (
                f"{pnl_icon} {dir_icon} <b>{sym}</b> | "
                f"${entry:,.4f} → ${exit_p:,.4f} | "
                f"{pnl_pct:+.1f}% (${pnl_dollar:+,.2f})\n"
            )

        msg += "\n💡 Use /pnl for total P&L summary"
        await update.message.reply_html(msg)

    # ─── Screenshot Auto-Trade ────────────────────────────────

    async def handle_photo_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle photos — general image discussion or trade extraction."""
        if not self._auth_check(update):
            return

        if not self.ai_analyzer or not self.ai_analyzer.gemini_key:
            await update.message.reply_html(
                "❌ Image analysis requires <b>Gemini API key</b>.\n"
                "Set <code>GEMINI_API_KEY</code> in your .env file."
            )
            return

        caption = (update.message.caption or "").strip()

        # Download the highest resolution photo
        try:
            photo = update.message.photo[-1]
            file = await self.app.bot.get_file(photo.file_id)
            image_bytes = await file.download_as_bytearray()
        except Exception as e:
            logger.error(f"Failed to download photo: {e}")
            await update.message.reply_text("❌ Failed to download image.")
            return

        # If user sent a caption, use it for general image discussion
        if caption:
            status_msg = await update.message.reply_text("🤖 Looking at your image...")
            response = await self.ai_analyzer.chat_with_image(
                bytes(image_bytes), caption, self.chat_history
            )
            if response:
                self.chat_history.append({"role": "user", "content": f"[Sent a photo] {caption}"})
                self.chat_history.append({"role": "assistant", "content": response})
                if len(self.chat_history) > 20:
                    self.chat_history = self.chat_history[-20:]
                await status_msg.edit_text(f"🤖 {response}")
            else:
                await status_msg.edit_text("❌ Couldn't analyze the image. Try again.")
            return

        # No caption — try trade extraction first
        status_msg = await update.message.reply_text("📸 Analyzing image...")

        try:
            result = await self.ai_analyzer.extract_trade_from_screenshot(bytes(image_bytes))

            if result:
                # Trade detected — register it
                symbol = result.get("coin_symbol", "").upper().replace("USDT", "")
                entry_price = float(result.get("entry_price", 0))
                trade_type = result.get("trade_type", "spot").lower()
                leverage = int(result.get("leverage", 1))
                direction = result.get("direction", "long").lower()
                amount_invested = float(result.get("amount_invested", 0))

                if symbol and entry_price:
                    search = await self.coingecko.search_coin(symbol)
                    if search:
                        coin_id = search["id"]
                        coin_name = search.get("name", symbol)
                        coin_symbol = search.get("symbol", symbol).upper()

                        await self.db.open_trade(
                            coin_id, search.get("symbol", symbol),
                            entry_price, 0,
                            trade_type, leverage=leverage, direction=direction,
                            investment_amount=amount_invested
                        )

                        dir_label = "⬇️ SHORT" if direction == "short" else "⬆️ LONG"
                        label = f"⚡ FUTURES ({leverage}x) {dir_label}" if trade_type == "futures" else "📈 SPOT"
                        invest_line = f"💵 Invested: <b>${amount_invested:,.2f}</b>\n" if amount_invested > 0 else ""

                        msg = (
                            f"📸✅ <b>Trade Auto-Registered!</b>\n\n"
                            f"{label} — <b>{coin_name} ({coin_symbol}/USDT)</b>\n\n"
                            f"💰 Entry: <b>${entry_price:,.4f}</b>\n"
                            f"{invest_line}"
                            f"\n🔔 Live P&L alerts active\n"
                            f"💡 /sell {coin_id} to close"
                        )

                        cancel_btn = InlineKeyboardMarkup([
                            [InlineKeyboardButton("❌ Cancel (Wrong)", callback_data=f"cancel_ss_trade:{coin_id}")]
                        ])
                        await status_msg.edit_text(msg, parse_mode="HTML", reply_markup=cancel_btn)
                        return

            # No trade found — do general image analysis
            response = await self.ai_analyzer.chat_with_image(
                bytes(image_bytes),
                "Describe what you see in this image. What's interesting about it? If it contains anything useful (data, text, charts), summarize that too.",
                self.chat_history
            )
            if response:
                self.chat_history.append({"role": "user", "content": "[Sent a photo]"})
                self.chat_history.append({"role": "assistant", "content": response})
                if len(self.chat_history) > 20:
                    self.chat_history = self.chat_history[-20:]
                await status_msg.edit_text(f"🤖 {response}")
            else:
                await status_msg.edit_text("❌ Couldn't analyze this image. Try sending it with a caption.")

        except Exception as e:
            logger.error(f"Photo handler error: {e}", exc_info=True)
            await status_msg.edit_text(f"❌ Error: {str(e)[:100]}")

    async def handle_cancel_screenshot_trade(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Cancel a trade that was auto-registered from a screenshot."""
        query = update.callback_query
        await query.answer()

        coin_id = query.data.split(":")[1]
        await self.db.close_trade(coin_id)

        await query.edit_message_text(
            f"🗑️ Trade for <b>{coin_id}</b> has been cancelled.",
            parse_mode="HTML"
        )
