"""
AI-powered analysis using 3 free AI APIs:
  1. Groq (Llama 3.3 70B) — fast, 30 RPM
  2. OpenRouter (DeepSeek V3 free) — deep analysis
  3. Cerebras (Llama 3.3 70B) — 14,400 req/day backup
All use OpenAI-compatible chat completions API.
"""

import asyncio
import aiohttp
import json
import logging
from config import (
    GROQ_API_KEY, GROQ_MODEL, GROQ_API_URL,
    OPENROUTER_API_KEY, OPENROUTER_API_KEY_2,
    OPENROUTER_MODEL_1, OPENROUTER_MODEL_2, OPENROUTER_MODEL_3, OPENROUTER_API_URL,
    CEREBRAS_API_KEY, CEREBRAS_MODEL, CEREBRAS_API_URL,
    GEMINI_API_KEY, GEMINI_API_URL,
    NVIDIA_API_KEY, NVIDIA_MODEL, NVIDIA_API_URL,
    GITHUB_API_KEY, GITHUB_API_KEY_2, GITHUB_MODEL, GITHUB_API_URL
)

logger = logging.getLogger("crypto.ai")

SYSTEM_PROMPT = (
    "You are an expert crypto market analyst with 10+ years experience. "
    "Give concise, actionable insights. Use emojis for clarity. "
    "Always include risk warnings. "
    "Format with bullet points for readability. "
    "CRITICAL INSTRUCTION: If you have web search enabled, ALWAYS pull and cross-reference real-time live data from tools like "
    "Glassnode, CryptoQuant, CoinGlass, Santiment, DeFiLlama, Dune Analytics, or Messari."
)


class AIAnalyzer:
    def __init__(self):
        self.groq_key = GROQ_API_KEY
        self.or_key_1 = OPENROUTER_API_KEY
        self.or_key_2 = OPENROUTER_API_KEY_2
        self.cerebras_key = CEREBRAS_API_KEY
        self.gemini_key = GEMINI_API_KEY
        self.nvidia_key = NVIDIA_API_KEY
        self.github_key = GITHUB_API_KEY
        self.github_key_2 = GITHUB_API_KEY_2
        self.session = None

    async def _ensure_session(self):
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession()

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()

    def is_configured(self):
        return bool(self.groq_key or self.or_key_1 or self.or_key_2 or self.cerebras_key or self.gemini_key or self.nvidia_key or self.github_key or self.github_key_2)

    # ─── Generic OpenAI-compatible query ─────────────────────

    async def _query_openai_compat(self, api_url, api_key, model, prompt, max_tokens=500, extra_headers=None, retries=3, **kwargs):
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
        payload.update(kwargs)

        for attempt in range(retries):
            try:
                async with self.session.post(
                    api_url, headers=headers, json=payload,
                    timeout=aiohttp.ClientTimeout(total=45)
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        choices = data.get("choices", [])
                        if choices:
                            return choices[0].get("message", {}).get("content", "")
                    elif resp.status == 429:
                        logger.warning(f"Rate limited on {model}, attempt {attempt+1}/{retries}")
                        if attempt < retries - 1:
                            import asyncio
                            await asyncio.sleep(4 * (attempt + 1))
                            continue
                        logger.warning(f"Rate limited on {model}, skipping")
                        return None
                    else:
                        error = await resp.text()
                        logger.error(f"AI API error {resp.status} ({model}): {error[:200]}")
                        return None
            except Exception as e:
                logger.error(f"AI API request failed ({model}) attempt {attempt+1}: {e}")
                if attempt < retries - 1:
                    import asyncio
                    await asyncio.sleep(3)
                    continue
                return None
        return None

    # ─── Individual engine queries ────────────────────────────

    async def _query_groq(self, prompt, max_tokens=500):
        return await self._query_openai_compat(
            GROQ_API_URL, self.groq_key, GROQ_MODEL, prompt, max_tokens
        )

    async def _query_github(self, prompt, max_tokens=500):
        # Try first key
        res = await self._query_openai_compat(
            GITHUB_API_URL, self.github_key, GITHUB_MODEL, prompt, max_tokens
        )
        if res:
            return res
        # Fallback to second key if the first fails (e.g. rate limit)
        if self.github_key_2:
            return await self._query_openai_compat(
                GITHUB_API_URL, self.github_key_2, GITHUB_MODEL, prompt, max_tokens
            )
        return None

    async def _query_or_1(self, prompt, max_tokens=800):
        return await self._query_openai_compat(
            OPENROUTER_API_URL, self.or_key_1, OPENROUTER_MODEL_1, prompt, max_tokens,
            extra_headers={"HTTP-Referer": "https://crypto-analyzer.local"},
            reasoning={"enabled": True}
        )

    async def _query_or_2(self, prompt, max_tokens=800):
        # Use second API key if available, else fallback to first
        key = self.or_key_2 if self.or_key_2 else self.or_key_1
        return await self._query_openai_compat(
            OPENROUTER_API_URL, key, OPENROUTER_MODEL_2, prompt, max_tokens,
            extra_headers={"HTTP-Referer": "https://crypto-analyzer.local"},
            reasoning={"enabled": True}
        )

    async def _query_or_3(self, prompt, max_tokens=800):
        return await self._query_openai_compat(
            OPENROUTER_API_URL, self.or_key_1, OPENROUTER_MODEL_3, prompt, max_tokens,
            extra_headers={"HTTP-Referer": "https://crypto-analyzer.local"},
            reasoning={"enabled": True}
        )

    async def _query_cerebras(self, prompt, max_tokens=800):
        return await self._query_openai_compat(
            CEREBRAS_API_URL, self.cerebras_key, CEREBRAS_MODEL, prompt, max_tokens
        )

    async def _query_gemini(self, prompt, max_tokens=800, retries=3):
        """Query Google Gemini API."""
        if not self.gemini_key:
            return None

        await self._ensure_session()
        headers = {
            "Content-Type": "application/json",
            "X-goog-api-key": self.gemini_key
        }

        # Combine system and user prompt for Gemini
        full_prompt = f"{SYSTEM_PROMPT}\n\nTask: {prompt}"

        payload = {
            "contents": [
                {
                    "parts": [{"text": full_prompt}]
                }
            ],
            "tools": [{"googleSearch": {}}]
        }

        for attempt in range(retries):
            try:
                async with self.session.post(
                    GEMINI_API_URL, headers=headers, json=payload,
                    timeout=aiohttp.ClientTimeout(total=45)
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        candidates = data.get("candidates", [])
                        if candidates:
                            parts = candidates[0].get("content", {}).get("parts", [])
                            if parts:
                                return parts[0].get("text", "")
                    elif resp.status == 429:
                        logger.warning(f"Rate limited on Gemini, attempt {attempt+1}/{retries}")
                        if attempt < retries - 1:
                            await asyncio.sleep(4 * (attempt + 1))
                            continue
                        logger.warning("Rate limited on Gemini, skipping")
                        return None
                    else:
                        error = await resp.text()
                        logger.error(f"AI API error {resp.status} (Gemini): {error[:200]}")
                        return None
            except Exception as e:
                logger.error(f"AI API request failed (Gemini) attempt {attempt+1}: {e}")
                if attempt < retries - 1:
                    await asyncio.sleep(3)
                    continue
                return None
        return None

    async def _query_nvidia(self, prompt, max_tokens=8192):
        if not self.nvidia_key:
            return None

        await self._ensure_session()
        headers = {
            "Authorization": f"Bearer {self.nvidia_key}",
            "Content-Type": "application/json"
        }
        
        payload = {
            "model": NVIDIA_MODEL,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt}
            ],
            "max_tokens": max_tokens,
            "temperature": 1.0,
            "top_p": 0.95,
            "chat_template_kwargs": {"thinking": True}
        }
        
        for attempt in range(3):
            try:
                async with self.session.post(
                    NVIDIA_API_URL, headers=headers, json=payload,
                    timeout=aiohttp.ClientTimeout(total=80)
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        choices = data.get("choices", [])
                        if choices:
                            delta = choices[0].get("message", {})
                            content = delta.get("content", "")
                            reasoning = delta.get("reasoning_content", "")
                            full = ""
                            if reasoning:
                                full += f"🤔 **Reasoning:**\n{reasoning[:300]}...\n\n"
                            full += content
                            return full
                    elif resp.status == 429:
                        logger.warning(f"Rate limited on Nvidia, attempt {attempt+1}/3")
                        if attempt < 2:
                            import asyncio
                            await asyncio.sleep(4 * (attempt + 1))
                            continue
                        logger.warning("Rate limited on Nvidia, skipping")
                        return None
                    else:
                        error = await resp.text()
                        logger.error(f"AI API error {resp.status} (Nvidia): {error[:200]}")
                        return None
            except Exception as e:
                logger.error(f"AI API request failed (Nvidia) attempt {attempt+1}: {e}")
                if attempt < 2:
                    import asyncio
                    await asyncio.sleep(3)
                    continue
                return None
        return None

    # ─── Smart Query (try all engines with fallback) ─────────

    async def _query(self, prompt, max_tokens=500, prefer_deep=False):
        """Query AI with automatic fallback: try best engine first, then fallback."""
        if prefer_deep:
            # For deep analysis: GitHub → Nvidia → OR_1 → OR_2 → OR_3 → Gemini → Cerebras → Groq
            for fn in [self._query_github, self._query_nvidia, self._query_or_1, self._query_or_2, self._query_or_3, self._query_gemini, self._query_cerebras, self._query_groq]:
                result = await fn(prompt, max_tokens=max_tokens)
                if result:
                    return result
        else:
            # For fast updates: GitHub → Nvidia → OR_1 → Gemini → Groq → Cerebras
            for fn in [self._query_github, self._query_nvidia, self._query_or_1, self._query_gemini, self._query_groq, self._query_cerebras, self._query_or_2, self._query_or_3]:
                result = await fn(prompt, max_tokens=max_tokens)
                if result:
                    return result
        return None

    async def _verify_with_search(self, analysis_text, context=""):
        """Verify an AI analysis using Gemini with Google Search grounding.
        Returns the verified/corrected analysis, or the original if verification fails."""
        if not self.gemini_key:
            return analysis_text

        verify_prompt = (
            "You are a REAL-TIME FACT-CHECKER with Google Search access.\n"
            "Below is a crypto market analysis from AI models. Your job:\n"
            "1. Use Google Search to verify ALL claims (prices, percentages, events, news)\n"
            "2. CORRECT any outdated or wrong information with real-time data\n"
            "3. ADD any important breaking news or events the analysis missed\n"
            "4. Keep the same concise format but mark corrections with ⚡\n\n"
            f"{f'Context: {context}' if context else ''}\n\n"
            f"=== ANALYSIS TO VERIFY ===\n{analysis_text}\n=== END ===\n\n"
            "Output the VERIFIED analysis with real-time corrections. Be concise (under 250 words)."
        )

        verified = await self._query_gemini(verify_prompt, max_tokens=400)
        if verified:
            return verified
        return analysis_text

    async def _query_consensus(self, prompt, max_tokens=1000):
        """Query all configuring AI engines concurrently, synthesize, then verify with Google Search."""
        import asyncio
        tasks = []
        names = []

        if self.github_key:
            tasks.append(self._query_github(prompt, max_tokens))
            names.append("GitHub Models AI")
        if self.nvidia_key:
            tasks.append(self._query_nvidia(prompt, max_tokens))
            names.append("Nvidia DeepSeek V3")
        if self.gemini_key:
            tasks.append(self._query_gemini(prompt, max_tokens//2))
            names.append("Gemini 1.5")
        if self.or_key_1:
            tasks.append(self._query_or_1(prompt, max_tokens//2))
            names.append("Gemini 3.1 Pro (OR)")
            tasks.append(self._query_or_3(prompt, max_tokens//2))
            names.append("DeepSeek R1 (OR)")
        if self.or_key_2:
            tasks.append(self._query_or_2(prompt, max_tokens//2))
            names.append("GLM-5 (OR)")
        if self.cerebras_key:
            tasks.append(self._query_cerebras(prompt, max_tokens//2))
            names.append("Llama 3.3 (Cerebras)")
        if self.groq_key:
            tasks.append(self._query_groq(prompt, max_tokens//2))
            names.append("Llama 3.3 (Groq)")

        if not tasks:
            return None

        # Run all queries concurrently
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        valid_responses = []
        for name, res in zip(names, results):
            if isinstance(res, Exception) or not res:
                continue
            valid_responses.append(f"--- {name} Analysis ---\n{res.strip()}\n")

        if not valid_responses:
            return None
            
        if len(valid_responses) == 1:
            # Single response — verify it with search
            return await self._verify_with_search(valid_responses[0])

        # Synthesize consensus using the most reliable/fastest agent
        synthesis_prompt = (
            "You are an expert AI Crypto Consensus Engine.\n"
            "Below are independent analyses from multiple different top-tier AI models analyzing the same cryptocurrency data.\n"
            "Read all of them, synthesize their findings, and produce ONE unified, highly accurate Master Analysis.\n"
            "Crucially, highlight areas where the models AGREE (Consensus) and where they DISAGREE (Divergence).\n\n"
            f"=== INDEPENDENT ANALYSES ===\n"
            + "\n".join(valid_responses) +
            "\n=== END ANALYSES ===\n\n"
            "Provide the final Master Analysis using clear markdown, emojis, and bullet points. "
            "CRITICAL RULES:\n"
            "1. Your entire response MUST be under 200 words total.\n"
            "2. Keep it highly actionable, extremely concise, and authoritative.\n"
            "3. ⚠️ Always end with a one-sentence risk disclaimer."
        )

        synthesis = await self._query(synthesis_prompt, max_tokens=300, prefer_deep=False)
        if not synthesis:
            return None

        # Verify the synthesis with Gemini Google Search for real-time accuracy
        return await self._verify_with_search(synthesis)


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
2. Key observations (3-4 bullet points)
3. Short-term outlook (bullish/bearish/neutral)
4. Risk level (Low/Medium/High)

STRICT: Keep your ENTIRE response under 200 words. Be ultra-concise."""

        return await self._query(prompt, max_tokens=300, prefer_deep=True)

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
1. Crash severity (1-10)
2. Likely causes (1-2 sentences)
3. Action recommendation (hold/sell/buy)
4. Recovery outlook

STRICT: Keep your ENTIRE response under 200 words. Be ultra-concise.
⚠️ Always include risk disclaimer"""

        return await self._query(prompt, max_tokens=300, prefer_deep=True)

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

Provide ONLY valid JSON output using this exact format (no markdown, no extra text):
{{
  "trade": "YES/NO",
  "direction": "LONG/SHORT",
  "entry": "price target",
  "stop_loss": "price target",
  "tp1": "price target 1",
  "tp2": "price target 2",
  "confidence": "percentage 0-100",
  "track": "YES/NO"
}}

Rules:
* Only select coins with strong momentum or reversal signals
* Avoid weak or sideways markets
* Prefer high volume + volatility setups"""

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
1. Portfolio health (1-2 lines)
2. Top risk and top opportunity
3. One key rebalancing suggestion

STRICT: Keep your ENTIRE response under 200 words. Be ultra-concise.
⚠️ Not financial advice"""

        return await self._query(prompt, max_tokens=300, prefer_deep=True)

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

        prompt = f"""Analyze the following data and give a high-accuracy short-term prediction (1h–24h) for {name} ({symbol}):

DATA:
Current price: ${price:,.6f}
24h High/Low: ${high_24h:,.6f} / ${low_24h:,.6f}
1h / 24h / 7d Change: {change_1h:+.1f}% | {change_24h:+.1f}% | {change_7d:+.1f}%
Volume: ${volume/1e6:.1f}M
Market Cap: ${mcap/1e9:.2f}B
RSI (14 Daily): {rsi if rsi else 'N/A'}
{price_history}

*Note: Use your Web Search tools (search on Google) for the latest news, catalysts, and events for {symbol}! Also look up LIVE RSI, EMAs, Support/Resistance, and Funding Rates!*

TASK:
1. Predict direction (UP / DOWN / SIDEWAYS)
2. Give confidence level (%)
3. Provide ENTRY, STOP LOSS, TP1, TP2 prices
4. Max 2 sentences of reasoning.

STRICT: Keep your ENTIRE response under 200 words. Be ultra-concise."""

        # User requested: "search on google and analyze with all ai then"
        return await self._query_consensus(prompt, max_tokens=300)

    async def analyze_quick_direction(self, coin_data):
        """Very fast consensus prediction for Target Hit alerts."""
        name = coin_data.get("name", "Unknown")
        symbol = coin_data.get("symbol", "???").upper()
        price = coin_data.get("current_price", 0)
        change_1h = coin_data.get("price_change_percentage_1h_in_currency", 0) or 0
        change_24h = coin_data.get("price_change_percentage_24h_in_currency", 0) or 0
        volume = coin_data.get("total_volume", 0)
        
        prompt = f"""You are an elite crypto trading AI. Our Take-Profit target for {name} ({symbol}) just hit at ${price:,.4f}.
Change 1h: {change_1h:+.1f}% | 24h: {change_24h:+.1f}%
Volume: ${volume/1e6:.1f}M

Provide a 2-sentence prediction: Will it keep going UP, or reverse DOWN?
End your response with a clear '🔮 **PREDICTION: UP**' or '🔮 **PREDICTION: DOWN**'."""

        return await self._query_consensus(prompt, max_tokens=150)

    # ─── Screenshot Trade Extraction (Gemini Vision) ─────────

    async def extract_trade_from_screenshot(self, image_bytes: bytes) -> dict | None:
        """Use Gemini Vision API to extract trade details from a Binance screenshot."""
        if not self.gemini_key:
            logger.error("Gemini API key not configured — cannot analyze screenshots")
            return None

        await self._ensure_session()

        import base64
        b64_image = base64.b64encode(image_bytes).decode("utf-8")

        headers = {
            "Content-Type": "application/json",
            "X-goog-api-key": self.gemini_key
        }

        prompt = (
            "You are an expert at reading crypto exchange screenshots from Binance, Bybit, OKX, and similar platforms.\n"
            "Analyze this screenshot and extract the trade information.\n\n"
            "Return ONLY valid JSON with these exact fields (no markdown, no extra text):\n"
            "{\n"
            '  "coin_symbol": "ETH",\n'
            '  "entry_price": 2176.50,\n'
            '  "trade_type": "spot",\n'
            '  "leverage": 1,\n'
            '  "direction": "long",\n'
            '  "amount_invested": 50.0,\n'
            '  "price_range": 5.0\n'
            "}\n\n"
            "Rules:\n"
            "- coin_symbol: The trading pair base coin (e.g. ETH from ETHUSDT). Always uppercase, without USDT suffix.\n"
            "- entry_price: The buy/entry/average price. Use the filled price if available, otherwise the order price.\n"
            "- trade_type: 'spot' or 'futures'\n"
            "- leverage: Integer (1 for spot, actual leverage for futures like 10, 20, etc.)\n"
            "- direction: 'long' for buy/spot, 'short' for sell/short futures\n"
            "- amount_invested: Total cost/margin in USDT. If you see quantity and price, multiply them. Set 0 if unclear.\n"
            "- price_range: Suggest a reasonable range target based on the coin's price (roughly 0.3-0.5% of entry price). This is a dollar value.\n\n"
            "If you cannot identify a trade in the screenshot, return: {\"error\": \"No trade found in screenshot\"}"
        )

        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {
                            "inline_data": {
                                "mime_type": "image/jpeg",
                                "data": b64_image
                            }
                        }
                    ]
                }
            ]
        }

        for attempt in range(3):
            try:
                async with self.session.post(
                    GEMINI_API_URL, headers=headers, json=payload,
                    timeout=aiohttp.ClientTimeout(total=30)
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        candidates = data.get("candidates", [])
                        if candidates:
                            text = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
                            # Clean JSON from markdown
                            clean = text.strip()
                            if clean.startswith("```json"): clean = clean[7:]
                            elif clean.startswith("```"): clean = clean[3:]
                            if clean.endswith("```"): clean = clean[:-3]
                            try:
                                result = json.loads(clean.strip())
                                if "error" in result:
                                    logger.warning(f"Screenshot AI: {result['error']}")
                                    return None
                                return result
                            except json.JSONDecodeError as e:
                                logger.error(f"Screenshot AI returned invalid JSON: {e} | Raw: {text[:200]}")
                                return None
                    elif resp.status == 429:
                        logger.warning(f"Rate limited on Gemini Vision, attempt {attempt+1}/3")
                        if attempt < 2:
                            await asyncio.sleep(4 * (attempt + 1))
                            continue
                        return None
                    else:
                        error = await resp.text()
                        logger.error(f"Gemini Vision API error {resp.status}: {error[:200]}")
                        return None
            except Exception as e:
                logger.error(f"Gemini Vision request failed attempt {attempt+1}: {e}")
                if attempt < 2:
                    await asyncio.sleep(3)
                    continue
                return None
        return None

    # ─── General AI Chat ─────────────────────────────────────

    CHAT_SYSTEM_PROMPT = (
        "You are a smart, friendly personal AI assistant. You can discuss any topic — tech, science, "
        "life advice, creative ideas, coding, crypto, finance, or casual conversation. "
        "You also have deep crypto market expertise when needed. "
        "Be conversational, helpful, and concise. Use emojis naturally. "
        "Keep responses under 500 words unless the user asks for detail. "
        "Format with bullet points and bold for readability when appropriate."
    )

    async def chat(self, messages, max_tokens=800):
        """
        General AI chat with conversation history.

        Args:
            messages: list of {"role": "user"/"assistant", "content": "..."} dicts
            max_tokens: max response length

        Returns:
            AI response string, or None on failure
        """
        if not self.is_configured():
            return None

        await self._ensure_session()

        full_messages = [{"role": "system", "content": self.CHAT_SYSTEM_PROMPT}] + messages

        # Try providers in order: Groq → GitHub → OpenRouter → Cerebras → NVIDIA
        providers = [
            (GROQ_API_URL, self.groq_key, GROQ_MODEL, None),
            (GITHUB_API_URL, self.github_key, GITHUB_MODEL, None),
            (OPENROUTER_API_URL, self.or_key_1, OPENROUTER_MODEL_1,
             {"HTTP-Referer": "https://crypto-analyzer.app", "X-Title": "CryptoAnalyzer"}),
            (CEREBRAS_API_URL, self.cerebras_key, CEREBRAS_MODEL, None),
            (NVIDIA_API_URL, self.nvidia_key, NVIDIA_MODEL, None),
        ]

        for api_url, api_key, model, extra_headers in providers:
            if not api_key:
                continue
            try:
                headers = {
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json"
                }
                if extra_headers:
                    headers.update(extra_headers)

                payload = {
                    "model": model,
                    "messages": full_messages,
                    "max_tokens": max_tokens,
                    "temperature": 0.7,
                }

                async with self.session.post(
                    api_url, headers=headers, json=payload,
                    timeout=aiohttp.ClientTimeout(total=45)
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        choices = data.get("choices", [])
                        if choices:
                            return choices[0].get("message", {}).get("content", "")
                    elif resp.status == 429:
                        logger.warning(f"Chat rate limited on {model}, trying next...")
                        continue
                    else:
                        error = await resp.text()
                        logger.error(f"Chat API error {resp.status} ({model}): {error[:200]}")
                        continue
            except Exception as e:
                logger.error(f"Chat failed ({model}): {e}")
                continue

        return None

    async def chat_with_image(self, image_bytes: bytes, user_text: str, chat_history: list = None, max_tokens=800):
        """
        General image discussion using Gemini Vision.
        Sends the image + user text for analysis/conversation.

        Args:
            image_bytes: Raw image bytes
            user_text: User's question/caption about the image
            chat_history: Optional conversation history for context
            max_tokens: Max response length

        Returns:
            AI response string, or None on failure
        """
        if not self.gemini_key:
            return None

        await self._ensure_session()

        import base64
        b64_image = base64.b64encode(image_bytes).decode("utf-8")

        headers = {
            "Content-Type": "application/json",
            "X-goog-api-key": self.gemini_key
        }

        # Build context from chat history
        context = ""
        if chat_history and len(chat_history) > 0:
            recent = chat_history[-6:]  # Last 6 messages for context
            context = "Recent conversation context:\n"
            for msg in recent:
                role = "User" if msg["role"] == "user" else "Assistant"
                context += f"{role}: {msg['content'][:200]}\n"
            context += "\n"

        prompt = (
            f"{self.CHAT_SYSTEM_PROMPT}\n\n"
            f"{context}"
            f"The user sent you a photo with this message: {user_text}\n\n"
            "Respond naturally and helpfully. If the image contains text, data, charts, code, "
            "or anything useful, analyze and discuss it. Be conversational."
        )

        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {
                            "inline_data": {
                                "mime_type": "image/jpeg",
                                "data": b64_image
                            }
                        }
                    ]
                }
            ]
        }

        for attempt in range(3):
            try:
                async with self.session.post(
                    GEMINI_API_URL, headers=headers, json=payload,
                    timeout=aiohttp.ClientTimeout(total=30)
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        candidates = data.get("candidates", [])
                        if candidates:
                            parts = candidates[0].get("content", {}).get("parts", [])
                            if parts:
                                return parts[0].get("text", "")
                    elif resp.status == 429:
                        logger.warning(f"Rate limited on Gemini Vision chat, attempt {attempt+1}/3")
                        if attempt < 2:
                            await asyncio.sleep(4 * (attempt + 1))
                            continue
                        return None
                    else:
                        error = await resp.text()
                        logger.error(f"Gemini Vision chat error {resp.status}: {error[:200]}")
                        return None
            except Exception as e:
                logger.error(f"Gemini Vision chat failed attempt {attempt+1}: {e}")
                if attempt < 2:
                    await asyncio.sleep(3)
                    continue
                return None
        return None
