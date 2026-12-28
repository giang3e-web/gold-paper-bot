"""Paper-trading bot for XAU/USD (simulation only, no real money, no broker).

Runs the GoldTrendEA strategy on real price data each time it is started: GitHub Actions starts it
every 5 minutes for the 5-minute chart (bot/loop.py can instead call it every minute for the 1-minute chart). It only acts on what the market does from the moment it runs:
  * entries happen at the latest price at run time, on a signal candle that closed recently;
  * a stop loss / take profit is filled at its level when a candle after the entry touches it;
  * nothing is ever back-filled, edited or deleted. Each run is committed to the `bot-data`
    branch, so the git history shows when every trade was recorded.

Usage: python bot/paper_bot.py --data-dir data
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import data_sources
from strategy import (H4, M15, atr, closed_candles, crossover_signals, in_session,
                      lot_size, resample, trend_direction)

ROOT = Path(__file__).resolve().parent.parent
SIM_LABEL = "Giao dịch mô phỏng (paper trading), không phải tiền thật"
STATE_VERSION = 1


def iso(ts: int | float | None) -> str:
    if not ts:
        return ""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(ts)))


def load_json(path: Path, default):
    if path.exists():
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(path: Path, obj) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def new_state(cfg: dict, now: int) -> dict:
    return {
        "version": STATE_VERSION,
        "label": SIM_LABEL,
        "started_at": iso(now),
        "starting_balance": cfg["starting_balance"],
        "currency": cfg.get("currency", "USD"),
        "balance": cfg["starting_balance"],
        "equity": cfg["starting_balance"],
        "position": None,
        "next_id": 1,
        "last_signal_bar_t": None,
        "last_run": None,
        "last_price": None,
        "last_candle_t": None,
        "status": "starting",
        "message": "",
        "data_source": "",
        "instrument": "",
        "runs": 0,
    }


def position_pnl(pos: dict, exit_price: float, contract_size: float) -> float:
    diff = exit_price - pos["entry_price"] if pos["side"] == "buy" else pos["entry_price"] - exit_price
    return round(diff * pos["lots"] * contract_size, 2)


def find_exit(pos: dict, candles: list[dict], half_spread: float, tf: int = M15):
    """First candle after the entry that touches SL or TP. Candle prices are treated as mid prices:
    a buy closes at bid (mid - half spread), a sell at ask (mid + half spread).
    If one candle touches both, the stop loss is assumed (the worse case)."""
    start = pos["entry_ts"] - (pos["entry_ts"] % tf) + tf  # skip the candle the entry was made in
    for c in candles:
        if c["t"] < start:
            continue
        if pos["side"] == "buy":
            sl_hit = c["l"] - half_spread <= pos["sl"]
            tp_hit = pos["tp"] is not None and c["h"] - half_spread >= pos["tp"]
        else:
            sl_hit = c["h"] + half_spread >= pos["sl"]
            tp_hit = pos["tp"] is not None and c["l"] + half_spread <= pos["tp"]
        if sl_hit:
            return c, "sl", pos["sl"]
        if tp_hit:
            return c, "tp", pos["tp"]
    return None


def run(data_dir: Path, cfg: dict, now: int | None = None, market: dict | None = None) -> dict:
    now = int(now if now is not None else time.time())
    data_dir.mkdir(parents=True, exist_ok=True)

    state = load_json(data_dir / "state.json", None) or new_state(cfg, now)
    trades = load_json(data_dir / "trades.json", [])
    equity = load_json(data_dir / "equity.json", [])
    events: list[str] = []

    state["runs"] = state.get("runs", 0) + 1
    state["params"] = {k: cfg[k] for k in (
        "timeframe", "tf_seconds", "trend_tf_seconds", "fast_ema", "slow_ema", "use_trend_filter", "trend_ema", "atr_period", "sl_atr_mult",
        "tp_atr_mult", "risk_percent", "spread", "contract_size", "use_session",
        "session_start_hour_utc", "session_end_hour_utc") if k in cfg}
    state["last_run"] = iso(now)
    half = cfg["spread"] / 2.0
    cs = cfg["contract_size"]

    if market is None:
        try:
            market = data_sources.fetch(cfg)
        except data_sources.DataError as e:
            state["status"] = "data_error"
            state["message"] = f"Không lấy được dữ liệu giá: {e}"
            save_all(data_dir, state, trades, equity, None)
            return {"events": [state["message"]], "state": state}

    tf = int(cfg.get("tf_seconds", M15))
    trend_tf = int(market.get("trend_tf") or cfg.get("trend_tf_seconds", H4))
    m15 = market["signal"]          # signal-timeframe candles (1m or 15m)
    h4 = market.get("trend") or []  # trend-timeframe candles
    state["data_source"] = market.get("source", "")
    state["instrument"] = market.get("instrument", "")
    if not m15:
        state["status"] = "data_error"
        state["message"] = "Nguồn dữ liệu không trả về nến nào."
        save_all(data_dir, state, trades, equity, None)
        return {"events": [state["message"]], "state": state}

    latest = m15[-1]
    price = latest["c"]
    bid, ask = price - half, price + half
    state["last_price"] = round(price, 3)
    state["last_candle_t"] = latest["t"]
    fresh = (now - latest["t"]) <= cfg["max_data_age_minutes"] * 60
    state["status"] = "ok" if fresh else "market_closed"
    state["message"] = "" if fresh else "Không có giá mới (thị trường nghỉ hoặc dữ liệu chậm), bot không vào lệnh mới."

    closed = closed_candles(m15, now, tf)
    h4_closed = closed_candles(h4, now, trend_tf)

    # ---- 1. open position: did the market reach SL or TP? -----------------------------
    pos = state.get("position")
    if pos:
        hit = find_exit(pos, m15, half, tf)
        if hit:
            candle, reason, exit_price = hit
            pnl = position_pnl(pos, exit_price, cs)
            state["balance"] = round(state["balance"] + pnl, 2)
            trade = dict(pos)
            trade.update({
                "exit_ts": max(candle["t"], pos["entry_ts"]),
                "exit_time": iso(max(candle["t"], pos["entry_ts"])),
                "exit_candle_t": candle["t"],
                "exit_price": round(exit_price, 3),
                "exit_reason": reason,
                "pnl": pnl,
                "balance_after": state["balance"],
                "recorded_close_at": iso(now),
            })
            trades.append(trade)
            state["position"] = None
            pos = None
            events.append(f"Đóng lệnh #{trade['id']} {trade['side']} ở {trade['exit_price']} ({reason}), lãi/lỗ {pnl}")

    # ---- 2. new signal on candles that closed since the last run ----------------------
    if closed:
        last_seen = state.get("last_signal_bar_t")
        newest_closed_t = closed[-1]["t"]
        if pos is None and fresh:
            sigs = crossover_signals(closed, cfg["fast_ema"], cfg["slow_ema"])
            atrs = atr(closed, cfg["atr_period"])
            max_age = cfg["max_signal_age_minutes"] * 60
            chosen = None
            for i in range(len(closed) - 1, -1, -1):
                c = closed[i]
                if last_seen is not None and c["t"] <= last_seen:
                    break
                if now - (c["t"] + tf) > max_age:
                    break
                if sigs.get(c["t"]):
                    chosen = (i, c, sigs[c["t"]])
                    break
            if chosen:
                i, c, direction = chosen
                ok = True
                why = ""
                if cfg.get("use_trend_filter", True):
                    td = trend_direction(h4_closed, cfg["trend_ema"], c["t"] + tf, trend_tf)
                    if td != direction:
                        ok, why = False, "ngược xu hướng khung lớn"
                if ok and cfg.get("use_session", True) and not in_session(
                        now, cfg["session_start_hour_utc"], cfg["session_end_hour_utc"]):
                    ok, why = False, "ngoài giờ giao dịch"
                a = atrs[i]
                if ok and not a:
                    ok, why = False, "chưa đủ dữ liệu ATR"
                if ok:
                    side = "buy" if direction > 0 else "sell"
                    entry = ask if side == "buy" else bid
                    sl_d = a * cfg["sl_atr_mult"]
                    tp_d = a * cfg["tp_atr_mult"]
                    sl = entry - sl_d if side == "buy" else entry + sl_d
                    tp = None
                    if cfg["tp_atr_mult"] > 0:
                        tp = entry + tp_d if side == "buy" else entry - tp_d
                    lots = lot_size(state["balance"], cfg["risk_percent"], sl_d, cs,
                                    cfg["lot_step"], cfg["min_lot"], cfg["max_lot"])
                    if lots <= 0:
                        why = "khối lượng quá nhỏ so với mức rủi ro"
                        ok = False
                    else:
                        pos = {
                            "id": state["next_id"],
                            "side": side,
                            "lots": lots,
                            "entry_ts": now,
                            "entry_time": iso(now),
                            "entry_price": round(entry, 3),
                            "sl": round(sl, 3),
                            "tp": round(tp, 3) if tp is not None else None,
                            "signal_candle_t": c["t"],
                            "atr": round(a, 3),
                            "balance_before": state["balance"],
                            "source": state["data_source"],
                            "recorded_open_at": iso(now),
                        }
                        state["next_id"] += 1
                        state["position"] = pos
                        events.append(f"Mở lệnh #{pos['id']} {side} {lots} lot ở {pos['entry_price']}, SL {pos['sl']}, TP {pos['tp']}")
                if not ok:
                    events.append(f"Có tín hiệu nhưng bỏ qua: {why}")
        state["last_signal_bar_t"] = newest_closed_t if last_seen is None else max(last_seen, newest_closed_t)

    # ---- 3. mark to market --------------------------------------------------------------
    eq = state["balance"]
    if pos:
        mark = bid if pos["side"] == "buy" else ask
        pos["current_price"] = round(mark, 3)
        pos["unrealized_pnl"] = position_pnl(pos, mark, cs)
        eq = round(state["balance"] + pos["unrealized_pnl"], 2)
    state["equity"] = eq

    if (not equity or events or now - equity[-1]["t"] >= cfg["equity_point_minutes"] * 60):
        equity.append({"t": now, "balance": state["balance"], "equity": eq})

    candles = m15[-cfg["candles_to_keep"]:]
    if tf == 15 * 60:
        c15 = m15
    elif tf < 15 * 60:
        c15 = resample(m15, 15 * 60)
    else:
        c15 = None
    save_all(data_dir, state, trades, equity, candles, c15)
    traded = any(e.startswith(("Mở lệnh", "Đóng lệnh")) for e in events)
    return {"events": events, "state": state, "traded": traded}


def save_all(data_dir: Path, state: dict, trades: list, equity: list, candles, candles_15m=None) -> None:
    save_json(data_dir / "state.json", state)
    save_json(data_dir / "trades.json", trades)
    save_json(data_dir / "equity.json", equity)
    if candles is not None:
        slim = [{"t": c["t"], "o": round(c["o"], 3), "h": round(c["h"], 3),
                 "l": round(c["l"], 3), "c": round(c["c"], 3)} for c in candles]
        save_json(data_dir / "candles.json", slim)
    else:
        slim = load_json(data_dir / "candles.json", [])
    if candles_15m:
        # keep about a week of 15-minute candles for the weekly video, newest data wins
        merged = {c["t"]: c for c in load_json(data_dir / "candles_15m.json", [])}
        for c in candles_15m:
            merged[c["t"]] = {"t": c["t"], "o": round(c["o"], 3), "h": round(c["h"], 3),
                              "l": round(c["l"], 3), "c": round(c["c"], 3)}
        save_json(data_dir / "candles_15m.json", [merged[t] for t in sorted(merged)][-700:])
    build_dashboard(data_dir, state, trades, equity, slim)
    readme = data_dir / "README.md"
    if not readme.exists():
        readme.write_text(DATA_README, encoding="utf-8")


def build_dashboard(data_dir: Path, state, trades, equity, candles) -> None:
    """Writes dashboard.html with the data inside, so the single file opens offline."""
    template = (ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
    payload = json.dumps({"state": state, "trades": trades, "equity": equity, "candles": candles},
                         ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    marker = "window.BOT_DATA = null;"
    if marker not in template:
        raise RuntimeError("dashboard template marker missing")
    html = template.replace(marker, f"window.BOT_DATA = {payload};", 1)
    (data_dir / "dashboard.html").write_text(html, encoding="utf-8")
    (data_dir / "index.html").write_text(html, encoding="utf-8")   # served by GitHub Pages
    (data_dir / ".nojekyll").write_text("", encoding="utf-8")


DATA_README = """# Dữ liệu bot mô phỏng

**Giao dịch mô phỏng (paper trading), không phải tiền thật.**

Nhánh này chỉ do bot ghi. Mỗi lần bot chạy là một commit, nên lịch sử commit cho thấy mỗi lệnh được ghi lúc nào.

- `index.html` (và bản sao `dashboard.html`): trang theo dõi, GitHub Pages phục vụ tại https://giang3e-web.github.io/gold-paper-bot/
- `state.json`: số dư ảo, lệnh đang mở, lần chạy gần nhất.
- `trades.json`: các lệnh đã đóng.
- `equity.json`: số dư và vốn ảo theo thời gian.
- `candles.json`: nến gần nhất của khung tín hiệu (5 phút) cho biểu đồ.
- `candles_15m.json`: nến 15 phút gần nhất, dùng cho video tổng kết tuần.
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--config", default=str(ROOT / "bot" / "config.json"))
    args = ap.parse_args()
    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)
    result = run(Path(args.data_dir), cfg)
    st = result["state"]
    print(f"[{st['last_run']}] status={st['status']} price={st['last_price']} balance={st['balance']} equity={st['equity']} source={st['data_source']}")
    if st.get("message"):
        print(st["message"])
    for e in result["events"]:
        print(e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
