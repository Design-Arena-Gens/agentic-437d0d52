from __future__ import annotations

import asyncio
import json
import time
from typing import Optional

import aiohttp

from .config import SETTINGS


class TelegramNotifier:
    def __init__(self, bot_token: str, chat_id: str) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self._base_url = f"https://api.telegram.org/bot{bot_token}"

    async def send_message(self, text: str, disable_web_page_preview: bool = True) -> bool:
        if not self.bot_token or not self.chat_id:
            return False
        url = f"{self._base_url}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "Markdown",
            "disable_web_page_preview": disable_web_page_preview,
        }
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                return resp.status == 200


NOTIFIER = TelegramNotifier(SETTINGS.telegram_bot_token, SETTINGS.telegram_chat_id)
