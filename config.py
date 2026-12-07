"""Настройки NEVVA AI. Секреты читаются только из окружения."""
from __future__ import annotations
import os

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)
BRAND = os.getenv("BRAND", "NEVVA AI").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
SUPPORT_URL = os.getenv("SUPPORT_URL", "").strip()
CHANNEL_URL = os.getenv("CHANNEL_URL", "").strip()
AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
AI_MODEL = os.getenv("AI_MODEL", "gpt-4o-mini").strip()
AI_FAST_MODEL = os.getenv("AI_FAST_MODEL", "nvidia/nemotron-3.5-bolt-e4b").strip()
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://integrate.api.nvidia.com/v1").strip().rstrip("/")
for suffix in ("/chat/completions", "/models"):
    if AI_BASE_URL.endswith(suffix):
        AI_BASE_URL = AI_BASE_URL[:-len(suffix)].rstrip("/")
if "integrate.api.nvidia.com" in AI_BASE_URL and not AI_BASE_URL.endswith("/v1"):
    AI_BASE_URL += "/v1"
RUNWAY_API_KEY = os.getenv("RUNWAY_API_KEY", "").strip()
DATABASE_PATH = os.getenv("DATABASE_PATH", "/data/nevva.sqlite3").strip()
USE_PREMIUM_EMOJI = os.getenv("USE_PREMIUM_EMOJI", "0") == "1"
