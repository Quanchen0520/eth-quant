"""
模擬倉儀表板 (Paper Trading Dashboard)
=======================================
讀取 state/paper_state.json 與 logs/decisions.csv，
產生一份自給自足的 dashboard.html。

「自給自足」的意思是：資料直接嵌進 HTML，圖表用內嵌 SVG 畫，
不需要伺服器、不需要 API、用瀏覽器直接開檔案就能看。
之後要放上 GitHub Pages 也是同一個檔案，不用改任何東西。

設計上的主角是「訊號階梯」而不是權益曲線。
因為這個策略一年只動 2~3 次，權益曲線會平好幾個月，
每天真正有資訊量的問題是：離訊號還有多遠。

執行方式：
  python dashboard.py              產生 dashboard.html（會抓即時價）
  python dashboard.py --no-fetch   不連網，只用紀錄檔裡的資料
  python dashboard.py --open       產生後直接開啟瀏覽器
"""

import argparse
import json
import os
import webbrowser
from datetime import datetime, timedelta, timezone

import pandas as pd

STATE_FILE = os.path.join("state", "paper_state.json")
LOG_FILE = os.path.join("logs", "decisions.csv")
OUT_FILE = "dashboard.html"

SYMBOL = "ETH/USDT"
INITIAL_CAPITAL = 100.0

# 與 live_engine.py 的 FROZEN 一致
BUFFER = 0.02
MA_DAYS = 175
TARGET_VOL = 0.40


# ============================================================
# 資料讀取
# ============================================================
def load_all(fetch_live=True):
    state, log, live_price = None, None, None

    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            state = json.load(f)

    if os.path.exists(LOG_FILE):
        try:
            log = pd.read_csv(LOG_FILE)
            if log.empty:
                log = None
        except Exception:
            log = None

    if fetch_live:
        try:
            import ccxt
            ex = ccxt.bybit({"enableRateLimit": True})
            live_price = float(ex.fetch_ticker(SYMBOL)["last"])
        except Exception:
            live_price = None

    return state, log, live_price


# ============================================================
# SVG 元件
# ============================================================
def signal_ladder(price, ma, upper, lower, w=340, h=380):
    """
    訊號階梯 —— 這份儀表板的主角。

    一條垂直價格軸，標出出場門檻、均線、進場門檻，
    以及現價的位置。用工程圖的尺寸標註方式呈現距離。
    """
    pad_t, pad_b = 44, 44
    axis_x = 128

    lo = min(lower, price) * 0.985
    hi = max(upper, price) * 1.015
    span = hi - lo if hi > lo else 1.0

    def y(v):
        return pad_t + (hi - v) / span * (h - pad_t - pad_b)

    y_up, y_ma, y_lo, y_px = y(upper), y(ma), y(lower), y(price)

    # 現價所在區域
    if price > upper:
        zone, zone_c = "進場區", "var(--mint)"
    elif price < lower:
        zone, zone_c = "出場區", "var(--coral)"
        
    else:
        zone, zone_c = "無動作區", "var(--amber)"

    parts = [f'<svg viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg" '
             f'role="img" aria-label="價格相對於門檻的位置">']

    # 無動作區塊（緩衝帶）
    parts.append(
        f'<rect x="{axis_x-30}" y="{y_up:.1f}" width="132" height="{max(y_lo-y_up,1):.1f}" '
        f'fill="var(--amber)" opacity="0.07"/>'
    )
    # 緩衝帶的斜線紋理，像工程圖的剖面線
    step = 9
    yy = y_up
    while yy < y_lo:
        parts.append(
            f'<line x1="{axis_x-30}" y1="{min(yy+10, y_lo):.1f}" '
            f'x2="{axis_x+22}" y2="{yy:.1f}" '
            f'stroke="var(--amber)" stroke-width="0.5" opacity="0.18"/>'
        )
        yy += step

    # 主軸
    parts.append(f'<line x1="{axis_x}" y1="{pad_t-18}" x2="{axis_x}" y2="{h-pad_b+18}" '
                 f'stroke="var(--grid)" stroke-width="1"/>')

    # 三條門檻線
    for yv, label, val, col in [
        (y_up, "進場門檻", upper, "var(--mint)"),
        (y_ma, f"{MA_DAYS}日均線", ma, "var(--annotate)"),
        (y_lo, "出場門檻", lower, "var(--coral)"),
    ]:
        dash = '' if label.endswith("均線") else ' stroke-dasharray="4 3"'
        parts.append(
            f'<line x1="{axis_x-30}" y1="{yv:.1f}" x2="{axis_x+102}" y2="{yv:.1f}" '
            f'stroke="{col}" stroke-width="1" opacity="0.75"{dash}/>'
        )
        parts.append(
            f'<text x="{axis_x-38}" y="{yv+3.5:.1f}" text-anchor="end" '
            f'class="lad-label">{label}</text>'
        )
        parts.append(
            f'<text x="{axis_x+108}" y="{yv+3.5:.1f}" class="lad-val">{val:,.0f}</text>'
        )

    # 現價標記
    parts.append(
        f'<line x1="{axis_x-46}" y1="{y_px:.1f}" x2="{axis_x+102}" y2="{y_px:.1f}" '
        f'stroke="var(--paper)" stroke-width="1.5"/>'
    )
    parts.append(
        f'<polygon points="{axis_x-46},{y_px:.1f} {axis_x-56},{y_px-5:.1f} '
        f'{axis_x-56},{y_px+5:.1f}" fill="var(--paper)"/>'
    )
    parts.append(
        f'<rect x="{axis_x+30}" y="{y_px-13:.1f}" width="96" height="26" rx="2" '
        f'fill="var(--ink)" stroke="var(--paper)" stroke-width="1"/>'
    )
    parts.append(
        f'<text x="{axis_x+78}" y="{y_px+5:.1f}" text-anchor="middle" '
        f'class="lad-price">{price:,.2f}</text>'
    )

    # 目前區域標籤
    parts.append(
        f'<text x="{axis_x-46}" y="{h-10}" class="lad-zone" fill="{zone_c}">{zone}</text>'
    )
    parts.append('</svg>')
    return "\n".join(parts), zone, zone_c


def line_chart(values, labels, w=760, h=180, color="var(--amber)", fill=True):
    """權益曲線／部位歷史。純 SVG，不需要任何圖表函式庫。"""
    if not values or len(values) < 2:
        return ('<div class="empty-chart">紀錄不足，至少需要兩筆決策才能畫圖</div>')

    pad_l, pad_r, pad_t, pad_b = 8, 56, 14, 22
    lo, hi = min(values), max(values)
    if hi == lo:
        hi = lo + max(abs(lo) * 0.01, 0.01)
    iw, ih = w - pad_l - pad_r, h - pad_t - pad_b

    pts = []
    for i, v in enumerate(values):
        x = pad_l + i / (len(values) - 1) * iw
        y = pad_t + (hi - v) / (hi - lo) * ih
        pts.append(f"{x:.1f},{y:.1f}")

    parts = [f'<svg viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg">']

    # 水平參考線
    for frac in (0, 0.5, 1):
        yy = pad_t + frac * ih
        val = hi - frac * (hi - lo)
        parts.append(f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{pad_l+iw}" y2="{yy:.1f}" '
                     f'stroke="var(--grid)" stroke-width="0.5"/>')
        parts.append(f'<text x="{pad_l+iw+8}" y="{yy+3.5:.1f}" class="ch-tick">{val:,.2f}</text>')

    if fill:
        area = f"{pad_l},{pad_t+ih} " + " ".join(pts) + f" {pad_l+iw},{pad_t+ih}"
        parts.append(f'<polygon points="{area}" fill="{color}" opacity="0.12"/>')

    parts.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{color}" '
                 f'stroke-width="1.6" stroke-linejoin="round"/>')

    # 首尾時間標籤
    if labels:
        parts.append(f'<text x="{pad_l}" y="{h-6}" class="ch-tick">{labels[0]}</text>')
        parts.append(f'<text x="{pad_l+iw}" y="{h-6}" text-anchor="end" '
                     f'class="ch-tick">{labels[-1]}</text>')

    parts.append('</svg>')
    return "\n".join(parts)


# ============================================================
# HTML 組裝
# ============================================================
CSS = """
:root{
  --ink:#0B1F2E; --panel:#102B3C; --grid:#1E4157; --annotate:#7FA9C4;
  --paper:#E8F1F6; --amber:#F2B138; --mint:#4FD1A5; --coral:#E8705F;
}
*{box-sizing:border-box;margin:0;padding:0}
body{
  background:var(--ink); color:var(--paper);
  font-family:'IBM Plex Sans',system-ui,-apple-system,'Noto Sans TC',sans-serif;
  padding:28px 20px 60px; line-height:1.5;
  background-image:linear-gradient(var(--grid) .5px,transparent .5px),
                   linear-gradient(90deg,var(--grid) .5px,transparent .5px);
  background-size:32px 32px; background-position:-1px -1px;
}
.wrap{max-width:1080px;margin:0 auto}
.mono{font-family:'IBM Plex Mono',ui-monospace,'SFMono-Regular',monospace;
      font-variant-numeric:tabular-nums}

header{display:flex;flex-wrap:wrap;gap:14px;align-items:baseline;
       justify-content:space-between;padding-bottom:14px;
       border-bottom:1px solid var(--grid);margin-bottom:24px}
h1{font-family:'Space Grotesk',system-ui,sans-serif;font-size:1.42rem;
   font-weight:600;letter-spacing:.01em}
h1 span{color:var(--annotate);font-weight:400}
.eyebrow{font-size:.66rem;letter-spacing:.18em;text-transform:uppercase;
         color:var(--annotate);display:block;margin-bottom:5px}
.stamp{font-size:.74rem;color:var(--annotate);text-align:right}

.pill{display:inline-block;padding:3px 11px;border:1px solid currentColor;
      border-radius:2px;font-size:.68rem;letter-spacing:.13em;
      text-transform:uppercase;font-weight:500}

.grid-main{display:grid;grid-template-columns:minmax(300px,380px) 1fr;
           gap:18px;margin-bottom:18px}
.panel{background:var(--panel);border:1px solid var(--grid);
       border-radius:3px;padding:18px 20px}
.panel h2{font-family:'Space Grotesk',sans-serif;font-size:.7rem;
          letter-spacing:.16em;text-transform:uppercase;
          color:var(--annotate);font-weight:500;margin-bottom:14px}

.lad-label{font-size:9.5px;fill:var(--annotate);letter-spacing:.06em;
           font-family:'IBM Plex Sans',sans-serif}
.lad-val{font-size:10.5px;fill:var(--annotate);
         font-family:'IBM Plex Mono',monospace}
.lad-price{font-size:12.5px;fill:var(--paper);font-weight:600;
           font-family:'IBM Plex Mono',monospace}
.lad-zone{font-size:11px;letter-spacing:.14em;font-weight:600;
          font-family:'IBM Plex Sans',sans-serif}

.readout{display:flex;justify-content:space-between;align-items:baseline;
         padding:9px 0;border-bottom:1px dotted var(--grid)}
.readout:last-child{border-bottom:none}
.readout .k{font-size:.78rem;color:var(--annotate)}
.readout .v{font-size:1.02rem;font-weight:500}

.bar{height:7px;background:var(--grid);border-radius:1px;overflow:hidden;margin-top:9px}
.bar>i{display:block;height:100%;background:var(--amber)}
.bar.ghost>i{background:var(--annotate);opacity:.5}

.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(148px,1fr));
       gap:1px;background:var(--grid);border:1px solid var(--grid);
       border-radius:3px;margin-bottom:18px;overflow:hidden}
.stat{background:var(--panel);padding:14px 16px}
.stat .k{font-size:.64rem;letter-spacing:.13em;text-transform:uppercase;
         color:var(--annotate);margin-bottom:5px}
.stat .v{font-size:1.28rem;font-weight:600}
.stat .sub{font-size:.7rem;color:var(--annotate);margin-top:2px}

.pos{color:var(--mint)} .neg{color:var(--coral)} .amb{color:var(--amber)}

.ch-tick{font-size:9.5px;fill:var(--annotate);
         font-family:'IBM Plex Mono',monospace}
.empty-chart{padding:34px 0;text-align:center;color:var(--annotate);font-size:.82rem}

table{width:100%;border-collapse:collapse;font-size:.79rem}
.tbl-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch}
.tbl-wrap table{min-width:640px}
th{text-align:left;font-size:.63rem;letter-spacing:.13em;text-transform:uppercase;
   color:var(--annotate);font-weight:500;padding:0 10px 9px 0;
   border-bottom:1px solid var(--grid)}
td{padding:9px 10px 9px 0;border-bottom:1px dotted var(--grid)}
td.num{font-family:'IBM Plex Mono',monospace;font-variant-numeric:tabular-nums}
tr:last-child td{border-bottom:none}

.tag{font-size:.63rem;letter-spacing:.08em;padding:2px 7px;border-radius:2px;
     border:1px solid currentColor}
.note{margin-top:22px;font-size:.76rem;color:var(--annotate);line-height:1.75}
.empty-state{text-align:center;padding:58px 20px}
.empty-state h2{border:none;font-size:1rem;letter-spacing:0;text-transform:none;
                color:var(--paper);margin-bottom:10px}
.empty-state code{background:var(--panel);padding:3px 8px;border-radius:2px;
                  font-family:'IBM Plex Mono',monospace;font-size:.82rem}
@media (max-width:820px){.grid-main{grid-template-columns:1fr}}
"""

HEAD = """<!doctype html>
<html lang="zh-Hant"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>模擬倉儀表板 · ETH/USDT</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600&family=Noto+Sans+TC:wght@400;500&display=swap" rel="stylesheet">
<style>%s</style>
</head><body><div class="wrap">
"""


def cost_basis_from_log(log):
    """
    從決策紀錄回推「持有單位」與「成本基礎」。

    為什麼不直接存在 state 裡？
      因為加減碼會讓平均成本變動：買入時累加成本，
      部分賣出時要按比例攤銷剩餘成本，全部賣出則歸零。
      決策紀錄裡已經有每一筆的成交價與成交金額，
      直接從紀錄重建，就不需要在 state 裡多維護一份可能對不上的資料。

    註：這裡的成本不含手續費（紀錄檔沒有逐筆費用），
        所以平均成本會略低於實際，差距約 0.1%。
    """
    cost, units = 0.0, 0.0

    for _, r in log.iterrows():
        try:
            traded = float(r.get("traded_usdt", 0) or 0)
            price = float(r.get("exec_price", 0) or 0)
        except (TypeError, ValueError):
            continue
        if traded == 0 or price <= 0:
            continue

        d_units = traded / price
        if traded > 0:
            cost += traded                       # 買入：累加成本
        elif units > 1e-12:
            sold = min(abs(d_units) / units, 1.0)
            cost *= (1 - sold)                   # 賣出：按比例攤銷
        units += d_units

        if units < 1e-12:                        # 出清後歸零
            units, cost = 0.0, 0.0

    return cost, units


def tag_style(action):
    if action in ("ENTRY", "REBALANCE_UP"):
        return "pos"
    if action in ("EXIT", "REBALANCE_DOWN"):
        return "neg"
    return "amb"


def build_html(state, log, live_price):
    now = datetime.now(timezone.utc)
    html = [HEAD % CSS]

    # ---------- 空狀態 ----------
    if state is None or log is None:
        html.append(f"""
<header>
  <div><span class="eyebrow">Paper Trading</span>
       <h1>{SYMBOL} <span>· 趨勢濾網 + 波動率目標</span></h1></div>
  <div class="stamp mono">{now:%Y-%m-%d %H:%M} UTC</div>
</header>
<div class="panel empty-state">
  <h2>還沒有資料</h2>
  <p style="color:var(--annotate);font-size:.85rem">
    執行 <code>python live_engine.py</code> 產生第一筆決策紀錄後，回來重新產生這份儀表板。
  </p>
</div></div></body></html>""")
        return "".join(html)

    last = log.iloc[-1]
    price = live_price if live_price else float(last["signal_price"])
    ma = float(last["ma"])
    upper, lower = ma * (1 + BUFFER), ma * (1 - BUFFER)
    vol = float(last["vol"])
    target = float(last["target_frac"])

    units = float(state.get("units", 0))
    cash = float(state.get("cash", 0))
    equity = cash + units * price
    pnl = (equity / INITIAL_CAPITAL - 1) * 100
    cur_frac = (units * price / equity) if equity else 0.0

    started = state.get("started_at")
    days = (now - datetime.fromisoformat(started)).days if started else 0

    ladder_svg, zone, zone_c = signal_ladder(price, ma, upper, lower)
    in_pos = units > 1e-9
    pill_c = "var(--mint)" if in_pos else "var(--annotate)"
    pill_t = "持倉中" if in_pos else "空手"

    # 距離門檻多遠
    if price > upper:
        dist = f"高於進場門檻 {(price/upper-1)*100:.2f}%"
    elif price < lower:
        dist = f"低於出場門檻 {(1-price/lower)*100:.2f}%"
    else:
        dist = (f"距進場門檻 {(upper/price-1)*100:.2f}% · "
                f"距出場門檻 {(1-lower/price)*100:.2f}%")

    # ---- 持倉明細：平均成本與未實現損益 ----
    cost_basis, _ = cost_basis_from_log(log)
    market_value = units * price

    if units > 1e-9 and cost_basis > 0:
        avg_cost = cost_basis / units
        unreal_usdt = market_value - cost_basis
        unreal_pct = (price / avg_cost - 1) * 100
        avg_cost_s = f"{avg_cost:,.2f}"
        unreal_s = f"{unreal_pct:+.2f}%"
        unreal_sub = f"{unreal_usdt:+,.2f} USDT"
        unreal_cls = "pos" if unreal_pct >= 0 else "neg"
    else:
        avg_cost_s, unreal_s, unreal_sub, unreal_cls = "—", "—", "空手", ""

    html.append(f"""
<header>
  <div><span class="eyebrow">Paper Trading · KuCoin</span>
       <h1>{SYMBOL} <span>· 趨勢濾網 + 波動率目標</span></h1></div>
  <div class="stamp">
    <span class="pill" style="color:{pill_c}">{pill_t}</span><br>
    <span class="mono">{now:%Y-%m-%d %H:%M} UTC</span>
  </div>
</header>

<div class="grid-main">
  <div class="panel">
    <h2>訊號階梯</h2>
    {ladder_svg}
    <p style="font-size:.76rem;color:var(--annotate);margin-top:10px">{dist}</p>
  </div>

  <div class="panel">
    <h2>波動率 → 目標部位</h2>
    <div class="readout"><span class="k">近 30 日年化波動率</span>
      <span class="v mono">{vol:.1%}</span></div>
    <div class="readout"><span class="k">目標波動率（固定）</span>
      <span class="v mono" style="color:var(--annotate)">{TARGET_VOL:.0%}</span></div>
    <div class="readout"><span class="k">計算出的目標部位</span>
      <span class="v mono amb">{target:.1%}</span></div>
    <div class="bar ghost"><i style="width:{min(target,1)*100:.1f}%"></i></div>
    <div class="readout" style="margin-top:14px"><span class="k">實際持有部位</span>
      <span class="v mono">{cur_frac:.1%}</span></div>
    <div class="bar"><i style="width:{min(cur_frac,1)*100:.1f}%"></i></div>
    <div class="readout" style="margin-top:16px"><span class="k">最近動作</span>
      <span class="v mono" style="font-size:.9rem">{last['action']}</span></div>
    <div class="readout"><span class="k">最近處理的 K 線</span>
      <span class="v mono" style="font-size:.82rem">{last['candle']}</span></div>
  </div>
</div>

<div class="panel" style="margin-bottom:18px">
  <h2>持倉明細</h2>
  <div class="stats" style="margin:0;border:none">
    <div class="stat"><div class="k">持有單位</div>
      <div class="v mono">{units:.6f}</div><div class="sub">ETH</div></div>
    <div class="stat"><div class="k">平均成本</div>
      <div class="v mono">{avg_cost_s}</div><div class="sub">USDT / ETH</div></div>
    <div class="stat"><div class="k">現價</div>
      <div class="v mono">{price:,.2f}</div><div class="sub">USDT / ETH</div></div>
    <div class="stat"><div class="k">未實現損益</div>
      <div class="v mono {unreal_cls}">{unreal_s}</div>
      <div class="sub">{unreal_sub}</div></div>
    <div class="stat"><div class="k">持倉市值</div>
      <div class="v mono">{market_value:,.2f}</div><div class="sub">USDT</div></div>
    <div class="stat"><div class="k">現金</div>
      <div class="v mono">{cash:,.2f}</div><div class="sub">USDT</div></div>
  </div>
  <p class="note" style="margin-top:12px">
    平均成本由決策紀錄回推（加減碼會攤薄成本），未計入手續費，實際約高 0.1%。
  </p>
</div>

<div class="stats">
  <div class="stat"><div class="k">權益</div>
    <div class="v mono">{equity:,.2f}</div><div class="sub">USDT</div></div>
  <div class="stat"><div class="k">損益</div>
    <div class="v mono {'pos' if pnl>=0 else 'neg'}">{pnl:+.2f}%</div>
    <div class="sub">起始 {INITIAL_CAPITAL:,.0f}</div></div>
  <div class="stat"><div class="k">已運行</div>
    <div class="v mono">{days}</div><div class="sub">天</div></div>
  <div class="stat"><div class="k">進出場</div>
    <div class="v mono">{state.get('trades',0)}</div>
    <div class="sub">再平衡 {state.get('rebalances',0)} 次</div></div>
  <div class="stat"><div class="k">累計手續費</div>
    <div class="v mono">{state.get('fees_paid',0):.4f}</div><div class="sub">USDT</div></div>
  <div class="stat"><div class="k">決策紀錄</div>
    <div class="v mono">{len(log)}</div><div class="sub">筆</div></div>
</div>
""")

    # ---------- 圖表 ----------
    eq = log["equity"].astype(float).tolist()
    fr = (log["current_frac"].astype(float) * 100).tolist()
    lbl = [str(c)[:10] for c in log["candle"].tolist()]

    html.append(f"""
<div class="panel" style="margin-bottom:18px">
  <h2>權益曲線 · USDT</h2>
  {line_chart(eq, lbl)}
</div>
<div class="panel" style="margin-bottom:18px">
  <h2>部位比例 · %</h2>
  {line_chart(fr, lbl, color="var(--mint)")}
</div>
""")

    # ---------- 滑價 ----------
    if "slippage_bps" in log.columns:
        s = log["slippage_bps"].astype(float)
        html.append(f"""
<div class="panel" style="margin-bottom:18px">
  <h2>實測滑價 · 訊號價與成交價的落差</h2>
  <div class="stats" style="margin:0;border:none">
    <div class="stat"><div class="k">平均</div>
      <div class="v mono">{s.mean():+.2f}</div><div class="sub">bps</div></div>
    <div class="stat"><div class="k">絕對值中位數</div>
      <div class="v mono">{s.abs().median():.2f}</div><div class="sub">bps</div></div>
    <div class="stat"><div class="k">最大</div>
      <div class="v mono">{s.abs().max():.2f}</div><div class="sub">bps</div></div>
    <div class="stat"><div class="k">回測假設</div>
      <div class="v mono" style="color:var(--annotate)">10.00</div><div class="sub">bps</div></div>
  </div>
  <p class="note" style="margin-top:12px">
    實測值若持續低於 10 bps，代表回測的成本假設偏保守，實際結果會比回測好一些。
  </p>
</div>
""")

    # ---------- 決策紀錄 ----------
    rows = []
    for _, r in log.tail(14).iloc[::-1].iterrows():
        try:
            ex_p = f"{float(r['exec_price']):,.2f}"
            slip = f"{float(r['slippage_bps']):+.1f}"
        except (KeyError, TypeError, ValueError):
            ex_p, slip = "—", "—"

        traded = float(r.get("traded_usdt", 0) or 0)
        traded_s = f"{traded:+,.2f}" if traded else "—"
        traded_cls = "pos" if traded > 0 else ("neg" if traded < 0 else "")

        u = float(r.get("units", 0) or 0)

        rows.append(f"""<tr>
  <td class="num">{r['candle']}</td>
  <td><span class="tag {tag_style(r['action'])}">{r['action']}</span></td>
  <td class="num">{float(r['signal_price']):,.2f}</td>
  <td class="num">{ex_p}</td>
  <td class="num">{slip}</td>
  <td class="num {traded_cls}">{traded_s}</td>
  <td class="num">{float(r['current_frac'])*100:.1f}%</td>
  <td class="num">{u:.6f}</td>
  <td class="num">{float(r['equity']):,.2f}</td>
</tr>""")

    html.append(f"""
<div class="panel">
  <h2>決策紀錄 · 最近 14 筆</h2>
  <div class="tbl-wrap">
  <table>
    <thead><tr><th>K 線</th><th>動作</th><th>訊號價</th><th>成交價</th>
    <th>滑價 bps</th><th>成交額</th><th>部位</th><th>持有單位</th><th>權益</th></tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
  </div>
</div>

<p class="note">
  大部分時候這裡只會出現 HOLD_CASH 或 HOLD_POSITION —— 這個策略一年只動 2~3 次，
  沒有動作才是常態。<br>
  資料為模擬成交，非真實下單。重新產生請執行 <code style="color:var(--paper)">python dashboard.py</code>。
</p>
</div></body></html>""")

    return "".join(html)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-fetch", action="store_true", help="不連網抓即時價")
    ap.add_argument("--open", action="store_true", help="產生後開啟瀏覽器")
    args = ap.parse_args()

    state, log, price = load_all(fetch_live=not args.no_fetch)
    html = build_html(state, log, price)

    with open(OUT_FILE, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"✓ 已產生 {OUT_FILE}")
    if state is None or log is None:
        print("  （目前還沒有資料，先執行 python live_engine.py）")
    else:
        print(f"  {len(log)} 筆決策紀錄"
              + (f"，即時價 {price:,.2f}" if price else "，未抓即時價"))

    if args.open:
        webbrowser.open("file://" + os.path.abspath(OUT_FILE))


if __name__ == "__main__":
    main()
