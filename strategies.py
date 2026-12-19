"""
策略模組 v3 (Strategies)
========================
方向 C：純做多 + 空手。

v3 新增 TrendRegimeVolTarget：
    進出場時機不變，改變的是「每次押多少」。
    部位大小與近期波動率成反比 —— 市場平靜時押多，開始劇烈時自動減碼。

    這是為了解決一個已經確認的架構問題：
    45 組參數掃遍，沒有一組能把最大回撤壓到 -55% 以下。
    因為策略每次都全倉，回撤幾乎等於 ETH 在持倉期間的跌幅。
    參數解決不了的事，只能靠部位控制。
"""

import numpy as np
import pandas as pd
from backtesting import Strategy


def SMA(values, n):
    """簡單移動平均。"""
    return pd.Series(values).rolling(n).mean()


def realized_vol(values, n, bars_per_year=24 * 365):
    """
    年化實際波動率 (Annualized Realized Volatility)。

    做法：
      1. 算每根 K 線的報酬率變化
      2. 取近 n 根的標準差（衡量震盪幅度）
      3. 年化：乘以 sqrt(一年有幾根 K 線)

    為什麼乘 sqrt 而不是直接乘？
      因為波動率隨時間是以「平方根」成長的（隨機漫步的性質），
      不是線性成長。這是金融數學的標準換算方式。

    bars_per_year 要跟資料對應，否則波動率會整個算錯：
      加密貨幣 1H   24 × 365 = 8760（全年無休）
      加密貨幣 日線       365
      股票／商品 日線     252（一年約 252 個交易日）
    """
    returns = pd.Series(values).pct_change()
    return returns.rolling(n).std() * np.sqrt(bars_per_year)


# ============================================================
# 基礎版：全倉進出
# ============================================================
class TrendRegime(Strategy):
    """
    「價格在長期均線之上 -> 進場；跌破 -> 抱現金。」全倉操作。

    穩健性測試結論（統一起跑日後）：
      ma_days 的高原在 150~200，中心 175
      buffer 只要 > 0 就好，1%~5% 之間差異在雜訊範圍內
    """

    ma_days = 175          # 高原中心值
    buffer = 0.02
    start_trading = None

    # 資料頻率。預設是加密貨幣 1H；日線資料傳 1。
    bars_per_day = 24

    def init(self):
        self.ma = self.I(SMA, self.data.Close, int(self.ma_days * self.bars_per_day))
        self._start_ts = pd.Timestamp(self.start_trading) if self.start_trading else None

    def next(self):
        # 【坑 18】統一起跑日，讓不同暖機長度的參數組可以公平比較
        if self._start_ts is not None and self.data.index[-1] < self._start_ts:
            return

        price = self.data.Close[-1]
        ma = self.ma[-1]

        # 【坑 14】暖機期 NaN 必須明確擋掉
        if np.isnan(ma):
            return

        # 【坑 15】遲滯緩衝帶，避免 whipsaw
        if not self.position and price > ma * (1 + self.buffer):
            self.buy()
        elif self.position and price < ma * (1 - self.buffer):
            self.position.close()


# ============================================================
# 波動率目標版：動態部位
# ============================================================
class TrendRegimeVolTarget(Strategy):
    """
    趨勢狀態 + 波動率目標 (Trend Regime with Volatility Targeting)
    ------------------------------------------------------------
    進出場時機跟基礎版完全一樣。唯一的差別是部位大小：

                        目標波動率
        部位比例 = ───────────────────  （上限 max_position）
                      近期實際波動率

    原理：波動率會「群聚」——今天震盪大，明天大概也大。
          而且大崩盤前波動率通常會先上升，
          所以減碼會發生在崩盤「之前」，不是之後。

    這是機構最常用的風險控制手法，因為它降低回撤的幅度
    通常大於降低報酬的幅度 —— 也就是 MAR 會上升。

    弱點要誠實說：如果崩盤從完全平靜的市場瞬間發生
    （一夜跳空），波動率來不及上升，這招幫不上忙。
    """

    # ---- 趨勢濾網（與基礎版相同）----
    ma_days = 175
    buffer = 0.02

    # ---- 波動率目標 ----
    target_vol = 0.40      # 目標年化波動率 40%（已凍結，見 PRE_REGISTRATION.md）
    vol_days = 30          # 用近 30 天的資料估算波動率
    max_position = 1.00    # 部位上限 100%，不使用槓桿

    # ---- 再平衡控制 ----
    rebalance_band = 0.25  # 目標與現況偏離超過 25% 才調整

    start_trading = None

    # ---- 資料頻率（跨資產類別測試才需要改）----
    # 預設是加密貨幣 1H 資料。要套到股票／商品的日線時：
    #   bars_per_day  = 1
    #   bars_per_year = 252
    # 並且 ma_days / vol_days 要做日曆天 -> 交易日的等價換算，
    # 否則同樣的數字在兩個市場代表的期間長度不一樣。
    bars_per_day = 24
    bars_per_year = 24 * 365

    def init(self):
        self.ma = self.I(SMA, self.data.Close,
                         int(self.ma_days * self.bars_per_day))
        self.vol = self.I(realized_vol, self.data.Close,
                          int(self.vol_days * self.bars_per_day),
                          self.bars_per_year)
        self._start_ts = pd.Timestamp(self.start_trading) if self.start_trading else None
        self.rebalances = 0

    def _target_fraction(self, vol):
        """依波動率算出目標部位比例。"""
        if vol <= 0:
            return 0.0
        return min(self.target_vol / vol, self.max_position)

    def next(self):
        if self._start_ts is not None and self.data.index[-1] < self._start_ts:
            return

        price = self.data.Close[-1]
        ma = self.ma[-1]
        vol = self.vol[-1]

        # 兩個指標都要等暖機完成
        if np.isnan(ma) or np.isnan(vol):
            return

        target = self._target_fraction(vol)

        # ---- 趨勢狀態判斷（與基礎版相同的遲滯邏輯）----
        if not self.position:
            if price > ma * (1 + self.buffer) and target > 0.01:
                self.buy(size=min(target, 0.99))
            return

        # 已有部位：先檢查是否該全部出場
        if price < ma * (1 - self.buffer):
            self.position.close()
            return

        # ---- 再平衡 ----
        # 【坑 19 — 再平衡必須設容忍帶，否則成本會失控】
        #
        # 波動率每根 K 線都在變，如果每根都把部位調到剛好等於目標，
        # 六年半下來會產生上萬次微調，每次都付手續費。
        # 那會重演你基準線「被成本凌遲」的死法，只是換一種形式。
        #
        # 解法：只有當「目標」與「現況」偏離超過 rebalance_band 才動作。
        # 這跟緩衝帶是同一個思路 —— 用死區換取交易次數的下降。
        current = self.position.size * price / self.equity

        if target > current * (1 + self.rebalance_band):
            # 加碼：算出需要投入「可用現金」的多少比例
            room = max(1.0 - current, 1e-9)
            add = min((target - current) / room, 0.99)
            if add > 0.01:
                self.buy(size=add)
                self.rebalances += 1

        elif target < current * (1 - self.rebalance_band):
            # 減碼：關閉現有部位的一部分
            portion = min((current - target) / current, 1.0)
            if portion > 0.01:
                self.position.close(portion=portion)
                self.rebalances += 1


# ============================================================
# 對照組
# ============================================================
class BuyAndHold(Strategy):
    """第一根就全倉買進，之後什麼都不做。任何策略若打不贏它，就是在做白工。"""

    start_trading = None

    def init(self):
        self._start_ts = pd.Timestamp(self.start_trading) if self.start_trading else None

    def next(self):
        if self._start_ts is not None and self.data.index[-1] < self._start_ts:
            return
        if not self.position:
            self.buy()
