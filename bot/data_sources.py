"""Real XAU/USD price data from free sources.

1. Twelve Data (spot XAU/USD), used when the TWELVEDATA_API_KEY secret is set. Free plan: 800 requests/day.
2. Yahoo Finance (COMEX gold futures GC=F) as a fallback with no key (and always for the 1-minute chart). Unofficial and sometimes refuses
   requests from cloud servers; futures trade a few dollars above spot.

Returns candles as {"t": open time unix seconds UTC, "o", "h", "l", "c"}, oldest first,
including the candle that is still forming.
"""
from __future__ import annotations

import calendar
import json
import os
import time
import urllib.parse
import urllib.request

from strategy import H4, resample

USER_AGENT = "Mozilla/5.0 (paper-bot; +https://github.com)"


class DataError(Exception):
    pass


def _get_json(url: str, timeout: int = 20) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    last_err = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:  # network hiccup, retry a little later
            last_err = e
            time.sleep(2 + attempt * 3)
    raise DataError(f"request failed: {last_err}")


def _twelvedata(key: str, interval: str, outputsize: int) -> list[dict]:
    q = urllib.parse.urlencode({
        "symbol": "XAU/USD", "interval": interval, "outputsize": outputsize,
        "timezone": "UTC", "apikey": key,
    })
    data = _get_json(f"https://api.twelvedata.com/time_series?{q}")
    if data.get("status") != "ok":
        raise DataError(f"Twelve Data: {data.get('message', 'unknown error')}")
    out = []
    for v in data.get("values", []):
        t = calendar.timegm(time.strptime(v["datetime"], "%Y-%m-%d %H:%M:%S"))
        out.append({"t": t, "o": float(v["open"]), "h": float(v["high"]),
                    "l": float(v["low"]), "c": float(v["close"])})
    out.sort(key=lambda c: c["t"])
    return out


def _yahoo(symbol: str, interval: str, rng: str) -> list[dict]:
    q = urllib.parse.urlencode({"interval": interval, "range": rng, "includePrePost": "false"})
    data = _get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?{q}")
    try:
        res = data["chart"]["result"][0]
        ts = res["timestamp"]
        quote = res["indicators"]["quote"][0]
    except (KeyError, IndexError, TypeError):
        raise DataError(f"Yahoo: unexpected answer {str(data)[:200]}")
    out = []
    for i, t in enumerate(ts):
        o, h, l, c = quote["open"][i], quote["high"][i], quote["low"][i], quote["close"][i]
        if None in (o, h, l, c):
            continue
        out.append({"t": int(t), "o": float(o), "h": float(h), "l": float(l), "c": float(c)})
    out.sort(key=lambda c: c["t"])
    return _align(out, YAHOO_SECONDS.get(interval, 0))


YAHOO_SECONDS = {"1m": 60, "5m": 5 * 60, "15m": 15 * 60, "60m": 60 * 60}


def _align(candles: list[dict], seconds: int) -> list[dict]:
    """Yahoo stamps the still-forming candle with the time of the last trade. Put every candle on its
    period start and merge any that then share a start."""
    if seconds <= 0:
        return candles
    out: list[dict] = []
    for c in candles:
        t = c["t"] - (c["t"] % seconds)
        if out and out[-1]["t"] == t:
            b = out[-1]
            b["h"] = max(b["h"], c["h"])
            b["l"] = min(b["l"], c["l"])
            b["c"] = c["c"]
        else:
            out.append({"t": t, "o": c["o"], "h": c["h"], "l": c["l"], "c": c["c"]})
    return out


def fetch(cfg: dict | None = None, need_trend: bool = True) -> dict:
    """Returns {"source", "instrument", "signal": candles, "trend": candles or None, "trend_tf": seconds}.

    1-minute mode always uses Yahoo: polling every minute would pass Twelve Data's free daily limit."""
    tf = (cfg or {}).get("timeframe", "15m")
    if tf == "1m":
        signal = _yahoo("GC=F", "1m", "2d")
        trend = _yahoo("GC=F", "15m", "5d") if need_trend else None
        return {"source": "Yahoo Finance", "instrument": "GC=F (hợp đồng tương lai vàng COMEX)",
                "signal": signal, "trend": trend, "trend_tf": 15 * 60}

    key = os.environ.get("TWELVEDATA_API_KEY", "").strip()
    if tf == "5m":
        if key:
            m5 = _twelvedata(key, "5min", 500)
            h1 = _twelvedata(key, "1h", 300) if need_trend else None
            return {"source": "Twelve Data", "instrument": "XAU/USD (giá vàng giao ngay)",
                    "signal": m5, "trend": h1, "trend_tf": 3600}
        m5 = _yahoo("GC=F", "5m", "5d")
        h1 = _yahoo("GC=F", "60m", "60d") if need_trend else None
        return {"source": "Yahoo Finance", "instrument": "GC=F (hợp đồng tương lai vàng COMEX)",
                "signal": m5, "trend": h1, "trend_tf": 3600}

    if key:
        m15 = _twelvedata(key, "15min", 500)
        h4 = _twelvedata(key, "4h", 300) if need_trend else None
        return {"source": "Twelve Data", "instrument": "XAU/USD (giá vàng giao ngay)",
                "signal": m15, "trend": h4, "trend_tf": H4}

    m15 = _yahoo("GC=F", "15m", "5d")
    h4 = resample(_yahoo("GC=F", "60m", "60d"), H4) if need_trend else None
    return {"source": "Yahoo Finance", "instrument": "GC=F (hợp đồng tương lai vàng COMEX)",
            "signal": m15, "trend": h4, "trend_tf": H4}
