"""Runs the paper bot once a minute for a few hours (one long GitHub Actions job).

* checks the price every minute and records entries/exits as they happen;
* saves (commits and pushes) the bot-data branch every 10 minutes, and soon after a trade,
  because GitHub Pages rebuilds the site at most about 10 times an hour;
* stops early when the market has been closed for a while, and always saves before it ends.

Usage: python bot/loop.py --data-dir data --minutes 345
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import data_sources
import paper_bot

ROOT = Path(__file__).resolve().parent.parent


def git(data_dir: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=data_dir, check=check, capture_output=True, text=True)


def save(data_dir: Path) -> bool:
    git(data_dir, "add", "-A")
    if git(data_dir, "diff", "--cached", "--quiet", check=False).returncode == 0:
        return False
    git(data_dir, "commit", "-q", "-m", "Bot " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    for attempt in range(3):
        r = git(data_dir, "push", "-q", "origin", "HEAD:refs/heads/bot-data", check=False)
        if r.returncode == 0:
            return True
        print("push failed, retrying:", r.stderr.strip()[:200], flush=True)
        time.sleep(5 + attempt * 10)
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--config", default=str(ROOT / "bot" / "config.json"))
    ap.add_argument("--minutes", type=float, default=345)
    ap.add_argument("--save-minutes", type=float, default=10)
    ap.add_argument("--stop-after-closed-checks", type=int, default=15)
    args = ap.parse_args()
    data_dir = Path(args.data_dir)
    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)
    step = int(cfg.get("tf_seconds", 60))
    trend_every = int(cfg.get("trend_tf_seconds", 900))

    started = time.time()
    last_save = time.time()
    trend_cache, trend_at = None, 0.0
    closed_checks = 0
    errors = 0

    while time.time() - started < args.minutes * 60:
        now = int(time.time())
        try:
            need_trend = trend_cache is None or now - trend_at >= trend_every
            market = data_sources.fetch(cfg, need_trend=need_trend)
            if market.get("trend") is None:
                market["trend"] = trend_cache
            else:
                trend_cache, trend_at = market["trend"], now
            res = paper_bot.run(data_dir, cfg, now=now, market=market)
            errors = 0
            st = res["state"]
            line = f"[{st['last_run']}] {st['status']} price={st['last_price']} equity={st['equity']}"
            print(line + ("" if not res["events"] else " | " + " | ".join(res["events"])), flush=True)
            closed_checks = closed_checks + 1 if st["status"] == "market_closed" else 0
            due = time.time() - last_save >= args.save_minutes * 60
            soon_after_trade = res.get("traded") and time.time() - last_save >= 5 * 60
            if due or soon_after_trade:
                save(data_dir)
                last_save = time.time()
        except data_sources.DataError as e:
            errors += 1
            print(f"[{time.strftime('%H:%M:%S', time.gmtime())}] data error: {e}", flush=True)
            if errors >= 30:
                print("Too many data errors in a row, stopping.", flush=True)
                break
        if closed_checks >= args.stop_after_closed_checks:
            print("Market closed, stopping until the next scheduled start.", flush=True)
            break
        # wake up a few seconds after the next candle opens
        nxt = (int(time.time()) // step + 1) * step + 3
        time.sleep(max(1, nxt - time.time()))

    save(data_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
