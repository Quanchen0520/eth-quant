"""
ETH/USDT 1H 歷史資料下載器
===========================
量化專案的第一步：把「乾淨、可信、量夠大」的歷史資料存到本地。

為什麼要獨立成一支程式？
  回測期間你會反覆修改策略、跑幾十次回測。如果每次都重打交易所 API，
  你會遇到：速度慢、被限流、以及最可怕的——每次抓到的資料範圍不一樣，
  導致你根本分不清「績效變了」是因為策略改了，還是因為資料換了。
  資料必須先固定下來，變成一個不會動的檔案，實驗才有意義。

執行方式：
  python download_data.py
"""

import os
import time
from datetime import datetime, timezone

import ccxt
import pandas as pd

# ============================================================
# 設定區
# ============================================================
SYMBOL = "ETH/USDT"
TIMEFRAME = "1h"
DAYS_BACK = 1800
OUTPUT_DIR = "data"
LIMIT_PER_CALL = 1000     # 幣安單次上限，這是硬限制，不是我們選的

START_DATE = "2017-08-17"   # 固定起點，不隨執行日期改變
END_DATE   = None            # None = 抓到最新

# 各時間級別對應的毫秒數，用來做分頁與連續性檢查
TIMEFRAME_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}


def fetch_ohlcv_paginated(exchange, symbol, timeframe, since_ms, until_ms):
    """
    分頁抓取 K 線。

    【坑 1】交易所單次只回傳 1000 根。一年的 1H 資料約 8760 根，
    所以必須用 `since` 參數一批一批往前推，直到抓到現在為止。
    """
    step_ms = TIMEFRAME_MS[timeframe]
    all_rows = []
    cursor = since_ms
    batch_no = 0

    while cursor < until_ms:
        batch_no += 1
        batch = exchange.fetch_ohlcv(symbol, timeframe, since=cursor, limit=LIMIT_PER_CALL)

        if not batch:
            print(f"  第 {batch_no} 批：無資料，結束抓取。")
            break

        all_rows.extend(batch)
        last_ts = batch[-1][0]

        print(
            f"  第 {batch_no} 批：{len(batch):>4} 根 | "
            f"最後一根 {ms_to_utc_str(last_ts)}"
        )

        # 【坑 2】無限迴圈防護。
        # 如果交易所回傳的最後一根時間沒有往前推進（例如已經到最新資料），
        # cursor 就不會前進，程式會永遠卡在這裡。必須主動跳出。
        next_cursor = last_ts + step_ms
        if next_cursor <= cursor:
            print("  游標未前進，判定已抓到最新資料，結束。")
            break
        cursor = next_cursor

        # 【坑 3】尊重交易所的流量限制。
        # 抓太快會被回 429 或直接封 IP。ccxt 有內建建議間隔，照著建議就好。
        time.sleep(exchange.rateLimit / 1000)

    return all_rows


def ms_to_utc_str(ms):
    """毫秒時間戳 -> 可讀的 UTC 字串。"""
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def build_dataframe(rows):
    """把原始 list 轉成乾淨的 DataFrame，並處理三個資料品質問題。"""
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])

    # 【坑 4】時區。
    # 交易所回傳的是 UTC 毫秒時間戳。一律用 UTC，不要轉成台北時間。
    # 理由：一旦混用時區，你在對照 TradingView 圖表時會差 8 小時卻找不出原因，
    # 而且夏令時間會讓某些市場的資料錯位。全流程統一 UTC，最後要看圖再轉。
    df["datetime"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)

    # 【坑 5】重複資料。
    # 分頁抓取時，相鄰兩批的邊界很容易重疊，同一根 K 線被抓兩次。
    # 如果不去重複，回測會把同一根 K 線算兩遍。
    before = len(df)
    df = df.drop_duplicates(subset="timestamp", keep="first")
    dupes = before - len(df)
    if dupes:
        print(f"  已移除 {dupes} 根重複 K 線")

    df = df.sort_values("timestamp").reset_index(drop=True)

    return df


def drop_unclosed_candle(df, timeframe):
    """
    【坑 6 — 這是最容易被忽略、也最致命的一個】
    最後一根 K 線通常「還沒收盤」。

    例如現在是 14:30，你抓到的最後一根 1H K 線是 14:00 那根，
    但它要到 15:00 才會收盤。此刻它的 close / high / low 都還會繼續變動。

    如果你把這根未完成的 K 線放進回測或即時訊號判斷，
    等於在用「未來還會改變的數字」做決策——這就是前視偏誤的溫床。
    一律砍掉，只保留已經確定收盤的 K 線。
    """
    step_ms = TIMEFRAME_MS[timeframe]
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    last_ts = df["timestamp"].iloc[-1]
    if last_ts + step_ms > now_ms:
        print(f"  已移除未收盤的最後一根 K 線 ({ms_to_utc_str(last_ts)})")
        df = df.iloc[:-1].reset_index(drop=True)

    return df


def check_continuity(df, timeframe):
    """
    【坑 7】資料缺口。
    交易所偶爾會因為維護、系統異常而漏掉某幾根 K 線。
    缺口不一定要修補，但你「必須知道它存在」——
    否則回測時你的策略會在缺口處產生莫名其妙的跳空，而你找不到原因。
    """
    step_ms = TIMEFRAME_MS[timeframe]
    diffs = df["timestamp"].diff().dropna()
    gaps = diffs[diffs != step_ms]

    print("\n--- 資料連續性檢查 ---")
    if gaps.empty:
        print("時間軸完全連續，無缺口。")
        return

    print(f"偵測到 {len(gaps)} 處時間缺口：")
    for idx, gap_ms in gaps.items():
        missing = int(gap_ms / step_ms) - 1
        gap_start = df["timestamp"].iloc[idx - 1]
        print(
            f"    {ms_to_utc_str(gap_start)} 之後缺少約 {missing} 根 K 線"
        )
    print("    （少量缺口通常可接受，若大量缺失建議換資料來源）")


def main():
    exchange = ccxt.binance({"enableRateLimit": True})


    start = datetime.fromisoformat(START_DATE).replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc) if END_DATE is None \
      else datetime.fromisoformat(END_DATE).replace(tzinfo=timezone.utc)

    since_ms = int(start.timestamp() * 1000)
    until_ms = int(now.timestamp() * 1000)

    expected = int((until_ms - since_ms) / TIMEFRAME_MS[TIMEFRAME])

    print("=" * 60)
# 刪掉 DAYS_BACK 那行，並把 print 改成：
    print(f"下載目標：{SYMBOL} | {TIMEFRAME}")
    print(f"時間範圍：{ms_to_utc_str(since_ms)} ~ {ms_to_utc_str(until_ms)} (UTC)")
    print(f"預期根數：約 {expected} 根")
    print("=" * 60)

    rows = fetch_ohlcv_paginated(exchange, SYMBOL, TIMEFRAME, since_ms, until_ms)
    if not rows:
        print("沒有抓到任何資料，請檢查網路或交易對名稱。")
        return

    df = build_dataframe(rows)
    df = drop_unclosed_candle(df, TIMEFRAME)
    check_continuity(df, TIMEFRAME)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    filename = (f"{SYMBOL.replace('/', '')}_{TIMEFRAME}_"f"{df['datetime'].iloc[0]:%Y%m%d}_{df['datetime'].iloc[-1]:%Y%m%d}.csv")
    path = os.path.join(OUTPUT_DIR, filename)

    # 只存需要的欄位，datetime 放第一欄方便閱讀
    df[["datetime", "open", "high", "low", "close", "volume"]].to_csv(path, index=False)

    print("\n--- 下載完成 ---")
    print(f"總根數：{len(df)} 根（預期約 {expected} 根）")
    print(f"起始：{df['datetime'].iloc[0]}")
    print(f"結束：{df['datetime'].iloc[-1]}")
    print(f"存檔位置：{path}")
    print("\n前 3 筆預覽：")
    print(df[["datetime", "open", "high", "low", "close", "volume"]].head(3).to_string(index=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"執行失敗：{type(e).__name__}: {e}")