"""
樣本外最終驗證 (Final Out-of-Sample Validation)
================================================
⚠️ 這支程式只能跑一次。

跑之前請先讀完 PRE_REGISTRATION.md，並理解：
  一旦看過樣本外結果，這段資料就永久失去驗證能力。
  無論結果好壞，都不准回頭調參數再測。

執行方式：
  1. 讀 PRE_REGISTRATION.md
  2. 把下面的 CONFIRM 改成 True
  3. python3 final_validation.py
"""

import numpy as np
import pandas as pd
from backtesting import Backtest

from data_loader import load_full, SPLIT_DATE
from strategies import TrendRegimeVolTarget, BuyAndHold, realized_vol

# ============================================================
# ⚠️ 解除保險
# ============================================================
CONFIRM = True   # 讀完 PRE_REGISTRATION.md 之後改成 True

# ============================================================
# 凍結的參數（與 PRE_REGISTRATION.md 一致，不得更動）
# ============================================================
FROZEN = dict(
    ma_days=175,
    buffer=0.02,
    target_vol=0.40,
    vol_days=30,
    max_position=1.00,
    rebalance_band=0.25,
)

INITIAL_CASH = 1_000_000
COMMISSION = 0.002
BARS_PER_YEAR = 24 * 365

# 預先登記的門檻
DD_THRESHOLD = -45.0

# 樣本內參考成績（開發區，凍結參數）
IS_REFERENCE = {"mar": 1.44, "ann": 42.1, "dd": -29.3}


def metrics(equity):
    """從權益曲線算出全部績效指標（自己算，因為要只取樣本外那一段）。"""
    eq = equity.dropna()
    total = eq.iloc[-1] / eq.iloc[0] - 1
    years = len(eq) / BARS_PER_YEAR

    ann = (1 + total) ** (1 / years) - 1 if years > 0 and total > -1 else -1.0

    r = eq.pct_change().dropna()
    vol = r.std() * np.sqrt(BARS_PER_YEAR) if len(r) > 1 else 0.0
    downside = r[r < 0].std() * np.sqrt(BARS_PER_YEAR) if (r < 0).any() else 0.0
    dd = (eq / eq.cummax() - 1).min()

    return {
        "total": total * 100,
        "ann": ann * 100,
        "vol": vol * 100,
        "dd": dd * 100,
        "sharpe": ann / vol if vol else 0.0,
        "sortino": ann / downside if downside else 0.0,
        "mar": ann / abs(dd) if dd else 0.0,
        "years": years,
    }


def drawdown_window(equity):
    """找出最大回撤的區間（從高點到谷底）。"""
    dd = equity / equity.cummax() - 1
    trough = dd.idxmin()
    peak = equity.loc[:trough].idxmax()
    return peak, trough


def main():
    if not CONFIRM:
        print("\n" + "=" * 66)
        print("  ⛔ 保險未解除")
        print("=" * 66)
        print("  這支程式會用掉唯一一次樣本外驗證機會。")
        print()
        print("  執行前請：")
        print("    1. 讀完 PRE_REGISTRATION.md")
        print("    2. 確認參數已凍結、判準已寫下")
        print("    3. 準備好接受「策略其實沒用」這個結果")
        print()
        print("  然後把這支檔案裡的 CONFIRM 改成 True。")
        print("=" * 66)
        return

    print("=" * 74)
    print("樣本外最終驗證")
    print("=" * 74)
    print("凍結參數：")
    for k, v in FROZEN.items():
        print(f"  {k:<16} = {v}")
    print(f"\n樣本外起點：{SPLIT_DATE}")

    # ------------------------------------------------------------
    # 載入完整資料
    # ------------------------------------------------------------
    # 為什麼載入完整資料而不是只載封存區？
    # 因為 175 日均線需要 175 天暖機。如果只給封存區的資料，
    # 前面 175 天會被暖機吃掉，等於白白損失近半年的驗證樣本。
    #
    # 解法：資料全給（讓指標正常暖機），但用 start_trading 限制
    # 「2025-01-01 之前不准交易」，再只取那之後的權益曲線來算績效。
    # 這樣既有完整暖機，又沒有動用封存區以外的資訊做決策。
    df = load_full(confirm_final=True)

    print("\n--- 執行 ---")
    bt_s = Backtest(df, TrendRegimeVolTarget, cash=INITIAL_CASH,
                    commission=COMMISSION, exclusive_orders=False,
                    finalize_trades=True)
    st = bt_s.run(start_trading=SPLIT_DATE, **FROZEN)
    print("  ✓ 策略")

    bt_b = Backtest(df, BuyAndHold, cash=INITIAL_CASH,
                    commission=COMMISSION, exclusive_orders=False,
                    finalize_trades=True)
    bh = bt_b.run(start_trading=SPLIT_DATE)
    print("  ✓ Buy & Hold")

    # ------------------------------------------------------------
    # 只取樣本外那一段權益曲線
    # ------------------------------------------------------------
    split = pd.Timestamp(SPLIT_DATE)
    eq_s = st["_equity_curve"]["Equity"]
    eq_b = bh["_equity_curve"]["Equity"]
    eq_s = eq_s[eq_s.index >= split]
    eq_b = eq_b[eq_b.index >= split]

    m_s = metrics(eq_s)
    m_b = metrics(eq_b)

    # 交易筆數（只算樣本外）
    tr = st["_trades"]
    n_trades = int((pd.to_datetime(tr["EntryTime"]) >= split).sum()) if len(tr) else 0

    # ------------------------------------------------------------
    print("\n" + "=" * 74)
    print(f"樣本外成績（{eq_s.index[0]:%Y-%m-%d} ~ {eq_s.index[-1]:%Y-%m-%d}，"
          f"{m_s['years']:.2f} 年）")
    print("=" * 74)
    print(f"{'指標':<20}{'策略':>16}{'Buy & Hold':>16}{'樣本內參考':>16}")
    print("-" * 74)
    print(f"{'總報酬率':<20}{m_s['total']:>14.2f} %{m_b['total']:>14.2f} %{'—':>16}")
    print(f"{'年化報酬率':<20}{m_s['ann']:>14.2f} %{m_b['ann']:>14.2f} %"
          f"{IS_REFERENCE['ann']:>14.1f} %")
    print(f"{'最大回撤':<20}{m_s['dd']:>14.2f} %{m_b['dd']:>14.2f} %"
          f"{IS_REFERENCE['dd']:>14.1f} %")
    print(f"{'年化波動率':<20}{m_s['vol']:>14.2f} %{m_b['vol']:>14.2f} %{'—':>16}")
    print("-" * 74)
    print(f"{'MAR':<20}{m_s['mar']:>16.2f}{m_b['mar']:>16.2f}"
          f"{IS_REFERENCE['mar']:>16.2f}")
    print(f"{'夏普比率':<20}{m_s['sharpe']:>16.2f}{m_b['sharpe']:>16.2f}{'—':>16}")
    print(f"{'Sortino 比率':<20}{m_s['sortino']:>16.2f}{m_b['sortino']:>16.2f}{'—':>16}")
    print("-" * 74)
    print(f"{'交易次數':<20}{n_trades:>16}{'1':>16}{'110':>16}")

    degrade = ((m_s["mar"] - IS_REFERENCE["mar"]) / IS_REFERENCE["mar"] * 100)
    print(f"\nMAR 退化幅度：{degrade:+.1f} %  （預先登記的預期：退化 30~60%）")

    # ------------------------------------------------------------
    # 機制驗證：波動率控制器有沒有真的在該減碼時減碼
    # ------------------------------------------------------------
    print("\n" + "=" * 74)
    print("機制驗證")
    print("=" * 74)

    vol_ser = realized_vol(df["Close"].values, int(FROZEN["vol_days"] * 24))
    vol_ser.index = df.index
    target_pos = np.minimum(FROZEN["target_vol"] / vol_ser,
                            FROZEN["max_position"])
    target_oos = target_pos[target_pos.index >= split].dropna()

    peak, trough = drawdown_window(eq_s)
    in_dd = target_oos[(target_oos.index >= peak) & (target_oos.index <= trough)]

    avg_all = target_oos.mean()
    avg_dd = in_dd.mean() if len(in_dd) else float("nan")

    print(f"整體平均目標部位：      {avg_all:.3f}")
    print(f"最大回撤期間平均部位：  {avg_dd:.3f}")
    print(f"回撤區間：              {peak:%Y-%m-%d} ~ {trough:%Y-%m-%d}")
    print(f"\n樣本外實際波動率範圍：  {vol_ser[vol_ser.index >= split].min():.2f}"
          f" ~ {vol_ser[vol_ser.index >= split].max():.2f}")

    # ------------------------------------------------------------
    # 對照預先登記的三項門檻
    # ------------------------------------------------------------
    print("\n" + "=" * 74)
    print("預先登記門檻逐項判定")
    print("=" * 74)

    c1 = m_s["mar"] > m_b["mar"]
    c2 = m_s["dd"] > DD_THRESHOLD
    c3 = (avg_dd < avg_all) if not np.isnan(avg_dd) else False

    def mark(ok):
        return "✅ 通過" if ok else "❌ 未通過"

    print(f"1. 策略 MAR > Buy&Hold MAR")
    print(f"   {m_s['mar']:.2f} vs {m_b['mar']:.2f}  ->  {mark(c1)}")
    print(f"\n2. 最大回撤不差於 {DD_THRESHOLD:.0f}%")
    print(f"   {m_s['dd']:.2f} %  ->  {mark(c2)}")
    print(f"\n3. 回撤期間平均部位 < 整體平均部位（機制運作）")
    print(f"   {avg_dd:.3f} vs {avg_all:.3f}  ->  {mark(c3)}")

    print("\n" + "=" * 74)
    if c1 and c2 and c3:
        print("  結論：三項全數通過")
        print("=" * 74)
        print("  下一步：模擬交易(paper trading)，不是實盤。")
        print()
        print("  回測驗證的是「邏輯在歷史上成立」，")
        print("  模擬交易驗證的是「你能不能真的執行」。這是兩件不同的事。")
        print()
        print("  ⚠️ 但請記住預先登記裡寫的限制：")
        print("     這段樣本外主要是下跌市，沒有測試到")
        print("     「大多頭該重壓時能不能在場」那一面。")
        print("     通過 ≠ 完整驗證。")
    else:
        failed = [n for n, ok in [("1", c1), ("2", c2), ("3", c3)] if not ok]
        print(f"  結論：未通過（第 {', '.join(failed)} 項失敗）")
        print("=" * 74)
        print("  依照預先登記的約定：不准回頭調參數再測一次。")
        print()
        print("  這段樣本外資料已經用掉了。若要繼續開發，需要取得新的")
        print("  樣本外資料——等時間累積，或改用其他標的當準樣本外。")
        print()
        print("  失敗本身是有價值的資訊：它省下了你把真錢投進去的代價。")
    print("=" * 74)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"執行失敗：{type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
