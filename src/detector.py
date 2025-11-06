from __future__ import annotations

import asyncio
import json
import time
from typing import Dict, List, Optional, Tuple
from collections import defaultdict

import aiohttp
import numpy as np

from .config import SETTINGS
from .strategies import (
    SymbolState,
    TriggerThresholds,
    EnrichedMarketSnapshot,
    bollinger_bandwidth,
    should_signal,
)
from .notifier import NOTIFIER


BINANCE_WS_ALL_MINI_TICKER = "wss://stream.binance.com:9443/ws/!miniTicker@arr"
BINANCE_API = "https://api.binance.com"


class BinanceClient:
    def __init__(self, session: aiohttp.ClientSession) -> None:
        self.session = session

    async def get_exchange_info(self) -> dict:
        async with self.session.get(f"{BINANCE_API}/api/v3/exchangeInfo", timeout=15) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def get_24h_tickers(self) -> List[dict]:
        async with self.session.get(f"{BINANCE_API}/api/v3/ticker/24hr", timeout=15) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def get_klines(self, symbol: str, interval: str = "1m", limit: int = 200) -> List[List]:
        params = {"symbol": symbol, "interval": interval, "limit": limit}
        async with self.session.get(f"{BINANCE_API}/api/v3/klines", params=params, timeout=15) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def get_depth(self, symbol: str, limit: int = 200) -> dict:
        params = {"symbol": symbol, "limit": limit}
        async with self.session.get(f"{BINANCE_API}/api/v3/depth", params=params, timeout=15) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def get_recent_trades(self, symbol: str, limit: int = 1000) -> List[dict]:
        params = {"symbol": symbol, "limit": min(1000, limit)}
        async with self.session.get(f"{BINANCE_API}/api/v3/trades", params=params, timeout=15) as resp:
            resp.raise_for_status()
            return await resp.json()


class MarketUniverse:
    def __init__(self, quote_assets: List[str], min_quote_volume: float, blacklist: set) -> None:
        self.quote_assets = set(quote_assets)
        self.min_quote_volume = min_quote_volume
        self.blacklist = blacklist
        self.symbols: List[str] = []

    @staticmethod
    def is_spot_tradable(symbol_info: dict) -> bool:
        return symbol_info.get("status") == "TRADING"

    def filter_symbols(self, exchange_info: dict, tickers24h: List[dict]) -> List[str]:
        symbol_info_map = {s["symbol"]: s for s in exchange_info.get("symbols", [])}
        vol_map = {t["symbol"]: float(t.get("quoteVolume", 0.0)) for t in tickers24h}

        symbols = []
        for sym, info in symbol_info_map.items():
            if sym in self.blacklist:
                continue
            if not self.is_spot_tradable(info):
                continue
            # quote asset filter
            if info.get("quoteAsset") not in self.quote_assets:
                continue
            # exclude leveraged tokens
            if sym.endswith("UP") or sym.endswith("DOWN") or sym.endswith("BULL") or sym.endswith("BEAR"):
                continue
            if vol_map.get(sym, 0.0) < self.min_quote_volume:
                continue
            symbols.append(sym)
        self.symbols = sorted(symbols)
        return self.symbols


class PumpDetector:
    def __init__(self, thresholds: TriggerThresholds) -> None:
        self.thresholds = thresholds
        self.states: Dict[str, SymbolState] = defaultdict(SymbolState)
        self.last_prices: Dict[str, float] = {}

    def update_price(self, symbol: str, price: float, ts: float) -> None:
        st = self.states[symbol]
        st.last_prices.append((ts, price))
        st.last_60s_prices.append((ts, price))
        self.last_prices[symbol] = price

    async def enrich_snapshot(self, client: BinanceClient, symbol: str, now_ts: float) -> Optional[EnrichedMarketSnapshot]:
        # Fetch recent klines for volume spike and BB squeeze
        try:
            kl = await client.get_klines(symbol, interval="1m", limit=120)
        except Exception:
            return None
        closes = np.array([float(k[4]) for k in kl], dtype=float)
        vols = np.array([float(k[7]) for k in kl], dtype=float)  # quote volume in kline

        if len(closes) < 21:
            return None

        last_price = float(closes[-1])
        curr_vol = float(vols[-1])
        baseline_vol = float(np.median(vols[-21:-1])) if len(vols) >= 22 else float(np.mean(vols[:-1]))
        vol_spike_x = (curr_vol / baseline_vol) if baseline_vol > 0 else None

        bb_prev = bollinger_bandwidth(closes[:-1], period=20)
        bb_curr = bollinger_bandwidth(closes, period=20)

        # Order book imbalance
        try:
            depth = await client.get_depth(symbol, limit=100)
            bids = depth.get("bids", [])
            asks = depth.get("asks", [])
            bid_quote = sum(float(p) * float(q) for p, q in bids[:50])
            ask_quote = sum(float(p) * float(q) for p, q in asks[:50])
            ob_bid_pct = bid_quote / (bid_quote + ask_quote) if (bid_quote + ask_quote) > 0 else None
        except Exception:
            ob_bid_pct = None

        # Taker buy ratio from recent trades
        try:
            trades = await client.get_recent_trades(symbol, limit=500)
            # isBuyerMaker = True means buyer is maker => taker is seller
            taker_buy_quote = 0.0
            total_quote = 0.0
            for t in trades:
                qty = float(t.get("qty", 0.0))
                price = float(t.get("price", 0.0))
                is_buyer_maker = bool(t.get("isBuyerMaker", False))
                quote = qty * price
                total_quote += quote
                if not is_buyer_maker:  # taker buy
                    taker_buy_quote += quote
            taker_buy_ratio = (taker_buy_quote / total_quote) if total_quote > 0 else None
        except Exception:
            taker_buy_ratio = None

        snap = EnrichedMarketSnapshot(
            symbol=symbol,
            last_price=last_price,
            now_ts=now_ts,
            vol_spike_x=vol_spike_x,
            taker_buy_ratio=taker_buy_ratio,
            ob_bid_pct=ob_bid_pct,
            bb_prev_width=bb_prev,
            bb_curr_width=bb_curr,
        )
        return snap

    async def maybe_signal(self, client: BinanceClient, symbol: str, now_ts: float) -> Optional[str]:
        st = self.states[symbol]
        snap = await self.enrich_snapshot(client, symbol, now_ts)
        if snap is None:
            return None
        ok, details = should_signal(st, snap, self.thresholds)
        if not ok:
            return None
        st.last_signal_ts = now_ts
        return details


async def run_detector() -> None:
    thresholds = TriggerThresholds(
        price_30s_change_pct=SETTINGS.price_30s_change_pct,
        price_60s_change_pct=SETTINGS.price_60s_change_pct,
        volume_spike_x=SETTINGS.volume_spike_x,
        taker_buy_ratio=SETTINGS.taker_buy_ratio,
        ob_imbalance_bid=SETTINGS.ob_imbalance_bid,
        squeeze_bb_width=SETTINGS.squeeze_bb_width,
        squeeze_expansion_x=SETTINGS.squeeze_expansion_x,
        signal_cooldown_sec=SETTINGS.signal_cooldown_sec,
    )

    timeout = aiohttp.ClientTimeout(total=20)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        client = BinanceClient(session)

        # Build universe
        exchange_info, tickers24h = await asyncio.gather(
            client.get_exchange_info(), client.get_24h_tickers()
        )
        universe = MarketUniverse(
            SETTINGS.quote_assets, SETTINGS.min_24h_quote_volume, SETTINGS.symbols_blacklist
        )
        symbols = universe.filter_symbols(exchange_info, tickers24h)
        tracked = set(symbols)

        detector = PumpDetector(thresholds)

        async for symbol, price, ts in stream_all_mini_tickers():
            if symbol not in tracked:
                continue
            detector.update_price(symbol, price, ts)

            # Fast prefilter: only check symbols moving quickly over 15s
            c15 = quick_change(detector.states[symbol].last_prices, 15, ts)
            if c15 is None or c15 < thresholds.price_30s_change_pct * 0.6:
                continue

            details = await detector.maybe_signal(client, symbol, ts)
            if details:
                text = (
                    f"?? Early Pump Watch\n"
                    f"Symbol: {symbol}\nPrice: {price:.8f}\n{details}\n\n"
                    f"Idea: Breakout + Volume Spike + OB Imbalance + Taker Buy Flow\n"
                    f"Risk: Consider stop below recent 3m swing low."
                )
                await NOTIFIER.send_message(text)


def quick_change(prices_deque, window_seconds: int, now_ts: float) -> Optional[float]:
    if not prices_deque:
        return None
    start_price = None
    end_price = None
    for ts, p in prices_deque:
        if ts >= now_ts - window_seconds:
            if start_price is None:
                start_price = p
            end_price = p
    if start_price is None or end_price is None:
        return None
    if start_price == 0:
        return None
    return (end_price - start_price) / start_price * 100.0


async def stream_all_mini_tickers():
    import websockets

    uri = BINANCE_WS_ALL_MINI_TICKER
    async for ws in websockets.connect(uri, ping_interval=15, ping_timeout=10, close_timeout=5):
        try:
            async for msg in ws:
                data = json.loads(msg)
                ts = time.time()
                if isinstance(data, list):
                    for item in data:
                        s = item.get("s")
                        c = item.get("c")
                        if s and c:
                            try:
                                price = float(c)
                            except Exception:
                                continue
                            yield s, price, ts
        except Exception:
            await asyncio.sleep(2.0)
            continue
