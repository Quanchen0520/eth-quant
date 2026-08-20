"""
波動率目標參數的穩健性測試
==========================
上一步得到了很好的結果（MAR 0.91 -> 1.40），但那是用四個「隨手設定」的參數跑出來的：

    target_vol = 0.50, vol_days = 30, max_position = 1.00, rebalance_band = 0.25

這些值是在看到結果之前憑一般原則挑的，所以嚴格說不算過度擬合。
但我們還不知道「結果對這些數字有多敏感」。

    如果 target_vol 0.45 / 0.55 也都好      -> 高原，效果真實
    如果只有 0.50 好、旁邊都掉             -> 孤峰，是巧合

【要特別警覺的理由】
加上 ma_days 與 buffer，這個策略現在有六個參數，
而真正獨立的趨勢判斷只有約 18 次進出場 —— 平均每個參數只有 3 次判斷支撐。
（91 筆交易裡大部分是同一個部位的再平衡微調，不是獨立決策，不能算進樣本數。）

這個比例很薄，所以穩健性檢查不是可選項，是必要項。

執行方式：
  python3 robustness_voltarget.py
"""

from backtesting import Backtest

from data_loader import load_in_sample
from strategies import TrendRegime, TrendRegimeVolTarget

# ============================================================
# 設定區
# ============================================================
INITIAL_CASH = 1_000_000      # 坑 20：本金要夠大，部位大小才有精度
COMMISSION = 0.002
COMMON_START = "2018-07-01"

TARGET_VOL_GRID = [0.35, 0.40, 0.50, 0.60, 0.75, 1.00]
VOL_DAYS_GRID = [10, 20, 30, 45, 60, 90]
BAND_GRID = [0.10, 0.15, 0.25, 0.35, 0.50]

CURRENT = (0.50, 30)


def make_bt(df, cls):
    return Backtest(
        df, cls,
        cash=INITIAL_CASH,
        commission=COMMISSION,
        exclusive_orders=False,
        finalize_trades=True,
    )


def mar(s):
    dd = abs(s["Max. Drawdown [%]"])
    return s["Return (Ann.) [%]"] / dd if dd else 0.0


def print_grid(results, rows_key, cols_key, title, extract, fmt, note=""):
    print("\n" + "=" * 78)
    print(title)
    if note:
        print(note)
    print("=" * 78)

    print(f"{'':<12}" + "".join(f"{f'{c}':>11}" for c in cols_key))
    print("-" * 78)
    for r in rows_key:
        line = f"{r:<12}"
        for c in cols_key:
            cell = fmt(extract(results[(r, c)]))
            if (r, c) == CURRENT:
                cell = f"[{cell.strip()}]"
            line += f"{cell:>11}"
        print(line)


def main():
    print("=" * 78)
    print("波動率目標 —— 參數穩健性測試")
    print("=" * 78)

    df = load_in_sample()
    print(f"\n統一起跑日：{COMMON_START}")

    # ---- 參考點：全倉版 ----
    print("\n--- 參考基準 ---")
    base = make_bt(df, TrendRegime).run(start_trading=COMMON_START)
    print(f"  全倉版（無部位控制）：MAR = {mar(base):.2f}, "
          f"回撤 = {base['Max. Drawdown [%]']:.1f}%")

    # ============================================================
    # 網格一：target_vol × vol_days
    # ============================================================
    print(f"\n--- 網格一：target_vol × vol_days "
          f"（{len(TARGET_VOL_GRID)} × {len(VOL_DAYS_GRID)} = "
          f"{len(TARGET_VOL_GRID) * len(VOL_DAYS_GRID)} 組）---")

    bt = make_bt(df, TrendRegimeVolTarget)
    grid1 = {}
    total = len(TARGET_VOL_GRID) * len(VOL_DAYS_GRID)
    done = 0

    for tv in TARGET_VOL_GRID:
        for vd in VOL_DAYS_GRID:
            grid1[(tv, vd)] = bt.run(
                target_vol=tv, vol_days=vd,
                start_trading=COMMON_START,
            )
            done += 1
            print(f"\r  進度 {done}/{total}   ", end="")
    print()

    print_grid(
        grid1, TARGET_VOL_GRID, VOL_DAYS_GRID,
        "MAR 比率（列 = target_vol，欄 = vol_days）",
        mar, lambda v: f"{v:.2f}",
        note=f"[  ] = 目前參數。全倉版參考值 MAR = {mar(base):.2f}",
    )

    print_grid(
        grid1, TARGET_VOL_GRID, VOL_DAYS_GRID,
        "最大回撤 (%)",
        lambda s: s["Max. Drawdown [%]"], lambda v: f"{v:.1f}",
        note=f"全倉版參考值：{base['Max. Drawdown [%]']:.1f}%",
    )

    print_grid(
        grid1, TARGET_VOL_GRID, VOL_DAYS_GRID,
        "年化報酬率 (%)",
        lambda s: s["Return (Ann.) [%]"], lambda v: f"{v:.1f}",
        note=f"全倉版參考值：{base['Return (Ann.) [%]']:.1f}%",
    )

    print_grid(
        grid1, TARGET_VOL_GRID, VOL_DAYS_GRID,
        "交易次數（含再平衡微調）",
        lambda s: s["# Trades"], lambda v: f"{int(v)}",
    )

    # ---- 邊際平均 ----
    print("\n" + "=" * 78)
    print("邊際平均（比單格更抗雜訊）")
    print("=" * 78)

    print(f"\n{'target_vol':<14}{'平均 MAR':>12}{'平均回撤':>12}{'平均年化':>12}")
    print("-" * 50)
    for tv in TARGET_VOL_GRID:
        vals = [grid1[(tv, vd)] for vd in VOL_DAYS_GRID]
        print(f"{tv:<14.2f}{sum(mar(s) for s in vals)/len(vals):>12.2f}"
              f"{sum(s['Max. Drawdown [%]'] for s in vals)/len(vals):>12.1f}"
              f"{sum(s['Return (Ann.) [%]'] for s in vals)/len(vals):>12.1f}")

    print(f"\n{'vol_days':<14}{'平均 MAR':>12}{'平均回撤':>12}{'平均年化':>12}")
    print("-" * 50)
    for vd in VOL_DAYS_GRID:
        vals = [grid1[(tv, vd)] for tv in TARGET_VOL_GRID]
        print(f"{vd:<14}{sum(mar(s) for s in vals)/len(vals):>12.2f}"
              f"{sum(s['Max. Drawdown [%]'] for s in vals)/len(vals):>12.1f}"
              f"{sum(s['Return (Ann.) [%]'] for s in vals)/len(vals):>12.1f}")

    # ============================================================
    # 網格二：rebalance_band 單維掃描
    # ============================================================
    print("\n" + "=" * 78)
    print("再平衡容忍帶（rebalance_band）單維掃描")
    print("=" * 78)
    print("容忍帶越窄 -> 部位追蹤越精確，但交易次數與成本越高。")
    print("要找的是「成本還沒失控、但追蹤已經足夠」的區間。\n")

    print(f"{'band':<10}{'MAR':>9}{'回撤':>10}{'年化':>10}{'交易數':>9}{'手續費%':>10}")
    print("-" * 60)
    for b in BAND_GRID:
        s = bt.run(rebalance_band=b, start_trading=COMMON_START)
        fee_pct = s.get("Commissions [$]", 0) / s["Equity Final [$]"] * 100
        mark = "  <-- 目前" if b == 0.25 else ""
        print(f"{b:<10.2f}{mar(s):>9.2f}{s['Max. Drawdown [%]']:>10.1f}"
              f"{s['Return (Ann.) [%]']:>10.1f}{s['# Trades']:>9}{fee_pct:>10.2f}{mark}")

    # ============================================================
    print("\n" + "=" * 78)
    print("怎麼判讀")
    print("=" * 78)

    mars = {k: mar(s) for k, s in grid1.items()}
    best = max(mars, key=mars.get)
    worst = min(mars, key=mars.get)
    above_base = sum(1 for v in mars.values() if v > mar(base))

    print(f"目前參數 {CURRENT}：MAR = {mars[CURRENT]:.2f}")
    print(f"網格最高 {best}：MAR = {mars[best]:.2f}")
    print(f"網格最低 {worst}：MAR = {mars[worst]:.2f}")
    print(f"\n打敗全倉版（MAR {mar(base):.2f}）的組數："
          f"{above_base} / {len(mars)}  ({above_base/len(mars)*100:.0f}%)")

    print("\n這個比例是最重要的判準：")
    print("  • 大部分組別都打敗全倉版 -> 「加入波動率目標」本身有效，")
    print("    跟具體參數關係不大。這是最理想的結果。")
    print("  • 只有少數組別打敗       -> 效果依賴特定參數，很可能是巧合，")
    print("    不該相信。")
    print("\n注意：不要因為看到 MAR 更高的格子就改參數。")
    print("      要找的是一整片穩定的區域，然後取中間值。")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ 執行失敗：{type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
