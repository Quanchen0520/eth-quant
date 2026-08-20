"""
三方比較 (Compare Strategies)
=============================
把三者放在同一張表上比：

    TrendRegime          全倉進出（目前的版本）
    TrendRegimeVolTarget 波動率目標動態部位（新版）
    BuyAndHold           對照基準

要驗證的假設：
    「波動率目標能降低最大回撤，而且降幅大於報酬的降幅（也就是 MAR 上升）。」

如果 MAR 沒有上升，那這個改動就不值得，該退回去想別的辦法。

執行方式：
  python3 compare.py
"""

import pandas as pd
from backtesting import Backtest

from data_loader import load_in_sample
from strategies import TrendRegime, TrendRegimeVolTarget, BuyAndHold

# ============================================================
# 設定區
# ============================================================
# 【坑 20 — 本金太小會讓「部位大小」失去精度】
#
# backtesting.py 只能買「整數單位」的資產。
#
# 用 10,000 USDT 的本金去買 2021 年高點 4,800 美元的 ETH，
# 一單位就佔權益的 48% —— 你根本無法表達「持有 63% 部位」這件事，
# 只能在 0%、48%、96% 之間跳。
#
# 這對全倉策略影響很小（反正就是全押），
# 但對波動率目標策略是致命的：它的整個價值就建立在「精細調節部位」上。
# 精度不足會讓測試結果完全失真，而且不會報錯 —— 這種錯最難發現。
#
# 解法：把本金放大到讓單位granularity可以忽略。
# 100 萬本金 / 4,800 美元 = 208 單位，精度約 0.5%，足夠了。
# 報酬率是百分比，放大本金不影響結論的可比較性。
INITIAL_CASH = 1_000_000

COMMISSION = 0.002
COMMON_START = "2018-07-01"


def run(df, strategy_cls, label, **params):
    bt = Backtest(
        df,
        strategy_cls,
        cash=INITIAL_CASH,
        commission=COMMISSION,
        # 波動率目標需要「部分加減碼」，所以不能用 exclusive_orders
        # （它會在每次下單前先平掉舊倉位，等於每次再平衡都付全額來回成本）
        exclusive_orders=False,
        finalize_trades=True,
    )
    stats = bt.run(start_trading=COMMON_START, **params)
    print(f"  ✓ {label}")
    return stats


def mar(stats):
    dd = abs(stats["Max. Drawdown [%]"])
    return stats["Return (Ann.) [%]"] / dd if dd else 0.0


def max_dd(equity):
    if len(equity) < 2:
        return 0.0
    return (equity / equity.cummax() - 1).min() * 100


def yearly_rows(curves):
    """逐年分解。curves = {label: equity_series}"""
    labels = list(curves)
    all_years = sorted(set(curves[labels[0]].index.year))
    prev = {k: INITIAL_CASH for k in labels}
    rows = []

    for y in all_years:
        row = {"year": y}
        for k in labels:
            seg = curves[k][curves[k].index.year == y]
            if seg.empty:
                row[k] = 0.0
                row[k + "_dd"] = 0.0
                continue
            end = seg.iloc[-1]
            row[k] = (end / prev[k] - 1) * 100
            row[k + "_dd"] = max_dd(seg)
            prev[k] = end
        rows.append(row)

    return rows


def main():
    print("=" * 76)
    print("三方比較：全倉 vs 波動率目標 vs Buy & Hold")
    print("=" * 76)

    df = load_in_sample()
    print(f"\n本金：{INITIAL_CASH:,} USDT（放大以取得部位精度，見坑 20）")
    print(f"統一起跑日：{COMMON_START}")

    print("\n--- 執行回測 ---")
    base = run(df, TrendRegime, "TrendRegime（全倉）")
    volt = run(df, TrendRegimeVolTarget, "TrendRegimeVolTarget（波動率目標）")
    bh = run(df, BuyAndHold, "BuyAndHold")

    # ------------------------------------------------------------
    print("\n" + "=" * 76)
    print("整體對照")
    print("=" * 76)
    print(f"{'指標':<24}{'全倉':>16}{'波動率目標':>16}{'Buy&Hold':>16}")
    print("-" * 76)

    def line(name, key, unit="%"):
        print(f"{name:<24}{base[key]:>14.2f} {unit}"
              f"{volt[key]:>14.2f} {unit}{bh[key]:>14.2f} {unit}")

    line("總報酬率", "Return [%]")
    line("年化報酬率", "Return (Ann.) [%]")
    line("最大回撤", "Max. Drawdown [%]")
    line("年化波動率", "Volatility (Ann.) [%]")
    print("-" * 76)
    print(f"{'MAR (年化/回撤)':<24}{mar(base):>16.2f}{mar(volt):>16.2f}{mar(bh):>16.2f}")
    print(f"{'夏普比率':<24}{base['Sharpe Ratio']:>16.2f}"
          f"{volt['Sharpe Ratio']:>16.2f}{bh['Sharpe Ratio']:>16.2f}")
    print(f"{'Sortino 比率':<24}{base['Sortino Ratio']:>16.2f}"
          f"{volt['Sortino Ratio']:>16.2f}{bh['Sortino Ratio']:>16.2f}")
    print("-" * 76)
    print(f"{'在場時間':<24}{base['Exposure Time [%]']:>14.2f} %"
          f"{volt['Exposure Time [%]']:>14.2f} %{bh['Exposure Time [%]']:>14.2f} %")
    print(f"{'交易次數':<24}{base['# Trades']:>16}{volt['# Trades']:>16}{bh['# Trades']:>16}")

    f_base = base.get("Commissions [$]", float("nan"))
    f_volt = volt.get("Commissions [$]", float("nan"))
    print(f"{'手續費佔最終權益':<24}"
          f"{f_base / base['Equity Final [$]'] * 100:>14.2f} %"
          f"{f_volt / volt['Equity Final [$]'] * 100:>14.2f} %{'—':>16}")

    # ------------------------------------------------------------
    print("\n" + "=" * 76)
    print("假設檢驗：波動率目標有沒有達到目的？")
    print("=" * 76)

    dd_change = (abs(volt["Max. Drawdown [%]"]) - abs(base["Max. Drawdown [%]"])) \
                / abs(base["Max. Drawdown [%]"]) * 100
    ret_change = (volt["Return (Ann.) [%]"] - base["Return (Ann.) [%]"]) \
                 / abs(base["Return (Ann.) [%]"]) * 100
    mar_change = (mar(volt) - mar(base)) / mar(base) * 100 if mar(base) else 0

    print(f"最大回撤變化：      {dd_change:+.1f} %  （負數 = 回撤變小，好）")
    print(f"年化報酬變化：      {ret_change:+.1f} %  （負數 = 報酬變少，預期會有代價）")
    print(f"MAR 變化：          {mar_change:+.1f} %  ← 這個才是判準")
    print()
    if mar_change > 5:
        print("✅ MAR 明顯上升：回撤的降幅大於報酬的降幅，這個改動值得保留。")
    elif mar_change > -5:
        print("➖ MAR 幾乎沒變：回撤和報酬等比例下降，等於只是把倉位縮小。")
        print("   這樣的話用『固定比例部位』就好，不需要波動率目標的複雜度。")
    else:
        print("❌ MAR 下降：波動率目標在這段資料上是負貢獻，應該退回重新思考。")

    # ------------------------------------------------------------
    print("\n" + "=" * 76)
    print("逐年分解")
    print("=" * 76)

    curves = {
        "base": base["_equity_curve"]["Equity"],
        "volt": volt["_equity_curve"]["Equity"],
        "bh": bh["_equity_curve"]["Equity"],
    }
    rows = yearly_rows(curves)

    print(f"{'年份':<7}{'全倉':>11}{'波動目標':>11}{'Buy&Hold':>11}"
          f"{'全倉回撤':>11}{'波動回撤':>11}")
    print("-" * 76)
    for r in rows:
        print(f"{r['year']:<7}{r['base']:>10.1f}%{r['volt']:>10.1f}%{r['bh']:>10.1f}%"
              f"{r['base_dd']:>10.1f}%{r['volt_dd']:>10.1f}%")

    print("\n重點看 2021 年那列（5 月閃崩）與 2022 年那列（熊市）：")
    print("  波動率目標的年內回撤應該明顯小於全倉版，")
    print("  因為波動率在崩盤前會先上升，部位會提前縮小。")
    print("  如果 2021 沒有改善，代表那次崩得太快，波動率來不及反應。")

    # ------------------------------------------------------------
    print("\n" + "=" * 76)
    print("現實檢查")
    print("=" * 76)
    for label, s in [("全倉", base), ("波動率目標", volt)]:
        dd = abs(s["Max. Drawdown [%]"])
        print(f"{label:<12} 回撤 {dd:>5.1f} %  ->  100 萬會一度剩下 "
              f"{1_000_000 * (1 - dd/100):>9,.0f}，需漲 {(1/(1-dd/100)-1)*100:>5.0f}% 回本")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ 執行失敗：{type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
