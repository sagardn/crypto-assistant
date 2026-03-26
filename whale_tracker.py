import asyncio
import aiohttp
import logging
import json

logger = logging.getLogger("crypto.whale")

# Track top coins for whale movements
TRACKED_SYMBOLS = ["btcusdt", "ethusdt", "solusdt", "xrpusdt", "dogeusdt", "adausdt", "bnbusdt"]
# Alert on any single market order larger than $500,000
WHALE_ALERT_THRESHOLD = 500000 

class WhaleTracker:
    def __init__(self, telegram_bot):
        self.telegram = telegram_bot
        self.session = None
        self.ws = None
        self._running = False

    async def start(self):
        """Connects to Binance websocket to track huge market orders."""
        self._running = True
        self.session = aiohttp.ClientSession()
        
        # Create stream names
        streams = "/".join([f"{s}@aggTrade" for s in TRACKED_SYMBOLS])
        url = f"wss://stream.binance.com:9443/ws/{streams}"

        # Restart loop to handle disconnects
        while self._running:
            try:
                logger.info(f"Connecting to Binance Whale stream: {url}")
                async with self.session.ws_connect(url, timeout=30) as ws:
                    self.ws = ws
                    logger.info("Connected to Whale stream!")
                    await self._listen()
            except Exception as e:
                logger.error(f"Whale stream error: {e}")
                if self._running:
                    await asyncio.sleep(5)  # reconnect delay

    async def _listen(self):
        async for msg in self.ws:
            if msg.type == aiohttp.WSMsgType.TEXT:
                data = json.loads(msg.data)
                await self._process_trade(data)
            elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                break

    async def _process_trade(self, data):
        # Expected format from Binance aggTrade:
        # { 's': 'BTCUSDT', 'p': '60000.00', 'q': '2.5', 'm': True (is_buyer_maker), 'T': timestamp }
        try:
            symbol = data.get("s", "").replace("USDT", "")
            price = float(data.get("p", 0))
            quantity = float(data.get("q", 0))
            is_sell = data.get("m", False)  # If buyer is maker, it's a market SELL.

            trade_value = price * quantity

            if trade_value >= WHALE_ALERT_THRESHOLD:
                await self._trigger_alert(symbol, trade_value, price, quantity, is_sell)
        except Exception as e:
            logger.error(f"Error processing whale trade: {e}")

    async def _trigger_alert(self, symbol, value, price, quantity, is_sell):
        # We fire and forget the telegram message
        action = "🔴 DUMP" if is_sell else "🟢 PUMP"
        verb = "SOLD" if is_sell else "BOUGHT"
        emoji = "🐋" * min(5, int(value / 500000)) # 1 whale per 500k
        
        msg = (
            f"🚨 <b>WHALE ALERT — {action}</b> 🚨\n\n"
            f"{emoji}\n"
            f"<b>{symbol}</b>: Someone just {verb} <b>${value/1e6:.2f}M</b> at market price!\n\n"
            f"💰 Price: ${price:,.2f}\n"
            f"📦 Amount: {quantity:,.2f} {symbol}\n\n"
            f"<i>Massive {'sell' if is_sell else 'buy'} pressure detected on Binance.</i>"
        )
        
        logger.info(f"Whale Alert: {symbol} ${value/1e6:.2f}M {'SELL' if is_sell else 'BUY'}")
        
        # Start a background task to send the message to not block the websocket
        asyncio.create_task(self.telegram.send_message(msg))

    async def stop(self):
        self._running = False
        if self.ws:
            await self.ws.close()
        if self.session:
            await self.session.close()
