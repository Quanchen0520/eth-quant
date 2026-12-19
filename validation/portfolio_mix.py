"""
組合配置測試 (Portfolio Allocation)
====================================
回答一個具體問題：加密貨幣和傳統資產要各配多少，
才能在保住報酬的同時吃到分散效益？

────────────────────────────────────────────────────────
已知的兩個事實
────────────────────────────────────────────────────────
  純加密    報酬高（年化 15~19%），但彼此相關性 0.63~0.84，分散有限
  純傳統    分散效果極強（回撤 -32% -> -8.6%），但報酬低（年化 4.9%）

  問題：混合之後能不能兩者兼得？

────────────────────────────────────────────────────────
⚠️ 這一步的過度擬合風險是全專案最高的
────────────────────────────────────────────────────────
權重直接對應歷史績效 —— 你一定找得到某個比例讓數字最漂亮，
而那個比例幾乎確定是擬合出來的。

所以規則先定死，跟處理 ma_days 完全一樣：
  1. 只掃固定的整數比例（0/20/30/40/50/70/100）
  2. 看整片區間穩不穩，不看單點最高
  3. 最終取「表現持續不錯那一段」的中間值
  4. 不准因為某個比例分數高就選它

────────────────────────────────────────────────────────
資料與參數的處理
────────────────────────────────────────────────────────
加密貨幣全年無休（365 天），股票一年約 252 個交易日。
兩者的均線長度與波動率年化因子必須分開設定，否則算出來的
「175 日均線」和「40% 年化波動」在兩個市場代表的意義不一樣。

  加密日線   ma_days=175  vol_days=30  bars_per_year=365
  傳統日線   ma_days=121  vol_days=21  bars_per_year=252（日曆天等價換算）

組合只保留兩邊都有資料的日子（即交易日），加密貨幣的週末走勢
會併入下一個交易日 —— 這也符合實際：股票部位本來就只能在交易日調整。

執行方式：
  python -m validation.portfolio_mix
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
# 標的
# ============================================================
# SOL-USD 從 2020 才有資料，納入會把共同期間砍到只剩 5 年。
# 這裡用 BTC + ETH 換取更長的樣本（約 8 年），SOL 的個別結果
# 在 cross_asset.py 已經測過。
CRYPTO = {
    "BTC-USD": "比特幣",
    "ETH-USD": "以太幣",
}

TRADITIONAL = {
    "SPY": "美股",
    "EEM": "新興市場",
    "GLD": "黃金",
    "TLT": "美國公債",
    "DBC": "商品",
    "UUP": "美元",
}

# ============================================================
# 參數（凍結，只依市場日曆調整換算）
# ============================================================
CRYPTO_PARAMS = dict(
    ma_days=175, vol_days=30, buffer=0.02, target_vol=0.40,
    max_position=1.00, rebalance_band=0.25,
    bars_per_day=1, bars_per_year=365,
)

TRAD_PARAMS = dict(
    ma_days=121, vol_days=21, buffer=0.02, target_vol=0.40,
    max_position=1.00, rebalance_band=0.25,
    bars_per_day=1, bars_per_year=252,
)

INITIAL_CASH = 1_000_000
COMMISSION = 0.002
PORT_BARS_PER_YEAR = 252          # 組合以交易日為基準

# 要掃描的加密比重（其餘配給傳統資產）
CRYPTO_WEIGHTS = [0.0, 0.20, 0.30, 0.40, 0.50, 0.70, 1.00]


def load(ticker):
    df = yf.download(ticker, period="max", interval="1d",
                     auto_adjust=True, progress=False)
    if df is None or df.empty:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns=str.title)
    need = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in df.columns for c in need):
        return None
    df = df[need].dropna()
    df.index = pd.to_datetime(df.index).tz_localize(None)
    return df


def metrics(equity, bars_per_year=PORT_BARS_PER_YEAR):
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
        "ann": ann * 100, "dd": dd * 100, "vol": vol * 100, "years": years,
        "sharpe": ann / vol if vol else 0.0,
        "sortino": ann / down if down else 0.0,
        "mar": ann / abs(dd) if dd else 0.0,
    }


def run_strategy(df, params, warmup_bars):
    start = df.index[min(warmup_bars, len(df) - 1)]
    bt = Backtest(df, TrendRegimeVolTarget, cash=INITIAL_CASH,
                  commission=COMMISSION, exclusive_orders=False,
                  finalize_trades=True)
    st = bt.run(start_trading=start.strftime("%Y-%m-%d"), **params)
    eq = st["_equity_curve"]["Equity"]
    return eq[eq.index >= start]


def blend(curves, weights):
    """把多條權益曲線按權重合併。等同每日再平衡的加權組合。"""
    df = pd.DataFrame(curves).dropna()
    if df.empty or len(df) < 30:
        return None
    norm = df / df.iloc[0]
    w = pd.Series({k: weights.get(k, 0.0) for k in df.columns})
    if w.sum() <= 0:
        return None
    w = w / w.sum()
    return (norm * w).sum(axis=1) * INITIAL_CASH


def main():
    print("=" * 88)
    print("組合配置測試 —— 加密 vs 傳統資產的權重掃描")
    print("=" * 88)

    # ---------------- 下載與個別回測 ----------------
    print("\n--- 下載並回測各標的 ---")
    curves, singles = {}, {}

    for tk, name in {**CRYPTO, **TRADITIONAL}.items():
        df = load(tk)
        if df is None or len(df) < 500:
            print(f"  ⚠️ {tk:<9}{name:<10} 資料不足，跳過")
            continue

        is_crypto = tk in CRYPTO
        params = CRYPTO_PARAMS if is_crypto else TRAD_PARAMS
        warm = 260 if is_crypto else 200

        eq = run_strategy(df, params, warm)
        bpy = 365 if is_crypto else 252
        m = metrics(eq, bpy)
        if m is None:
            continue

        curves[tk] = eq
        singles[tk] = m
        print(f"  ✓ {tk:<9}{name:<10} {m['years']:>5.1f} 年 | "
              f"年化 {m['ann']:>6.1f}% | 回撤 {m['dd']:>7.1f}% | MAR {m['mar']:>5.2f}")

    if len(curves) < 3:
        print("可用標的太少，無法測組合。")
        return

    crypto_ok = [t for t in CRYPTO if t in curves]
    trad_ok = [t for t in TRADITIONAL if t in curves]

    # ---------------- 相關性 ----------------
    aligned = pd.DataFrame(curves).dropna()
    print(f"\n共同期間：{aligned.index[0]:%Y-%m-%d} ~ {aligned.index[-1]:%Y-%m-%d}"
          f"（{len(aligned)/PORT_BARS_PER_YEAR:.1f} 年）")

    print("\n" + "=" * 88)
    print("策略權益曲線的相關性")
    print("=" * 88)
    print("注意：這是「策略績效」的相關性，不是標的價格的相關性。")
    print("兩者可能差很多 —— 兩個標的價格高度相關，但若策略在不同時間進出場，")
    print("績效相關性會低得多。決定分散效益的是這一張，不是價格那一張。\n")
    print(aligned.pct_change().dropna().corr().round(3).to_string())

    # ---------------- 權重掃描 ----------------
    print("\n" + "=" * 88)
    print("權重掃描")
    print("=" * 88)
    print(f"加密 {crypto_ok}（組內等權）")
    print(f"傳統 {trad_ok}（組內等權）\n")

    print(f"{'加密比重':<10}{'傳統比重':<10}{'年化':>9}{'最大回撤':>11}"
          f"{'MAR':>8}{'夏普':>8}{'年化波動':>11}")
    print("-" * 88)

    rows = []
    for cw in CRYPTO_WEIGHTS:
        tw = 1.0 - cw
        weights = {}
        if crypto_ok and cw > 0:
            for t in crypto_ok:
                weights[t] = cw / len(crypto_ok)
        if trad_ok and tw > 0:
            for t in trad_ok:
                weights[t] = tw / len(trad_ok)

        port = blend(curves, weights)
        if port is None:
            continue
        m = metrics(port)
        rows.append((cw, m))
        print(f"{cw:<10.0%}{tw:<10.0%}{m['ann']:>8.1f}%{m['dd']:>10.1f}%"
              f"{m['mar']:>8.2f}{m['sharpe']:>8.2f}{m['vol']:>10.1f}%")

    # ---------------- 對照基準 ----------------
    print("\n" + "=" * 88)
    print("對照基準（同期間）")
    print("=" * 88)

    bench = {}
    for tk in ["SPY", "BTC-USD"]:
        df = load(tk)
        if df is None:
            continue
        bt = Backtest(df, BuyAndHold, cash=INITIAL_CASH, commission=COMMISSION,
                      exclusive_orders=False, finalize_trades=True)
        start = aligned.index[0]
        st = bt.run(start_trading=start.strftime("%Y-%m-%d"))
        eq = st["_equity_curve"]["Equity"]
        eq = eq[eq.index >= start]
        m = metrics(eq, 365 if "USD" in tk else 252)
        if m:
            bench[tk] = m

    print(f"{'':<20}{'年化':>9}{'最大回撤':>11}{'MAR':>8}{'夏普':>8}")
    print("-" * 60)
    for tk, m in bench.items():
        label = "買進持有 " + ("S&P 500" if tk == "SPY" else "比特幣")
        print(f"{label:<20}{m['ann']:>8.1f}%{m['dd']:>10.1f}%"
              f"{m['mar']:>8.2f}{m['sharpe']:>8.2f}")

    # ---------------- 判讀 ----------------
    print("\n" + "=" * 88)
    print("怎麼判讀")
    print("=" * 88)

    if rows:
        best = max(rows, key=lambda x: x[1]["mar"])
        print(f"MAR 最高出現在加密比重 {best[0]:.0%}（MAR {best[1]['mar']:.2f}）")
        print("\n⚠️ 不要因為這個數字就選它。要看的是「鄰居穩不穩」：")
        print("   • 相鄰比重的 MAR 落差都很小 -> 整片高原，這個區間可信")
        print("   • 只有單一比重特別突出       -> 擬合出來的，不可信")
        print("\n   最終取表現持續不錯那一段的「中間值」。")

    spy_ann = bench.get("SPY", {}).get("ann")
    if spy_ann is not None:
        print(f"\n打敗 ETF 的門檻：年化要高於 {spy_ann:.1f}%（同期間買進持有 SPY）")
        beat = [(cw, m) for cw, m in rows if m["ann"] > spy_ann]
        if beat:
            print("  達標的比重：" +
                  "、".join(f"{cw:.0%}(MAR {m['mar']:.2f})" for cw, m in beat))
            print("\n  在這些達標的選項裡，挑 MAR 最好的那一段區間，")
            print("  而不是報酬最高的那一個 —— 報酬最高通常也是回撤最大的。")
        else:
            print("  ⚠️ 沒有任何比重的年化超過買進持有 SPY。")
            print("     這代表在這段期間，這套系統的報酬打不贏單純買 ETF。")
            print("     但要一起看回撤：若組合回撤遠小於 SPY，")
            print("     那它贏的是「風險調整後」，不是絕對報酬。")
            print("     哪個對你比較重要，是你要自己決定的取捨。")

    print("\n⚠️ 這個測試的三個限制：")
    print("   1. 樣本只有 8 年左右，而且完全落在同一個總體環境")
    print("      （低利率 -> 通膨 -> 升息），下一個環境未必適用")
    print("   2. 這裡是每日再平衡，未計入再平衡成本；實作會用容忍帶降低頻率")
    print("   3. 加密用日線，與你實際跑的 1H 版本不同 ——")
    print("      對照個別結果就能看出換頻率的代價")


if __name__ == "__main__":
    main()
