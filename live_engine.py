"""
模擬倉即時引擎 (Paper Trading Engine)
======================================
這支程式跟前面所有檔案性質不同：前面是分析歷史，這支要真的跑起來、活好幾個月。

它的任務不是賺錢，是驗證四件工程上的事：
    1. 訊號能不能穩定產生（程式不掛、資料源不斷）
    2. 訊號時間點跟回測是否一致（時區、未收盤 K 線有沒有搞錯）
    3. 實際成交價與訊號價的落差有多大（真實滑價）
    4. 你自己看著訊號時，會不會想手動干預

【設計上最重要的一件事】
訊號計算直接 import 回測用的同一份函式（SMA / realized_vol），
並在啟動時檢查參數是否與凍結值一致。

原因：「回測有效、實盤失效」最常見的原因，是實盤的訊號程式
跟回測的不是同一份，改著改著就漂移了，而且不會有人發現。
共用同一份程式碼，這個風險就從根本消失。

執行方式：
  python live_engine.py --status      查看目前狀態，不做任何動作
  python live_engine.py               執行一次（適合掛 cron 每小時跑）
  python live_engine.py --loop        持續執行，每根 K 線收盤後自動觸發
"""

import argparse
import json
import os
import time
from datetime import datetime, timedelta, timezone

import ccxt
import numpy as np
import pandas as pd

# 直接沿用回測的計算函式 —— 這是回測/實盤一致性的保證
from strategies import SMA, realized_vol, TrendRegimeVolTarget

# ============================================================
# 凍結參數（必須與 PRE_REGISTRATION.md 完全一致）
# ============================================================
FROZEN = dict(
    ma_days=175,
    buffer=0.02,
    target_vol=0.40,
    vol_days=30,
    max_position=1.00,
    rebalance_band=0.25,
)

# ============================================================
# 環境設定
# ============================================================
EXCHANGE_ID = "kucoin" #bybit
SYMBOL = "ETH/USDT"
TIMEFRAME = "1h"

INITIAL_CAPITAL = 100.0     # 模擬倉起始資金 (USDT)
FEE_RATE = 0.001            # 單邊手續費，與回測假設一致

STATE_FILE = os.path.join("state", "paper_state.json")
LOG_FILE = os.path.join("logs", "decisions.csv")

TIMEFRAME_MS = {"1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}
STEP_MS = TIMEFRAME_MS[TIMEFRAME]

# 需要的歷史長度：175 天均線 + 一點餘裕
WARMUP_BARS = int(FROZEN["ma_days"] * 24) + 200


# ============================================================
# 參數一致性檢查
# ============================================================
def verify_params():
    """
    確認實盤參數與策略類別的預設值一致。

    這是防止「悄悄漂移」的保險：如果哪天你改了 strategies.py 卻忘了改這裡，
    或反過來，程式會立刻停下來，而不是安靜地用不同參數跑好幾個月。
    """
    mismatches = []
    for k, v in FROZEN.items():
        cls_val = getattr(TrendRegimeVolTarget, k, None)
        if cls_val != v:
            mismatches.append(f"  {k}: live={v}  vs  strategies.py={cls_val}")

    if mismatches:
        raise SystemExit(
            "❌ 參數不一致，拒絕執行：\n" + "\n".join(mismatches) +
            "\n\n請確認哪一邊才是正確的，兩邊改成一致後再跑。"
        )


# ============================================================
# 狀態持久化
# ============================================================
def load_state():
    if not os.path.exists(STATE_FILE):
        return {
            "cash": INITIAL_CAPITAL,
            "units": 0.0,              # 持有多少顆 ETH
            "last_candle_ms": 0,       # 已處理到哪根 K 線（防重複執行）
            "trades": 0,
            "rebalances": 0,
            "fees_paid": 0.0,
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_state(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    # 先寫暫存檔再改名 —— 避免程式在寫入途中被中斷，導致狀態檔損毀
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
    os.replace(tmp, STATE_FILE)


def log_decision(row):
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    new = not os.path.exists(LOG_FILE)
    df = pd.DataFrame([row])
    df.to_csv(LOG_FILE, mode="a", header=new, index=False)


# ============================================================
# 資料抓取
# ============================================================
def fetch_bars(exchange, n_bars):
    """
    抓取最近 n_bars 根「已收盤」的 K 線。

    【坑 6 的實盤版本】最新那根 K 線還沒收盤，數值會持續變動。
    回測時我們把它砍掉，實盤更要砍 —— 因為用一個還會變的收盤價
    去判斷進出場，就是最典型的前視偏誤，而且實盤上根本執行不了。
    """
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    since = now_ms - STEP_MS * (n_bars + 50)

    rows, cursor, pages = [], since, 0
    while cursor < now_ms and pages < 60:
        pages += 1
        batch = exchange.fetch_ohlcv(SYMBOL, TIMEFRAME, since=cursor, limit=1000)
        if not batch:
            break
        rows.extend(batch)
        nxt = batch[-1][0] + STEP_MS

        # 【修正】原本這裡還有一個 `or len(batch) < 1000` 的中斷條件，
        # 那是錯的：它假設「回傳不滿 1000 根 = 已經抓到最新」，
        # 但交易所的單次上限本來就可能低於 1000，或某一頁剛好少給幾根。
        # 那樣會讓分頁在中途安靜地停掉，拿到不完整的資料，
        # 然後觸發「資料不足，跳過本次」—— 而且不會報錯。
        #
        # 唯一可靠的中斷依據是「游標有沒有前進」。
        if nxt <= cursor:
            break
        cursor = nxt
        time.sleep(exchange.rateLimit / 1000)

    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    df = df.drop_duplicates(subset="ts").sort_values("ts").reset_index(drop=True)

    # 砍掉尚未收盤的最後一根
    if len(df) and df["ts"].iloc[-1] + STEP_MS > now_ms:
        df = df.iloc[:-1].reset_index(drop=True)

    return df


# ============================================================
# 訊號計算（與回測完全相同的邏輯）
# ============================================================
def compute_signal(df):
    """回傳目前的均線、波動率、目標部位比例與趨勢狀態。"""
    close = df["close"].values

    ma_series = SMA(close, int(FROZEN["ma_days"] * 24))
    vol_series = realized_vol(close, int(FROZEN["vol_days"] * 24))

    price = float(close[-1])
    ma = float(ma_series.iloc[-1])
    vol = float(vol_series.iloc[-1])

    if np.isnan(ma) or np.isnan(vol):
        return None

    upper = ma * (1 + FROZEN["buffer"])
    lower = ma * (1 - FROZEN["buffer"])
    target = min(FROZEN["target_vol"] / vol, FROZEN["max_position"]) if vol > 0 else 0.0

    return {
        "price": price,
        "ma": ma,
        "vol": vol,
        "upper": upper,
        "lower": lower,
        "target": target,
        "above_entry": price > upper,
        "below_exit": price < lower,
        "candle_ms": int(df["ts"].iloc[-1]),
    }


def decide(sig, current_fraction):
    """
    決定目標部位。邏輯與 TrendRegimeVolTarget.next() 一字不差。
    回傳 (新的目標比例, 動作說明)。
    """
    band = FROZEN["rebalance_band"]

    if current_fraction < 0.01:                      # 目前空手
        if sig["above_entry"] and sig["target"] > 0.01:
            return sig["target"], "ENTRY"
        return 0.0, "HOLD_CASH"

    if sig["below_exit"]:                            # 跌破出場門檻
        return 0.0, "EXIT"

    if sig["target"] > current_fraction * (1 + band):
        return sig["target"], "REBALANCE_UP"
    if sig["target"] < current_fraction * (1 - band):
        return sig["target"], "REBALANCE_DOWN"

    return current_fraction, "HOLD_POSITION"


# ============================================================
# 模擬成交
# ============================================================
def execute(state, target_fraction, exec_price, min_cost):
    """
    以即時價格模擬成交，扣除手續費。
    回傳 (實際成交金額, 說明)。負數代表賣出。
    """
    equity = state["cash"] + state["units"] * exec_price
    target_value = equity * target_fraction
    current_value = state["units"] * exec_price
    delta_value = target_value - current_value

    # 最小下單金額檢查 —— 這是小資金帳戶最常撞到的牆
    if abs(delta_value) < min_cost:
        return 0.0, f"SKIP（調整額 {abs(delta_value):.2f} < 最小下單 {min_cost:.2f}）"

    units_delta = delta_value / exec_price
    fee = abs(delta_value) * FEE_RATE

    state["units"] += units_delta
    state["cash"] -= delta_value + fee
    state["fees_paid"] += fee

    if state["units"] < 1e-12:
        state["units"] = 0.0

    return delta_value, f"{'BUY' if delta_value > 0 else 'SELL'} {abs(delta_value):.2f} USDT"


# ============================================================
# 主流程
# ============================================================
def run_once(exchange, market, verbose=True):
    state = load_state()

    df = fetch_bars(exchange, WARMUP_BARS)
    if len(df) < WARMUP_BARS * 0.9:
        print(f"⚠️ 資料不足（{len(df)} 根），跳過本次。")
        return state

    sig = compute_signal(df)
    if sig is None:
        print("⚠️ 指標尚在暖機，跳過本次。")
        return state

    # ---- 冪等性檢查：同一根 K 線只處理一次 ----
    # 若 cron 因為重試或時間漂移而重複觸發，這裡會擋下來，
    # 避免同一個訊號被執行兩次。
    if sig["candle_ms"] <= state["last_candle_ms"]:
        if verbose:
            print(f"⏭  這根 K 線（{ms_str(sig['candle_ms'])}）已處理過，跳過。")
        return state

    # ---- 取得即時價格作為成交價 ----
    ticker = exchange.fetch_ticker(SYMBOL)
    exec_price = float(ticker["last"])

    # 訊號價與成交價的落差 = 真實的時間差滑價，這是模擬倉唯一能測到的真滑價
    slip_bps = (exec_price - sig["price"]) / sig["price"] * 10_000

    equity_before = state["cash"] + state["units"] * exec_price
    current_fraction = (state["units"] * exec_price / equity_before) if equity_before else 0.0

    target_fraction, action = decide(sig, current_fraction)

    min_cost = (market.get("limits", {}).get("cost", {}) or {}).get("min") or 1.0

    traded, exec_note = 0.0, "—"
    if action not in ("HOLD_CASH", "HOLD_POSITION"):
        traded, exec_note = execute(state, target_fraction, exec_price, min_cost)
        if traded != 0:
            if action == "ENTRY":
                state["trades"] += 1
            elif action == "EXIT":
                state["trades"] += 1
            else:
                state["rebalances"] += 1

    state["last_candle_ms"] = sig["candle_ms"]
    equity_after = state["cash"] + state["units"] * exec_price
    save_state(state)

    log_decision({
        "utc_time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "candle": ms_str(sig["candle_ms"]),
        "signal_price": round(sig["price"], 2),
        "exec_price": round(exec_price, 2),
        "slippage_bps": round(slip_bps, 2),
        "ma": round(sig["ma"], 2),
        "vol": round(sig["vol"], 4),
        "target_frac": round(target_fraction, 4),
        "current_frac": round(current_fraction, 4),
        "action": action,
        "traded_usdt": round(traded, 2),
        "equity": round(equity_after, 4),
        "cash": round(state["cash"], 4),
        "units": round(state["units"], 8),
    })

    if verbose:
        print_status(sig, state, exec_price, current_fraction,
                     target_fraction, action, exec_note, slip_bps)

    return state


def ms_str(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def print_status(sig, state, price, cur_frac, tgt_frac, action, note, slip):
    equity = state["cash"] + state["units"] * price
    pnl = (equity / INITIAL_CAPITAL - 1) * 100

    print("\n" + "=" * 58)
    print(f"  {ms_str(sig['candle_ms'])}   {SYMBOL}")
    print("=" * 58)
    print(f"  收盤價          {sig['price']:>12,.2f}")
    print(f"  成交價          {price:>12,.2f}   (滑價 {slip:+.2f} bps)")
    print(f"  {FROZEN['ma_days']} 日均線     {sig['ma']:>12,.2f}")
    print(f"  進場門檻        {sig['upper']:>12,.2f}")
    print(f"  出場門檻        {sig['lower']:>12,.2f}")
    print("-" * 58)
    print(f"  年化波動率      {sig['vol']:>12.1%}")
    print(f"  目標部位        {sig['target']:>12.1%}")
    print("-" * 58)
    print(f"  目前部位        {cur_frac:>12.1%}")
    print(f"  調整為          {tgt_frac:>12.1%}")
    print(f"  動作            {action:>12}   {note}")
    print("-" * 58)
    print(f"  權益            {equity:>12,.2f} USDT  ({pnl:+.2f}%)")
    print(f"  現金 / 持幣     {state['cash']:>9,.2f} / {state['units']:.6f} ETH")
    print(f"  進出場 {state['trades']} 次 | 再平衡 {state['rebalances']} 次 | "
          f"累計手續費 {state['fees_paid']:.4f}")
    print("=" * 58)


def show_status(exchange):
    """只看狀態，不做任何動作。"""
    state = load_state()
    price = float(exchange.fetch_ticker(SYMBOL)["last"])
    equity = state["cash"] + state["units"] * price

    print("\n" + "=" * 58)
    print("  模擬倉狀態")
    print("=" * 58)
    print(f"  啟動時間        {state.get('started_at', '—')}")
    print(f"  最後處理 K 線   {ms_str(state['last_candle_ms']) if state['last_candle_ms'] else '尚未開始'}")
    print(f"  現價            {price:>12,.2f}")
    print("-" * 58)
    print(f"  權益            {equity:>12,.2f} USDT "
          f"({(equity/INITIAL_CAPITAL-1)*100:+.2f}%)")
    print(f"  現金            {state['cash']:>12,.2f}")
    print(f"  持幣            {state['units']:>12.6f} ETH "
          f"({state['units']*price/equity*100 if equity else 0:.1f}%)")
    print("-" * 58)
    print(f"  進出場 {state['trades']} 次 | 再平衡 {state['rebalances']} 次")
    print(f"  累計手續費      {state['fees_paid']:>12.4f} USDT")
    print("=" * 58)

    if os.path.exists(LOG_FILE):
        log = pd.read_csv(LOG_FILE)
        print(f"\n  決策紀錄 {len(log)} 筆 -> {LOG_FILE}")
        if "slippage_bps" in log and len(log):
            print(f"  平均滑價 {log['slippage_bps'].mean():+.2f} bps "
                  f"(回測假設 {FEE_RATE*10000:.0f} bps)")
        print("\n  最近 5 筆：")
        cols = ["candle", "action", "target_frac", "equity"]
        print(log[cols].tail(5).to_string(index=False))


def seconds_to_next_bar():
    """算出距離下一根 K 線收盤還有幾秒，收盤後多等 30 秒讓交易所資料穩定。"""
    now = datetime.now(timezone.utc)
    nxt = (now.replace(minute=0, second=0, microsecond=0)
           + timedelta(seconds=STEP_MS / 1000))
    return max((nxt - now).total_seconds() + 30, 5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true", help="只顯示狀態，不執行")
    ap.add_argument("--loop", action="store_true", help="持續執行")
    args = ap.parse_args()

    verify_params()

    exchange = getattr(ccxt, EXCHANGE_ID)({"enableRateLimit": True})
    exchange.load_markets()
    market = exchange.market(SYMBOL)

    min_cost = (market.get("limits", {}).get("cost", {}) or {}).get("min")
    min_amt = (market.get("limits", {}).get("amount", {}) or {}).get("min")

    print(f"交易所 {EXCHANGE_ID} | {SYMBOL} | {TIMEFRAME}")
    print(f"最小下單金額 {min_cost} USDT | 最小下單量 {min_amt} ETH")
    print("（這些值交易所會定期調整，所以每次啟動都重新查詢，不寫死在程式裡）")

    if args.status:
        show_status(exchange)
        return

    if args.loop:
        print("\n持續執行中，Ctrl+C 結束。")
        while True:
            try:
                run_once(exchange, market)
            except Exception as e:
                # 跑幾個月的程式不能因為一次網路錯誤就死掉
                print(f"⚠️ 本次執行失敗（{type(e).__name__}: {e}），下一輪重試。")
            wait = seconds_to_next_bar()
            print(f"\n💤 等待下一根 K 線收盤（{wait/60:.1f} 分鐘後）...")
            time.sleep(wait)
    else:
        run_once(exchange, market)


if __name__ == "__main__":
    main()
