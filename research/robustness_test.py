"""
穩健性測試 v2 (Robustness Test)
================================
【目的不是找出最好的參數】，而是回答：
    「這個績效是因為邏輯有效，還是因為某個數字剛好幸運？」

  最佳化（錯）：挑 MAR 最高的那組拿去用 = 在歷史裡挑冠軍。
  穩健性（對）：看鄰居。孤峰是雜訊，高原才是效果。

  取值原則：不要選最高點，要找一片平坦的高原，站在中間。

────────────────────────────────────────────────────────
v2 修正：統一起跑日
────────────────────────────────────────────────────────
v1 有一個嚴重缺陷：不同均線長度的暖機時間不同，
導致每組參數實際測試的期間不一樣。

  ma_days=50  -> 2017-10 開始交易（吃到 2017 年底那波 4 倍行情）
  ma_days=300 -> 2018-06 才開始交易（完全錯過）

於是短均線的績效被墊高，看起來「比較好」，其實只是分到了好日子。
v2 強制所有組別從 COMMON_START 才開始交易，讓比較回到同一起跑線。

執行方式：
  python robustness_test.py
"""

from backtesting import Backtest

from data_loader import load_in_sample
from strategies import TrendRegime

# ============================================================
# 設定區
# ============================================================
INITIAL_CASH = 10_000
COMMISSION = 0.002

# 統一起跑日：必須晚於「最長均線的暖機結束日」。
# 資料從 2017-08-17 開始，最長 300 天暖機 -> 2018-06-13 才有效，
# 所以取 2018-07-01 讓所有組別都站在同一條線上。
COMMON_START = "2018-07-01"

MA_DAYS_GRID = [50, 75, 100, 125, 150, 175, 200, 250, 300]
BUFFER_GRID = [0.00, 0.01, 0.02, 0.03, 0.05]

CURRENT = (200, 0.02)


def build_grid(df):
    bt = Backtest(
        df,
        TrendRegime,
        cash=INITIAL_CASH,
        commission=COMMISSION,
        exclusive_orders=True,
        finalize_trades=True,
    )

    results = {}
    total = len(MA_DAYS_GRID) * len(BUFFER_GRID)
    done = 0

    for m in MA_DAYS_GRID:
        for b in BUFFER_GRID:
            # start_trading 讓每組都從同一天才開始交易
            stats = bt.run(ma_days=m, buffer=b, start_trading=COMMON_START)
            results[(m, b)] = stats
            done += 1
            print(f"\r  進度 {done}/{total}  (ma_days={m}, buffer={b:.2f})   ", end="")

    print()
    return results


def print_grid(results, title, extract, fmt, note=""):
    print("\n" + "=" * 74)
    print(title)
    if note:
        print(note)
    print("=" * 74)

    print(f"{'ma_days':<10}" + "".join(f"{f'buf {b:.0%}':>12}" for b in BUFFER_GRID))
    print("-" * 74)

    for m in MA_DAYS_GRID:
        line = f"{m:<10}"
        for b in BUFFER_GRID:
            cell = fmt(extract(results[(m, b)]))
            if (m, b) == CURRENT:
                cell = f"[{cell.strip()}]"
            line += f"{cell:>12}"
        print(line)


def main():
    print("=" * 74)
    print("穩健性測試 v2（統一起跑日）")
    print("=" * 74)

    df = load_in_sample()

    print(f"\n統一起跑日：{COMMON_START}")
    print("  -> 所有參數組的暖機期都在此之前結束，測試期間完全相同。")
    print(f"\n掃描網格：{len(MA_DAYS_GRID)} × {len(BUFFER_GRID)} "
          f"= {len(MA_DAYS_GRID) * len(BUFFER_GRID)} 組\n")

    results = build_grid(df)

    print_grid(
        results,
        "MAR 比率（年化報酬 / 最大回撤）—— 主要判讀對象",
        lambda s: s["Return (Ann.) [%]"] / abs(s["Max. Drawdown [%]"])
                  if s["Max. Drawdown [%]"] else 0,
        lambda v: f"{v:.2f}",
        note="[  ] = 目前參數。看的是「這一片區域」整體是否都好，不是找最大值。",
    )

    print_grid(
        results,
        "最大回撤 (%)",
        lambda s: s["Max. Drawdown [%]"],
        lambda v: f"{v:.1f}",
        note="回撤決定實盤能不能執行下去。太大的格子，再高的報酬都沒意義。",
    )

    print_grid(
        results,
        "年化報酬率 (%)",
        lambda s: s["Return (Ann.) [%]"],
        lambda v: f"{v:.1f}",
    )

    print_grid(
        results,
        "交易次數",
        lambda s: s["# Trades"],
        lambda v: f"{int(v)}",
        note="次數越高成本越重，每筆來回吃掉 0.4%。",
    )

    # ------------------------------------------------------------
    print("\n" + "=" * 74)
    print("判讀輔助")
    print("=" * 74)

    mar = {k: (s["Return (Ann.) [%]"] / abs(s["Max. Drawdown [%]"])
               if s["Max. Drawdown [%]"] else 0)
           for k, s in results.items()}

    best_key = max(mar, key=mar.get)
    print(f"目前參數 {CURRENT}：MAR = {mar[CURRENT]:.2f}")
    print(f"網格最高 {best_key}：MAR = {mar[best_key]:.2f}")
    print("\n⚠️ 看到更高的數字不要直接改參數。先確認它是高原還是孤峰。")

    # 每列平均：看 ma_days 的整體趨勢，比單格更抗雜訊
    print("\n--- 各均線長度的橫向平均（排除 buffer=0）---")
    print(f"{'ma_days':<10}{'平均 MAR':>12}{'平均回撤':>12}{'平均交易數':>12}")
    print("-" * 46)
    nonzero_bufs = [b for b in BUFFER_GRID if b > 0]
    for m in MA_DAYS_GRID:
        avg_mar = sum(mar[(m, b)] for b in nonzero_bufs) / len(nonzero_bufs)
        avg_dd = sum(results[(m, b)]["Max. Drawdown [%]"] for b in nonzero_bufs) / len(nonzero_bufs)
        avg_tr = sum(results[(m, b)]["# Trades"] for b in nonzero_bufs) / len(nonzero_bufs)
        print(f"{m:<10}{avg_mar:>12.2f}{avg_dd:>12.1f}{avg_tr:>12.0f}")

    print("\n--- 各緩衝帶的縱向平均 ---")
    print(f"{'buffer':<10}{'平均 MAR':>12}{'平均回撤':>12}{'平均交易數':>12}")
    print("-" * 46)
    for b in BUFFER_GRID:
        avg_mar = sum(mar[(m, b)] for m in MA_DAYS_GRID) / len(MA_DAYS_GRID)
        avg_dd = sum(results[(m, b)]["Max. Drawdown [%]"] for m in MA_DAYS_GRID) / len(MA_DAYS_GRID)
        avg_tr = sum(results[(m, b)]["# Trades"] for m in MA_DAYS_GRID) / len(MA_DAYS_GRID)
        print(f"{b:<10.0%}{avg_mar:>12.2f}{avg_dd:>12.1f}{avg_tr:>12.0f}")

    # 全網格的回撤下限：看架構極限
    worst_best_dd = max(results[k]["Max. Drawdown [%]"] for k in results)
    print(f"\n全網格最小回撤：{worst_best_dd:.1f} %")
    print("  如果整片網格都無法把回撤壓到可接受範圍，")
    print("  那問題在架構，不在參數——繼續掃參數是浪費時間。")

    print("\n判讀原則：")
    print("  • 橫向/縱向平均比單一格子可靠，因為單格容易是雜訊")
    print("  • 鄰居落差小 -> 高原，可信；孤峰 -> 雜訊，不可信")
    print("  • 最終取「表現持續不錯那一段區間的中間值」，不取最高點")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ 執行失敗：{type(e).__name__}: {e}")
