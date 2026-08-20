"""
資料載入與樣本切割 (Data Loader)
=================================
負責兩件事：
  1. 把 CSV 轉成 backtesting.py 要求的格式
  2. 把資料切成「開發區」與「封存區」，並且讓你很難不小心碰到封存區

這支程式不做任何策略邏輯，它只管資料的進出。
"""

import os

import pandas as pd

# ============================================================
# 設定區
# ============================================================
DATA_DIR = "data"
DATA_FILE = "ETHUSDT_1h_20170817_20260817.csv"

# 樣本切割點：這個日期之後的資料是「封存區」，策略定案前不准碰
SPLIT_DATE = "2025-01-01"


def _load_raw():
    """讀取 CSV 並轉成 backtesting.py 格式。"""
    path = os.path.join(DATA_DIR, DATA_FILE)

    if not os.path.exists(path):
        raise FileNotFoundError(
            f"找不到資料檔：{path}\n請先執行 python download_data.py"
        )

    df = pd.read_csv(path, parse_dates=["datetime"])
    df = df.set_index("datetime")

    # 仍是 UTC，只是拿掉時區標記，避開部分版本處理 tz-aware 索引的相容性問題
    df.index = df.index.tz_localize(None)

    df = df.rename(columns={
        "open": "Open",
        "high": "High",
        "low": "Low",
        "close": "Close",
        "volume": "Volume",
    })

    return df[["Open", "High", "Low", "Close", "Volume"]]


def load_in_sample():
    """
    載入開發區資料 (In-Sample)。

    這是你的遊樂場：隨便試策略、隨便調參數、跑幾百次都沒關係。
    所有的想法、實驗、失敗，都應該只發生在這段資料上。
    """
    df = _load_raw()
    df = df[df.index < SPLIT_DATE]

    print(f"開發區 (In-Sample)：{len(df):,} 根")
    print(f"   {df.index[0]} ~ {df.index[-1]}")

    return df


def load_out_of_sample(confirm_final=False):
    """
    載入封存區資料 (Out-of-Sample)。

    【坑 13 — 紀律要靠結構，不能靠意志力】
    這個函式故意設計得「難用」：你必須明確傳入 confirm_final=True 才拿得到資料。

    為什麼要這樣搞自己？

    因為樣本外驗證只有「一次」機會。它的價值完全建立在「你事先不知道結果」上。
    一旦你看過封存區的績效，之後任何調整都會不自覺地朝那個方向靠——
    就算你主觀上覺得自己很客觀，你的策略還是會慢慢被塞進那段資料的形狀裡。
    這叫「樣本外汙染」，而且它是不可逆的：看過就是看過了，沒辦法假裝沒看過。

    這跟 backtesting.py 用架構擋掉前視偏誤是同一個道理——
    與其依賴「我會記得不要偷看」，不如讓偷看這件事需要動手解除保險。
    多打幾個字的摩擦，剛好夠讓你停下來問自己：策略真的定案了嗎？
    """
    if not confirm_final:
        raise PermissionError(
            "\n"
            "═══════════════════════════════════════════════\n"
            "  ⛔ 封存區資料被鎖住了\n"
            "═══════════════════════════════════════════════\n"
            "  樣本外驗證只能用一次，用掉就沒了。\n"
            "\n"
            "  在解鎖之前，先誠實回答自己：\n"
            "    • 策略邏輯已經定案，不會再改了嗎？\n"
            "    • 參數已經固定，不會再調了嗎？\n"
            "    • 你準備好接受「它其實沒用」這個結果嗎？\n"
            "\n"
            "  三個都是 Yes 才傳入 confirm_final=True。\n"
            "═══════════════════════════════════════════════"
        )

    df = _load_raw()
    df = df[df.index >= SPLIT_DATE]

    print(f"🔓 封存區 (Out-of-Sample)：{len(df):,} 根")
    print(f"   {df.index[0]} ~ {df.index[-1]}")
    print("   ⚠️ 這次驗證的結果就是最終答案，不要看完再回頭改策略。")

    return df


def load_full(confirm_final=False):
    """載入完整資料。同樣需要解鎖，因為它包含封存區。"""
    if not confirm_final:
        raise PermissionError("完整資料包含封存區，需要 confirm_final=True")

    df = _load_raw()
    print(f"完整資料：{len(df):,} 根")
    print(f"   {df.index[0]} ~ {df.index[-1]}")

    return df


if __name__ == "__main__":
    # 直接執行這支程式時，印出切割狀況供確認
    full = _load_raw()
    is_df = full[full.index < SPLIT_DATE]
    oos_df = full[full.index >= SPLIT_DATE]

    print("=" * 55)
    print("樣本切割檢視")
    print("=" * 55)
    print(f"完整資料：{len(full):,} 根 | {full.index[0]:%Y-%m-%d} ~ {full.index[-1]:%Y-%m-%d}")
    print(f"切割點：  {SPLIT_DATE}")
    print("-" * 55)
    print(f"開發區：  {len(is_df):,} 根 ({len(is_df)/len(full)*100:.1f}%) | "
          f"{is_df.index[0]:%Y-%m-%d} ~ {is_df.index[-1]:%Y-%m-%d}")
    print(f"封存區：  {len(oos_df):,} 根 ({len(oos_df)/len(full)*100:.1f}%) | "
          f"{oos_df.index[0]:%Y-%m-%d} ~ {oos_df.index[-1]:%Y-%m-%d}")
    print("=" * 55)
