# GitHub Actions 自動化設定

讓模擬倉每小時自己跑、自己更新儀表板，電腦完全不用開。

---

## 檔案擺放位置

```
eth-quant/
├── .github/
│   └── workflows/
│       └── paper-trading.yml     ← 從 paper-trading.yml 搬進來
├── .gitignore
├── requirements.txt
├── live_engine.py
├── dashboard.py
├── summary.py
├── strategies.py
├── data_loader.py
├── state/                        ← 會由 workflow 自動建立與更新
├── logs/                         ← 同上
└── docs/
    └── index.html                ← 儀表板，GitHub Pages 從這裡讀
```

`paper-trading.yml` 必須放在 `.github/workflows/` 底下，GitHub 才認得。

---

## 設定步驟

**1. 建立 repo 並推上去**

```bash
cd eth-quant
git init
git add .
git commit -m "init: 量化模擬倉"
git branch -M main
git remote add origin https://github.com/<你的帳號>/eth-quant.git
git push -u origin main
```

**2. 開啟 workflow 的寫入權限**

Settings → Actions → General → Workflow permissions
→ 選 **Read and write permissions** → Save

沒開這個，bot 無法把狀態檔 commit 回來，每次執行都會從零開始。

**3. 先手動觸發一次確認能跑**

Actions 分頁 → 左側選 `Paper Trading` → **Run workflow**

跑完點進去看，最下方會有「執行摘要」區塊顯示目前狀態。

**4.（選用）開啟 GitHub Pages**

Settings → Pages → Source 選 `Deploy from a branch`
→ Branch 選 `main`、資料夾選 `/docs` → Save

一兩分鐘後儀表板會在：
```
https://<你的帳號>.github.io/eth-quant/
```

---

## 一個需要先決定的取捨：repo 要公開還是私有

| | 公開 repo | 私有 repo |
|---|---|---|
| GitHub Pages | ✅ 免費可用 | ❌ 免費方案不支援 |
| Actions 額度 | 無限 | 每月 2,000 分鐘 |
| 策略內容 | 任何人可見 | 只有你看得到 |

**每小時執行的用量估算**：每次約 1 分鐘 × 24 次 × 30 天 ≈ **720 分鐘/月**。
私有 repo 的 2,000 分鐘額度夠用，但佔掉三分之一。

**如果選私有 repo**，儀表板改用這兩種方式看：
- Actions 執行頁面的「執行摘要」（`summary.py` 產生的，手機開 GitHub App 就能看）
- 需要完整儀表板時，本機執行 `git pull && python dashboard.py --open`

**我的建議**：這個策略是公開的經典邏輯（長期均線 + 波動率目標），沒有什麼商業機密，公開 repo 換免費 Pages 很划算。真正需要保密的是 API 金鑰，而金鑰本來就不該進版控（`.gitignore` 已經擋掉 `.env`）。

---

## 三個會踩到的實務問題

### 1. 排程不準時，而且偶爾會漏跑

GitHub 的 cron **不保證準時**。尖峰時段延遲 5~30 分鐘是常態，偶爾整點會被直接跳過。

**對這個策略沒影響**，因為它是「狀態型」：每次執行只問「以現在的均線和波動率來看，我該持有多少」，不需要知道中間發生過什麼。晚幾十分鐘、甚至漏跑幾次，下次執行都會自動補到正確狀態。

如果是「當 A 穿越 B 的瞬間下單」那種訊號型策略，漏跑就真的錯過了——那種策略不適合用 Actions 跑。

### 2. 閒置 60 天，排程會被自動停用

GitHub 規定：repo 連續 60 天沒有活動，排程 workflow 會被自動關閉。

麻煩的是 **workflow 自己的 commit 不一定算「活動」**。你要跑到 12/31，超過 60 天，所以請：

- 每個月手動 push 一次（改個 README 就行），或
- 到 Actions 頁面手動觸發一次，或
- 至少每個月去看一眼確認它還活著

**這是最容易讓模擬倉在你不知情的情況下悄悄停掉的原因。**

### 3. Commit 會很多

每小時一次，四個半月約 **3,000 個 commit**。

這是有代價的整潔問題，但也是好處：**每一次決策都變成一個有時間戳、不可竄改的紀錄**。對「驗證執行紀律」這個目的來說，這比什麼日誌都可靠。

覺得太吵的話，把 workflow 裡的 cron 改成每 4 小時：

```yaml
- cron: '5 */4 * * *'
```

commit 降到六分之一，Actions 用量也降到約 180 分鐘/月。

**代價是與回測的一致性**：回測是每根 1H K 線評估一次。改成 4 小時會有微小偏離。不過這個偏離可以實測——把回測資料 resample 成 4H 跑一次，比較 MAR 差多少。我猜差異很小，但猜測不算數。

---

## 確認它有在運作

```bash
# 本機同步最新狀態
git pull

# 看目前狀態
python live_engine.py --status

# 產生並開啟儀表板
python dashboard.py --open
```

或直接看 Actions 分頁——每小時應該有一次綠勾。

---

## 之後要接真實下單時

**不要把 API 金鑰寫進程式或 commit 進 repo。**

用 GitHub Secrets：Settings → Secrets and variables → Actions → New repository secret，
然後在 workflow 裡透過環境變數取用：

```yaml
      - name: 執行訊號引擎
        env:
          BYBIT_API_KEY:    ${{ secrets.BYBIT_API_KEY }}
          BYBIT_API_SECRET: ${{ secrets.BYBIT_API_SECRET }}
        run: python live_engine.py
```

不過那是很後面的事。現在的重點是讓模擬倉穩定跑滿四個半月。
