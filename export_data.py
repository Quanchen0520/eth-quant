"""
資料匯出 (Export Data)
======================
把後續分析需要的所有市場資料，一次抓齊存成 CSV。

用途：跑完之後把整個 market_data/ 資料夾上傳到對話裡，
之後的回測、參數掃描、組合測試、樣本外驗證都能直接在那邊完成，
不需要你再一輪一輪地執行程式、貼結果。

抓什麼：
  加密貨幣  BTC / ETH / SOL —— 日線（來自 Yahoo）與 1H（來自 KuCoin）
  傳統資產  SPY EEM GLD TLT DBC UUP —— 日線
  再加幾個  QQQ IWM SLV USO VNQ —— 擴充分散測試的候選

執行方式：
  pip install yfinance ccxt pandas
  python export_data.py

跑完會產生 market_data/ 資料夾，把它整個上傳即可。
"""

import os
import time
from datetime import datetime, timezone

import pandas as pd

OUT_DIR = "market_data"

# ============================================================
# 標的清單
# ============================================================
YF_DAILY = {
    # 加密貨幣（日線）
    "BTC-USD": "比特幣",
    "ETH-USD": "以太幣",
    "SOL-USD": "Solana",
    # 已驗證過的六個
    "SPY": "美股 S&P 500",
    "EEM": "新興市場股票",
    "GLD": "黃金",
    "TLT": "20 年期公債",
    "DBC": "商品指數",
    "UUP": "美元指數",
    # 擴充候選：讓分散測試有更多市場可選
    "QQQ": "那斯達克 100",
    "IWM": "美國小型股",
    "SLV": "白銀",
    "USO": "原油",
    "VNQ": "房地產 REIT",
    "IEF": "7-10 年期公債",
    "HYG": "高收益債",
    "EFA": "已開發市場股票",
    "FXY": "日圓",
}

# 加密貨幣 1H（來自交易所，資料較細）
EXCHANGE_1H = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
EXCHANGE_ID = "kucoin"
CRYPTO_START = "2017-08-01"

STEP_MS = 3_600_000


# ============================================================
# Yahoo 日線
# ============================================================
def export_yf():
    try:
        import yfinance as yf
    except ImportError:
        print("⚠️ 沒有 yfinance，跳過日線。安裝：pip install yfinance")
        return []

    print("\n--- Yahoo 日線 ---")
    done = []

    for tk, name in YF_DAILY.items():
        try:
            df = yf.download(tk, period="max", interval="1d",
                             auto_adjust=True, progress=False)
        except Exception as e:
            print(f"  ⚠️ {tk:<9}{name:<14} 失敗：{type(e).__name__}")
            continue

        if df is None or df.empty:
            print(f"  ⚠️ {tk:<9}{name:<14} 無資料")
            continue

        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)

        df = df.rename(columns=str.title)
        need = ["Open", "High", "Low", "Close", "Volume"]
        if not all(c in df.columns for c in need):
            print(f"  ⚠️ {tk:<9}{name:<14} 欄位不完整")
            continue

        df = df[need].dropna()
        df.index = pd.to_datetime(df.index).tz_localize(None)
        df.index.name = "datetime"
        df.columns = [c.lower() for c in df.columns]

        path = os.path.join(OUT_DIR, "daily", f"{tk.replace('-', '_')}.csv")
        df.to_csv(path)
        print(f"  ✓ {tk:<9}{name:<14} {len(df):>6,} 根 | "
              f"{df.index[0]:%Y-%m-%d} ~ {df.index[-1]:%Y-%m-%d}")
        done.append((tk, name, len(df), df.index[0], df.index[-1], "1d"))

    return done


# ============================================================
# 交易所 1H
# ============================================================
def export_1h():
    try:
        import ccxt
    except ImportError:
        print("⚠️ 沒有 ccxt，跳過 1H。安裝：pip install ccxt")
        return []

    print(f"\n--- {EXCHANGE_ID} 1H ---")
    ex = getattr(ccxt, EXCHANGE_ID)({"enableRateLimit": True})
    since0 = int(datetime.fromisoformat(CRYPTO_START)
                 .replace(tzinfo=timezone.utc).timestamp() * 1000)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    done = []

    for sym in EXCHANGE_1H:
        rows, cursor, pages = [], since0, 0
        try:
            while cursor < now_ms and pages < 200:
                pages += 1
                batch = ex.fetch_ohlcv(sym, "1h", since=cursor, limit=1000)
                if not batch:
                    break
                rows.extend(batch)
                nxt = batch[-1][0] + STEP_MS
                if nxt <= cursor:
                    break
                cursor = nxt
                time.sleep(ex.rateLimit / 1000)
        except Exception as e:
            print(f"  ⚠️ {sym:<11} 失敗：{type(e).__name__}")
            continue

        if not rows:
            print(f"  ⚠️ {sym:<11} 無資料")
            continue

        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
        df = df.drop_duplicates(subset="ts").sort_values("ts").reset_index(drop=True)
        df["datetime"] = pd.to_datetime(df["ts"], unit="ms", utc=True).dt.tz_localize(None)

        # 剔除未收盤的最後一根
        if df["ts"].iloc[-1] + STEP_MS > now_ms:
            df = df.iloc[:-1]

        df = df[["datetime", "open", "high", "low", "close", "volume"]].set_index("datetime")
        path = os.path.join(OUT_DIR, "hourly", f"{sym.replace('/', '')}.csv")
        df.to_csv(path)
        print(f"  ✓ {sym:<11} {len(df):>7,} 根 | "
              f"{df.index[0]:%Y-%m-%d} ~ {df.index[-1]:%Y-%m-%d} ({pages} 頁)")
        done.append((sym, "", len(df), df.index[0], df.index[-1], "1h"))

    return done


def main():
    os.makedirs(os.path.join(OUT_DIR, "daily"), exist_ok=True)
    os.makedirs(os.path.join(OUT_DIR, "hourly"), exist_ok=True)

    print("=" * 72)
    print("資料匯出")
    print("=" * 72)
    print(f"輸出目錄：{OUT_DIR}/")
    print(f"匯出時間：{datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC")

    done = export_yf() + export_1h()

    # 清單檔，方便對照
    if done:
        manifest = pd.DataFrame(
            done, columns=["ticker", "name", "bars", "start", "end", "timeframe"])
        manifest.to_csv(os.path.join(OUT_DIR, "manifest.csv"), index=False)

    total_mb = sum(
        os.path.getsize(os.path.join(r, f))
        for r, _, fs in os.walk(OUT_DIR) for f in fs
    ) / 1024 / 1024

    print("\n" + "=" * 72)
    print(f"完成：{len(done)} 個檔案，共 {total_mb:.1f} MB")
    print("=" * 72)
    print(f"\n把整個 {OUT_DIR}/ 資料夾上傳到對話裡即可。")
    print("（檔案較多時可以先壓成 zip 再上傳）")

    if total_mb > 25:
        print("\n⚠️ 資料量偏大。若上傳受限，可以只傳 daily/ 那一層，")
        print("   組合分析用日線就夠了，1H 只有實盤引擎需要。")


if __name__ == "__main__":
    main()
