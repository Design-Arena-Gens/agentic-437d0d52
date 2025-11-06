from __future__ import annotations

from dataclasses import dataclass
from typing import Deque, Dict, Optional, Tuple
from collections import deque
import time
import numpy as np


@dataclass
class SymbolState:
    last_prices: Deque[Tuple[float, float]]  # (timestamp, price)
    last_60s_prices: Deque[Tuple[float, float]]
    last_signal_ts: float

    def __init__(self) -> None:
        self.last_prices = deque(maxlen=120)
        self.last_60s_prices = deque(maxlen=600)
        self.last_signal_ts = 0.0


def pct_change(a: float, b: float) -> float:
    if a == 0:
        return 0.0
    return (b - a) / a * 100.0


def rolling_change(prices: Deque[Tuple[float, float]], window_seconds: int, now_ts: float) -> Optional[float]:
    if not prices:
        return None
    # find first element within window
    start_price = None
    end_price = None
    for ts, p in prices:
        if ts >= now_ts - window_seconds:
            if start_price is None:
                start_price = p
            end_price = p
    if start_price is None or end_price is None:
        return None
    return pct_change(start_price, end_price)


@dataclass
class TriggerThresholds:
    price_30s_change_pct: float
    price_60s_change_pct: float
    volume_spike_x: float
    taker_buy_ratio: float
    ob_imbalance_bid: float
    squeeze_bb_width: float
    squeeze_expansion_x: float
    signal_cooldown_sec: int


@dataclass
class EnrichedMarketSnapshot:
    symbol: str
    last_price: float
    now_ts: float
    vol_spike_x: Optional[float]
    taker_buy_ratio: Optional[float]
    ob_bid_pct: Optional[float]
    bb_prev_width: Optional[float]
    bb_curr_width: Optional[float]


def bollinger_bandwidth(close_prices: np.ndarray, period: int = 20) -> Optional[float]:
    if len(close_prices) < period:
        return None
    window = close_prices[-period:]
    sma = np.mean(window)
    std = np.std(window)
    if sma == 0:
        return None
    upper = sma + 2 * std
    lower = sma - 2 * std
    width = (upper - lower) / sma
    return float(width)


def should_signal(state: SymbolState, snapshot: EnrichedMarketSnapshot, th: TriggerThresholds) -> Tuple[bool, str]:
    now_ts = snapshot.now_ts

    # Cooldown
    if now_ts - state.last_signal_ts < th.signal_cooldown_sec:
        return False, "cooldown"

    c30 = rolling_change(state.last_prices, 30, now_ts)
    c60 = rolling_change(state.last_prices, 60, now_ts)
    if c30 is None or c60 is None:
        return False, "insufficient_price_window"

    if c30 < th.price_30s_change_pct or c60 < th.price_60s_change_pct:
        return False, "price_change_insufficient"

    if snapshot.vol_spike_x is None or snapshot.vol_spike_x < th.volume_spike_x:
        return False, "volume_spike_low"

    if snapshot.taker_buy_ratio is None or snapshot.taker_buy_ratio < th.taker_buy_ratio:
        return False, "taker_buy_low"

    if snapshot.ob_bid_pct is None or snapshot.ob_bid_pct < th.ob_imbalance_bid:
        return False, "orderbook_imbalance_low"

    if snapshot.bb_prev_width is None or snapshot.bb_curr_width is None:
        return False, "no_bb_data"

    if not (snapshot.bb_prev_width < th.squeeze_bb_width and snapshot.bb_curr_width > snapshot.bb_prev_width * th.squeeze_expansion_x):
        return False, "no_squeeze_breakout"

    details = (
        f"?30s={c30:.2f}% ?60s={c60:.2f}% | "
        f"VolSpike?{snapshot.vol_spike_x:.1f}x | TB%={snapshot.taker_buy_ratio:.2f} | "
        f"OB_bid%={snapshot.ob_bid_pct:.2f} | BB {snapshot.bb_prev_width:.3f}?{snapshot.bb_curr_width:.3f}"
    )
    return True, details
