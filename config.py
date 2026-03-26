"""
Configuration for Crypto Analyzer
"""
import os
from dotenv import load_dotenv

load_dotenv()

# ─── Telegram Bot ───────────────────────────────────────────
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = int(os.getenv("TELEGRAM_CHAT_ID", "0"))

# ─── Free AI API (Groq - free tier: 30 RPM, 14.4K tokens/min) ──
# Get your free key at https://console.groq.com/keys
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = "llama-3.3-70b-versatile"
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"

# ─── OpenRouter (free DeepSeek V3 — deep analysis) ──────────
# Get free key at https://openrouter.ai/keys (sign up free)
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_API_KEY_2 = os.getenv("OPENROUTER_API_KEY_2", "")
OPENROUTER_MODEL_1 = "google/gemini-3.1-pro-preview"
OPENROUTER_MODEL_2 = "z-ai/glm-5"
OPENROUTER_MODEL_3 = "deepseek/deepseek-r1"
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"

# ─── Cerebras (free Llama 3.3 70B — 14,400 req/day) ────────
# Get free key at https://cloud.cerebras.ai (sign up free)
CEREBRAS_API_KEY = os.getenv("CEREBRAS_API_KEY", "")
CEREBRAS_MODEL = "qwen-3-235b-a22b-instruct-2507"
CEREBRAS_API_URL = "https://api.cerebras.ai/v1/chat/completions"

# ─── Gemini (Google AI) ─────────────────────────────────────
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent"

# ─── NVIDIA API (DeepSeek V3) ──────────────────────────────
NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY", "")
NVIDIA_MODEL = "deepseek-ai/deepseek-v3.2"
NVIDIA_API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"

# ─── GitHub Models API ──────────────────────────────────────
GITHUB_API_KEY = os.getenv("GITHUB_API_KEY", "")
GITHUB_API_KEY_2 = os.getenv("GITHUB_API_KEY_2", "")
GITHUB_MODEL = "gpt-4o"  # Can also be "gpt-4o-mini" or others
GITHUB_API_URL = "https://models.inference.ai.azure.com/chat/completions"

# ─── CoinGecko API (free, no key needed) ────────────────────
COINGECKO_BASE_URL = "https://api.coingecko.com/api/v3"

# ─── Monitoring Settings ────────────────────────────────────
PRICE_CHECK_INTERVAL = 30          # seconds between price checks
PRICE_CHANGE_THRESHOLD = 1.0       # % change to trigger alert
CRASH_THRESHOLD = 3.0              # % market cap drop in 1h = crash
VOLUME_SPIKE_MULTIPLIER = 2.0      # volume > 2x avg = spike
RSI_OVERSOLD = 30                  # RSI below this = oversold
RSI_OVERBOUGHT = 70                # RSI above this = overbought

# ─── Risk Management ───────────────────────────────────────
MAX_RISK_PER_TRADE = 0.02          # 2% of portfolio per trade
DEFAULT_STOP_LOSS_PCT = 5.0        # default stop-loss %
DEFAULT_TAKE_PROFIT_PCT = 10.0     # default take-profit %
MAX_CONCURRENT_TRADES = 5          # max open trades at once
MAX_DRAWDOWN_ALERT_PCT = 10.0      # alert if portfolio drops > 10%
FUTURES_LEVERAGE = 10              # leverage for futures trades

# ─── Chart Settings ─────────────────────────────────────────
CHART_STYLE = "dark"               # dark | light
CHART_WIDTH = 12                   # figure width (inches)
CHART_HEIGHT = 8                   # figure height (inches)

# ─── Backtest Defaults ──────────────────────────────────────
BACKTEST_DEFAULT_DAYS = 30
BACKTEST_MAX_DAYS = 365

# ─── Auto-Trading ───────────────────────────────────────────
AUTO_TRADE_ENABLED = True
AUTO_TRADE_AMOUNT = 10  # Dollar amount per automated trade
TRADE_UP_ALERT_INTERVAL_MIN = 0  # Default UP alert interval in minutes. 0 = OFF. Controllable via /settings in Telegram.

# ─── Tracked Coins ──────────────────────────────────────────
# Top coins to monitor (CoinGecko IDs)
TRACKED_COINS = [
    "bitcoin", "ethereum", "binancecoin", "solana", "ripple",
    "cardano", "dogecoin", "polkadot", "avalanche-2", "chainlink",
    "polygon-pos", "tron", "litecoin", "uniswap", "stellar",
    "near", "aptos", "sui", "arbitrum", "optimism",
    "injective-protocol", "render-token", "fetch-ai", "pepe",
    "shiba-inu", "bonk1", "floki", "worldcoin-wld", "sei-network",
    "celestia", "jupiter-exchange-solana", "jito-governance-token",
    "ondo-finance", "ethena", "mantra-dao", "kaspa", "hedera-hashgraph",
    "internet-computer", "vechain", "filecoin", "aave", "maker",
    "thorchain", "the-graph", "lido-dao", "rocket-pool", "pendle",
    "matic-network", "immutable-x", "gala"
]

# ─── Database ────────────────────────────────────────────────
DB_PATH = "crypto_analyzer.db"

# ─── Schedule ────────────────────────────────────────────────
DAILY_SUMMARY_HOUR = 8    # 8 AM IST
DAILY_SUMMARY_MINUTE = 0
TRENDING_CHECK_HOURS = 4  # Check trending every 4 hours
