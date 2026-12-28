"""Weekly recap video (MP4) of the paper bot, made only from what the bot actually recorded.

Every frame carries the label "GIAO DỊCH MÔ PHỎNG (PAPER TRADING), KHÔNG PHẢI TIỀN THẬT".
Also writes mo-ta-youtube.txt with a Vietnamese title and description to paste into YouTube Studio.

Usage: python bot/make_video.py --data-dir data --out out [--days 7]
Needs matplotlib, numpy and ffmpeg.
"""
from __future__ import annotations

import argparse
import calendar
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

M15 = 900
VN = 7 * 3600            # Asia/Ho_Chi_Minh, no daylight saving
W, H, DPI, FPS = 1280, 720, 100, 12
BG, PANEL, GRID, TEXT, MUTED = "#131722", "#1e222d", "#242833", "#d1d4dc", "#787b86"
UP, DOWN, BLUE, ORANGE, AMBER = "#089981", "#f23645", "#2962ff", "#ff9800", "#f7a600"
LABEL = "GIAO DỊCH MÔ PHỎNG (PAPER TRADING), KHÔNG PHẢI TIỀN THẬT"


def vn(ts: int, fmt: str) -> str:
    return time.strftime(fmt, time.gmtime(ts + VN))


def ema(vals, p):
    out = [None] * len(vals)
    if len(vals) < p:
        return out
    k = 2 / (p + 1)
    prev = sum(vals[:p]) / p
    out[p - 1] = prev
    for i in range(p, len(vals)):
        prev = vals[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def tf_text(seconds: int) -> str:
    seconds = int(seconds)
    return f"{seconds // 3600} giờ" if seconds >= 3600 else f"{seconds // 60} phút"


def money(v: float) -> str:
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("-" if v < 0 else "") + s + " USD"


def signed(v: float) -> str:
    return ("+" if v > 0 else "") + money(v)


def load(data_dir: Path, name: str, default):
    p = data_dir / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--out", default="out")
    ap.add_argument("--days", type=int, default=7)
    args = ap.parse_args()
    data_dir, out_dir = Path(args.data_dir), Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    state = load(data_dir, "state.json", None)
    # the video uses 15-minute candles (a week of 1-minute candles would be unreadable)
    candles = load(data_dir, "candles_15m.json", []) or load(data_dir, "candles.json", [])
    trades = load(data_dir, "trades.json", [])
    equity = load(data_dir, "equity.json", [])
    if not state or not candles:
        print("Chưa có dữ liệu của bot, không làm video.")
        return 1
    if not shutil.which("ffmpeg"):
        print("Thiếu ffmpeg.")
        return 1

    end_ts = candles[-1]["t"] + M15
    start_ts = end_ts - args.days * 86400
    # never show days before the bot started, so the video doesn't suggest it was running then
    try:
        bot_start = calendar.timegm(time.strptime(state["started_at"], "%Y-%m-%dT%H:%M:%SZ"))
        start_ts = max(start_ts, bot_start - bot_start % M15)
    except (KeyError, ValueError):
        pass
    bars = [c for c in candles if c["t"] >= start_ts]
    if len(bars) < 10:
        print("Quá ít nến trong tuần, không làm video.")
        return 1
    start_ts = bars[0]["t"]
    idx = {c["t"]: i for i, c in enumerate(bars)}

    def bar_index(ts):
        t = ts - ts % M15
        return idx.get(t)

    week_trades = [t for t in trades if t.get("exit_ts", 0) >= start_ts]
    opened = [t for t in trades if t.get("entry_ts", 0) >= start_ts]
    pos = state.get("position")
    if pos and pos.get("entry_ts", 0) >= start_ts:
        opened = opened + [pos]
    eq_pts = [e for e in equity if e["t"] >= start_ts]
    start_equity = eq_pts[0]["equity"] if eq_pts else state["balance"]

    params = state.get("params", {})
    fp, sp = params.get("fast_ema", 20), params.get("slow_ema", 50)
    all_closes = [c["c"] for c in candles]
    off = len(candles) - len(bars)
    ef_all, es_all = ema(all_closes, fp), ema(all_closes, sp)
    ef, es = ef_all[off:], es_all[off:]

    period = f"{vn(start_ts, '%d/%m')} đến {vn(end_ts - 1, '%d/%m/%Y')}"
    fig = plt.figure(figsize=(W / DPI, H / DPI), dpi=DPI, facecolor=BG)

    def draw(upto: int, final: bool) -> None:
        fig.clf()
        fig.patch.set_facecolor(BG)
        # banner
        fig.patches.append(Rectangle((0, 0.935), 1, 0.065, transform=fig.transFigure, color=AMBER, zorder=0))
        fig.text(0.5, 0.967, LABEL, ha="center", va="center", color=BG, fontsize=15, fontweight="bold")
        fig.text(0.04, 0.895, f"Bot vàng XAU/USD · giao dịch khung {tf_text(params.get('tf_seconds', 900))}", color=TEXT, fontsize=18, fontweight="bold", va="center")
        fig.text(0.04, 0.855, f"Tổng kết tuần {period} · số dư ảo, giá vàng thật", color=MUTED, fontsize=12, va="center")

        shown = bars[:upto]
        cut_ts = shown[-1]["t"] + M15
        ax = fig.add_axes([0.04, 0.33, 0.66, 0.49], facecolor=BG)
        for i, c in enumerate(shown):
            col = UP if c["c"] >= c["o"] else DOWN
            ax.vlines(i, c["l"], c["h"], color=col, linewidth=0.7)
            lo, hi = sorted((c["o"], c["c"]))
            ax.add_patch(Rectangle((i - 0.35, lo), 0.7, max(hi - lo, 0.02), color=col, linewidth=0))
        xs = list(range(len(shown)))
        ax.plot([x for x in xs if ef[x] is not None], [ef[x] for x in xs if ef[x] is not None], color=BLUE, linewidth=1)
        ax.plot([x for x in xs if es[x] is not None], [es[x] for x in xs if es[x] is not None], color=ORANGE, linewidth=1)
        lows = [c["l"] for c in bars]
        highs = [c["h"] for c in bars]
        pad = (max(highs) - min(lows)) * 0.06
        ax.set_xlim(-1, len(bars))
        ax.set_ylim(min(lows) - pad, max(highs) + pad)
        for t in opened:
            i = bar_index(t["entry_ts"])
            if i is not None and i < upto:
                buy = t["side"] == "buy"
                y = bars[i]["l"] - pad * 0.4 if buy else bars[i]["h"] + pad * 0.4
                ax.scatter(i, y, marker="^" if buy else "v", s=90, color=UP if buy else DOWN, zorder=5)
                ax.text(i, y - pad * 0.5 if buy else y + pad * 0.5, ("Mua #" if buy else "Bán #") + str(t["id"]),
                        color=TEXT, fontsize=8, ha="center", va="top" if buy else "bottom")
        for t in week_trades:
            i = bar_index(t.get("exit_candle_t") or t["exit_ts"])
            if i is not None and i < upto:
                col = UP if t["pnl"] >= 0 else DOWN
                ax.scatter(i, t["exit_price"], marker="o", s=60, facecolors="none", edgecolors=col, linewidths=1.8, zorder=5)
        ax.tick_params(colors=MUTED, labelsize=9)
        for s in ax.spines.values():
            s.set_color(GRID)
        ax.grid(color=GRID, linewidth=0.6)
        ax.yaxis.tick_right()
        ticks = [i for i, c in enumerate(bars) if vn(c["t"], "%H:%M") == "07:00"] or list(range(0, len(bars), 96))
        ax.set_xticks(ticks)
        ax.set_xticklabels([vn(bars[i]["t"], "%d/%m") for i in ticks])
        ax.text(0.01, 0.97, f"EMA {fp}", color=BLUE, transform=ax.transAxes, fontsize=9, va="top")
        ax.text(0.08, 0.97, f"EMA {sp}", color=ORANGE, transform=ax.transAxes, fontsize=9, va="top")
        ax.text(0.5, 0.5, "MÔ PHỎNG", color=AMBER, alpha=0.08, fontsize=60, fontweight="bold",
                transform=ax.transAxes, ha="center", va="center")

        # equity
        ax2 = fig.add_axes([0.04, 0.07, 0.66, 0.2], facecolor=BG)
        pts = [e for e in eq_pts if e["t"] <= cut_ts]
        if pts:
            ex = [(e["t"] - start_ts) / M15 for e in pts]
            ax2.plot(ex, [e["equity"] for e in pts], color=BLUE, linewidth=1.6)
            ax2.fill_between(ex, [e["equity"] for e in pts], start_equity, color=BLUE, alpha=0.15)
        ax2.axhline(start_equity, color=MUTED, linewidth=0.8, linestyle="--")
        ax2.set_xlim(-1, len(bars))
        allv = [e["equity"] for e in eq_pts] or [start_equity]
        span = max(max(allv) - min(allv), start_equity * 0.002)
        ax2.set_ylim(min(allv) - span * 0.2, max(allv) + span * 0.2)
        ax2.set_xticks([])
        ax2.ticklabel_format(axis="y", useOffset=False, style="plain")
        ax2.yaxis.tick_right()
        ax2.tick_params(colors=MUTED, labelsize=8)
        for s in ax2.spines.values():
            s.set_color(GRID)
        ax2.text(0.01, 0.92, "Vốn ảo (USD)", color=MUTED, transform=ax2.transAxes, fontsize=9, va="top")

        # stats panel
        done = [t for t in week_trades if t["exit_ts"] <= cut_ts]
        wins = [t for t in done if t["pnl"] > 0]
        pnl = sum(t["pnl"] for t in done)
        eq_now = pts[-1]["equity"] if pts else start_equity
        peak, dd = -1e18, 0.0
        for e in pts:
            peak = max(peak, e["equity"])
            dd = max(dd, (peak - e["equity"]) / peak * 100 if peak > 0 else 0)
        fig.patches.append(Rectangle((0.745, 0.07), 0.225, 0.75, transform=fig.transFigure, color=PANEL, zorder=0))
        rows = [
            ("Lệnh đã đóng", str(len(done))),
            ("Thắng / thua", f"{len(wins)} / {len(done) - len(wins)}"),
            ("Tỷ lệ thắng", f"{len(wins) / len(done) * 100:.0f}%" if done else "–"),
            ("Lãi/lỗ trong tuần", signed(pnl)),
            ("Vốn ảo", money(eq_now)),
            ("Sụt giảm tối đa", f"{dd:.2f}%"),
        ]
        y = 0.78
        for k, v in rows:
            fig.text(0.76, y, k, color=MUTED, fontsize=11)
            colr = TEXT
            if k.startswith("Lãi"):
                colr = UP if pnl > 0 else (DOWN if pnl < 0 else TEXT)
            fig.text(0.76, y - 0.04, v, color=colr, fontsize=15, fontweight="bold")
            y -= 0.115
        fig.text(0.04, 0.025, "Kết quả quá khứ không bảo đảm kết quả tương lai. Không phải lời khuyên đầu tư. "
                 "Biểu đồ vẽ từ dữ liệu bot ghi lại.", color=MUTED, fontsize=9)
        if final:
            fig.text(0.37, 0.58, "Hết tuần" if done else "Tuần này bot không đóng lệnh nào",
                     color=TEXT, fontsize=22, fontweight="bold", ha="center",
                     bbox=dict(facecolor=PANEL, edgecolor=AMBER, boxstyle="round,pad=0.6"))

    out_mp4 = out_dir / f"tong-ket-tuan-{vn(end_ts - 1, '%Y-%m-%d')}.mp4"
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}",
         "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
         "-movflags", "+faststart", str(out_mp4)],
        stdin=subprocess.PIPE)
    n = len(bars)
    step = max(1, n // 240)
    frames = list(range(min(10, n), n + 1, step))
    if frames[-1] != n:
        frames.append(n)
    for upto in frames:
        draw(upto, False)
        fig.canvas.draw()
        proc.stdin.write(fig.canvas.buffer_rgba().tobytes())
    draw(n, True)
    fig.canvas.draw()
    last = fig.canvas.buffer_rgba().tobytes()
    for _ in range(FPS * 5):
        proc.stdin.write(last)
    proc.stdin.close()
    if proc.wait() != 0:
        print("ffmpeg lỗi")
        return 1

    # YouTube text
    done = week_trades
    wins = [t for t in done if t["pnl"] > 0]
    pnl = sum(t["pnl"] for t in done)
    lines = [
        f"TIÊU ĐỀ: Bot vàng XAU/USD mô phỏng, tổng kết tuần {period}",
        "",
        "MÔ TẢ:",
        "⚠️ Giao dịch mô phỏng (paper trading), không phải tiền thật. Không phải lời khuyên đầu tư.",
        "",
        f"Tổng kết tuần {period} của bot giao dịch vàng chạy tự động trên giá thật, với số dư ảo.",
        f"Số lệnh đã đóng: {len(done)} ({len(wins)} thắng, {len(done) - len(wins)} thua)."
        + (f" Lãi/lỗ trong tuần: {signed(pnl)}." if done else ""),
        f"Vốn ảo cuối tuần: {money(state['equity'])} (ban đầu {money(state['starting_balance'])}).",
        "",
        f"Chiến lược: EMA {params.get('fast_ema', 20)} cắt EMA {params.get('slow_ema', 50)} khung {tf_text(params.get('tf_seconds', 900))}, "
        f"lọc xu hướng EMA {params.get('trend_ema', 200)} khung {tf_text(params.get('trend_tf_seconds', 14400))}, cắt lỗ và chốt lời theo ATR,",
        "rủi ro 1% số dư ảo mỗi lệnh. Lệnh vào ở giá lúc bot chạy, lệnh ra khi giá chạm cắt lỗ hoặc chốt lời.",
        f"Nguồn giá: {state.get('instrument', '')} ({state.get('data_source', '')}). Có phí chênh lệch giả định, không có trượt giá thật.",
        "",
        "Kết quả quá khứ không bảo đảm kết quả tương lai. Giao dịch vàng có đòn bẩy có thể mất toàn bộ vốn.",
        "",
        "#vang #XAUUSD #papertrading #botgiaodich",
    ]
    (out_dir / "mo-ta-youtube.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Đã tạo {out_mp4} ({len(frames) + FPS * 5} khung hình)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
