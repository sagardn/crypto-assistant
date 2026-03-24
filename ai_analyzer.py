"""
AI-powered analysis using 3 free AI APIs:
  1. Groq (Llama 3.3 70B) — fast, 30 RPM
  2. OpenRouter (DeepSeek V3 free) — deep analysis
  3. Cerebras (Llama 3.3 70B) — 14,400 req/day backup
All use OpenAI-compatible chat completions API.
"""

import aiohttp
import json
import logging
from config import (
    GROQ_API_KEY, GROQ_MODEL, GROQ_API_URL,
    OPENROUTER_API_KEY, OPENROUTER_MODEL, OPENROUTER_API_URL,
    CEREBRAS_API_KEY, CEREBRAS_MODEL, CEREBRAS_API_URL
)

logger = logging.getLogger("crypto.ai")

SYSTEM_PROMPT = (
    "You are an expert crypto market analyst with 10+ years experience. "
    "Give concise, actionable insights. Use emojis for clarity. "
    "Always include risk warnings. "
    "Format with bullet points for readability."
)


class AIAnalyzer:
    def __init__(self):
        self.groq_key = GROQ_API_KEY
        self.openrouter_key = OPENROUTER_API_KEY
        self.cerebras_key = CEREBRAS_API_KEY
        self.session = None

    async def _ensure_session(self):
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession()

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()

    def is_configured(self):
        return bool(self.groq_key or self.openrouter_key or self.cerebras_key)

    # ─── Generic OpenAI-compatible query ─────────────────────

    async def _query_openai_compat(self, api_url, api_key, model, prompt, max_tokens=500, extra_headers=None):
        """Query any OpenAI-compatible chat completions API."""
        if not api_key:
            return None

        await self._ensure_session()
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        if extra_headers:
            headers.update(extra_headers)

        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt}
            ],
            "max_tokens": max_tokens,
            "temperature": 0.3,
        }

        try:
            async with self.session.post(
                api_url, headers=headers, json=payload,
                timeout=aiohttp.ClientTimeout(total=60)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    choices = data.get("choices", [])
                    if choices:
                        return choices[0].get("message", {}).get("content", "")
                elif resp.status == 429:
                    logger.warning(f"Rate limited on {model}, skipping")
                    return None
                else:
                    error = await resp.text()
                    logger.error(f"AI API error {resp.status} ({model}): {error[:200]}")
                    return None
        except Exception as e:
            logger.error(f"AI API request failed ({model}): {e}")
            return None

    # ─── Individual engine queries ────────────────────────────

    async def _query_groq(self, prompt, max_tokens=500):
        return await self._query_openai_compat(
            GROQ_API_URL, self.groq_key, GROQ_MODEL, prompt, max_tokens
        )

    async def _query_openrouter(self, prompt, max_tokens=800):
        return await self._query_openai_compat(
            OPENROUTER_API_URL, self.openrouter_key, OPENROUTER_MODEL, prompt, max_tokens,
            extra_headers={"HTTP-Referer": "https://crypto-analyzer.local"}
        )

    async def _query_cerebras(self, prompt, max_tokens=800):
        return await self._query_openai_compat(
            CEREBRAS_API_URL, self.cerebras_key, CEREBRAS_MODEL, prompt, max_tokens
        )

    # ─── Smart Query (try all engines with fallback) ─────────

    async def _query(self, prompt, max_tokens=500, prefer_deep=False):
        """Query AI with automatic fallback: try best engine first, then fallback."""
        if prefer_deep:
            # For deep analysis: OpenRouter (DeepSeek) → Cerebras → Groq
            for fn in [self._query_openrouter, self._query_cerebras, self._query_groq]:
                result = await fn(prompt, max_tokens=max_tokens)
                if result:
                    return result
        else:
            # For fast updates: Groq → Cerebras → OpenRouter
            for fn in [self._query_groq, self._query_cerebras, self._query_openrouter]:
                result = await fn(prompt, max_tokens=max_tokens)
                if result:
                    return result
        return None

    # ─── Analysis Methods ────────────────────────────────────

    async def analyze_market_overview(self, market_data, global_data, fear_greed):
        """AI-powered daily market summary."""
        top_gainers = sorted(market_data, key=lambda x: x.get("price_change_percentage_24h_in_currency", 0) or 0, reverse=True)[:5]
        top_losers = sorted(market_data, key=lambda x: x.get("price_change_percentage_24h_in_currency", 0) or 0)[:5]

        btc = next((c for c in market_data if c["id"] == "bitcoin"), None)
        eth = next((c for c in market_data if c["id"] == "ethereum"), None)

        if not btc or not eth:
            return await self._query("Provide a generic crypto market analysis.", prefer_deep=True)

        prompt = f"""Analyze this crypto market data and give a comprehensive market outlook:

BTC: ${btc['current_price']:,.2f} ({btc.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}% 24h) — MCap: ${btc.get('market_cap', 0)/1e9:.0f}B
ETH: ${eth['current_price']:,.2f} ({eth.get('price_change_percentage_24h_in_currency', 0) or 0:+.1f}% 24h) — MCap: ${eth.get('market_cap', 0)/1e9:.0f}B

Top Gainers (24h):
{chr(10).join(f"- {c.get('symbol','').upper()}: {c.get('price_change_percentage_24h_in_currency',0) or 0:+.1f}%" for c in top_gainers)}

Top Losers (24h):
{chr(10).join(f"- {c.get('symbol','').upper()}: {c.get('price_change_percentage_24h_in_currency',0) or 0:+.1f}%" for c in top_losers)}

Total MCap: ${global_data.get('total_market_cap', {}).get('usd', 0)/1e12:.2f}T
BTC Dominance: {global_data.get('market_cap_percentage', {}).get('btc', 0):.1f}%
Fear & Greed: {fear_greed['value'] if fear_greed else 'N/A'} ({fear_greed['classification'] if fear_greed else 'N/A'})

Provide:
1. Market sentiment summary (2-3 lines)
2. Key observations (4-5 bullet points)
3. Sector analysis (DeFi, L1s, memes, AI tokens)
4. Short-term outlook (bullish/bearish/neutral)
5. Risk level (Low/Medium/High)
6. Key levels to watch for BTC & ETH"""

        return await self._query(prompt, max_tokens=800, prefer_deep=True)

    async def analyze_crash(self, crash_signals, market_data, fear_greed):
        """AI crash analysis."""
        signal_text = json.dumps(crash_signals, indent=2)

        top_coins = []
        for c in market_data[:10]:
            change = c.get("price_change_percentage_1h_in_currency", 0) or 0
            top_coins.append(f"{c.get('symbol','').upper()}: {change:+.1f}% (1h)")

        prompt = f"""URGENT: Market crash detected! Deep analysis needed:

Crash Signals:
{signal_text}

Top 10 Coins (1h change):
{chr(10).join(f'- {c}' for c in top_coins)}

Fear & Greed: {fear_greed['value'] if fear_greed else 'N/A'} ({fear_greed['classification'] if fear_greed else 'N/A'})

Provide:
1. Crash severity assessment (1-10)
2. Likely causes (macro, whale activity, liquidations)
3. Historical comparison
4. Action recommendations (hold/sell/buy the dip)
5. Recovery timeline estimate
6. Key support levels
⚠️ Always include risk disclaimer"""

        return await self._query(prompt, max_tokens=800, prefer_deep=True)

    async def analyze_buy_opportunity(self, opportunity):
        """AI analysis of buy opportunity — fast."""
        prompt = f"""Analyze this potential crypto buy opportunity:

Coin: {opportunity['name']} ({opportunity['symbol']})
Price: ${opportunity['price']:,.4f}
24h Change: {opportunity['change_24h']:.1f}%
RSI(14): {opportunity.get('rsi', 'N/A')}
Volume: ${opportunity['volume']/1e6:.1f}M
Market Cap: ${opportunity['market_cap']/1e9:.2f}B
Buy Score: {opportunity['score']}/10

Signal Reasons:
{chr(10).join(f'- {r}' for r in opportunity['reasons'])}

Provide:
1. Quick verdict (BUY / WAIT / RISKY)
2. Key risk factors (2-3 points)
3. Good entry range estimate
4. Target profit % (short term)
5. Stop-loss suggestion
⚠️ Not financial advice"""

        return await self._query(prompt, max_tokens=500, prefer_deep=False)

    async def analyze_portfolio(self, portfolio_data, current_prices):
        """AI portfolio analysis — deep."""
        holdings = []
        total_value = 0
        total_invested = 0

        for item in portfolio_data:
            coin_id = item["coin_id"]
            amount = item["amount"]
            buy_price = item.get("buy_price", 0)
            current = current_prices.get(coin_id, 0)

            value = amount * current
            invested = amount * buy_price if buy_price else 0
            pnl = value - invested if invested else 0
            pnl_pct = (pnl / invested * 100) if invested else 0

            total_value += value
            total_invested += invested

            holdings.append(
                f"- {item['symbol'].upper()}: {amount} @ ${buy_price:,.2f} → ${current:,.2f} "
                f"(P&L: ${pnl:,.2f} / {pnl_pct:+.1f}%)"
            )

        prompt = f"""Analyze this crypto portfolio:

Holdings:
{chr(10).join(holdings)}

Total Value: ${total_value:,.2f}
Invested: ${total_invested:,.2f}
P&L: ${total_value - total_invested:,.2f} ({((total_value - total_invested) / total_invested * 100) if total_invested else 0:+.1f}%)

Provide:
1. Portfolio health assessment
2. Diversification analysis
3. Risk exposure evaluation
4. Rebalancing suggestions
5. Top recommendation
⚠️ Not financial advice"""

        return await self._query(prompt, max_tokens=600, prefer_deep=True)

    async def analyze_specific_coin(self, coin_data, chart_prices=None, rsi=None):
        """Deep analysis of a specific coin — always uses deepest available AI."""
        name = coin_data.get("name", "Unknown")
        symbol = coin_data.get("symbol", "???").upper()
        price = coin_data.get("current_price", 0)
        mcap = coin_data.get("market_cap", 0)
        volume = coin_data.get("total_volume", 0)
        change_1h = coin_data.get("price_change_percentage_1h_in_currency", 0) or 0
        change_24h = coin_data.get("price_change_percentage_24h_in_currency", 0) or 0
        change_7d = coin_data.get("price_change_percentage_7d_in_currency", 0) or 0
        high_24h = coin_data.get("high_24h", 0)
        low_24h = coin_data.get("low_24h", 0)
        ath = coin_data.get("ath", 0)
        ath_change = coin_data.get("ath_change_percentage", 0) or 0
        rank = coin_data.get("market_cap_rank", "N/A")

        price_history = ""
        if chart_prices and len(chart_prices) > 10:
            recent = chart_prices[-10:]
            price_history = f"Recent prices: {', '.join(f'${p:,.2f}' for p in recent)}"

        prompt = f"""Give a DEEP, COMPREHENSIVE analysis of this cryptocurrency:

📊 {name} ({symbol}) — Rank #{rank}
💰 Price: ${price:,.6f}
📈 1h: {change_1h:+.1f}% | 24h: {change_24h:+.1f}% | 7d: {change_7d:+.1f}%
🔝 24h High: ${high_24h:,.6f} | Low: ${low_24h:,.6f}
🏆 ATH: ${ath:,.6f} ({ath_change:+.1f}% from ATH)
🏦 MCap: ${mcap/1e9:.2f}B | Volume: ${volume/1e6:.1f}M
📊 Vol/MCap: {(volume/mcap*100) if mcap else 0:.2f}%
📊 RSI(14): {rsi if rsi else 'N/A'}
{price_history}

Provide COMPREHENSIVE analysis:
1. 📊 Sentiment: Bullish / Bearish / Neutral with reasoning
2. 📈 Technical Analysis:
   - Support & resistance levels
   - Trend direction (short/medium/long)
   - RSI interpretation
3. 💡 Trading Recommendation:
   - Action: BUY / SELL / HOLD / WAIT
   - Entry price range
   - Target price (short & medium term)
   - Stop-loss level
4. ⚡ Key catalysts & risks
5. 🎯 Overall Score: X/10
6. 📅 24h Prediction: UP or DOWN and why

⚠️ NOT financial advice. DYOR."""

        return await self._query(prompt, max_tokens=1000, prefer_deep=True)
