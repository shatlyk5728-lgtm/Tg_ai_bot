"""Асинхронный слой SQLite и версионируемые миграции NEVVA AI."""
from __future__ import annotations
import os
from pathlib import Path
import aiosqlite

DATABASE_PATH = os.getenv("DATABASE_PATH", "/data/nevva.sqlite3").strip()
SCHEMA_VERSION = 1

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, joined TEXT DEFAULT CURRENT_TIMESTAMP, trial_used INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS chat_history (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS premium_access (user_id INTEGER PRIMARY KEY, expires_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS daily_usage (user_id INTEGER NOT NULL, day TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(user_id, day))""",
    """CREATE TABLE IF NOT EXISTS user_modes (user_id INTEGER PRIMARY KEY, mode TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS user_models (user_id INTEGER PRIMARY KEY, model TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS premium_usage (user_id INTEGER PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0)""",
)

async def initialize_database(path: str | None = None) -> None:
    """Создаёт каталог, таблицы и фиксирует версию схемы."""
    target = path or DATABASE_PATH
    if target != ":memory:":
        Path(target).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(target) as connection:
        await connection.execute("PRAGMA foreign_keys=ON")
        await connection.execute("PRAGMA journal_mode=WAL")
        await connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        cursor = await connection.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations")
        row = await cursor.fetchone()
        current = int(row[0] or 0)
        if current < 1:
            for statement in SCHEMA:
                await connection.execute(statement)
            await connection.execute("INSERT INTO schema_migrations(version) VALUES (1)")
        await connection.commit()

async def connect(path: str | None = None) -> aiosqlite.Connection:
    """Открывает соединение; вызывающий код отвечает за закрытие."""
    target = path or DATABASE_PATH
    if target != ":memory:":
        Path(target).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    connection = await aiosqlite.connect(target)
    connection.row_factory = aiosqlite.Row
    await connection.execute("PRAGMA foreign_keys=ON")
    await connection.execute("PRAGMA journal_mode=WAL")
    return connection
