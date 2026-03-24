"""
Telegram bot — sends alerts, handles commands, interactive menu.
"""

import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)
from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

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
    return f"${n:.6f}"


class TelegramBot:

    def __init__(self, analyzer=None, db=None, coingecko=None, ai_analyzer=None):
        self.app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
        self.chat_id = TELEGRAM_CHAT_ID
        self.analyzer = analyzer
        self.db = db
        self.coingecko = coingecko
        self.ai_analyzer = ai_analyzer
        self._setup_handlers()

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
        self.app.add_handler(CommandHandler("buy", self.cmd_buy))
        self.app.add_handler(CommandHandler("sell", self.cmd_sell))
        self.app.add_handler(CommandHandler("trades", self.cmd_trades))
        # Inline button callback (for quick buy from opportunities)
        self.app.add_handler(CallbackQueryHandler(self.handle_buy_callback, pattern=r"^quickbuy:"))
        # Text message handler — must be last (catches all non-command text)
        self.app.add_handler(MessageHandler(
            filters.TEXT & ~filters.COMMAND, self.handle_text_message
        ))

    # ─── Send Message Helper ────────────────────────────────

    async def send_message(self, text, parse_mode="HTML"):
        """Send a message to the configured chat."""
        try:
            # Split long messages (Telegram limit: 4096 chars)
            if len(text) > 4000:
                parts = [text[i:i+4000] for i in range(0, len(text), 4000)]
                for part in parts:
                    await self.app.bot.send_message(
                        chat_id=self.chat_id,
                        text=part,
                        parse_mode=parse_mode
                    )
            else:
                await self.app.bot.send_message(
                    chat_id=self.chat_id,
                    text=text,
                    parse_mode=parse_mode
                )
        except Exception as e:
            logger.error(f"Failed to send Telegram message: {e}")

    # ─── Alert Message Formatters ────────────────────────────

    async def send_price_alert(self, alert):
        emoji = "🟢" if alert["direction"] == "UP" else "🔴"
        arrow = "📈" if alert["direction"] == "UP" else "📉"

        msg = (
            f"{emoji} <b>{alert['symbol']} {alert['direction']} {abs(alert['pct_change']):.1f}%</b>\n\n"
            f"💰 Price: {format_number(alert['new_price'])}\n"
            f"📊 Was: {format_number(alert['old_price'])}\n"
            f"{arrow} 24h Change: {alert.get('price_change_24h', 0):+.1f}%\n"
            f"📦 Volume: {format_number(alert.get('volume', 0))}\n"
            f"🏦 MCap: {format_number(alert.get('market_cap', 0))}"
        )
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
        msg = (
            f"💡 <b>BUY OPPORTUNITY: {opp['name']} ({opp['symbol']})</b>\n\n"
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

        if ai_analysis:
            msg += f"\n🤖 <b>AI Verdict:</b>\n{ai_analysis}"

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
        msg = (
            f"🐋 <b>VOLUME SPIKE: {spike['name']} ({spike['symbol']})</b>\n\n"
            f"💰 Price: {format_number(spike['price'])}\n"
            f"📦 Volume: {format_number(spike['volume'])}\n"
            f"📊 Vol/MCap Ratio: {spike['vol_ratio']:.2%}\n"
            f"📈 24h Change: {spike.get('price_change_24h', 0):+.1f}%\n\n"
            f"⚠️ <i>Unusual trading activity detected!</i>"
        )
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

    async def send_startup_message(self):
        msg = (
            "🟢 <b>Crypto Analyzer Started!</b>\n\n"
            "📊 Monitoring prices every 30 seconds\n"
            "🔔 Alerts on ±1% price changes\n"
            "🚨 Crash detection active\n"
            "💡 Buy opportunity scanner active\n"
            f"🤖 AI Analysis: {'✅ Enabled' if self.ai_analyzer and self.ai_analyzer.is_configured() else '❌ Disabled (set GROQ_API_KEY in config.py)'}\n\n"
            "📝 Commands: /help for full list"
        )
        await self.send_message(msg)

    # ─── Bot Commands ────────────────────────────────────────

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_html(
            "🟢 <b>Crypto Analyzer Bot</b>\n\n"
            "I monitor crypto markets 24/7 and alert you on:\n"
            "• Price changes ≥1%\n"
            "• Market crashes\n"
            "• Buy opportunities\n"
            "• Whale activity\n\n"
            "Type /help for all commands"
        )

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = (
            "📝 <b>Available Commands:</b>\n\n"
            "🔍 <b>Analysis:</b>\n"
            "/analyze &lt;coin&gt; — Deep analysis of any coin\n"
            "💬 Or just <b>type any coin name</b> (e.g. SOL, bitcoin, PEPE)\n\n"
            "📊 <b>Market:</b>\n"
            "/status — Current top coin prices\n"
            "/summary — Market overview + AI analysis\n"
            "/top — Top gainers & losers (24h)\n"
            "/trending — Trending coins\n"
            "/fear — Fear & Greed Index\n"
            "/ai — Force AI market analysis\n\n"
            "📈 <b>Trades:</b>\n"
            "/buy &lt;coin&gt; &lt;price&gt; &lt;range&gt; — Open spot trade\n"
            "/buy &lt;coin&gt; &lt;price&gt; &lt;range&gt; futures — Open futures\n"
            "/sell &lt;coin&gt; — Close trade (mark sold)\n"
            "/trades — View all open trades\n\n"
            "📂 <b>Portfolio:</b>\n"
            "/portfolio — View your portfolio\n"
            "/add &lt;coin&gt; &lt;amount&gt; &lt;buy_price&gt; — Add to portfolio\n"
            "/remove &lt;coin&gt; — Remove from portfolio\n"
            "/alert &lt;coin&gt; &lt;above/below&gt; &lt;price&gt; — Set price alert\n\n"
            "/help — This message"
        )
        await update.message.reply_html(msg)

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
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
            price = coin.get("current_price", 0)
            change = coin.get("price_change_percentage_24h_in_currency", 0) or 0
            emoji = "🟢" if change >= 0 else "🔴"
            msg += f"{emoji} <b>{symbol}</b>: {format_number(price)} ({change:+.1f}%)\n"

        await update.message.reply_html(msg)

    async def cmd_summary(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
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
            msg += f"₿ BTC: {format_number(btc['current_price'])} ({btc.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}%)\n"
        if eth:
            msg += f"Ξ ETH: {format_number(eth['current_price'])} ({eth.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}%)\n"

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
            msg += f"  🟢 {c.get('symbol','').upper()}: {c.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}%\n"

        msg += "\n💀 <b>Top Losers (24h):</b>\n"
        for c in sorted_data[-3:]:
            msg += f"  🔴 {c.get('symbol','').upper()}: {c.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}%\n"

        await update.message.reply_html(msg)

        # AI analysis
        if self.ai_analyzer and self.ai_analyzer.is_configured():
            ai = await self.ai_analyzer.analyze_market_overview(data, global_data, fear_greed)
            if ai:
                await update.message.reply_html(f"🤖 <b>AI Analysis:</b>\n\n{ai}")

    async def cmd_top(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        data = await self.coingecko.get_prices()
        if not data:
            await update.message.reply_text("❌ Failed to fetch data")
            return

        sorted_data = sorted(data, key=lambda x: x.get("price_change_percentage_24h_in_currency", 0) or 0, reverse=True)

        msg = "🏆 <b>Top 10 Gainers (24h):</b>\n\n"
        for c in sorted_data[:10]:
            change = c.get("price_change_percentage_24h_in_currency", 0) or 0
            msg += f"🟢 <b>{c.get('symbol','').upper()}</b>: {format_number(c['current_price'])} ({change:+.1f}%)\n"

        msg += "\n💀 <b>Top 10 Losers (24h):</b>\n\n"
        for c in sorted_data[-10:]:
            change = c.get("price_change_percentage_24h_in_currency", 0) or 0
            msg += f"🔴 <b>{c.get('symbol','').upper()}</b>: {format_number(c['current_price'])} ({change:+.1f}%)\n"

        await update.message.reply_html(msg)

    async def cmd_trending(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        trending = await self.coingecko.get_trending()
        if not trending:
            await update.message.reply_text("❌ Failed to fetch trending")
            return

        msg = "🔥 <b>Trending Coins:</b>\n\n"
        for i, coin in enumerate(trending[:10], 1):
            item = coin.get("item", {})
            name = item.get("name", "Unknown")
            symbol = item.get("symbol", "???")
            rank = item.get("market_cap_rank", "N/A")
            msg += f"{i}. <b>{name}</b> ({symbol}) — Rank #{rank}\n"

        await update.message.reply_html(msg)

    async def cmd_fear(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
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
            await update.message.reply_html("Usage: /remove &lt;coin_id&gt;")
            return

        coin_id = context.args[0].lower()
        await self.db.remove_from_portfolio(coin_id)
        await update.message.reply_text(f"✅ Removed {coin_id} from portfolio")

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

        # Open trade with investment amount tracking
        # Range = 10% of entry (auto)
        auto_range = current_price * 0.10
        await self.db.open_trade(
            coin_id, coin.get("symbol", coin_id),
            current_price, auto_range,
            trade_type="spot", investment_amount=amount
        )

        msg = (
            f"✅ <b>Invested ${amount:.0f} in {name} ({symbol})</b>\n\n"
            f"💰 Entry Price: {format_number(current_price)}\n"
            f"📊 Quantity: {quantity:.6f} {symbol}\n"
            f"💵 Invested: <b>${amount:.2f}</b>\n"
            f"🎯 Auto Range: ±{format_number(auto_range)} (10%)\n\n"
            f"🔔 You'll get P&L alerts:\n"
            f"  🟢 Profit → shows how much you made\n"
            f"  🔴 Loss → shows how much you lost\n\n"
            f"Use /sell {coin_id} to stop tracking\n"
            f"Use /trades to see all open trades"
        )
        await query.edit_message_text(msg, parse_mode="HTML")

    # ─── Trade Commands ──────────────────────────────────────

    async def cmd_buy(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Open a trade: /buy <coin> <entry_price> <range> [futures]"""
        args = context.args
        if len(args) < 3:
            await update.message.reply_html(
                "📈 <b>Open a Trade:</b>\n\n"
                "<b>Spot trade:</b>\n"
                "/buy &lt;coin&gt; &lt;entry_price&gt; &lt;range&gt;\n\n"
                "<b>Futures trade:</b>\n"
                "/buy &lt;coin&gt; &lt;entry_price&gt; &lt;range&gt; futures\n\n"
                "<b>Examples:</b>\n"
                "/buy ethereum 2142 6 — Spot ETH at $2142, $6 range\n"
                "/buy bitcoin 67000 500 futures — Futures BTC\n\n"
                "💡 Range = profit/loss target in $"
            )
            return

        coin_query = args[0].lower()
        try:
            entry_price = float(args[1])
            price_range = float(args[2])
        except ValueError:
            await update.message.reply_text("❌ Invalid price or range format")
            return

        trade_type = "futures" if len(args) > 3 and args[3].lower() in ("futures", "future", "f") else "spot"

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

        # Open trade
        await self.db.open_trade(coin_id, search.get("symbol", coin_query), entry_price, price_range, trade_type)

        label = "⚡ FUTURES" if trade_type == "futures" else "📈 SPOT"
        pnl_now = current_price - entry_price if current_price else 0
        pnl_emoji = "🟢" if pnl_now >= 0 else "🔴"

        msg = (
            f"✅ <b>{label} Trade Opened — {name} ({symbol})</b>\n\n"
            f"💰 Entry: <b>${entry_price:,.2f}</b>\n"
            f"🎯 Range: <b>${price_range:,.2f}</b>\n"
            f"🟢 Profit Target: ${entry_price + price_range:,.2f}\n"
            f"🔴 Max Loss: ${entry_price - price_range:,.2f}\n"
        )
        if current_price:
            msg += f"\n{pnl_emoji} Current: ${current_price:,.2f} (P&L: ${pnl_now:+,.2f})\n"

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
            await update.message.reply_html(
                "Usage: /sell &lt;coin&gt;\n"
                "Example: /sell ethereum"
            )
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
            await update.message.reply_text(f"❌ No active trade found for {symbol}")
            return

        # Get final price
        data = await self.coingecko.get_prices([coin_id])
        current_price = data[0].get("current_price", 0) if data else 0
        entry = trade["entry_price"]
        pnl = current_price - entry if current_price else 0
        pnl_pct = (pnl / entry * 100) if entry else 0
        trade_type = trade.get("trade_type", "spot")
        label = "⚡ FUTURES" if trade_type == "futures" else "📈 SPOT"

        # Close trade
        await self.db.close_trade(coin_id)

        if pnl >= 0:
            emoji = "🟢"
            result = "PROFIT"
        else:
            emoji = "🔴"
            result = "LOSS"

        msg = (
            f"✅ <b>{label} Trade Closed — {symbol}</b>\n\n"
            f"💰 Entry: ${entry:,.2f}\n"
            f"💰 Exit: ${current_price:,.2f}\n"
            f"{emoji} <b>Result: {result} ${abs(pnl):,.2f} ({pnl_pct:+.1f}%)</b>\n\n"
            f"🔕 Alerts stopped for this trade."
        )
        await update.message.reply_html(msg)

    async def cmd_trades(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Show all open trades with current P&L."""
        trades = await self.db.get_active_trades()
        if not trades:
            await update.message.reply_html(
                "📈 No active trades.\n\n"
                "Open one with:\n"
                "/buy &lt;coin&gt; &lt;price&gt; &lt;range&gt;\n"
                "/buy &lt;coin&gt; &lt;price&gt; &lt;range&gt; futures"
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
            rng = trade["price_range"]
            trade_type = trade.get("trade_type", "spot")
            current = price_map.get(coin_id, 0)

            if current:
                pnl = current - entry
                pnl_pct = (pnl / entry * 100) if entry else 0
                total_pnl += pnl
                emoji = "🟢" if pnl >= 0 else "🔴"
                pnl_text = f"${pnl:+,.2f} ({pnl_pct:+.1f}%)"
            else:
                emoji = "❓"
                pnl_text = "(price unavailable)"

            label = "⚡F" if trade_type == "futures" else "📈S"
            msg += (
                f"{emoji} {label} <b>{symbol}</b>\n"
                f"   Entry: ${entry:,.2f} | Now: ${current:,.2f}\n"
                f"   P&L: <b>{pnl_text}</b>\n"
                f"   Range: ${rng:,.2f} | Target: ${entry+rng:,.2f}\n\n"
            )

        total_emoji = "🟢" if total_pnl >= 0 else "🔴"
        msg += (
            f"────────────────────\n"
            f"{total_emoji} Total P&L: <b>${total_pnl:+,.2f}</b>"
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
                rsi_text = f"{rsi}"
                rsi_signal = " (⚡ OVERSOLD)"
            elif rsi > 70:
                rsi_text = f"{rsi}"
                rsi_signal = " (🔥 OVERBOUGHT)"
            else:
                rsi_text = f"{rsi}"
                rsi_signal = " (Neutral)"

        msg = (
            f"🔎 <b>Deep Analysis: {coin_name} ({coin_symbol})</b>\n"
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
        await reply_func(msg)

        # 5. AI deep analysis
        if self.ai_analyzer and self.ai_analyzer.is_configured():
            ai = await self.ai_analyzer.analyze_specific_coin(coin, chart_data, rsi)
            if ai:
                await reply_func(f"🤖 <b>AI Analysis — {coin_symbol}:</b>\n\n{ai}")
        else:
            await reply_func(
                "💡 Set GROQ_API_KEY in config.py for AI-powered insights!\n"
                "Get free key: https://console.groq.com/keys"
            )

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
        """Handle any text message as a coin name to analyze."""
        text = update.message.text.strip()
        if not text or len(text) > 50:
            return  # Ignore empty or very long messages

        async def reply(text):
            await update.message.reply_html(text)
        await self._analyze_coin(text, reply)
