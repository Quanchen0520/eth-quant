"""
執行摘要 (Job Summary)
======================
輸出 Markdown 到 stdout，由 workflow 導向 $GITHUB_STEP_SUMMARY，
顯示在 Actions 執行頁面上。

用途：私人 repo 無法使用 GitHub Pages 時，這是查看狀態最方便的方式——
手機開 GitHub App 就能看到每次執行的結果，不需要任何額外設定。

執行方式：
  python summary.py
  python summary.py >> "$GITHUB_STEP_SUMMARY"
"""

import json
import os
from datetime import datetime, timezone

import pandas as pd

STATE_FILE = os.path.join("state", "paper_state.json")
LOG_FILE = os.path.join("logs", "decisions.csv")
INITIAL_CAPITAL = 100.0
BUFFER = 0.02

ACTION_ICON = {
    "ENTRY": "🟢", "EXIT": "🔴",
    "REBALANCE_UP": "🔵", "REBALANCE_DOWN": "🟠",
    "HOLD_CASH": "⚪", "HOLD_POSITION": "⚫",
}


def main():
    now = datetime.now(timezone.utc)

    if not os.path.exists(STATE_FILE) or not os.path.exists(LOG_FILE):
        print("## 模擬倉\n\n尚無資料。")
        return

    with open(STATE_FILE, encoding="utf-8") as f:
        state = json.load(f)

    log = pd.read_csv(LOG_FILE)
    if log.empty:
        print("## 模擬倉\n\n尚無決策紀錄。")
        return

    last = log.iloc[-1]
    price = float(last["signal_price"])
    ma = float(last["ma"])
    upper, lower = ma * (1 + BUFFER), ma * (1 - BUFFER)

    units = float(state.get("units", 0))
    cash = float(state.get("cash", 0))
    equity = cash + units * price
    pnl = (equity / INITIAL_CAPITAL - 1) * 100
    frac = (units * price / equity * 100) if equity else 0.0

    action = str(last["action"])
    icon = ACTION_ICON.get(action, "•")
    status = "持倉中" if units > 1e-9 else "空手"

    # 離門檻多遠
    if price > upper:
        dist = f"高於進場門檻 **{(price/upper-1)*100:.2f}%**"
    elif price < lower:
        dist = f"低於出場門檻 **{(1-price/lower)*100:.2f}%**"
    else:
        dist = (f"在無動作區內 — 距進場 **{(upper/price-1)*100:.2f}%**，"
                f"距出場 **{(1-lower/price)*100:.2f}%**")

    print(f"## {icon} {action} · {status}")
    print()
    print(f"`{last['candle']}` · 產生於 {now:%Y-%m-%d %H:%M} UTC")
    print()
    print("| 項目 | 數值 |")
    print("|---|---|")
    print(f"| 權益 | **{equity:,.2f}** USDT ({pnl:+.2f}%) |")
    print(f"| 部位 | {frac:.1f}%（目標 {float(last['target_frac'])*100:.1f}%） |")
    print(f"| 收盤價 | {price:,.2f} |")
    print(f"| 175 日均線 | {ma:,.2f} |")
    print(f"| 年化波動率 | {float(last['vol']):.1%} |")
    print(f"| 進出場次數 | {state.get('trades', 0)}（再平衡 {state.get('rebalances', 0)}） |")
    print(f"| 累計手續費 | {state.get('fees_paid', 0):.4f} USDT |")
    print(f"| 決策紀錄 | {len(log)} 筆 |")
    print()
    print(f"價格位置：{dist}")

    if "slippage_bps" in log.columns and len(log) > 1:
        s = log["slippage_bps"].astype(float)
        print()
        print(f"實測滑價平均 **{s.mean():+.2f} bps**、"
              f"絕對值中位數 {s.abs().median():.2f} bps（回測假設 10 bps）")

    # 最近有實際動作的紀錄
    acted = log[~log["action"].isin(["HOLD_CASH", "HOLD_POSITION"])]
    print()
    if acted.empty:
        print("> 尚未發生任何進出場。這個策略一年只動 2~3 次，沒有動作是常態。")
    else:
        print("<details><summary>最近的實際動作</summary>\n")
        print("| K 線 | 動作 | 價格 | 部位 | 權益 |")
        print("|---|---|---|---|---|")
        for _, r in acted.tail(8).iloc[::-1].iterrows():
            print(f"| {r['candle']} | {ACTION_ICON.get(str(r['action']),'•')} {r['action']} "
                  f"| {float(r['signal_price']):,.2f} "
                  f"| {float(r['target_frac'])*100:.1f}% "
                  f"| {float(r['equity']):,.2f} |")
        print("\n</details>")


if __name__ == "__main__":
    main()
