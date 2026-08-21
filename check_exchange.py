"""
交易所診斷 (Exchange Probe)
============================
`live_engine.py` 需要約 4,400 根 1H K 線（175 日均線暖機 + 餘裕）。
但每家交易所的限制不同：

  • 有些封鎖特定國家的 IP（Bybit 擋美國 → GitHub runner 跑不動）
  • 有些單次回傳上限很低（Coinbase 300 根）
  • 有些直接忽略 since 參數，永遠只給最近 N 根（Kraken 720 根，分頁無效）

最後一種最麻煩：程式不會報錯，只會安靜地「資料不足，跳過本次」，
然後永遠不產生訊號。你可能好幾天都不知道它其實沒在運作。

這支程式一次測完所有候選，直接告訴你哪家可用。

【重要】本機能連不代表 GitHub 能連。
       這支程式要在「實際會執行的環境」跑才有意義——
       也就是用 workflow_dispatch 在 GitHub Actions 上跑一次。

執行方式：
  python check_exchange.py
"""

import time
from datetime import datetime, timedelta, timezone

import ccxt
import pandas as pd

# ============================================================
# 設定
# ============================================================
CANDIDATES = [
    "binance", "binanceus", "coinbaseexchange", "coinbase",
    "kucoin", "kraken", "okx", "gateio", "mexc",
    "bitget", "cryptocom", "bitstamp", "bitfinex", "htx",
]

SYMBOL_PREFS = ["ETH/USDT", "ETH/USD", "ETH/USDC"]
TIMEFRAME = "1h"
STEP_MS = 3_600_000
NEEDED_BARS = 4_400          # live_engine.py 實際需要的量
MAX_PAGES = 25               # 診斷用，限制頁數避免測太久


def probe(ex_id):
    """回傳這家交易所的診斷結果。"""
    result = {
        "exchange": ex_id, "status": "—", "symbol": "—",
        "bars": 0, "earliest": "—", "min_cost": "—", "note": "",
    }

    try:
        ex = getattr(ccxt, ex_id)({"enableRateLimit": True, "timeout": 20000})
    except AttributeError:
        result["status"] = "無此 id"
        return result

    # ---- 1. 能不能連上、有沒有被地區封鎖 ----
    try:
        ex.load_markets()
    except Exception as e:
        msg = str(e)
        if "country" in msg.lower() or "403" in msg:
            result["status"] = "❌ 地區封鎖"
        elif "451" in msg:
            result["status"] = "❌ 法規封鎖"
        else:
            result["status"] = "❌ 連線失敗"
        result["note"] = type(e).__name__
        return result

    # ---- 2. 找一個可用的交易對 ----
    symbol = next((s for s in SYMBOL_PREFS if s in ex.markets), None)
    if symbol is None:
        result["status"] = "❌ 無 ETH 交易對"
        return result
    result["symbol"] = symbol

    # ---- 3. 最小下單金額 ----
    try:
        lim = ex.market(symbol).get("limits", {}).get("cost", {}) or {}
        result["min_cost"] = f"{lim.get('min')}" if lim.get("min") is not None else "未提供"
    except Exception:
        result["min_cost"] = "未提供"

    # ---- 4. 關鍵測試：能不能分頁抓到足夠的歷史 ----
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    since = now_ms - STEP_MS * (NEEDED_BARS + 50)

    rows, cursor, pages = [], since, 0
    ignores_since = False

    try:
        while cursor < now_ms and pages < MAX_PAGES:
            pages += 1
            batch = ex.fetch_ohlcv(symbol, TIMEFRAME, since=cursor, limit=1000)
            if not batch:
                break

            # 第一批就回傳「很新」的資料 -> 交易所忽略了 since
            if pages == 1 and batch[0][0] > since + STEP_MS * 500:
                ignores_since = True

            rows.extend(batch)
            nxt = batch[-1][0] + STEP_MS
            if nxt <= cursor:
                break
            cursor = nxt
            time.sleep(ex.rateLimit / 1000)
    except Exception as e:
        result["status"] = "❌ 抓取失敗"
        result["note"] = f"{type(e).__name__}"
        return result

    if not rows:
        result["status"] = "❌ 無 K 線資料"
        return result

    df = pd.DataFrame(rows, columns=["ts", "o", "h", "l", "c", "v"])
    df = df.drop_duplicates(subset="ts").sort_values("ts")

    result["bars"] = len(df)
    result["earliest"] = datetime.fromtimestamp(
        df["ts"].iloc[0] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")

    if ignores_since:
        result["status"] = "⚠️ 忽略 since"
        result["note"] = "分頁無效，只能拿到最近一段"
    elif len(df) >= NEEDED_BARS:
        result["status"] = "✅ 可用"
        result["note"] = f"{pages} 頁"
    else:
        result["status"] = "⚠️ 歷史不足"
        result["note"] = f"{pages} 頁後仍不足"

    return result


def main():
    print("=" * 96)
    print(f"交易所診斷 · 需要 {NEEDED_BARS:,} 根 {TIMEFRAME} K 線")
    print(f"執行時間 {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC")
    print("=" * 96)
    print("提醒：本機能連不代表 GitHub Actions 能連（Bybit 就是本機正常、CI 被擋）。")
    print("      要在實際執行的環境跑這支程式，結論才算數。\n")

    results = []
    for ex_id in CANDIDATES:
        print(f"  測試 {ex_id} ...", end="", flush=True)
        r = probe(ex_id)
        results.append(r)
        print(f"\r  {ex_id:<18} {r['status']:<14} {r['bars']:>6,} 根")

    print("\n" + "=" * 96)
    print("結果")
    print("=" * 96)
    print(f"{'交易所':<18}{'狀態':<14}{'交易對':<12}{'根數':>8}"
          f"{'最早日期':>13}{'最小下單':>11}   備註")
    print("-" * 96)

    for r in sorted(results, key=lambda x: (-x["bars"], x["exchange"])):
        print(f"{r['exchange']:<18}{r['status']:<14}{r['symbol']:<12}"
              f"{r['bars']:>8,}{r['earliest']:>13}{str(r['min_cost']):>11}   {r['note']}")

    usable = [r for r in results if r["status"] == "✅ 可用"]

    print("\n" + "=" * 96)
    if usable:
        best = usable[0]
        print(f"建議使用：{best['exchange']}（{best['symbol']}）")
        print()
        print("修改兩個地方：")
        print(f"  live_engine.py  EXCHANGE_ID = \"{best['exchange']}\"")
        print(f"                  SYMBOL      = \"{best['symbol']}\"")
        print(f"  dashboard.py    ccxt.{best['exchange']}(...)")
        print()
        print("其他可用選項：" + "、".join(r["exchange"] for r in usable[1:]) or "  無")
    else:
        print("❌ 沒有任何交易所能提供足夠的 1H 歷史。")
        print()
        print("備援方案（依推薦順序）：")
        print("  1. 把歷史資料快取進 repo —— 在本機（不受地區限制）建好完整 CSV 並 commit，")
        print("     之後每次執行只抓最近幾百根來延長，不需要每次都重抓四千多根。")
        print("     這是最穩健的做法，而且順便得到一份不會變動的資料稽核軌跡。")
        print()
        print("  2. 改用日線計算均線 —— 175 日均線用 175 根日線算，只需要 175 根資料，")
        print("     幾乎每家交易所都給得起。但這與回測（用 1H 資料）有偏離，")
        print("     採用前應該先把回測資料 resample 成日線重跑一次，確認 MAR 沒有明顯變化。")

    print("=" * 96)


if __name__ == "__main__":
    main()
