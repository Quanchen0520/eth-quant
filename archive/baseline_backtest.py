"""
基準線回測 (Baseline Backtest)
==============================
這支程式的目的「不是賺錢」。

它的唯一任務是：把整條回測 pipeline 跑通，並驗證它是可信的。
策略本身故意選最簡單、最古老的均線交叉——因為如果一個爛策略跑出
驚人的績效，那代表你的引擎有 bug，而不是你發現了聖杯。

跑完這支之後，你手上會有一條「基準線」。
之後任何新策略，都必須先打敗這條基準線，才有資格被認真看待。

執行方式：
  python baseline_backtest.py
"""

import os

import pandas as pd
from backtesting import Backtest, Strategy
from backtesting.lib import crossover

# ============================================================
# 設定區
# ============================================================
DATA_PATH = os.path.join("data", "ETHUSDT_1h_365d.csv")

INITIAL_CASH = 10_000      # 初始本金 (USDT)
COMMISSION = 0.002         # 單邊 0.2% = 幣安 0.1% 手續費 + 0.1% 滑價緩衝

FAST_MA = 20               # 快線週期
SLOW_MA = 50               # 慢線週期


def load_data(path):
    """
    讀取 CSV 並轉成 backtesting.py 要求的格式。

    【坑 8】欄位命名與索引格式是硬性要求。
    backtesting.py 規定欄位必須是 Open / High / Low / Close / Volume（首字大寫），
    而且索引必須是 DatetimeIndex。名字錯一個字母就會直接報錯。

    另外時區要轉成 tz-naive。我們的資料是 UTC，這裡拿掉時區標記但「不改變時間值」——
    等於整份資料仍然是 UTC，只是不再帶時區物件。這樣可以避開某些版本
    在處理 tz-aware 索引時的相容性問題。
    """
    df = pd.read_csv(path, parse_dates=["datetime"])
    df = df.set_index("datetime")
    df.index = df.index.tz_localize(None)   # 仍是 UTC，只是拿掉時區標記

    df = df.rename(columns={
        "open": "Open",
        "high": "High",
        "low": "Low",
        "close": "Close",
        "volume": "Volume",
    })

    return df[["Open", "High", "Low", "Close", "Volume"]]


def SMA(values, n):
    """簡單移動平均。回傳 pandas Series 讓 backtesting.py 能正確對齊索引。"""
    return pd.Series(values).rolling(n).mean()


class SmaCross(Strategy):
    """
    最陽春的均線交叉策略：
      快線由下往上穿過慢線 -> 買進（全倉做多）
      快線由上往下穿過慢線 -> 平倉

    刻意不加停損、不加濾網、不做空。這就是「爛基準」該有的樣子。
    """

    n_fast = FAST_MA
    n_slow = SLOW_MA

    def init(self):
        # self.I() 註冊指標。框架會自動處理暖機期（前 n 根沒有數值的部分）
        close = self.data.Close
        self.ma_fast = self.I(SMA, close, self.n_fast)
        self.ma_slow = self.I(SMA, close, self.n_slow)

    def next(self):
        """
        【坑 9 — 框架幫你擋掉的最重要的東西】
        next() 每根 K 線被呼叫一次，而在這個函式裡，
        self.data 只包含「到目前為止已收盤」的資料，看不到未來任何一根。

        更關鍵的是：當你在這裡呼叫 self.buy()，
        框架不會用「當根收盤價」成交，而是用「下一根的開盤價」成交。

        這正好就是你上一版最致命的傷——
        你用當根的 close 判斷訊號，又用同一根的 close 進場、用同一根的 low 設停損。
        那在實盤是不可能的，因為 K 線收盤的瞬間你才知道 close，而那時已經來不及下單。

        backtesting.py 從架構上就不允許你這樣做。這是用框架最大的價值。
        """
        if crossover(self.ma_fast, self.ma_slow):
            self.buy()
        elif crossover(self.ma_slow, self.ma_fast):
            self.position.close()


def main():
    if not os.path.exists(DATA_PATH):
        print(f"❌ 找不到資料檔：{DATA_PATH}")
        print("   請先執行 python download_data.py")
        return

    df = load_data(DATA_PATH)

    print("=" * 60)
    print("基準線回測")
    print("=" * 60)
    print(f"資料筆數：{len(df)} 根")
    print(f"期間：{df.index[0]} ~ {df.index[-1]} (UTC)")
    print(f"策略：SMA({FAST_MA}) / SMA({SLOW_MA}) 交叉，純做多")
    print(f"本金：{INITIAL_CASH:,} USDT")
    print(f"單邊成本：{COMMISSION * 100:.2f}%")
    print("=" * 60)

    # 【坑 10】手續費是雙邊收的。
    # commission=0.002 代表「每次成交」收 0.2%，一買一賣就是 0.4%。
    # 這聽起來很少，但如果策略一年交易 200 次，光成本就吃掉 80% 的本金週轉率。
    # 你上一版沒把成本放進最佳化考量，這是很多高頻策略帳面漂亮、實盤歸零的原因。
    #
    # exclusive_orders=True：新訂單會自動平掉舊倉位，避免同時堆疊多筆部位。
    bt = Backtest(
        df,
        SmaCross,
        cash=INITIAL_CASH,
        commission=COMMISSION,
        exclusive_orders=True,
    )

    stats = bt.run()

    print("\n--- 完整績效報表 ---")
    print(stats)

    # ------------------------------------------------------------
    # 重點指標解讀
    # ------------------------------------------------------------
    print("\n" + "=" * 60)
    print("關鍵指標檢視")
    print("=" * 60)

    strat_return = stats["Return [%]"]
    bh_return = stats["Buy & Hold Return [%]"]
    n_trades = stats["# Trades"]

    print(f"策略報酬率：      {strat_return:>10.2f} %")
    print(f"買進持有報酬率：  {bh_return:>10.2f} %")
    print(f"超額報酬：        {strat_return - bh_return:>10.2f} %")
    print(f"最大回撤：        {stats['Max. Drawdown [%]']:>10.2f} %")
    print(f"夏普比率：        {stats['Sharpe Ratio']:>10.2f}")
    print(f"交易次數：        {n_trades:>10} 筆")
    print(f"勝率：            {stats['Win Rate [%]']:>10.2f} %")

    print("\n--- 這份報表該怎麼看 ---")

    # 【坑 11】Buy & Hold 才是真正的基準線。
    if strat_return > bh_return:
        print("• 策略打敗了買進持有。但先別高興，看下面兩點。")
    else:
        print("• ⚠️ 策略「輸給」單純買進持有 ETH。")
        print("  這代表你花了一整年進進出出、付了一堆手續費，")
        print("  結果還不如什麼都不做直接抱著。這就是基準線存在的意義——")
        print("  一個策略若不能打敗 Buy & Hold，它創造的價值是負的。")

    # 【坑 12】樣本數太少，統計上不可信。
    if n_trades < 30:
        print(f"• ⚠️ 只有 {n_trades} 筆交易，樣本太少。")
        print("  這種數量的勝率是雜訊，不是 edge。任何結論都不該當真。")
    elif n_trades < 100:
        print(f"• {n_trades} 筆交易，勉強可參考，但仍偏少。")
    else:
        print(f"• {n_trades} 筆交易，樣本量堪用。")

    print("• 最大回撤比報酬率更重要。回撤 50% 需要漲 100% 才回本，")
    print("  而且實盤時你多半會在回撤中途就受不了而停手。")

    # 想看視覺化的話解開這行（會開瀏覽器）
    # bt.plot()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ 執行失敗：{type(e).__name__}: {e}")