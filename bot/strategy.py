"""Strategy maths shared by the paper bot (same logic as MQL5/Experts/GoldTrendEA.mq5).

Candles are dicts: {"t": open time (unix seconds, UTC), "o", "h", "l", "c"}.
"""
from __future__ import annotations

import math
from typing import Optional

M15 = 15 * 60
H4 = 4 * 60 * 60


def ema(values: list[float], period: int) -> list[Optional[float]]:
    """EMA seeded with the SMA of the first `period` values."""
    out: list[Optional[float]] = [None] * len(values)
    if period <= 0 or len(values) < period:
        return out
    k = 2.0 / (period + 1.0)
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1.0 - k)
        out[i] = prev
    return out


def atr(candles: list[dict], period: int) -> list[Optional[float]]:
    """ATR as in MetaTrader 5 iATR: simple average of the true range."""
    out: list[Optional[float]] = [None] * len(candles)
    trs: list[float] = []
    for i, c in enumerate(candles):
        if i == 0:
            tr = c["h"] - c["l"]
        else:
            pc = candles[i - 1]["c"]
            tr = max(c["h"] - c["l"], abs(c["h"] - pc), abs(c["l"] - pc))
        trs.append(tr)
        if i >= period:  # first TR uses no previous close, skip it like a warm-up
            window = trs[i - period + 1:i + 1]
            out[i] = sum(window) / period
    return out


def closed_candles(candles: list[dict], now_ts: int, tf_seconds: int) -> list[dict]:
    """Only candles whose period has fully ended."""
    return [c for c in candles if c["t"] + tf_seconds <= now_ts]


def resample(candles: list[dict], tf_seconds: int) -> list[dict]:
    """Group smaller candles into bigger ones aligned to UTC (e.g. 1h -> 4h)."""
    out: list[dict] = []
    for c in sorted(candles, key=lambda x: x["t"]):
        start = c["t"] - (c["t"] % tf_seconds)
        if out and out[-1]["t"] == start:
            b = out[-1]
            b["h"] = max(b["h"], c["h"])
            b["l"] = min(b["l"], c["l"])
            b["c"] = c["c"]
        else:
            out.append({"t": start, "o": c["o"], "h": c["h"], "l": c["l"], "c": c["c"]})
    return out


def trend_direction(trend_closed: list[dict], period: int, before_ts: int, tf_seconds: int = H4) -> int:
    """+1 if the last trend candle closed before `before_ts` is above its EMA, -1 below, 0 unknown."""
    usable = [c for c in trend_closed if c["t"] + tf_seconds <= before_ts] if trend_closed else []
    if len(usable) < period:
        return 0
    e = ema([c["c"] for c in usable], period)[-1]
    last = usable[-1]["c"]
    if e is None:
        return 0
    if last > e:
        return 1
    if last < e:
        return -1
    return 0


def crossover_signals(closed: list[dict], fast: int, slow: int) -> dict[int, int]:
    """Map candle open time -> +1 (fast crossed above slow on that candle) / -1 (crossed below)."""
    closes = [c["c"] for c in closed]
    ef = ema(closes, fast)
    es = ema(closes, slow)
    sig: dict[int, int] = {}
    for i in range(1, len(closed)):
        a0, b0, a1, b1 = ef[i - 1], es[i - 1], ef[i], es[i]
        if None in (a0, b0, a1, b1):
            continue
        if a0 <= b0 and a1 > b1:
            sig[closed[i]["t"]] = 1
        elif a0 >= b0 and a1 < b1:
            sig[closed[i]["t"]] = -1
    return sig


def lot_size(balance: float, risk_percent: float, sl_distance: float, contract_size: float,
             lot_step: float, min_lot: float, max_lot: float) -> float:
    """Lots so that hitting the stop loses about risk_percent of balance. 0 if below the minimum."""
    if sl_distance <= 0 or contract_size <= 0 or lot_step <= 0:
        return 0.0
    risk_money = balance * risk_percent / 100.0
    lots = risk_money / (sl_distance * contract_size)
    lots = math.floor(lots / lot_step + 1e-9) * lot_step
    lots = min(lots, max_lot)
    if lots < min_lot:
        return 0.0
    digits = max(0, round(-math.log10(lot_step)))
    return round(lots, digits)


def in_session(ts: int, start_hour: int, end_hour: int) -> bool:
    h = (ts // 3600) % 24
    if start_hour == end_hour:
        return True
    if start_hour < end_hour:
        return start_hour <= h < end_hour
    return h >= start_hour or h < end_hour
