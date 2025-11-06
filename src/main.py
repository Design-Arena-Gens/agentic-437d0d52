from __future__ import annotations

import asyncio
import argparse
import os

from .config import SETTINGS
from .detector import run_detector


async def self_test() -> int:
    # Simple logic checks without network
    from .strategies import SymbolState, TriggerThresholds, EnrichedMarketSnapshot, should_signal
    import time

    state = SymbolState()
    now = time.time()
    # simulate price rising 2% in 60s
    base = 1.0
    for i in range(61):
        state.last_prices.append((now - 60 + i, base * (1 + 0.02 * (i / 60.0))))
        state.last_60s_prices.append((now - 60 + i, base * (1 + 0.02 * (i / 60.0))))

    th = TriggerThresholds(
        price_30s_change_pct=1.0,
        price_60s_change_pct=1.6,
        volume_spike_x=4.0,
        taker_buy_ratio=0.60,
        ob_imbalance_bid=0.62,
        squeeze_bb_width=0.08,
        squeeze_expansion_x=1.5,
        signal_cooldown_sec=1,
    )

    snap = EnrichedMarketSnapshot(
        symbol="TESTUSDT",
        last_price=1.02,
        now_ts=now,
        vol_spike_x=5.0,
        taker_buy_ratio=0.7,
        ob_bid_pct=0.7,
        bb_prev_width=0.05,
        bb_curr_width=0.10,
    )

    ok, reason = should_signal(state, snap, th)
    return 0 if ok else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Binance Early Pump Detector")
    parser.add_argument("--self-test", action="store_true", help="Run quick logic self-test and exit")
    args = parser.parse_args()

    if args.self_test:
        code = asyncio.run(self_test())
        raise SystemExit(code)

    if not SETTINGS.has_telegram:
        print("[WARN] Telegram is not configured. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")

    asyncio.run(run_detector())


if __name__ == "__main__":
    main()
