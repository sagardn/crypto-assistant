"""
SQLite database for storing price history, portfolio, and alerts.
"""

import aiosqlite
import sqlite3
import json
import time
from config import DB_PATH


class Database:
    def __init__(self):
        self.db_path = DB_PATH
        self.db = None

    async def connect(self):
        self.db = await aiosqlite.connect(self.db_path)
        self.db.row_factory = aiosqlite.Row
        await self._create_tables()

    async def close(self):
        if self.db:
            await self.db.close()

    async def _create_tables(self):
        await self.db.executescript("""
            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                coin_id TEXT NOT NULL,
                price REAL NOT NULL,
                market_cap REAL,
                volume_24h REAL,
                price_change_24h REAL,
                timestamp REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS portfolio (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                coin_id TEXT NOT NULL UNIQUE,
                symbol TEXT NOT NULL,
                amount REAL NOT NULL,
                buy_price REAL DEFAULT 0,
                added_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                coin_id TEXT NOT NULL,
                alert_type TEXT NOT NULL,
                target_price REAL,
                is_active INTEGER DEFAULT 1,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS price_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                coin_id TEXT NOT NULL,
                price REAL NOT NULL,
                timestamp REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS market_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                total_market_cap REAL NOT NULL,
                btc_dominance REAL,
                timestamp REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_price_history_coin
                ON price_history(coin_id, timestamp);
            CREATE INDEX IF NOT EXISTS idx_snapshots_coin
                ON price_snapshots(coin_id, timestamp);
            CREATE INDEX IF NOT EXISTS idx_market_ts
                ON market_snapshots(timestamp);

            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                coin_id TEXT NOT NULL,
                symbol TEXT NOT NULL,
                trade_type TEXT NOT NULL DEFAULT 'spot',
                entry_price REAL NOT NULL,
                price_range REAL NOT NULL,
                investment_amount REAL DEFAULT 0,
                stop_loss REAL DEFAULT 0,
                take_profit REAL DEFAULT 0,
                is_active INTEGER DEFAULT 1,
                last_alert_price REAL DEFAULT 0,
                last_alert_time REAL DEFAULT 0,
                opened_at REAL NOT NULL,
                closed_at REAL DEFAULT 0,
                highest_price REAL DEFAULT 0,
                direction TEXT NOT NULL DEFAULT 'long'
            );

            CREATE TABLE IF NOT EXISTS smart_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                coin_id TEXT NOT NULL,
                alert_type TEXT NOT NULL,
                threshold REAL NOT NULL,
                extra_param TEXT DEFAULT '',
                is_active INTEGER DEFAULT 1,
                created_at REAL NOT NULL,
                triggered_at REAL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS backtest_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                coin_id TEXT NOT NULL,
                strategy TEXT NOT NULL,
                days INTEGER NOT NULL,
                result_json TEXT NOT NULL,
                created_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_smart_alerts_active
                ON smart_alerts(is_active, coin_id);
        """)
        await self.db.commit()

        # Safely add new columns if upgrading database
        for col, col_type, default in [
            ("highest_price", "REAL", "0"), ("stop_loss", "REAL", "0"), ("take_profit", "REAL", "0"),
            ("leverage", "REAL", "1"), ("direction", "TEXT", "'long'"), ("exit_price", "REAL", "0")
        ]:
            try:
                await self.db.execute(f"ALTER TABLE trades ADD COLUMN {col} {col_type} DEFAULT {default}")
                await self.db.commit()
            except sqlite3.OperationalError:
                pass  # Column already exists

    # ─── Price History ───────────────────────────────────────

    async def save_price(self, coin_id, price, market_cap=None,
                         volume_24h=None, price_change_24h=None):
        await self.db.execute(
            """INSERT INTO price_history
               (coin_id, price, market_cap, volume_24h, price_change_24h, timestamp)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (coin_id, price, market_cap, volume_24h, price_change_24h, time.time())
        )
        await self.db.commit()

    async def save_price_snapshot(self, coin_id, price):
        await self.db.execute(
            "INSERT INTO price_snapshots (coin_id, price, timestamp) VALUES (?, ?, ?)",
            (coin_id, price, time.time())
        )
        await self.db.commit()

    async def get_recent_prices(self, coin_id, limit=50):
        cursor = await self.db.execute(
            """SELECT price, timestamp FROM price_snapshots
               WHERE coin_id = ? ORDER BY timestamp DESC LIMIT ?""",
            (coin_id, limit)
        )
        rows = await cursor.fetchall()
        return [(row[0], row[1]) for row in rows]

    async def get_price_at(self, coin_id, seconds_ago):
        target_time = time.time() - seconds_ago
        cursor = await self.db.execute(
            """SELECT price, timestamp FROM price_snapshots
               WHERE coin_id = ? AND timestamp <= ?
               ORDER BY timestamp DESC LIMIT 1""",
            (coin_id, target_time)
        )
        row = await cursor.fetchone()
        return row[0] if row else None

    # ─── Market Snapshots ────────────────────────────────────

    async def save_market_snapshot(self, total_market_cap, btc_dominance=None):
        await self.db.execute(
            """INSERT INTO market_snapshots
               (total_market_cap, btc_dominance, timestamp) VALUES (?, ?, ?)""",
            (total_market_cap, btc_dominance, time.time())
        )
        await self.db.commit()

    async def get_market_cap_at(self, seconds_ago):
        target_time = time.time() - seconds_ago
        cursor = await self.db.execute(
            """SELECT total_market_cap, timestamp FROM market_snapshots
               WHERE timestamp <= ? ORDER BY timestamp DESC LIMIT 1""",
            (target_time,)
        )
        row = await cursor.fetchone()
        return row[0] if row else None

    # ─── Portfolio ───────────────────────────────────────────

    async def add_to_portfolio(self, coin_id, symbol, amount, buy_price=0):
        await self.db.execute(
            """INSERT INTO portfolio (coin_id, symbol, amount, buy_price, added_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(coin_id) DO UPDATE SET
               amount = amount + ?, buy_price = ?""",
            (coin_id, symbol, amount, buy_price, time.time(), amount, buy_price)
        )
        await self.db.commit()

    async def remove_from_portfolio(self, coin_id):
        await self.db.execute(
            "DELETE FROM portfolio WHERE coin_id = ?", (coin_id,)
        )
        await self.db.commit()

    async def get_portfolio(self):
        cursor = await self.db.execute("SELECT * FROM portfolio")
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    # ─── Price Alerts ────────────────────────────────────────

    async def add_alert(self, coin_id, alert_type, target_price):
        await self.db.execute(
            """INSERT INTO alerts (coin_id, alert_type, target_price, created_at)
               VALUES (?, ?, ?, ?)""",
            (coin_id, alert_type, target_price, time.time())
        )
        await self.db.commit()

    async def get_active_alerts(self):
        cursor = await self.db.execute(
            "SELECT * FROM alerts WHERE is_active = 1"
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def deactivate_alert(self, alert_id):
        await self.db.execute(
            "UPDATE alerts SET is_active = 0 WHERE id = ?", (alert_id,)
        )
        await self.db.commit()

    # ─── Trades ───────────────────────────────────────────────

    async def open_trade(self, coin_id, symbol, entry_price, price_range,
                         trade_type="spot", investment_amount=0,
                         stop_loss=0, take_profit=0, leverage=1, direction="long"):
        """Open a new trade position (spot or futures)."""
        # Close any existing active trade for this coin
        await self.db.execute(
            "UPDATE trades SET is_active = 0, closed_at = ? WHERE coin_id = ? AND is_active = 1",
            (time.time(), coin_id)
        )
        await self.db.execute(
            """INSERT INTO trades
               (coin_id, symbol, trade_type, entry_price, price_range,
                investment_amount, stop_loss, take_profit, leverage, is_active, opened_at, highest_price, direction)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)""",
            (coin_id, symbol, trade_type, entry_price, price_range,
             investment_amount, stop_loss, take_profit, leverage, time.time(), entry_price, direction)
        )
        await self.db.commit()

    async def close_trade(self, coin_id, exit_price=0):
        """Mark a trade as sold/closed and store exit price."""
        await self.db.execute(
            "UPDATE trades SET is_active = 0, closed_at = ?, exit_price = ? WHERE coin_id = ? AND is_active = 1",
            (time.time(), exit_price, coin_id)
        )
        await self.db.commit()

    async def get_closed_trades(self):
        """Get all closed trade positions."""
        cursor = await self.db.execute(
            "SELECT * FROM trades WHERE is_active = 0 ORDER BY closed_at DESC"
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def get_active_trades(self):
        """Get all open trade positions."""
        cursor = await self.db.execute(
            "SELECT * FROM trades WHERE is_active = 1"
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def count_active_trades(self):
        """Count active trades."""
        cursor = await self.db.execute(
            "SELECT COUNT(*) FROM trades WHERE is_active = 1"
        )
        row = await cursor.fetchone()
        return row[0] if row else 0

    async def update_trade_alert(self, trade_id, current_price):
        """Update last alert info for a trade."""
        await self.db.execute(
            "UPDATE trades SET last_alert_price = ?, last_alert_time = ? WHERE id = ?",
            (current_price, time.time(), trade_id)
        )
        await self.db.commit()

    async def update_highest_price(self, trade_id, price):
        """Update highest price recorded during this trade for trailing stops."""
        await self.db.execute(
            "UPDATE trades SET highest_price = ? WHERE id = ?",
            (price, trade_id)
        )
        await self.db.commit()

    # ─── Smart Alerts ─────────────────────────────────────────

    async def add_smart_alert(self, coin_id, alert_type, threshold, extra_param=""):
        """Add a smart alert (price_above, price_below, rsi_oversold, rsi_overbought, volume_spike, ma_cross)."""
        await self.db.execute(
            """INSERT INTO smart_alerts (coin_id, alert_type, threshold, extra_param, is_active, created_at)
               VALUES (?, ?, ?, ?, 1, ?)""",
            (coin_id, alert_type, threshold, extra_param, time.time())
        )
        await self.db.commit()

    async def get_active_smart_alerts(self):
        """Get all active smart alerts."""
        cursor = await self.db.execute(
            "SELECT * FROM smart_alerts WHERE is_active = 1"
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def deactivate_smart_alert(self, alert_id):
        """Deactivate a smart alert after it triggers or is deleted."""
        await self.db.execute(
            "UPDATE smart_alerts SET is_active = 0, triggered_at = ? WHERE id = ?",
            (time.time(), alert_id)
        )
        await self.db.commit()

    async def delete_smart_alert(self, alert_id):
        """Delete a smart alert by ID."""
        await self.db.execute(
            "DELETE FROM smart_alerts WHERE id = ?", (alert_id,)
        )
        await self.db.commit()

    # ─── Backtest Results ─────────────────────────────────────

    async def save_backtest(self, coin_id, strategy, days, result_json):
        """Save a backtest result."""
        await self.db.execute(
            """INSERT INTO backtest_results (coin_id, strategy, days, result_json, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (coin_id, strategy, days, result_json, time.time())
        )
        await self.db.commit()

    # ─── Cleanup ─────────────────────────────────────────────

    async def cleanup_old_data(self, days=7):
        """Remove data older than N days to keep DB small."""
        cutoff = time.time() - (days * 86400)
        await self.db.execute(
            "DELETE FROM price_snapshots WHERE timestamp < ?", (cutoff,)
        )
        await self.db.execute(
            "DELETE FROM price_history WHERE timestamp < ?", (cutoff,)
        )
        await self.db.execute(
            "DELETE FROM market_snapshots WHERE timestamp < ?", (cutoff,)
        )
        await self.db.commit()
