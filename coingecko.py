"""
CoinGecko API client — free, no API key needed.
Fetches prices, market data, trending coins, and global stats.
"""

import aiohttp
import asyncio
import logging
from config import COINGECKO_BASE_URL, TRACKED_COINS

logger = logging.getLogger("crypto.coingecko")


class CoinGeckoClient:
    def __init__(self):
        self.base_url = COINGECKO_BASE_URL
        self.session = None
        self._rate_limit_delay = 1.5  # CoinGecko free = ~30 req/min

    async def _ensure_session(self):
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(
                headers={"Accept": "application/json"}
            )

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()

    async def _get(self, endpoint, params=None, retries=5):
        await self._ensure_session()
        url = f"{self.base_url}{endpoint}"
        
        for attempt in range(retries):
            try:
                async with self.session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=45)) as resp:
                    if resp.status == 429:
                        wait_sec = 10 * (attempt + 1)
                        logger.warning(f"Rate limited by CoinGecko, waiting {wait_sec}s...")
                        await asyncio.sleep(wait_sec)
                        continue
                    if resp.status != 200:
                        error_text = await resp.text()
                        logger.error(f"CoinGecko API error {resp.status}: {error_text[:200]}")
                        if attempt < retries - 1:
                            await asyncio.sleep(2)
                            continue
                        return None
                    return await resp.json()
            except Exception as e:
                logger.error(f"CoinGecko request failed (attempt {attempt+1}): {e}")
                if attempt < retries - 1:
                    await asyncio.sleep(3)
                    continue
                return None
        return None

    async def get_prices(self, coin_ids=None):
        """Fetch current prices for all tracked coins."""
        if coin_ids is None:
            coin_ids = TRACKED_COINS

        # CoinGecko allows comma-separated IDs (batch request)
        all_data = []
        # Process in batches of 50 (CoinGecko limit)
        for i in range(0, len(coin_ids), 50):
            batch = coin_ids[i:i+50]
            ids_str = ",".join(batch)
            data = await self._get("/coins/markets", params={
                "vs_currency": "usd",
                "ids": ids_str,
                "order": "market_cap_desc",
                "per_page": "50",
                "page": "1",
                "sparkline": "false",
                "price_change_percentage": "1h,24h,7d"
            })
            if data:
                all_data.extend(data)
            if i + 50 < len(coin_ids):
                await asyncio.sleep(self._rate_limit_delay)

        return all_data

    async def get_global_data(self):
        """Fetch global market data (total market cap, BTC dominance, etc.)."""
        data = await self._get("/global")
        if data and "data" in data:
            return data["data"]
        return None

    async def get_trending(self):
        """Fetch trending coins on CoinGecko."""
        data = await self._get("/search/trending")
        return data

    async def get_fear_greed_index(self):
        """Fetch Fear & Greed Index from alternative.me API."""
        try:
            await self._ensure_session()
            async with self.session.get(
                "https://api.alternative.me/fng/?limit=1",
                timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if data and "data" in data and len(data["data"]) > 0:
                        entry = data["data"][0]
                        return {
                            "value": int(entry["value"]),
                            "classification": entry["value_classification"]
                        }
        except Exception as e:
            logger.error(f"Fear & Greed fetch failed: {e}")
        return None

    async def get_coin_details(self, coin_id):
        """Fetch detailed data for a specific coin."""
        data = await self._get(f"/coins/{coin_id}", params={
            "localization": "false",
            "tickers": "false",
            "community_data": "false",
            "developer_data": "false"
        })
        return data

    async def get_coin_chart(self, coin_id, days=7):
        """Fetch price chart data for RSI calculation."""
        data = await self._get(f"/coins/{coin_id}/market_chart", params={
            "vs_currency": "usd",
            "days": days
        })
        if data and "prices" in data:
            return [p[1] for p in data["prices"]]
        return None

    async def get_coin_ohlc(self, coin_id, days=7):
        """Fetch OHLC candlestick data. Returns list of [ts, open, high, low, close]."""
        data = await self._get(f"/coins/{coin_id}/ohlc", params={
            "vs_currency": "usd",
            "days": days
        })
        if data and isinstance(data, list) and len(data) > 0:
            return data  # Each item: [timestamp_ms, open, high, low, close]
        return None

    async def get_top_coins(self, count=250):
        """Fetch top coins by market cap. CoinGecko allows up to 250 per page."""
        all_data = []
        per_page = min(count, 250)
        pages = (count + per_page - 1) // per_page

        for page in range(1, pages + 1):
            data = await self._get("/coins/markets", params={
                "vs_currency": "usd",
                "order": "market_cap_desc",
                "per_page": str(per_page),
                "page": str(page),
                "sparkline": "false",
                "price_change_percentage": "1h,24h,7d"
            })
            if data:
                STABLECOINS = {"USDT", "USDC", "USDE", "DAI", "FDUSD", "TUSD", "USDD", "PYUSD", "EURI"}
                filtered = [c for c in data if c.get("symbol", "").upper() not in STABLECOINS]
                all_data.extend(filtered)
            if page < pages:
                await asyncio.sleep(self._rate_limit_delay)

        return all_data

    async def search_coin(self, query):
        """Search for a coin by name or symbol. Returns coin ID or None."""
        data = await self._get("/search", params={"query": query})
        if data and "coins" in data and len(data["coins"]) > 0:
            # Return the best match
            coin = data["coins"][0]
            return {
                "id": coin.get("id"),
                "name": coin.get("name"),
                "symbol": coin.get("symbol"),
                "market_cap_rank": coin.get("market_cap_rank"),
            }
        return None

