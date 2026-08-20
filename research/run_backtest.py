"""
回測執行器 v2 (Backtest Runner)
===============================
相對 v1 的修正與新增：

  [修正] 移除「曝險時間 × Buy&Hold 報酬」這個線性換算的基準。
         報酬是複利的，不能按時間比例切割。在多年期資料上這個數字毫無意義。
         改用風險調整後指標（MAR、夏普）做誠實比較。

  [修正] 手續費不再用「初始本金」當分母。權益會成長 10 倍以上，
         用初始本金當分母會嚴重誇大成本。改成報告週轉成本。

  [新增] 逐年報酬分解 —— 這是本版最重要的功能。
         總報酬會把「早期一次大行情」的貢獻攤平掉，讓你以為策略一直有效。
         必須逐年檢視，才知道它是「持續有效」還是「早就失效了」。

執行方式：
  python run_backtest.py
"""

import pandas as pd
from backtesting import Backtest

from data_loader import load_in_sample
from strategies import TrendRegime, BuyAndHold

# ============================================================
# 設定區
# ============================================================
INITIAL_CASH = 10_000
COMMISSION = 0.002        # 單邊 0.2%
ROUND_TRIP_COST = COMMISSION * 2


def run(df, strategy_cls, label):
    bt = Backtest(
        df,
        strategy_cls,
        cash=INITIAL_CASH,
        commission=COMMISSION,
        exclusive_orders=True,
        finalize_trades=True,   # 回測結束時平掉未結部位，統計才完整
    )
    stats = bt.run()
    print(f"  ✓ {label}")
    return stats


def max_drawdown(equity):
    """從權益序列算最大回撤（%）。"""
    if len(equity) < 2:
        return 0.0
    running_max = equity.cummax()
    dd = equity / running_max - 1.0
    return dd.min() * 100


def yearly_table(eq_strat, eq_bh, trades):
    """
    逐年分解報酬。

    【坑 17 — 總報酬會騙你】
    複利報酬有個殘酷的性質：早期的一次大行情，在總報酬裡是「乘法級」權重。
    一個在 2017 年賺 10 倍、之後七年原地踏步的策略，
    總報酬看起來依然驚人，而你會誤以為它一直有效。

    唯一的解法是把報酬攤開來看每一年：
      • 如果獲利集中在最早的一兩年 -> 策略可能已經失效，只是被歷史掩護著
      • 如果每個階段都有貢獻 -> 這才是 edge 的樣子
    """
    years = sorted(set(eq_strat.index.year))
    rows = []

    prev_s = INITIAL_CASH
    prev_b = INITIAL_CASH

    for y in years:
        s = eq_strat[eq_strat.index.year == y]
        b = eq_bh[eq_bh.index.year == y]
        if s.empty:
            continue

        end_s = s.iloc[-1]
        end_b = b.iloc[-1] if not b.empty else prev_b

        ret_s = (end_s / prev_s - 1) * 100
        ret_b = (end_b / prev_b - 1) * 100
        dd_s = max_drawdown(s)

        # 這一年有幾筆交易出場
        n_tr = 0
        if trades is not None and len(trades) and "ExitTime" in trades:
            n_tr = int((pd.to_datetime(trades["ExitTime"]).dt.year == y).sum())

        rows.append({
            "year": y,
            "strat": ret_s,
            "bh": ret_b,
            "diff": ret_s - ret_b,
            "dd": dd_s,
            "trades": n_tr,
        })

        prev_s = end_s
        prev_b = end_b

    return rows


def main():
    print("=" * 68)
    print("開發區回測 (In-Sample)")
    print("=" * 68)
    
    print(f"策略參數：ma_days={TrendRegime.ma_days}, buffer={TrendRegime.buffer}")

    df = load_in_sample()

    print("\n--- 執行回測 ---")
    st = run(df, TrendRegime, "TrendRegime")
    bh = run(df, BuyAndHold, "BuyAndHold")

    years = (df.index[-1] - df.index[0]).days / 365.25
    n_trades = st["# Trades"]

    # ------------------------------------------------------------
    print("\n" + "=" * 68)
    print("整體對照（風險調整後）")
    print("=" * 68)

    mar_s = st["Return (Ann.) [%]"] / abs(st["Max. Drawdown [%]"])
    mar_b = bh["Return (Ann.) [%]"] / abs(bh["Max. Drawdown [%]"])

    print(f"{'指標':<26}{'TrendRegime':>18}{'Buy & Hold':>18}")
    print("-" * 68)
    print(f"{'總報酬率':<26}{st['Return [%]']:>16.2f} %{bh['Return [%]']:>16.2f} %")
    print(f"{'年化報酬率':<26}{st['Return (Ann.) [%]']:>16.2f} %{bh['Return (Ann.) [%]']:>16.2f} %")
    print(f"{'最大回撤':<26}{st['Max. Drawdown [%]']:>16.2f} %{bh['Max. Drawdown [%]']:>16.2f} %")
    print("-" * 68)
    print(f"{'MAR (年化 / 回撤)':<26}{mar_s:>18.2f}{mar_b:>18.2f}")
    print(f"{'夏普比率':<26}{st['Sharpe Ratio']:>18.2f}{bh['Sharpe Ratio']:>18.2f}")
    print(f"{'Sortino 比率':<26}{st['Sortino Ratio']:>18.2f}{bh['Sortino Ratio']:>18.2f}")
    print("-" * 68)
    print(f"{'在場時間':<26}{st['Exposure Time [%]']:>16.2f} %{bh['Exposure Time [%]']:>16.2f} %")
    print(f"{'交易次數':<26}{n_trades:>18}{bh['# Trades']:>18}")
    print("\n  MAR 與夏普才是複利期間的誠實比較。")
    print("  總報酬無法反映你為那個數字承擔了多少風險。")

    # ------------------------------------------------------------
    print("\n" + "=" * 68)
    print("逐年報酬分解")
    print("=" * 68)
    print(f"{'年份':<8}{'策略':>12}{'Buy&Hold':>12}{'超額':>12}{'年內回撤':>12}{'交易':>8}")
    print("-" * 68)

    rows = yearly_table(st["_equity_curve"]["Equity"],
                        bh["_equity_curve"]["Equity"],
                        st.get("_trades"))

    for r in rows:
        mark = "  " if r["diff"] >= 0 else " *"
        print(f"{r['year']:<8}{r['strat']:>11.1f}%{r['bh']:>11.1f}%"
              f"{r['diff']:>11.1f}%{r['dd']:>11.1f}%{r['trades']:>8}{mark}")

    print("-" * 68)
    wins = sum(1 for r in rows if r["diff"] > 0)
    print(f"  打敗 Buy&Hold 的年數：{wins} / {len(rows)}")
    print("  * = 該年落後 Buy&Hold")

    best = max(rows, key=lambda r: r["strat"])
    print(f"\n  最佳年度：{best['year']} ({best['strat']:.1f}%)")
    print("  ⚠️ 如果把最佳的一兩年拿掉，剩下的年份還能賺錢嗎？")
    print("     若不能，那你擁有的是一次成功的觀察，不是一個策略。")

    # ------------------------------------------------------------
    print("\n" + "=" * 68)
    print("成本與頻率")
    print("=" * 68)
    fees = st.get("Commissions [$]", float("nan"))
    print(f"回測長度：            {years:.2f} 年")
    print(f"平均每年交易：        {n_trades / years:.1f} 次")
    print(f"累計手續費：          {fees:,.2f} USDT")
    print(f"週轉成本：            {n_trades * ROUND_TRIP_COST * 100:.1f} %"
          f"（{n_trades} 筆 × 來回 {ROUND_TRIP_COST*100:.1f}%）")
    print(f"打平成本需毛利：      每年約 {(n_trades / years) * ROUND_TRIP_COST * 100:.1f} %")
    print("\n  註：不要用『費用 / 初始本金』來看成本。權益會複利成長，")
    print("      那個分母會讓成本看起來大得離譜。週轉成本才是對的視角。")

    # ------------------------------------------------------------
    print("\n" + "=" * 68)
    print("現實檢查")
    print("=" * 68)
    dd = abs(st["Max. Drawdown [%]"])
    print(f"最大回撤 {dd:.1f}% 意味著：本金 10,000 會一度剩下 "
          f"{10000 * (1 - dd/100):,.0f}。")
    print(f"要從這個位置回到原點，需要上漲 {(1/(1-dd/100) - 1)*100:.0f}%。")
    print("\n  回測不會恐慌，你會。請誠實問自己：")
    print("  帳戶腰斬還繼續照著訊號執行——你做得到嗎？")
    print("  如果答案是否定的，那這個回撤水準就是不可接受的，")
    print("  必須從策略設計上解決（例如加入部位控制），而不是靠意志力硬撐。")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"執行失敗：{type(e).__name__}: {e}")