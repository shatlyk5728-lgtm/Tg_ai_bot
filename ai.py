"""Клиент ИИ. Реальная логика постепенно переносится из bot.py без смены API."""
from openai import AsyncOpenAI
from config import AI_API_KEY, AI_BASE_URL

client = AsyncOpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL or None) if AI_API_KEY else None
