"""
多標的資料下載器
================
跨標的驗證需要 BTC 與 SOL 的資料。邏輯與 download_data.py 相同，
只是改成迴圈跑多個交易對。

注意各標的在幣安的上市時間不同：
    BTC/USDT  2017-08
    ETH/USDT  2017-08
    SOL/USDT  2020-08
若 since 早於上市日，交易所會自動從最早可用的資料開始回傳。

執行方式：
  python3 download_multi.py
"""

import os
import time
from datetime import datetime, timezone

import ccxt
import pandas as pd

# ============================================================
# 設定區
# ============================================================
SYMBOLS = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
TIMEFRAME = "1h"
START_DATE = "2017-08-01"   # 早於所有標的上市日，各標的會自動從實際起點開始
OUTPUT_DIR = "data"
LIMIT_PER_CALL = 1000

TIMEFRAME_MS = {
    "1m": 60_000, "5m": 300_000, "15m": 900_000,
    "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000,
}


def ms_to_utc_str(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def fetch_paginated(exchange, symbol, timeframe, since_ms, until_ms):
    """【坑 1-3】分頁抓取 + 無限迴圈防護 + 尊重流量限制。"""
    step = TIMEFRAME_MS[timeframe]
    rows, cursor, batch = [], since_ms, 0

    while cursor < until_ms:
        batch += 1
        data = exchange.fetch_ohlcv(symbol, timeframe, since=cursor, limit=LIMIT_PER_CALL)
        if not data:
            break

        rows.extend(data)
        last = data[-1][0]
        if batch % 10 == 0 or len(data) < LIMIT_PER_CALL:
            print(f"    第 {batch} 批 | 至 {ms_to_utc_str(last)}")

        nxt = last + step
        if nxt <= cursor:
            break
        cursor = nxt
        time.sleep(exchange.rateLimit / 1000)

    return rows


def build_clean_df(rows, timeframe):
    """【坑 4-6】UTC + 去重 + 剔除未收盤 K 線。"""
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["datetime"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.drop_duplicates(subset="timestamp", keep="first")
    df = df.sort_values("timestamp").reset_index(drop=True)

    step = TIMEFRAME_MS[timeframe]
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    if df["timestamp"].iloc[-1] + step > now_ms:
        df = df.iloc[:-1].reset_index(drop=True)

    return df


def check_gaps(df, timeframe):
    """【坑 7】缺口檢查。"""
    step = TIMEFRAME_MS[timeframe]
    diffs = df["timestamp"].diff().dropna()
    gaps = diffs[diffs != step]
    if gaps.empty:
        return "無缺口"
    missing = int(sum(g / step - 1 for g in gaps))
    return f"{len(gaps)} 處缺口，共缺 {missing} 根"


def main():
    exchange = ccxt.binance({"enableRateLimit": True})
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    start = datetime.fromisoformat(START_DATE).replace(tzinfo=timezone.utc)
    since_ms = int(start.timestamp() * 1000)
    until_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    print("=" * 68)
    print(f"多標的下載：{', '.join(SYMBOLS)} | {TIMEFRAME}")
    print("=" * 68)

    summary = []

    for symbol in SYMBOLS:
        print(f"\n>>> {symbol}")
        try:
            rows = fetch_paginated(exchange, symbol, TIMEFRAME, since_ms, until_ms)
        except Exception as e:
            print(f"    ⚠️ 失敗：{e}")
            continue

        if not rows:
            print("    ⚠️ 無資料")
            continue

        df = build_clean_df(rows, TIMEFRAME)
        gap_info = check_gaps(df, TIMEFRAME)

        fname = (f"{symbol.replace('/', '')}_{TIMEFRAME}_"
                 f"{df['datetime'].iloc[0]:%Y%m%d}_{df['datetime'].iloc[-1]:%Y%m%d}.csv")
        path = os.path.join(OUTPUT_DIR, fname)
        df[["datetime", "open", "high", "low", "close", "volume"]].to_csv(path, index=False)

        print(f"    ✓ {len(df):,} 根 | "
              f"{df['datetime'].iloc[0]:%Y-%m-%d} ~ {df['datetime'].iloc[-1]:%Y-%m-%d}")
        print(f"      {gap_info}")
        print(f"      -> {path}")

        summary.append((symbol, len(df), df["datetime"].iloc[0], gap_info))

    print("\n" + "=" * 68)
    print("下載總結")
    print("=" * 68)
    print(f"{'標的':<12}{'根數':>10}{'起始日':>14}   缺口")
    print("-" * 68)
    for sym, n, first, gap in summary:
        print(f"{sym:<12}{n:>10,}{first:%Y-%m-%d:>14}   {gap}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ 執行失敗：{type(e).__name__}: {e}")
