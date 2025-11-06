from __future__ import annotations

import os
from pydantic import BaseModel, Field
from dotenv import load_dotenv
from typing import List, Set


load_dotenv()


class Settings(BaseModel):
    telegram_bot_token: str = Field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", ""))
    telegram_chat_id: str = Field(default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", ""))

    binance_api_key: str = Field(default_factory=lambda: os.getenv("BINANCE_API_KEY", ""))
    binance_api_secret: str = Field(default_factory=lambda: os.getenv("BINANCE_API_SECRET", ""))

    quote_assets: List[str] = Field(default_factory=lambda: [s.strip().upper() for s in os.getenv("QUOTE_ASSETS", "USDT").split(",") if s.strip()])
    symbols_blacklist: Set[str] = Field(default_factory=lambda: {s.strip().upper() for s in os.getenv("SYMBOLS_BLACKLIST", "").split(",") if s.strip()})

    min_24h_quote_volume: float = Field(default_factory=lambda: float(os.getenv("MIN_24H_QUOTE_VOLUME", "5000000")))

    price_30s_change_pct: float = Field(default_factory=lambda: float(os.getenv("PRICE_30S_CHANGE_PCT", "1.0")))
    price_60s_change_pct: float = Field(default_factory=lambda: float(os.getenv("PRICE_60S_CHANGE_PCT", "1.6")))
    volume_spike_x: float = Field(default_factory=lambda: float(os.getenv("VOLUME_SPIKE_X", "4.0")))
    taker_buy_ratio: float = Field(default_factory=lambda: float(os.getenv("TAKER_BUY_RATIO", "0.60")))
    ob_imbalance_bid: float = Field(default_factory=lambda: float(os.getenv("OB_IMBALANCE_BID", "0.62")))
    squeeze_bb_width: float = Field(default_factory=lambda: float(os.getenv("SQUEEZE_BB_WIDTH", "0.08")))
    squeeze_expansion_x: float = Field(default_factory=lambda: float(os.getenv("SQUEEZE_EXPANSION_X", "1.5")))

    signal_cooldown_sec: int = Field(default_factory=lambda: int(os.getenv("SIGNAL_COOLDOWN_SEC", "900")))

    @property
    def has_telegram(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)


SETTINGS = Settings()
