"""
跨標的驗證 (Cross-Asset Validation)
====================================
把「完全凍結」的六個參數，原封不動套到 BTC、ETH、SOL 上。

────────────────────────────────────────────────────────
為什麼這不違反預先登記
────────────────────────────────────────────────────────
預先登記禁止的是「看過 ETH 樣本外結果後，回頭調 ETH 的參數再測一次」。

這裡做的是相反的事：參數一個字都不改，換新的標的來測。
這叫「泛化測試」，是取得額外證據的正當方式。

────────────────────────────────────────────────────────
這個測試能證明什麼
────────────────────────────────────────────────────────
  三個標的都有效  -> 證明的是「趨勢濾網 + 波動率目標」這個邏輯成立，
                     而不是「175 和 0.40 剛好適配 ETH 這九年」
  只有 ETH 有效   -> 你擬合的是 ETH 的特性，不是市場的規律

【但必須事先承認的限制】
BTC / ETH / SOL 的相關性極高（日報酬相關係數通常在 0.7~0.9）。
它們大漲大跌基本同步，所以這不是三個獨立的測試，
證據強度大約只相當於 1.5 個獨立市場，不是 3 個。

真正最強的測試是換「資產類別」——黃金、股指、外匯。
趨勢跟隨在那些市場有數十年的文獻紀錄，
如果同一組參數在完全不同的市場也有效，那才是最硬的證據。

執行方式：
  python3 download_multi.py   （先抓資料）
  python3 cross_asset.py
"""

import glob
import os

import numpy as np
import pandas as pd
from backtesting import Backtest

from strategies import TrendRegimeVolTarget, BuyAndHold

# ============================================================
# 凍結參數 —— 一個字都不改
# ============================================================
FROZEN = dict(
    ma_days=175,
    buffer=0.02,
    target_vol=0.40,
    vol_days=30,
    max_position=1.00,
    rebalance_band=0.25,
)

SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
DATA_DIR = "data"
INITIAL_CASH = 1_000_000
COMMISSION = 0.002
BARS_PER_YEAR = 24 * 365

WARMUP_DAYS = 200          # 讓 175 日均線暖機完成後才開始交易
COMMON_START = "2021-03-01"  # SOL 上市 + 暖機之後，三者共同的起跑日


def load_symbol(symbol):
    pattern = os.path.join(DATA_DIR, f"{symbol}_1h_*.csv")
    files = glob.glob(pattern)
    if not files:
        raise FileNotFoundError(f"找不到 {symbol} 的資料，請先執行 download_multi.py")

    # 選「資料期間最長」的那一份，而不是檔名排序最後那個
    best, best_df = None, None
    for f in files:
        d = pd.read_csv(f, parse_dates=["datetime"])
        if best_df is None or len(d) > len(best_df):
            best, best_df = f, d
    if len(files) > 1:
        print(f"    （{symbol} 有 {len(files)} 份檔案，選用根數最多的）")

    df = best_df.set_index("datetime")
    df.index = df.index.tz_localize(None)
    df = df.rename(columns={"open": "Open", "high": "High", "low": "Low",
                            "close": "Close", "volume": "Volume"})
    return df[["Open", "High", "Low", "Close", "Volume"]], os.path.basename(best)


def metrics(equity):
    """自己計算指標，因為要只取「開始交易之後」那一段。"""
    eq = equity.dropna()
    if len(eq) < 2:
        return None

    total = eq.iloc[-1] / eq.iloc[0] - 1
    years = len(eq) / BARS_PER_YEAR
    ann = (1 + total) ** (1 / years) - 1 if years > 0 and total > -1 else -1.0

    r = eq.pct_change().dropna()
    vol = r.std() * np.sqrt(BARS_PER_YEAR) if len(r) > 1 else 0.0
    dd = (eq / eq.cummax() - 1).min()

    return {
        "total": total * 100,
        "ann": ann * 100,
        "vol": vol * 100,
        "dd": dd * 100,
        "sharpe": ann / vol if vol else 0.0,
        "mar": ann / abs(dd) if dd else 0.0,
        "years": years,
    }


def evaluate(df, start_ts):
    """在指定起跑日之後評估策略與 Buy & Hold。"""
    start_str = start_ts.strftime("%Y-%m-%d")

    bt_s = Backtest(df, TrendRegimeVolTarget, cash=INITIAL_CASH,
                    commission=COMMISSION, exclusive_orders=False,
                    finalize_trades=True)
    st = bt_s.run(start_trading=start_str, **FROZEN)

    bt_b = Backtest(df, BuyAndHold, cash=INITIAL_CASH,
                    commission=COMMISSION, exclusive_orders=False,
                    finalize_trades=True)
    bh = bt_b.run(start_trading=start_str)

    eq_s = st["_equity_curve"]["Equity"]
    eq_b = bh["_equity_curve"]["Equity"]
    eq_s = eq_s[eq_s.index >= start_ts]
    eq_b = eq_b[eq_b.index >= start_ts]

    tr = st["_trades"]
    n = int((pd.to_datetime(tr["EntryTime"]) >= start_ts).sum()) if len(tr) else 0

    return metrics(eq_s), metrics(eq_b), n, st["Exposure Time [%]"]


def print_block(title, results):
    """results = {symbol: (m_strat, m_bh, n_trades, exposure)}"""
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)
    print(f"{'標的':<10}{'年數':>7}{'策略年化':>11}{'B&H年化':>11}"
          f"{'策略回撤':>11}{'B&H回撤':>11}{'策略MAR':>10}{'B&H MAR':>10}")
    print("-" * 78)

    for sym, (ms, mb, n, exp) in results.items():
        print(f"{sym:<10}{ms['years']:>7.1f}{ms['ann']:>10.1f}%{mb['ann']:>10.1f}%"
              f"{ms['dd']:>10.1f}%{mb['dd']:>10.1f}%{ms['mar']:>10.2f}{mb['mar']:>10.2f}")

    print("-" * 78)
    print(f"{'標的':<10}{'交易數':>9}{'在場時間':>11}{'策略波動':>11}{'B&H波動':>11}"
          f"{'策略夏普':>11}{'B&H夏普':>11}")
    print("-" * 78)
    for sym, (ms, mb, n, exp) in results.items():
        print(f"{sym:<10}{n:>9}{exp:>10.1f}%{ms['vol']:>10.1f}%{mb['vol']:>10.1f}%"
              f"{ms['sharpe']:>11.2f}{mb['sharpe']:>11.2f}")


def verdict(results, label):
    """判定通過標的數，並印出解讀。"""
    print(f"\n--- {label} 判定 ---")
    wins = 0
    for sym, (ms, mb, n, exp) in results.items():
        if n < 5:
            print(f"  ⚠️ {sym:<10} 只有 {n} 筆交易，樣本不足，不予判定")
            continue
        better_mar = ms["mar"] > mb["mar"]
        better_dd = abs(ms["dd"]) < abs(mb["dd"])
        ok = better_mar and better_dd
        wins += ok
        flag = "✅" if ok else "❌"
        print(f"  {flag} {sym:<10} MAR {ms['mar']:>6.2f} vs {mb['mar']:>6.2f} | "
              f"回撤 {ms['dd']:>6.1f}% vs {mb['dd']:>6.1f}%")

    print(f"\n  通過：{wins} / {len(results)}")
    return wins


def main():
    print("=" * 78)
    print("跨標的驗證 —— 凍結參數，換標的")
    print("=" * 78)
    print("凍結參數：")
    for k, v in FROZEN.items():
        print(f"  {k:<16} = {v}")

    data = {}
    for sym in SYMBOLS:
        try:
            df, fname = load_symbol(sym)
            data[sym] = df
            print(f"\n  ✓ {sym:<10} {len(df):>7,} 根 | "
                  f"{df.index[0]:%Y-%m-%d} ~ {df.index[-1]:%Y-%m-%d}  ({fname})")
        except FileNotFoundError as e:
            print(f"\n  ⚠️ {e}")

    if not data:
        return

    # ============================================================
    # 測試一：各標的完整可用期間
    # ============================================================
    print("\n\n>>> 測試一：各標的用自己的完整歷史")
    print("    起跑日 = 該標的最早資料 + 200 天暖機")

    res_full = {}
    for sym, df in data.items():
        start = df.index[0] + pd.Timedelta(days=WARMUP_DAYS)
        ms, mb, n, exp = evaluate(df, start)
        res_full[sym] = (ms, mb, n, exp)
        print(f"    {sym}: 起跑 {start:%Y-%m-%d}")

    print_block("測試一結果：各自完整歷史", res_full)
    w1 = verdict(res_full, "測試一")

    # ============================================================
    # 測試二：三者共同期間（消除期間差異）
    # ============================================================
    print("\n\n>>> 測試二：三者共同期間")
    print(f"    統一起跑日 {COMMON_START}（SOL 上市 + 暖機之後）")
    print("    目的：排除「測試期間不同」造成的偏差（坑 18 的同一個道理）")

    common = pd.Timestamp(COMMON_START)
    res_common = {}
    for sym, df in data.items():
        if df.index[-1] <= common:
            continue
        ms, mb, n, exp = evaluate(df, common)
        res_common[sym] = (ms, mb, n, exp)

    print_block(f"測試二結果：共同期間（{COMMON_START} 起）", res_common)
    w2 = verdict(res_common, "測試二")

    # ============================================================
    print("\n" + "=" * 78)
    print("怎麼解讀")
    print("=" * 78)

    total = len(res_full)
    if w1 == total and w2 == len(res_common):
        print("✅ 全部標的通過（兩個測試都是）")
        print()
        print("   這是目前能取得的最強證據：同一組參數在三個標的上都有效，")
        print("   代表你驗證的是「趨勢濾網 + 波動率目標」這個邏輯，")
        print("   而不是某組數字剛好適配 ETH。")
    elif w1 >= 2 or w2 >= 2:
        print("➖ 部分標的通過")
        print()
        print("   邏輯有一定的泛化能力，但不是普遍成立。")
        print("   值得檢查失敗的標的有什麼結構性差異")
        print("   （波動率水準、趨勢持續性、上市時間長短）。")
    else:
        print("❌ 只有 ETH 有效")
        print()
        print("   這強烈暗示你擬合的是 ETH 的特性，不是市場規律。")
        print("   ETH 的樣本外通過，很可能只是因為那段剛好是熊市，")
        print("   而策略天生擅長空頭保護。")

    print("\n⚠️ 必須記住的限制：")
    print("   BTC / ETH / SOL 相關性極高（日報酬相關係數約 0.7~0.9），")
    print("   它們大漲大跌基本同步。")
    print("   所以這不是三個獨立測試，證據強度約等於 1.5 個獨立市場。")
    print()
    print("   真正最硬的測試是換資產類別（黃金、股指、外匯）。")
    print("   趨勢跟隨在那些市場有數十年文獻紀錄，")
    print("   若同一組參數在完全不同的市場也成立，那才是決定性的證據。")

    # 相關性實測，讓上面那句話有數字支撐
    if len(data) >= 2:
        print("\n--- 標的間相關性實測（1H 報酬）---")
        closes = pd.DataFrame({s: d["Close"] for s, d in data.items()}).dropna()
        corr = closes.pct_change().dropna().corr()
        print(corr.round(3).to_string())


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ 執行失敗：{type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
