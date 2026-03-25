"""
Binance public API client — free, no API key needed.
Fetches all USDT pairs with 24h stats in a single request.
Used to supplement CoinGecko and avoid rate limits.
"""

import aiohttp
import asyncio
import logging

logger = logging.getLogger("crypto.binance")

BINANCE_BASE_URL = "https://api.binance.com"


class BinanceClient:

    def __init__(self):
        self.session = None

    async def _ensure_session(self):
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(
                headers={"Accept": "application/json"}
            )

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()

    async def _get(self, endpoint, params=None, retries=3):
        await self._ensure_session()
        url = f"{BINANCE_BASE_URL}{endpoint}"

        for attempt in range(retries):
            try:
                async with self.session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                    if resp.status == 200:
                        return await resp.json()
                    elif resp.status == 429:
                        wait = 5 * (attempt + 1)
                        logger.warning(f"Rate limited by Binance, waiting {wait}s...")
                        await asyncio.sleep(wait)
                        continue
                    else:
                        logger.error(f"Binance API error {resp.status}")
                        return None
            except Exception as e:
                logger.error(f"Binance request failed (attempt {attempt+1}): {e}")
                if attempt < retries - 1:
                    await asyncio.sleep(2)
                    continue
                return None
        return None

    async def get_all_tickers(self):
        """Fetch 24h ticker stats for ALL USDT pairs in one request."""
        data = await self._get("/api/v3/ticker/24hr")
        if not data:
            return []

        # Filter to USDT pairs only and format like CoinGecko
        STABLECOINS = {"USDT", "USDC", "USDE", "DAI", "FDUSD", "TUSD", "USDD", "PYUSD", "EURI"}
        results = []
        for ticker in data:
            symbol = ticker.get("symbol", "")
            if not symbol.endswith("USDT"):
                continue

            base = symbol.replace("USDT", "")
            if base.upper() in STABLECOINS:
                continue
                
            price = float(ticker.get("lastPrice", 0))
            if price <= 0:
                continue

            change_pct = float(ticker.get("priceChangePercent", 0))
            volume = float(ticker.get("quoteVolume", 0))  # Volume in USDT
            high = float(ticker.get("highPrice", 0))
            low = float(ticker.get("lowPrice", 0))

            results.append({
                "symbol": base.lower(),
                "symbol_display": base,
                "current_price": price,
                "price_change_percentage_24h_in_currency": change_pct,
                "total_volume": volume,
                "high_24h": high,
                "low_24h": low,
                "source": "binance",
            })

        # Sort by volume descending
        results.sort(key=lambda x: x["total_volume"], reverse=True)
        return results

    async def get_top_coins(self, count=250):
        """Get top coins by USDT volume from Binance."""
        all_tickers = await self.get_all_tickers()
        return all_tickers[:count]

    async def get_ticker(self, symbol):
        """Get 24h ticker for a specific symbol (e.g. 'BTCUSDT')."""
        data = await self._get("/api/v3/ticker/24hr", params={"symbol": symbol})
        return data

    async def get_klines(self, symbol, interval="1h", limit=100):
        """
        Get candlestick/kline data.
        Intervals: 1m, 5m, 15m, 1h, 4h, 1d, 1w
        Returns: list of [open_time, open, high, low, close, volume, ...]
        """
        data = await self._get("/api/v3/klines", params={
            "symbol": symbol,
            "interval": interval,
            "limit": str(limit)
        })
        if not data:
            return []

        # Format: [timestamp, open, high, low, close, volume]
        return [
            [k[0], float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])]
            for k in data
        ]
