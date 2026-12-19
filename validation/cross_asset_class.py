"""
跨資產類別驗證 (Cross-Asset-Class Validation)
==============================================
把凍結參數套到「完全不是加密貨幣」的市場上：
股票、黃金、公債、商品、美元。

────────────────────────────────────────────────────────
為什麼這是目前最重要的一個測試
────────────────────────────────────────────────────────
BTC / ETH / SOL 的相關性是 0.63~0.84，它們基本上是同一個市場的
三種表現形式。三個都通過，證據強度大約只等於 1.4 個獨立市場。

而股票、黃金、公債跟加密貨幣的相關性通常在 0.3 以下，有時是負的。
如果同一組參數在這些市場也成立，證明的就不是
「它適配加密貨幣」，而是「它抓到了跨市場普遍存在的現象」。

趨勢跟隨在這些市場有數十年的公開文獻紀錄，
所以這個測試也等於是在對照學術界已知的結果。

────────────────────────────────────────────────────────
一個必須先處理的技術問題：日曆天 vs 交易日
────────────────────────────────────────────────────────
參數是在加密貨幣的 1H 資料上定出來的：
    ma_days = 175  ->  175 × 24 = 4200 根，剛好等於 175 個「日曆天」

但股市一年只交易約 252 天。若直接用 175 根日線：
    175 個交易日 ≈ 8.3 個日曆月  ->  比原本的 5.8 個月長了 43%

那就不是在測「同一個邏輯」，而是在測「同一個數字」。

所以要做日曆天等價換算：
    175 日曆天 × (252/365) ≈ 121 個交易日
     30 日曆天 × (252/365) ≈  21 個交易日

波動率年化因子也要跟著換：sqrt(8760) -> sqrt(252)

安裝相依套件：
  pip install yfinance

執行方式：
  python -m validation.cross_asset_class
"""

import numpy as np
import pandas as pd
from backtesting import Backtest

from strategies import TrendRegimeVolTarget, BuyAndHold

try:
    import yfinance as yf
except ImportError:
    raise SystemExit("需要 yfinance，請先執行：pip install yfinance")

# ============================================================
# 凍結參數（與 PRE_REGISTRATION.md 一致，一個字都不改）
# ============================================================
FROZEN = dict(
    ma_days=175,
    buffer=0.02,
    target_vol=0.40,
    vol_days=30,
    max_position=1.00,
    rebalance_band=0.25,
)

# ---- 日曆天 -> 交易日換算 ----
TRADING_DAYS = 252
CAL_TO_TRADING = TRADING_DAYS / 365          # ≈ 0.690

DAILY_PARAMS = dict(
    ma_days=round(FROZEN["ma_days"] * CAL_TO_TRADING),      # 175 -> 121
    vol_days=round(FROZEN["vol_days"] * CAL_TO_TRADING),    # 30  -> 21
    buffer=FROZEN["buffer"],
    target_vol=FROZEN["target_vol"],
    max_position=FROZEN["max_position"],
    rebalance_band=FROZEN["rebalance_band"],
    bars_per_day=1,
    bars_per_year=TRADING_DAYS,
)

# ============================================================
# 測試標的
# ============================================================
ASSETS = {
    "SPY": "美股 S&P 500",
    "EEM": "新興市場股票",
    "GLD": "黃金",
    "TLT": "20 年期美國公債",
    "DBC": "商品指數",
    "UUP": "美元指數",
}

INITIAL_CASH = 1_000_000

# 成本刻意沿用加密貨幣的假設（單邊 0.2%）。
# 這對 ETF 來說極度保守 —— 實際上多數券商零手續費、SPY 的滑價
# 也遠低於 0.2%。用這麼高的成本測試，若還能通過，結論會更硬。
COMMISSION = 0.002


def load_asset(ticker):
    """抓取日線資料並轉成 backtesting.py 格式。"""
    df = yf.download(ticker, period="max", interval="1d",
                     auto_adjust=True, progress=False)

    if df is None or df.empty:
        return None

    # 新版 yfinance 單一標的也可能回傳 MultiIndex 欄位
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    df = df.rename(columns=str.title)
    need = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in df.columns for c in need):
        return None

    df = df[need].dropna()
    df.index = pd.to_datetime(df.index).tz_localize(None)
    return df


def metrics(equity, bars_per_year=TRADING_DAYS):
    eq = equity.dropna()
    if len(eq) < 2:
        return None

    total = eq.iloc[-1] / eq.iloc[0] - 1
    years = len(eq) / bars_per_year
    ann = (1 + total) ** (1 / years) - 1 if years > 0 and total > -1 else -1.0

    r = eq.pct_change().dropna()
    vol = r.std() * np.sqrt(bars_per_year) if len(r) > 1 else 0.0
    down = r[r < 0].std() * np.sqrt(bars_per_year) if (r < 0).any() else 0.0
    dd = (eq / eq.cummax() - 1).min()

    return {
        "total": total * 100, "ann": ann * 100, "vol": vol * 100,
        "dd": dd * 100, "years": years,
        "sharpe": ann / vol if vol else 0.0,
        "sortino": ann / down if down else 0.0,
        "mar": ann / abs(dd) if dd else 0.0,
    }


def evaluate(df, start_ts):
    start_str = start_ts.strftime("%Y-%m-%d")

    bt_s = Backtest(df, TrendRegimeVolTarget, cash=INITIAL_CASH,
                    commission=COMMISSION, exclusive_orders=False,
                    finalize_trades=True)
    st = bt_s.run(start_trading=start_str, **DAILY_PARAMS)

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

    return metrics(eq_s), metrics(eq_b), n, eq_s


def main():
    print("=" * 92)
    print("跨資產類別驗證 —— 凍結參數，換資產類別")
    print("=" * 92)
    print("原始參數（加密貨幣 1H）：")
    print(f"  ma_days={FROZEN['ma_days']}  vol_days={FROZEN['vol_days']}"
          f"  target_vol={FROZEN['target_vol']}  buffer={FROZEN['buffer']}")
    print(f"\n日曆天等價換算（日線，一年 {TRADING_DAYS} 個交易日）：")
    print(f"  ma_days={DAILY_PARAMS['ma_days']}（175 日曆天）"
          f"  vol_days={DAILY_PARAMS['vol_days']}（30 日曆天）")
    print(f"\n交易成本沿用加密假設：單邊 {COMMISSION:.1%}（對 ETF 而言極度保守）")

    # ------------------------------------------------------------
    print("\n--- 下載資料 ---")
    data, curves = {}, {}
    for tk, name in ASSETS.items():
        df = load_asset(tk)
        if df is None or len(df) < 400:
            print(f"  ⚠️ {tk:<5} {name:<16} 資料不足，跳過")
            continue
        data[tk] = df
        print(f"  ✓ {tk:<5} {name:<16} {len(df):>6,} 根 | "
              f"{df.index[0]:%Y-%m-%d} ~ {df.index[-1]:%Y-%m-%d}")

    if not data:
        print("沒有可用資料。")
        return

    # ------------------------------------------------------------
    print("\n--- 執行回測（各標的用自己的完整歷史）---")
    results = {}
    for tk, df in data.items():
        # 暖機：121 個交易日的均線，抓 200 個交易日的緩衝
        start = df.index[min(200, len(df) - 1)]
        ms, mb, n, eq = evaluate(df, start)
        if ms is None:
            continue
        results[tk] = (ms, mb, n)
        curves[tk] = eq
        print(f"  ✓ {tk}  起跑 {start:%Y-%m-%d}")

    # ------------------------------------------------------------
    print("\n" + "=" * 92)
    print("逐標的結果")
    print("=" * 92)
    print(f"{'標的':<6}{'資產類別':<16}{'年數':>6}{'策略年化':>10}{'B&H年化':>10}"
          f"{'策略回撤':>10}{'B&H回撤':>10}{'策略MAR':>9}{'B&H MAR':>9}{'交易':>6}")
    print("-" * 92)

    for tk, (ms, mb, n) in results.items():
        print(f"{tk:<6}{ASSETS[tk]:<16}{ms['years']:>6.1f}"
              f"{ms['ann']:>9.1f}%{mb['ann']:>9.1f}%"
              f"{ms['dd']:>9.1f}%{mb['dd']:>9.1f}%"
              f"{ms['mar']:>9.2f}{mb['mar']:>9.2f}{n:>6}")

    # ------------------------------------------------------------
    print("\n" + "=" * 92)
    print("判定：策略 MAR 更好 且 回撤更小")
    print("=" * 92)

    wins = 0
    for tk, (ms, mb, n) in results.items():
        if n < 5:
            print(f"  ⚠️ {tk:<6} 只有 {n} 筆交易，樣本不足，不予判定")
            continue
        ok = ms["mar"] > mb["mar"] and abs(ms["dd"]) < abs(mb["dd"])
        wins += ok
        print(f"  {'✅' if ok else '❌'} {tk:<6}{ASSETS[tk]:<16}"
              f"MAR {ms['mar']:>6.2f} vs {mb['mar']:>6.2f} | "
              f"回撤 {ms['dd']:>7.1f}% vs {mb['dd']:>7.1f}%")

    judged = sum(1 for tk, (_, _, n) in results.items() if n >= 5)
    print(f"\n  通過：{wins} / {judged}")

    # ------------------------------------------------------------
    # 相關性 —— 分散效益的關鍵
    # ------------------------------------------------------------
    print("\n" + "=" * 92)
    print("標的間相關性（日報酬）")
    print("=" * 92)
    print("分散效益完全取決於這張表。加密貨幣彼此是 0.63~0.84，")
    print("這裡若能看到 0.3 以下甚至負值，才是真正的分散。\n")

    closes = pd.DataFrame({tk: d["Close"] for tk, d in data.items()}).dropna()
    if len(closes) > 30:
        corr = closes.pct_change().dropna().corr()
        print(corr.round(3).to_string())

    # ------------------------------------------------------------
    # 等權組合
    # ------------------------------------------------------------
    print("\n" + "=" * 92)
    print("等權組合（資金平分到所有標的）")
    print("=" * 92)

    if len(curves) >= 2:
        aligned = pd.DataFrame(curves).dropna()
        if len(aligned) > TRADING_DAYS:
            # 各自正規化後平均 = 每日再平衡的等權組合
            norm = aligned / aligned.iloc[0]
            port = norm.mean(axis=1) * INITIAL_CASH
            mp = metrics(port)

            avg_ann = np.mean([results[tk][0]["ann"] for tk in aligned.columns])
            avg_dd = np.mean([results[tk][0]["dd"] for tk in aligned.columns])
            avg_mar = np.mean([results[tk][0]["mar"] for tk in aligned.columns])

            print(f"共同期間：{aligned.index[0]:%Y-%m-%d} ~ "
                  f"{aligned.index[-1]:%Y-%m-%d}（{mp['years']:.1f} 年，"
                  f"{len(aligned.columns)} 個標的）\n")
            print(f"{'':<18}{'單獨平均':>12}{'等權組合':>12}{'差異':>12}")
            print("-" * 56)
            print(f"{'年化報酬':<18}{avg_ann:>11.1f}%{mp['ann']:>11.1f}%"
                  f"{mp['ann']-avg_ann:>11.1f}%")
            print(f"{'最大回撤':<18}{avg_dd:>11.1f}%{mp['dd']:>11.1f}%"
                  f"{mp['dd']-avg_dd:>11.1f}%")
            print(f"{'MAR':<18}{avg_mar:>12.2f}{mp['mar']:>12.2f}"
                  f"{mp['mar']-avg_mar:>12.2f}")
            print(f"{'夏普':<18}{'—':>12}{mp['sharpe']:>12.2f}{'':>12}")

            print("\n  重點在「最大回撤」那一列：")
            print("  組合報酬約等於各標的平均（分散不會提高報酬），")
            print("  但回撤應該明顯小於平均 —— 那個差額就是分散帶來的價值。")
            print("\n  註：這裡是把正規化後的權益曲線平均，")
            print("      等同於每日再平衡的等權組合，未計入再平衡成本。")
            print("      實際實作會用容忍帶降低頻率，結果會略有不同。")

    # ------------------------------------------------------------
    print("\n" + "=" * 92)
    print("怎麼解讀")
    print("=" * 92)
    if judged and wins >= judged * 0.6:
        print("✅ 多數資產類別通過")
        print()
        print("   這是目前能取得的最強證據。同一組參數在股票、黃金、公債等")
        print("   完全不同的市場也有效，代表你驗證的是「趨勢跟隨 + 波動率目標」")
        print("   這個跨市場現象，而不是加密貨幣的特性。")
        print()
        print("   下一步就可以認真做多資產組合了 —— 那才是真正的分散。")
    elif judged and wins > 0:
        print("➖ 部分通過")
        print()
        print("   邏輯有一定泛化能力，但不是所有市場都成立。")
        print("   值得檢查通過與失敗的市場有什麼結構差異")
        print("   （趨勢持續性、波動水準、是否長期單邊上漲）。")
        print()
        print("   註：SPY 這類長期單邊上漲的標的，趨勢跟隨很難打敗 Buy & Hold，")
        print("       因為『空手』的機會成本太高。這是已知現象，不代表邏輯錯。")
    else:
        print("❌ 幾乎都沒通過")
        print()
        print("   這強烈暗示參數是擬合到加密貨幣的特性。")
        print("   多資產分散的計畫應該暫緩，先回頭理解為什麼。")

    print("\n⚠️ 一個必須記住的限制：")
    print("   這些 ETF 的歷史大多只有 15~20 年，而且都在同一段美國市場環境裡。")
    print("   真正的跨市場驗證需要期貨資料（數十年、涵蓋多國），")
    print("   那超出目前的資料來源範圍。")


if __name__ == "__main__":
    main()
