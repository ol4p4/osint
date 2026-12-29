#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json, os, re, sys
from pathlib import Path
from datetime import datetime, timezone, timedelta


def safe_json(obj):
    """把对象序列化成可安全嵌入 <script> 的 JSON。

    json.dumps 不会转义 "</"，外部 RSS 文本一旦包含 "</script>"，
    浏览器会提前闭合脚本块，后面的内容会被当成 HTML/JS 执行。
    "<\\/" 是合法 JSON 转义，json.loads 仍能正确解析。
    """
    s = json.dumps(obj, ensure_ascii=False)
    return (s.replace("</", "<\\/")
             .replace("\u2028", "\\u2028")
             .replace("\u2029", "\\u2029"))


def _resolve_root():
    """解析项目根目录（2026-10-10）。

    本地默认 D:\\osint；云端 CI 用 OSINT_ROOT 指向 checkout 目录。
    环境变量来自外部输入，必须先校验再用（禁止 `..` 片段、必须是绝对路径），
    否则构成路径穿越面。校验失败退回默认根，绝不据此访问任意路径。
    """
    default = r"D:\osint"
    raw = (os.environ.get("OSINT_ROOT") or "").strip()
    if not raw:
        return Path(default)
    if ".." in raw.replace("\\", "/").split("/"):
        return Path(default)
    p = Path(raw)
    if not p.is_absolute():
        return Path(default)
    return p


_ROOT = _resolve_root()
_DATA = _ROOT / "data"
CLOUD_MODE = os.environ.get("OSINT_CLOUD", "").strip() in ("1", "true", "yes", "on")

DATA_FILE = _DATA / "dashboard_data.json"
HYP_FILE = _DATA / "hypotheses" / "active_hypotheses.json"
# 输出路径可覆盖（2026-10-10）：云端 CI 产物要落在 Pages 用的 dist/ 目录，
# 不覆盖仓库里的本地产物。为空时写回默认位置（本地行为不变）。
# 同 _resolve_root：环境变量属外部输入，先校验（禁 `..`）再用。
_HTML_OUT = (os.environ.get("OSINT_HTML_OUT") or "").strip()
if _HTML_OUT and ".." not in _HTML_OUT.replace("\\", "/").split("/"):
    _out = Path(_HTML_OUT)
    HTML_FILE = _out if _out.is_absolute() else (Path.cwd() / _out)
else:
    HTML_FILE = _DATA / "interactive_dashboard.html"

with open(DATA_FILE, "r", encoding="utf-8") as f:
    data = json.load(f)

intel = data.get("intelligence", [])
generated_at = data.get("generated_at", datetime.now(timezone(timedelta(hours=8))).isoformat())

hyps = []
try:
    with open(HYP_FILE, "r", encoding="utf-8") as f:
        hyps = json.load(f)
except:
    pass

# 云端瘦身（2026-10-10）：evidence_log 面板**零引用**（实测 JS 里 0 次），
# 但单节点可达 1MB，全树合计 12.9MB——占面板 1/3 体积却无人消费。
# 云端只读看板剔除该字段（本地保留，本地有 ACH 调试需要）。
if CLOUD_MODE:
    for _h in hyps:
        _h.pop("evidence_log", None)

# 指标 AI 判定合并（tools/assess_indicators.py 产出，展示层）：
# 按 (hyp_id, indicator) 把判定结果挂到对应指标上。**不改 confidence**——
# 只让面板显示"AI 判定：尚未到期/命中/未达"及其依据。必须在 h_json 之前执行。
ASSESS_FILE = _DATA / "indicator_assessments.json"
try:
    _ad = json.loads(ASSESS_FILE.read_text(encoding="utf-8"))
    _assess_map = {(i.get("hyp_id"), i.get("indicator")): i for i in (_ad.get("items") or [])
                   if i.get("hyp_id") and i.get("indicator")}
    if _assess_map:
        for _h in hyps:
            for _ind in (_h.get("indicators") or []):
                _m = _assess_map.get((_h.get("id"), _ind.get("name")))
                if _m:
                    _ind["ai_assessment"] = {"verdict": _m.get("verdict"),
                                             "reason": _m.get("reason"),
                                             "assessed_at": _m.get("assessed_at")}
except Exception:
    pass

# ACH 矩阵数据（周循环产出，不存在时面板不显示）
ACH_FILE = _DATA / "hypotheses" / "ach_matrix.json"
ach_data = None
try:
    with open(ACH_FILE, "r", encoding="utf-8") as f:
        ach_data = json.load(f)
except:
    pass

# 云端瘦身：ACH 的 evidence 数组（7166 条 / 6.9MB）面板同样**从不读取**——
# 实测 JS 只用 ACH_DATA.scoring 与 ACH_DATA.hypotheses。剔除后 6.9MB → ~0.2MB。
if CLOUD_MODE and isinstance(ach_data, dict):
    ach_data = {k: v for k, v in ach_data.items() if k != "evidence"}

by_id = {h["id"]: h for h in hyps}
major_ids = [h["id"] for h in hyps if h.get("level") == "major"]
major_ids.sort(key=lambda x: by_id.get(x, {}).get("confidence", 0), reverse=True)

h_json = safe_json(hyps)
m_json = safe_json(major_ids)
mega_ids = [h["id"] for h in hyps if h.get("level") == "mega"]
mega_json = safe_json(mega_ids)
i_json = safe_json(intel)
# 24h 高分榜（rebuild_data 产出，供右栏"24h 重要情报"；老数据无该字段时为空数组）
intel_top = data.get("intel_top", []) or []
itop_json = safe_json(intel_top)
ach_json = safe_json(ach_data) if ach_data else "null"

# 宏观指标数据（fetch_macro_indicators.py 产出）
MACRO_FILE = _DATA / "macro_indicators.json"
macro_data = None
try:
    with open(MACRO_FILE, "r", encoding="utf-8") as f:
        macro_data = json.load(f)
except:
    pass
macro_json = safe_json(macro_data) if macro_data else "null"

# 失业率历史时间序列
UNRATE_FILE = _DATA / "cn_unemployment_history.json"
unrate_data = None
try:
    with open(UNRATE_FILE, "r", encoding="utf-8") as f:
        unrate_data = json.load(f)
except:
    pass
unrate_json = safe_json(unrate_data) if unrate_data else "null"

# 估值数据 (A 股/港股/美股 PE 面板)
VALUATION_FILE = _DATA / "index_valuation.json"
valuation_data = None
try:
    with open(VALUATION_FILE, "r", encoding="utf-8") as f:
        valuation_data = json.load(f)
except:
    pass
valuation_json = safe_json(valuation_data) if valuation_data else "null"

# 校准数据（local/calibration.py 产出，P0-1：Brier + Murphy 三分解 + 十桶校准曲线）
CALIB_FILE = _DATA / "calibration.json"
calib_data = None
try:
    with open(CALIB_FILE, "r", encoding="utf-8") as f:
        calib_data = json.load(f)
except:
    pass
calib_json = safe_json(calib_data) if calib_data else "null"

# 验证结果明细（P1-4 高确信翻车高亮：resolutions.jsonl → hyp_id 索引）
RESOLUTIONS_FILE = _DATA / "hypotheses" / "resolutions.jsonl"
resolutions_map = {}
try:
    for _line in RESOLUTIONS_FILE.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line:
            _e = json.loads(_line)
            if _e.get("hyp_id"):
                resolutions_map[_e["hyp_id"]] = _e   # 同 id 取最后一条
except Exception:
    pass
resolutions_json = safe_json(resolutions_map) if resolutions_map else "{}"

# 主题: 从 config.yaml 读, 用户可点右上角 toggle 切换
THEME = "dark"
try:
    import yaml as _y
    _cfg = _y.safe_load((_ROOT / "config.yaml").read_text(encoding="utf-8"))
    THEME = ((_cfg or {}).get("output", {}).get("dashboard", {}).get("theme", "dark") or "dark").lower()
except Exception as _e:
    # 回归测试在临时目录跑 gen_dashboard，config.yaml 不在 _ROOT 下属预期，静默降级
    if (_ROOT / "config.yaml").exists():
        print("[WARN] config.yaml theme read failed, fallback dark:", _e)
if THEME not in ("dark", "light"):
    THEME = "dark"

now = datetime.now(timezone(timedelta(hours=8))).isoformat()

# Build HTML as list of parts
parts = []
parts.append('''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>参谋系统</title>
<link rel="preconnect" href="https://fonts.loli.net">
<link href="https://fonts.loli.net/css2?family=JetBrains+Mono:wght@400;600;700&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{
  --bg:#ffffff;--bg-subtle:#f8f9fa;--bg-muted:#f1f3f5;
  --border:#e5e7eb;--border-hover:#d1d5db;
  --accent:#2563eb;--accent-light:#eff6ff;
  --text:#111827;--text-secondary:#6b7280;--text-muted:#9ca3af;
  --success:#16a34a;--danger:#dc2626;--warning:#d97706;
  --shadow-sm:0 1px 2px rgba(0,0,0,.05);
  --shadow:0 1px 3px rgba(0,0,0,.1),0 1px 2px rgba(0,0,0,.06);
  --shadow-md:0 4px 6px rgba(0,0,0,.07),0 2px 4px rgba(0,0,0,.06);
}
body.dark{
  --bg:#0f172a;--bg-subtle:#1e293b;--bg-muted:#334155;
  --border:#334155;--border-hover:#475569;
  --accent:#60a5fa;--accent-light:#1e3a8a;
  --text:#f1f5f9;--text-secondary:#94a3b8;--text-muted:#64748b;
  --shadow-sm:0 1px 2px rgba(0,0,0,.3);
  --shadow:0 1px 3px rgba(0,0,0,.4),0 1px 2px rgba(0,0,0,.3);
  --shadow-md:0 4px 6px rgba(0,0,0,.4),0 2px 4px rgba(0,0,0,.3);
}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:"Inter",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:var(--bg-subtle);color:var(--text);-webkit-font-smoothing:antialiased;line-height:1.5}

/* ===== Layout ===== */
.container{max-width:1400px;margin:0 auto;padding:20px 24px 80px}
.section{background:var(--bg);border:1px solid var(--border);border-radius:8px;padding:20px;margin-bottom:16px;box-shadow:var(--shadow-sm)}
.section-header{display:flex;align-items:center;justify-content:space-between;margin-bottom:16px;gap:12px;flex-wrap:wrap}
.section-title{font-family:"JetBrains Mono",monospace;font-size:13px;font-weight:600;color:var(--text-secondary);letter-spacing:.5px;text-transform:uppercase}
.section-subtitle{font-size:11px;color:var(--text-muted);margin-top:2px}

/* ===== Header ===== */
.header{display:flex;align-items:center;justify-content:space-between;padding:16px 0;margin-bottom:4px}
.header h1{font-size:20px;font-weight:700;color:var(--text);letter-spacing:-.3px}
.header h1 span{color:var(--accent)}
.header-meta{font-size:11px;color:var(--text-muted);font-family:"JetBrains Mono",monospace}
.header-updated{font-size:11px;color:var(--text-secondary);font-family:"JetBrains Mono",monospace;background:var(--bg-subtle);padding:6px 12px;border-radius:6px;border:1px solid var(--border);cursor:help}

/* ===== KPI Bar ===== */
.kpi-bar{display:grid;grid-template-columns:1fr 340px;gap:16px}
.kpi-bar-3col{grid-template-columns:1fr 240px 320px}
@media(max-width:1400px){.kpi-bar-3col{grid-template-columns:1fr 1fr}.kpi-ach{grid-column:1/-1;border-left:0;border-top:1px solid var(--border);padding-left:0;padding-top:12px}}
@media(max-width:900px){.kpi-bar,.kpi-bar-3col{grid-template-columns:1fr}}
#valuationChart{min-height:240px}
.valuation-grid{display:flex;flex-direction:column;gap:6px}
.valuation-card{padding:8px 10px;border:1px solid var(--border);border-radius:6px;background:var(--bg);font-size:11px}
.valuation-card .v-name{font-size:10px;color:var(--text-secondary);margin-bottom:2px}
.valuation-card .v-val{font-size:14px;font-weight:600;font-family:"JetBrains Mono",monospace}
.valuation-card .v-pct{font-size:9px;font-family:"JetBrains Mono",monospace;margin-top:2px}
.valuation-card .v-bar{height:4px;background:var(--bg-muted);border-radius:99px;margin-top:4px;overflow:hidden}
.valuation-card .v-bar span{display:block;height:100%;border-radius:99px}
.v-low{color:var(--success)}.v-mid{color:var(--warning)}.v-high{color:var(--danger)}
.kpi-valuation{border-left:1px solid var(--border);padding-left:16px}
@media(max-width:900px){.kpi-valuation{border-left:0;border-top:1px solid var(--border);padding-left:0;padding-top:16px}}
.kpi-macro{min-width:0}
.kpi-ach{border-left:1px solid var(--border);padding-left:16px}
@media(max-width:900px){.kpi-ach{border-left:0;border-top:1px solid var(--border);padding-left:0;padding-top:16px}}
/* Calibration panel (P0-1) */
.calib-stats{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px}
.calib-stat{padding:8px 12px;border:1px solid var(--border);border-radius:6px;background:var(--bg)}
.calib-stat b{display:block;font-size:16px;font-family:"JetBrains Mono",monospace}
.calib-stat span{font-size:9px;color:var(--text-muted)}
.calib-bins{display:flex;gap:6px;align-items:stretch}
.calib-bin{flex:1;display:flex;flex-direction:column}
.calib-bin-bar{width:100%;height:80px;display:flex;align-items:flex-end;background:var(--bg-muted);border-radius:4px;overflow:hidden}
.calib-bin-bar span{display:block;width:100%}
.calib-bin-lab{font-size:9px;color:var(--text-secondary);margin-top:4px;font-family:"JetBrains Mono",monospace;text-align:center}
.calib-bin-val{font-size:8px;color:var(--text-muted);text-align:center;line-height:1.4}
@media(max-width:900px){.calib-bins{flex-wrap:wrap}.calib-bin{min-width:48px}}

/* Macro grid inside KPI */
.macro-grid{display:grid;grid-template-columns:repeat(5,1fr);gap:8px}
@media(max-width:1100px){.macro-grid{grid-template-columns:repeat(3,1fr)}}
@media(max-width:600px){.macro-grid{grid-template-columns:repeat(2,1fr)}}
.macro-cell{padding:10px;border:1px solid var(--border);border-radius:6px;background:var(--bg);font-size:11px;transition:box-shadow .15s}
.macro-cell:hover{box-shadow:var(--shadow)}
.macro-cell .cat{font-size:9px;color:var(--text-muted);text-transform:uppercase;letter-spacing:.5px;margin-bottom:4px;font-family:"JetBrains Mono",monospace}
.macro-cell .lab{color:var(--text-secondary);font-size:10px;line-height:1.3;margin-bottom:5px;min-height:24px}
.macro-cell .val{font-size:16px;font-weight:600;color:var(--text);font-family:"JetBrains Mono",monospace}
.macro-cell .meta{font-size:9px;color:var(--text-muted);margin-top:4px;font-family:"JetBrains Mono",monospace}
.macro-cell.stale{opacity:.45}
.macro-cell.stale .val{color:var(--danger)}

/* Mega hypotheses */
.mega-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:14px}
.mega-card{padding:16px;border:1px solid var(--border);border-radius:8px;background:linear-gradient(135deg,var(--bg) 0%,var(--bg-subtle) 100%);transition:box-shadow .15s,border-color .15s;border-left:4px solid #7c3aed}
.mega-card:hover{box-shadow:var(--shadow);border-color:#7c3aed}
.mega-card .mega-level{font-size:9px;color:#7c3aed;text-transform:uppercase;letter-spacing:.5px;margin-bottom:6px;font-family:"JetBrains Mono",monospace;font-weight:700}
.mega-card .mega-title{font-size:15px;font-weight:700;color:var(--text);margin-bottom:6px;line-height:1.3}
.mega-card .mega-rationale{font-size:12px;color:var(--text-secondary);line-height:1.5;margin-bottom:10px}
.mega-card .mega-indicators{margin-top:10px;padding-top:10px;border-top:1px dashed var(--border);font-size:10px}
.mega-card .mega-indicators b{color:var(--text);font-weight:600;display:block;margin-bottom:4px;font-size:10px;text-transform:uppercase;letter-spacing:.5px}
.mega-card .mega-ind{color:var(--text-muted);line-height:1.5;padding:2px 0}
.mega-card .mega-ind b{color:var(--text-secondary);font-weight:500;font-size:10px;display:inline;margin:0;text-transform:none;letter-spacing:0}
.mega-card .mega-conf{font-size:24px;font-weight:700;color:#7c3aed;font-family:"JetBrains Mono",monospace;float:right;line-height:1}

/* Trend section */
.trend-legend{display:flex;flex-wrap:wrap;gap:12px 18px;margin-top:12px;font-size:11px;color:var(--text-secondary)}
.legend-item{display:flex;align-items:center;gap:6px}
.legend-item i{width:10px;height:10px;display:inline-block;border-radius:2px}
.trend-note{font-size:10px;color:var(--text-muted);margin-top:8px;line-height:1.4}
#unrateChart{width:100%!important;max-height:280px}

/* ACH ranking inside KPI */
.ach-title{font-size:12px;font-weight:600;color:var(--text-secondary);margin-bottom:10px;font-family:"JetBrains Mono",monospace;letter-spacing:.3px}
.ach-rank{display:flex;align-items:center;gap:10px;padding:8px 10px;margin-bottom:5px;border:1px solid var(--border);border-radius:6px;cursor:pointer;transition:all .15s;background:var(--bg)}
.ach-rank:hover{border-color:var(--accent);box-shadow:var(--shadow)}
.ach-rank .rank-num{font-family:"JetBrains Mono",monospace;font-size:15px;font-weight:800;color:var(--text-muted);min-width:24px;text-align:center}
.ach-rank .rank-num.top{color:var(--accent)}
.ach-rank .rank-body{flex:1;min-width:0}
.ach-rank .rank-title{font-size:11px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:500}
.ach-rank .rank-meta{font-size:9px;color:var(--text-muted);margin-top:2px;font-family:"JetBrains Mono",monospace}
.ach-rank .rank-score{font-family:"JetBrains Mono",monospace;font-size:13px;font-weight:700;min-width:44px;text-align:right}
.ach-rank.ach-none{opacity:.72;border-style:dashed}
.rel-badge{display:inline-block;margin-left:6px;padding:1px 5px;border-radius:4px;font-size:9px;font-weight:600;vertical-align:middle}
.rel-badge.rel-warn{background:#fef3c7;color:#b45309;border:1px solid #fcd34d}
.rel-badge.rel-dim{background:#f1f5f9;color:#64748b;border:1px solid #cbd5e1}
.ach-rank .rank-score.high{color:var(--success)}
.ach-rank .rank-score.mid{color:var(--warning)}
.ach-rank .rank-score.low{color:var(--danger)}
.ach-bar{height:3px;background:var(--bg-muted);border-radius:99px;margin-top:4px;overflow:hidden}
.ach-bar span{display:block;height:100%;border-radius:99px}

/* ===== Intel Feed ===== */
.section-collapsible{border:1px solid var(--border);border-radius:8px;background:var(--bg);margin-bottom:24px;overflow:hidden}
.section-collapsible>summary{list-style:none;cursor:pointer;padding:14px 18px;display:flex;justify-content:space-between;align-items:center;user-select:none;background:var(--bg-subtle);border-bottom:1px solid transparent;transition:background .15s}
.section-collapsible>summary:hover{background:var(--bg-muted)}
.section-collapsible>summary::-webkit-details-marker{display:none}
.section-collapsible>summary::before{content:"▶";font-size:10px;margin-right:10px;color:var(--text-muted);transition:transform .15s;display:inline-block}
.section-collapsible[open]>summary::before{transform:rotate(90deg)}
.section-collapsible[open]>summary{border-bottom-color:var(--border)}
.section-toggle-hint{font-size:10px;color:var(--text-muted);font-family:"JetBrains Mono",monospace}
.section-body{padding:14px 18px 18px;max-height:600px;overflow-y:auto}
.filter-row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.btn{padding:5px 12px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--text-secondary);cursor:pointer;font-size:11px;font-family:"Inter",sans-serif;transition:all .15s}
.btn:hover{border-color:var(--accent);color:var(--accent)}
.btn.active{background:var(--accent);border-color:var(--accent);color:#fff}
.sort-btns{display:flex;gap:6px}
/* 情报流双栏（2026-10-06）：左=最新消息（时间序），右=24h 重要情报（分数序） */
.intel-cols{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}
@media(max-width:1100px){.intel-cols{grid-template-columns:1fr}}
.intel-col-head{display:flex;align-items:baseline;gap:8px;margin-bottom:8px;padding-bottom:6px;border-bottom:2px solid var(--border);position:sticky;top:0;background:var(--bg);z-index:2}
.intel-col-head h3{font-size:13px;font-weight:700;color:var(--text);margin:0}
.intel-col-head .col-sub{font-size:10px;color:var(--text-muted)}
.intel-col-head .col-count{font-size:10px;color:var(--text-secondary);margin-left:auto;font-family:"JetBrains Mono",monospace}
.item{border:1px solid var(--border);border-radius:6px;padding:12px 14px;margin-bottom:8px;transition:all .15s;background:var(--bg);border-left:3px solid transparent}
.item:hover{border-color:var(--border-hover);border-left-color:var(--accent);box-shadow:var(--shadow-sm)}
.meta-row{display:flex;gap:6px;margin-bottom:5px;flex-wrap:wrap;align-items:center}
.cat{font-size:9px;padding:2px 7px;border-radius:4px;font-weight:600;letter-spacing:.3px}
.cat-macro,.cat-macroeconomics{background:#f3e8ff;color:#7c3aed}
.cat-finance,.cat-金融市场{background:#fef3c7;color:#d97706}
.cat-geopolitics,.cat-地缘政治{background:#fee2e2;color:#dc2626}
.cat-energy,.cat-能源安全{background:#dcfce7;color:#16a34a}
.cat-east_asia,.cat-东亚,.cat-东亚政治经济{background:#ede9fe;color:#7c3aed}
.cat-trade,.cat-贸易,.cat-贸易政策{background:#dbeafe;color:#2563eb}
.cat-tech,.cat-科技,.cat-科技产业{background:#e0f2fe;color:#0284c7}
.cat-social,.cat-社会{background:#fff7ed;color:#ea580c}
.cat-health,.cat-公共卫生{background:#fce7f3;color:#db2777}
.cat-other{background:#f3f4f6;color:#6b7280}
.badge{font-size:9px;padding:1px 6px;border-radius:4px;background:var(--bg-muted);color:var(--text-muted);font-family:"JetBrains Mono",monospace}
.badge.story{background:rgba(139,92,246,.15);color:#8b5cf6;cursor:pointer}
/* P1-4 高确信翻车高亮 */
.flip-badge{font-size:9px;padding:1px 6px;border-radius:4px;background:rgba(220,38,38,.15);color:#f87171;font-weight:600;border:1px solid rgba(220,38,38,.35);font-family:"JetBrains Mono",monospace}
.flip-badge.flip-high{background:rgba(220,38,38,.3);color:#fecaca;box-shadow:0 0 6px rgba(220,38,38,.45)}
.flip-badge.flip-drop{background:rgba(217,119,6,.15);color:#fbbf24;border-color:rgba(217,119,6,.35)}
.major-card.flip,.small-card.flip{border-color:var(--danger);box-shadow:0 0 8px rgba(220,38,38,.35)}
.rel{font-size:9px;padding:1px 6px;border-radius:4px;margin-left:auto;font-family:"JetBrains Mono",monospace;font-weight:600}
.rel-5{background:#fee2e2;color:#dc2626}
.rel-4{background:#fef3c7;color:#d97706}
.rel-3{background:#dcfce7;color:#16a34a}
.src{font-size:10px;color:var(--text-muted)}
.time-tag{font-size:9px;color:var(--text-muted);background:var(--bg-muted);padding:2px 7px;border-radius:4px;font-family:"JetBrains Mono",monospace}
.item-title{font-size:14px;font-weight:600;color:var(--text);margin-bottom:4px;line-height:1.45}
.item-body{font-size:12px;color:var(--text-secondary);line-height:1.6}
.impact{font-size:11px;color:var(--success);margin-top:6px;padding:5px 10px;background:#f0fdf4;border-radius:4px;border-left:2px solid var(--success)}
.impact.grad{color:var(--accent);background:var(--accent-light);border-left-color:var(--accent)}
.kf{font-size:11px;color:var(--accent);margin-top:5px;padding:5px 10px;background:var(--accent-light);border-radius:4px;border-left:2px solid var(--accent)}
.dims{margin-top:6px;font-size:11px;color:var(--text-secondary)}
.dims summary{cursor:pointer;color:var(--accent);font-weight:500}
.dims-body{margin-top:4px;padding:8px 10px;background:var(--bg-muted);border-radius:4px;line-height:1.7}
.dims-body b{color:var(--text)}
.expand-btn{font-size:10px;padding:3px 10px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text-secondary);cursor:pointer;margin-top:6px;transition:all .15s}
.expand-btn:hover{background:var(--bg-muted);color:var(--text)}
.orig{display:none;font-size:11px;color:var(--text-muted);margin-top:8px;padding:10px;background:var(--bg-muted);border:1px solid var(--border);border-radius:4px;white-space:pre-wrap;max-height:200px;overflow-y:auto;font-family:"JetBrains Mono",monospace}

/* ===== Hypothesis Cockpit ===== */
#hypSearch{width:min(420px,42vw);padding:8px 12px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--text);font-size:12px;transition:border-color .15s}
#hypSearch::placeholder{color:var(--text-muted)}
#hypSearch:focus{outline:none;border-color:var(--accent);box-shadow:0 0 0 3px rgba(37,99,235,.1)}
.major-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px}
.major-card,.medium-card,.small-card{background:var(--bg);border:1px solid var(--border);border-radius:8px;padding:14px 16px;text-align:left;color:var(--text);border-left:3px solid var(--border);transition:all .15s}
.major-card{cursor:pointer;border-left-color:var(--accent)}
.major-card:hover{transform:translateY(-2px);box-shadow:var(--shadow-md);border-color:var(--border-hover);border-left-color:var(--accent)}
.major-card h3{min-height:42px;font-size:15px;font-weight:600;line-height:1.4;margin:8px 0;color:var(--text)}
.major-card p,.medium-card p,.small-card p{min-height:32px;font-size:11px;color:var(--text-secondary);line-height:1.5;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.card-top{display:flex;justify-content:space-between;align-items:center;font-size:9px;color:var(--text-muted)}
.level-pill{padding:2px 8px;border-radius:4px;font-weight:700;font-size:9px;letter-spacing:.3px}
.level-pill{background:#fee2e2;color:#dc2626}
.level-pill.medium{background:#fef3c7;color:#d97706}
.level-pill.small{background:var(--accent-light);color:var(--accent)}
.card-foot{display:flex;justify-content:space-between;gap:6px;margin-top:8px;font-size:9px;color:var(--text-muted)}
.progress{position:relative;height:5px;margin-top:8px;background:var(--bg-muted);border-radius:99px;overflow:hidden}
.progress span{display:block;height:100%;border-radius:99px}
.progress b{position:absolute;right:6px;top:-2px;font-size:9px;font-family:"JetBrains Mono",monospace;color:var(--text);text-shadow:0 0 3px #fff}
.progress-large{height:10px}
.progress-large b{top:-1px;font-size:10px}

/* ===== Modal ===== */
.hyp-modal{position:fixed;inset:0;z-index:999;display:none;padding:24px;background:rgba(0,0,0,.4);backdrop-filter:blur(4px)}
.hyp-modal.open{display:flex;align-items:center;justify-content:center}
.hyp-modal-box{width:min(1300px,97vw);height:min(900px,94vh);overflow:hidden;background:var(--bg);border:1px solid var(--border);border-radius:10px;box-shadow:0 20px 60px rgba(0,0,0,.15)}
.hyp-modal-top{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 16px;border-bottom:1px solid var(--border);background:var(--bg-subtle)}
.breadcrumb{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--text-secondary);overflow:hidden;white-space:nowrap}
.breadcrumb button{padding:5px 10px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--text);cursor:pointer;font-size:11px;transition:all .15s}
.breadcrumb button:hover{border-color:var(--accent);color:var(--accent)}
.breadcrumb b{color:var(--text);font-family:"JetBrains Mono",monospace;font-size:11px}
.modal-close{padding:6px 14px;border:0;border-radius:6px;background:var(--danger);color:white;cursor:pointer;font-size:11px;font-weight:600;transition:opacity .15s}
.modal-close:hover{opacity:.85}
.hyp-modal-columns{display:grid;grid-template-columns:minmax(300px,380px) 1fr;height:calc(100% - 53px)}
.modal-pane{padding:16px;overflow:auto}
.branch-pane{border-left:1px solid var(--border);background:var(--bg-subtle)}
.pane-title{margin:16px 0 9px;color:var(--accent);font-family:"JetBrains Mono",monospace;font-size:11px;font-weight:600;letter-spacing:.5px;text-transform:uppercase}
.modal-pane>.pane-title:first-child{margin-top:0}
.medium-card{width:100%;margin-bottom:8px;cursor:pointer;border-left:3px solid var(--warning)}
.medium-card:hover{border-color:var(--warning)}
.medium-card.selected{border-color:var(--accent);background:var(--accent-light)}
.medium-card h4,.small-card h4{font-size:12px;line-height:1.4;margin:7px 0;color:var(--text);font-weight:600}
.back-btn{width:100%;margin-bottom:12px;padding:8px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--text);cursor:pointer;font-size:11px;transition:all .15s}
.back-btn:hover{border-color:var(--accent);color:var(--accent)}
.detail-hero{padding:14px;border:1px solid var(--border);border-radius:8px;background:var(--bg);border-left:3px solid var(--accent)}
.detail-hero h2{font-size:17px;line-height:1.35;margin:8px 0;font-weight:600}
.detail-hero p{font-size:11px;line-height:1.55;color:var(--text-secondary)}
.meta-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-top:10px;font-size:9px;color:var(--text-secondary);text-align:center;font-family:"JetBrains Mono",monospace}
.meta-grid b{display:block;margin-top:3px;color:var(--text);font-size:10px}
.small-card{margin-bottom:8px;border-left:3px solid var(--accent)}
.indicator{display:grid;gap:3px;margin-top:8px;padding:8px;border:1px solid var(--border);border-radius:6px;background:var(--bg-subtle);font-size:10px;color:var(--text-secondary)}
.indicator b{color:var(--accent);font-size:11px;font-family:"JetBrains Mono",monospace}
.indicator .yes{color:var(--success)}
.indicator .no{color:var(--danger)}
.indicator .muted{color:var(--text-muted)}
.indicator .pending{color:#d97706}
.indicator .src-link{color:var(--accent);text-decoration:none}
.indicator .src-link:hover{text-decoration:underline}
.note{margin-top:8px;padding:8px;border-radius:6px;font-size:10px;line-height:1.45}
.no-note{background:#fef2f2;color:#b91c1c;border-left:2px solid var(--danger)}
.intel-note{background:var(--bg-subtle);color:var(--text-secondary);border-left:2px solid var(--border)}
.empty-tip{padding:16px;border:1px dashed var(--border);border-radius:6px;color:var(--text-muted);text-align:center;font-size:11px}

/* ===== Chat ===== */
#chatFab{position:fixed;right:26px;bottom:26px;width:52px;height:52px;border-radius:50%;background:var(--accent);color:#fff;font-size:22px;display:flex;align-items:center;justify-content:center;cursor:pointer;box-shadow:0 4px 12px rgba(37,99,235,.3);z-index:999;user-select:none;transition:all .2s}
#chatFab:hover{transform:scale(1.08);box-shadow:0 6px 20px rgba(37,99,235,.4)}
#chatPanel{position:fixed;top:0;right:-460px;width:440px;height:100vh;background:var(--bg);border-left:1px solid var(--border);z-index:1000;display:flex;flex-direction:column;transition:right .25s ease;box-shadow:-8px 0 24px rgba(0,0,0,.1)}
#chatPanel.open{right:0}
.chat-head{padding:12px 16px;background:var(--bg-subtle);border-bottom:1px solid var(--border);color:var(--text);font-size:13px;font-weight:600;display:flex;justify-content:space-between;align-items:center}
.chat-head button{background:none;border:none;color:var(--text-muted);font-size:16px;cursor:pointer}
.chat-msgs{flex:1;overflow-y:auto;padding:14px;display:flex;flex-direction:column;gap:10px}
.chat-msg{max-width:88%;padding:10px 14px;border-radius:8px;font-size:12.5px;line-height:1.65;white-space:pre-wrap;word-break:break-word}
.chat-msg.user{align-self:flex-end;background:var(--accent);color:#fff;border-bottom-right-radius:2px}
.chat-msg.ai{align-self:flex-start;background:var(--bg-subtle);color:var(--text);border:1px solid var(--border);border-bottom-left-radius:2px}
.chat-msg.typing{color:var(--text-muted);font-style:italic}
.chat-input-row{display:flex;gap:8px;padding:12px;border-top:1px solid var(--border);background:var(--bg-subtle)}
.chat-input-row textarea{flex:1;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:8px;font-size:12.5px;resize:none;font-family:inherit}
.chat-input-row textarea:focus{outline:none;border-color:var(--accent)}
.chat-input-row button{background:var(--accent);color:#fff;border:none;border-radius:6px;padding:0 16px;cursor:pointer;font-size:12px;font-weight:600;transition:opacity .15s}
.chat-input-row button:hover{opacity:.85}

/* ===== Responsive ===== */
@media(max-width:850px){.header{flex-direction:column;align-items:flex-start}#hypSearch{width:100%}.hyp-modal{padding:8px}.hyp-modal-box{height:96vh}.hyp-modal-columns{grid-template-columns:1fr;height:calc(100% - 53px)}.branch-pane{border-left:0;border-top:1px solid var(--border)}.meta-grid{grid-template-columns:repeat(2,1fr)}.kpi-bar{grid-template-columns:1fr}.kpi-ach{border-left:0;border-top:1px solid var(--border);padding-left:0;padding-top:16px}}

/* ===== 终端风覆盖层（2026-10-10）=====
   动机：原界面 emoji 密集（固定文案 23 个）、品类色 10 种高饱和、渐变 + 大圆角，
   视觉噪音压过信息本身，读起来像 AI 生成的展示页而非工作台。
   本层统一为「灰阶为主 + 单一强调色 + 细线 + 小圆角 + 紧凑行高」。
   放在最末以覆盖上方规则；**删掉本块即可完全还原**（不动上方任何定义）。 */
:root{
  --bg:#ffffff;--bg-subtle:#f7f7f8;--bg-muted:#eeeef0;
  --border:#e2e2e6;--border-hover:#c8c8cf;
  --accent:#3a5bd9;--accent-light:#eef1fb;
  --text:#17171a;--text-secondary:#4b4b54;--text-muted:#85858e;
  --success:#15803d;--danger:#b42318;--warning:#a15c07;
}
body.dark{
  --bg:#101013;--bg-subtle:#16161a;--bg-muted:#222228;
  --border:#28282f;--border-hover:#3a3a43;
  --accent:#8aa4ff;--accent-light:#1a2133;
  --text:#e6e6e9;--text-secondary:#9d9da6;--text-muted:#67676f;
  --success:#4ade80;--danger:#f87171;--warning:#fbbf24;
}
/* 密度：容器更宽、间距减半、圆角收窄（终端感来自紧凑而非装饰） */
.container{max-width:1680px;padding:10px 14px 40px}
.section{padding:12px 14px;margin-bottom:8px;border-radius:3px;box-shadow:none}
.section-header{margin-bottom:8px}
.section-title{font-size:11px;letter-spacing:.3px}
.section-subtitle{font-size:10px}
.header{padding:8px 0;margin-bottom:2px}
.header h1{font-size:16px;letter-spacing:0}
.header-updated{font-size:10px;padding:3px 8px;border-radius:3px}
/* 去渐变：AI 味最重的装饰之一 */
.mega-card{background:var(--bg);border-left-width:3px}
/* 品类色：10 种高饱和 → 灰底 + 单色文字，仅靠左侧细条区分 */
.cat{font-size:9px;padding:1px 5px;border-radius:2px;background:var(--bg-muted);color:var(--text-secondary);font-weight:500;letter-spacing:0;border-left:2px solid var(--border-hover)}
.cat-finance,.cat-金融市场{border-left-color:#a16207}
.cat-geopolitics,.cat-地缘政治{border-left-color:#b42318}
.cat-energy,.cat-能源安全{border-left-color:#15803d}
.cat-tech,.cat-科技,.cat-科技产业{border-left-color:#3a5bd9}
.cat-east_asia,.cat-东亚,.cat-东亚政治经济{border-left-color:#7c3aed}
.cat-trade,.cat-贸易,.cat-贸易政策{border-left-color:#0e7490}
.cat-social,.cat-社会{border-left-color:#c2410c}
.cat-health,.cat-公共卫生{border-left-color:#9d174d}
.cat-macro,.cat-macroeconomics{border-left-color:#6d28d9}
/* 情报卡片：紧凑行高（一屏多看几条） */
.item{padding:7px 9px;margin-bottom:4px;border-radius:2px;border-left-width:2px}
.item-title{font-size:12.5px;line-height:1.4;margin-bottom:3px}
.item-body{font-size:11px;line-height:1.45}
.meta-row{gap:5px;margin-bottom:3px}
.badge,.rel,.time-tag{font-size:9px;padding:1px 4px;border-radius:2px}
/* 两条 AI 影响：绿/蓝底 → 中性底 + 细色条 + 文字标签（见 imp-label） */
.impact{font-size:10.5px;line-height:1.45;padding:4px 7px;margin-top:4px;border-radius:2px;background:var(--bg-muted);color:var(--text-secondary);border-left:2px solid var(--text-muted)}
.impact.grad{background:var(--bg-muted);color:var(--text-secondary);border-left-color:var(--accent)}
.imp-label{font-family:"JetBrains Mono",monospace;font-size:9px;color:var(--text-muted);margin-right:5px;letter-spacing:.3px}
.imp-label.grad-label{color:var(--accent)}
.kf{font-size:10.5px;padding:4px 7px;background:var(--bg-muted);color:var(--text-secondary);border-left-color:var(--border-hover);border-radius:2px}
.intel-cols{gap:10px}
.intel-col-head{border-bottom-width:1px}
.intel-col-head h3{font-size:12px}
.section-body{max-height:760px;padding:10px 12px 12px}
.badge.story{background:var(--bg-muted);color:var(--text-muted)}
/* R 值：红黄绿三色 → 单色深浅（靠字重区分强弱） */
.rel-5,.rel-4,.rel-3{background:var(--bg-muted);color:var(--text-secondary)}
.rel-5{color:var(--text);font-weight:700}
/* 假设卡片：紧凑 + 取消悬浮位移 */
.major-grid{grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:8px}
.mega-grid{grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:8px}
.major-card,.medium-card,.small-card{padding:9px 11px;border-radius:3px}
.major-card:hover{transform:none;box-shadow:none;background:var(--bg-subtle)}
.major-card h3{font-size:13px;min-height:34px;margin:5px 0}
.major-card p,.medium-card p,.small-card p{font-size:10.5px;line-height:1.4}
.mega-card{padding:11px 13px;border-radius:3px}
.mega-card .mega-title{font-size:13.5px}
.mega-card .mega-rationale{font-size:11px;line-height:1.45}
.mega-card .mega-conf{font-size:19px}
/* 宏观格：一行放得下更多指标 */
.macro-grid{grid-template-columns:repeat(6,1fr);gap:6px}
.macro-cell{padding:7px 8px;border-radius:3px}
.macro-cell .val{font-size:14px}
.macro-cell .lab{font-size:9.5px;min-height:22px;margin-bottom:3px}
.macro-cell .meta{font-size:8.5px}
@media(max-width:1400px){.macro-grid{grid-template-columns:repeat(4,1fr)}}
@media(max-width:900px){.macro-grid{grid-template-columns:repeat(3,1fr)}}
/* 排名/校准/估值：紧凑 */
.ach-rank{padding:5px 7px;margin-bottom:3px;border-radius:2px}
.ach-rank .rank-num{font-size:13px;min-width:20px}
.ach-rank .rank-title{font-size:10.5px}
.calib-stat{padding:5px 8px;border-radius:3px}
.valuation-card{padding:6px 8px;border-radius:3px}
/* 层级药丸：彩色底 → 中性底（层级靠文字已可读） */
.level-pill{padding:1px 5px;border-radius:2px;background:var(--bg-muted);color:var(--text-secondary)}
.level-pill.medium{background:var(--bg-muted);color:var(--text-secondary)}
.level-pill.small{background:var(--bg-muted);color:var(--text-secondary)}
.progress{height:3px;border-radius:0}
.progress span{border-radius:0}
.progress b{font-size:9px;top:-3px}
.btn{padding:3px 9px;border-radius:2px;font-size:10.5px}
.btn.active{background:var(--text);border-color:var(--text);color:var(--bg)}
.expand-btn{border-radius:2px;font-size:9.5px;padding:2px 7px}
</style>
<link rel="icon" href="data:,">
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js" integrity="sha384-e6nUZLBkQ86NJ6TVVKAeSaK8jWa3NhkYWZFomE39AvDbQWeie9PlQqM3pmYW5d1g" crossorigin="anonymous"></script>
</head>
<body class="''' + THEME + '''">
<button id="themeToggle" onclick="toggleTheme()" style="position:fixed;top:14px;right:14px;z-index:1000;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:6px 10px;font-size:14px;cursor:pointer;box-shadow:var(--shadow-sm)">主题</button>
<button id="refreshBtn" onclick="manualRefresh()" style="position:fixed;top:14px;right:60px;z-index:1000;background:var(--accent);color:#fff;border:1px solid var(--accent);border-radius:6px;padding:6px 10px;font-size:13px;cursor:pointer;box-shadow:var(--shadow-sm)">重建</button>
<div class="container">

<!-- Header -->
<div class="header">
  <div>
    <h1>参谋系统 · <span>战略假设驾驶舱</span></h1>
    <div class="header-meta">四维研判框架 · CIA Heuer ACH · 贝叶斯更新</div>
  </div>
  <div class="header-updated" id="headerUpdated">最近更新: --</div>
</div>

<!-- KPI Bar: Macro + Valuation + ACH -->
<div class="section">
  <div class="kpi-bar kpi-bar-3col">
    <div class="kpi-macro">
      <div class="section-title">宏观关键指标</div>
      <div class="section-subtitle">汇率 / 利率 / 通胀 / 就业 / 增长 · 每日自动抓取</div>
      <div id="macroPanel" style="display:none;margin-top:12px">
        <div id="macroGrid" class="macro-grid"></div>
        <div id="macroMeta" style="font-size:10px;color:var(--text-muted);margin-top:8px"></div>
      </div>
    </div>
    <div class="kpi-valuation">
      <div class="section-title">估值分位</div>
      <div class="section-subtitle">PE-TTM 10 年百分位 · 多市场</div>
      <div id="valuationPanel" style="display:none;margin-top:12px">
        <div id="valuationGrid" class="valuation-grid"></div>
        <details style="margin-top:10px">
          <summary style="font-size:11px;color:var(--text-secondary);cursor:pointer;padding:4px 0">查看 10 年历史走势</summary>
          <div style="position:relative;height:240px;margin-top:6px"><canvas id="valuationChart"></canvas></div>
        </details>
        <div id="valuationMeta" style="font-size:10px;color:var(--text-muted);margin-top:8px"></div>
      </div>
    </div>
    <div class="kpi-ach">
      <div class="ach-title">ACH 竞争性假设排名</div>
      <div id="achPanel" style="display:none">
        <div id="achMeta" style="font-size:10px;color:var(--text-muted);margin-bottom:8px;font-family:'JetBrains Mono',monospace"></div>
        <div id="achRanks"></div>
      </div>
      <div id="achEmpty" class="empty-tip" style="margin-top:8px">等待周循环产出 ACH 矩阵…</div>
    </div>
  </div>
</div>

<!-- Trend Section: 中国分年龄组失业率走势 -->
<div class="section">
  <div class="section-header">
    <div>
      <div class="section-title">中国分年龄组失业率走势</div>
      <div class="section-subtitle">16-24岁（不含在校生）核心指标 · 月度 NBS 数据 · <span id="unrateAsOf">—</span></div>
    </div>
  </div>
  <div id="unratePanel" style="display:none">
    <canvas id="unrateChart" height="260"></canvas>
    <div class="trend-legend">
      <span class="legend-item"><i style="background:#dc2626"></i>16-24岁（不含在校生）</span>
      <span class="legend-item"><i style="background:#f59e0b"></i>25-29岁</span>
      <span class="legend-item"><i style="background:#3b82f6"></i>30-59岁</span>
      <span class="legend-item"><i style="background:#6b7280"></i>总失业率</span>
      <span class="legend-item"><i style="background:#9ca3af;border:1px dashed #9ca3af"></i>15-24岁 ILO 参考线 (年度)</span>
    </div>
    <p class="trend-note">注：NBS 2023-08~11 停发; 2023-12 起新口径"不含在校生"与历史不可比; 数据每月20日自动抓取</p>
  </div>
  <div id="unrateEmpty" class="empty-tip">等待历史数据加载…</div>
</div>

<!-- Calibration Section: 假设置信度校准（P0-1） -->
<div class="section">
  <div class="section-header">
    <div>
      <div class="section-title">假设校准 · Brier / Murphy 三分解</div>
      <div class="section-subtitle">预测概率 vs 实际命中率 · 验证结果由周循环写入 resolutions</div>
    </div>
  </div>
  <div id="calibPanel" style="display:none">
    <div id="calibStats" class="calib-stats"></div>
    <div id="calibBins" class="calib-bins"></div>
    <div id="calibMeta" style="font-size:10px;color:var(--text-muted);margin-top:8px"></div>
  </div>
  <div id="calibEmpty" class="empty-tip">暂无已验证假设 — 周循环验证到期假设后自动产出</div>
</div>

<!-- Intel Feed -->
<details class="section section-collapsible" id="intelSection" open>
  <summary>
    <div class="section-title">情报流 <span id="intelCount" style="font-weight:400;color:var(--text-muted)"></span></div>
    <span class="section-toggle-hint">点击收起 ▾</span>
  </summary>
  <div class="section-body">
    <div class="filter-row">
      <div class="btns" id="catBtns"></div>
    </div>
    <div class="intel-cols">
      <div class="intel-col">
        <div class="intel-col-head">
          <h3>最新消息</h3>
          <span class="col-sub">按时间倒序</span>
          <span class="col-count" id="cntLeft"></span>
        </div>
        <div id="il"></div>
      </div>
      <div class="intel-col">
        <div class="intel-col-head">
          <h3>24h 重要情报</h3>
          <span class="col-sub">按相关度 · 近 24 小时</span>
          <span class="col-count" id="cntRight"></span>
        </div>
        <div id="ilTop"></div>
      </div>
    </div>
  </div>
</details>

<!-- Mega Hypotheses (超大假设) -->
<div class="section">
  <div class="section-header">
    <div>
      <div class="section-title">超大假设 <span style="font-weight:400;color:var(--text-muted);font-size:12px">概率极低 × 影响最大 × 跨大假设关联</span></div>
      <div class="section-subtitle">战略级 mega 假设 · 历史先例驱动 · 不进 ACH 周循环 (单次 AI 成本太高)</div>
    </div>
    <div class="filter-row">
      <input id="megaSearch" placeholder="搜索三战 / 经济危机 / 金融危机…" oninput="renderMegas()" style="padding:5px 10px;border:1px solid var(--border);border-radius:6px;font-size:11px;width:220px">
    </div>
  </div>
  <div id="megaGrid" class="mega-grid"></div>
  <div id="megaEmpty" class="empty-tip">尚无 mega 假设</div>
</div>

<!-- Hypothesis Cockpit -->
<div class="section">
  <div class="section-header">
    <div>
      <div class="section-title">假设驾驶舱</div>
      <div class="section-subtitle">点击大假设 → 中假设 → 小假设与验证指标</div>
    </div>
    <input id="hypSearch" placeholder="搜索三战、经济危机、城投、AI、台海…" oninput="renderMajors()">
  </div>
  <div id="majorGrid" class="major-grid"></div>
</div>

</div><!-- /container -->

<!-- Hypothesis Modal -->
<div id="hypModal" class="hyp-modal" onclick="if(event.target===this)closeHyp()">
  <div class="hyp-modal-box">
    <div class="hyp-modal-top">
      <div id="hypBreadcrumb" class="breadcrumb"></div>
      <button class="modal-close" onclick="closeHyp()">关闭</button>
    </div>
    <div class="hyp-modal-columns">
      <div id="majorPane" class="modal-pane"></div>
      <div id="branchPane" class="modal-pane branch-pane"><div class="empty-tip">选择一个中假设。</div></div>
    </div>
  </div>
</div>
''')

# Write hypothesis JS as plain string concatenation (no f-string issues)
hyp_js_lines = []
hyp_js_lines.append('<script>')
hyp_js_lines.append('function esc(t){return String(t).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;")}')
hyp_js_lines.append('var H=' + h_json + ';')
hyp_js_lines.append('var byId={};H.forEach(function(h){byId[h.id]=h});')
hyp_js_lines.append('var orderedMajors=' + m_json + ';')
hyp_js_lines.append('function descendants(id){var h=byId[id];if(!h||!h.children)return[];var r=[];h.children.forEach(function(c){r.push(c);r=r.concat(descendants(c))});return r}')
hyp_js_lines.append('function statusLabel(s){return s==="active"?"\\u6d3b\\u8dc3":s==="verified"?"\\u5df2\\u9a8c\\u8bc1":s==="falsified"?"\\u5df2\\u8bc1\\u4f2a":"\\u5f85\\u5b9a"}')
hyp_js_lines.append('var RESOLUTIONS=' + resolutions_json + ';')
hyp_js_lines.append('function flipBadge(id){var r=RESOLUTIONS[id];if(!r)return"";var pre=r.confidence_at_deadline;var drop=(pre!=null&&r.confidence_after!=null)?(pre-r.confidence_after):0;if(r.outcome==="refuted"&&pre!=null&&pre>=0.7)return\'<span class="flip-badge flip-high">\\u26a1\\u9ad8\\u786e\\u4fe1\\u7ffb\\u8f66 \\u9884\\u6d4b\'+Math.round(pre*100)+\'%</span>\';if(r.outcome==="refuted")return\'<span class="flip-badge">\\u26a1\\u5df2\\u7ffb\\u8f66 \\u9884\\u6d4b\'+Math.round((pre||0)*100)+\'%</span>\';if(drop>0.2)return\'<span class="flip-badge flip-drop">\\u2193\\u7f6e\\u4fe1\\u5ea6\\u65ad\\u5d16 -\'+Math.round(drop*100)+\'%</span>\';return""}')
hyp_js_lines.append('function isFlip(id){var r=RESOLUTIONS[id];if(!r)return false;var pre=r.confidence_at_deadline;return r.outcome==="refuted"||(pre!=null&&r.confidence_after!=null&&(pre-r.confidence_after)>0.2)}')
hyp_js_lines.append('function progress(x,big){var c=x.confidence||0;var col=c>=0.7?"#16a34a":c>=0.4?"#d97706":"#dc2626";var cls=big?"progress-large":"";return \'<div class="progress \'+cls+\'"><span style="width:\'+Math.round(c*100)+\'%;background:\'+col+\'"></span><b>\'+Math.round(c*100)+\'%</b></div>\'}')
hyp_js_lines.append('''function indicatorBlock(ind){
var v=(ind.current_value===null||ind.current_value===undefined)?"":ind.current_value;
var st=ind.verify_status||"";
var cls="muted",label="未判定";
if(!v){cls="muted";label="\\u672a\\u6536\\u5f55";}
else if(st==="checked_met"){cls="yes";label=((ind.threshold_eval||{}).signal==="refute")?"\\u547d\\u4e2d\\u8bc1\\u4f2a\\u9608\\u503c":"\\u547d\\u4e2d\\u652f\\u6301\\u9608\\u503c";}
else if(st==="checked_unmet"){cls="no";label="\\u672a\\u8fbe\\u9608\\u503c";}
else if(st==="needs_ai"){cls="pending";label="\\u5f85AI\\u88c1\\u5224";}
var aa=ind.ai_assessment;
if(aa&&v){var vm={met:["yes","AI\\u5224\\u5b9a\\uff1a\\u547d\\u4e2d\\u9608\\u503c"],unmet:["no","AI\\u5224\\u5b9a\\uff1a\\u672a\\u8fbe\\u9608\\u503c"],uncertain:["pending","AI\\u5224\\u5b9a\\uff1a\\u5c1a\\u672a\\u5230\\u671f"]}[aa.verdict];if(vm){cls=vm[0];label=vm[1];}}
var thr=ind.threshold_support?('<span class="muted">\\u652f\\u6301\\u9608\\u503c: '+esc(ind.threshold_support)+'</span>'):"";
var upd=ind.last_updated?('<span class="muted">\\u53d6\\u6570: '+esc(ind.last_updated)+'</span>'):"";
var aar=(aa&&aa.reason)?('<span class="muted">AI\\u4f9d\\u636e: '+esc(aa.reason)+'</span>'):"";
var url=ind.source_url?(' <a class="src-link" href="'+esc(ind.source_url)+'" target="_blank" rel="noopener">\\u539f\\u6587</a>'):"";
var note=ind.value_note?('<span class="muted">\\u53e3\\u5f84: '+esc(ind.value_note)+'</span>'):"";
return '<div class="indicator"><b>'+esc(ind.name)+'</b><span>\\u5f53\\u524d: '+(v||"\\u672a\\u77e5")+'</span><span class="'+cls+'">'+label+'</span>'+thr+aar+note+'<span>\\u6765\\u6e90: '+esc(ind.data_source||ind.source||"\\u672a\\u77e5")+'</span>'+url+upd+'</div>'}
function intelCountNote(x){var c=x.intel_count;if(!c)return"";return '<div class="note intel-note">\\u65e0\\u6570\\u636e\\u6e90\\u6307\\u6807 '+c.window_days+'\\u5929\\u5185\\u60c5\\u62a5\\u63d0\\u53ca\\u300c'+esc(c.topic)+'\\u300d<'+'b>'+c.count+'</b> \\u6761\\uff08\\u4ec5\\u8ba1\\u6570\\uff0c\\u4e0d\\u4f5c\\u9608\\u503c\\u5224\\u5b9a\\uff09</div>'}''')


render_majors = """function renderMajors(){var q=document.getElementById('hypSearch').value.trim().toLowerCase();var rows=orderedMajors.map(function(id){return byId[id]}).filter(function(x){return !q||(x.title+' '+x.rationale+' '+x.direction).toLowerCase().includes(q)});document.getElementById('majorGrid').innerHTML=(rows.map(function(x){var n=descendants(x.id).length;return '<button class="major-card'+(isFlip(x.id)?' flip':'')+'" onclick="openMajor(\\''+x.id+'\\')"><div class="card-top"><span class="level-pill">大假设</span><span>'+statusLabel(x.status)+'</span>'+flipBadge(x.id)+'</div><h3>'+esc(x.title)+'</h3><p>'+esc(x.rationale)+'</p>'+progress(x,true)+'<div class="card-foot"><span>'+esc(x.direction||"方向未标")+'</span><span>'+n+' 条下级</span><span>'+esc(x.deadline||"无期限")+'</span></div></button>'}).join(""))||'<div class="empty-tip">没有匹配的大假设。</div>'}"""
hyp_js_lines.append(render_majors)

open_major = """function openMajor(id){currentMajor=id;currentMedium=null;var x=byId[id];if(!x)return;document.getElementById('hypModal').classList.add('open');document.getElementById('hypBreadcrumb').innerHTML='<button onclick="closeHyp()">首页</button><b>'+esc(x.title)+'</b>';var rows=(x.children||[]).map(function(cid){return byId[cid]}).filter(Boolean);document.getElementById('majorPane').innerHTML='<div class="detail-hero"><span class="level-pill">大假设</span><h2>'+esc(x.title)+'</h2><p>'+esc(x.rationale)+'</p>'+progress(x,true)+'<div class="meta-grid"><span>方向<br><b>'+esc(x.direction||"未标")+'</b></span><span>到期<br><b>'+esc(x.deadline||"无")+'</b></span><span>状态<br><b>'+statusLabel(x.status)+'</b></span><span>中假设<br><b>'+rows.length+'</b></span></div>'+(x.falsification_criteria?'<div class="note no-note">整体证伪标准：'+esc(x.falsification_criteria)+'</div>':"")+(x.indicators||[]).map(indicatorBlock).join("")+'</div><div class="pane-title">中假设（点击进入）</div>'+(rows.map(renderMediumCard).join(""))||'<div class="empty-tip">暂无中假设。</div>';document.getElementById('branchPane').innerHTML='<div class="empty-tip">选择一个中假设，查看小假设和验证阈值。</div>'}"""
hyp_js_lines.append(open_major)

render_medium = """function renderMediumCard(x){var kids=(x.children||[]).map(function(cid){return byId[cid]}).filter(Boolean);return '<button class="medium-card '+(currentMedium===x.id?"selected":"")+'" onclick="openMedium(\\''+x.id+'\\')"><div class="card-top"><span class="level-pill medium">中假设</span><span>'+kids.length+' 小假设</span></div><h4>'+esc(x.title)+'</h4>'+progress(x)+'<div class="card-foot"><span>'+esc(x.deadline||"无期限")+'</span><span>权重 '+esc(x.weight??"—")+'</span></div></button>'}"""
hyp_js_lines.append(render_medium)

open_medium = """function openMedium(id){currentMedium=id;var m=byId[id],major=byId[currentMajor];if(!m||!major)return;var mediums=(major.children||[]).map(function(cid){return byId[cid]}).filter(Boolean);document.getElementById('hypBreadcrumb').innerHTML='<button onclick="openMajor(\\''+currentMajor+'\\')">'+esc(major.title)+'</button><b>'+esc(m.title)+'</b>';document.getElementById('majorPane').innerHTML='<button class="back-btn" onclick="openMajor(\\''+currentMajor+'\\')">返回大假设</button><div class="detail-hero"><span class="level-pill medium">中假设</span><h2>'+esc(m.title)+'</h2><p>'+esc(m.rationale)+'</p>'+progress(m,true)+'<div class="meta-grid"><span>方向<br><b>'+esc(m.direction||"未标")+'</b></span><span>到期<br><b>'+esc(m.deadline||"无")+'</b></span><span>权重<br><b>'+esc(m.weight??"—")+'</b></span><span>状态<br><b>'+statusLabel(m.status)+'</b></span></div>'+(m.indicators||[]).map(indicatorBlock).join("")+intelCountNote(m)+(m.falsification_criteria?'<div class="note no-note">证伪标准：'+esc(m.falsification_criteria)+'</div>':"")+'</div><div class="pane-title">同组中假设</div>'+mediums.map(renderMediumCard).join("");var smalls=(m.children||[]).map(function(cid){return byId[cid]}).filter(Boolean);if(!smalls.length&&(m.indicators||[]).length)smalls=m.indicators.map(function(ind){return{title:ind.name,rationale:"验证来源："+(ind.source||"未填"),confidence:m.confidence,status:m.status,deadline:m.deadline,direction:m.direction,weight:m.weight,indicators:[ind]}});document.getElementById('branchPane').innerHTML='<div class="pane-title">小假设与验证指标</div>'+(smalls.map(renderSmallCard).join(""))||'<div class="empty-tip">暂无小假设。</div>'}"""
hyp_js_lines.append(open_medium)

render_small = """function renderSmallCard(x){return '<article class="small-card'+(isFlip(x.id)?' flip':'')+'"><div class="card-top"><span class="level-pill small">小假设</span><span>'+statusLabel(x.status)+'</span>'+flipBadge(x.id)+'</div><h4>'+esc(x.title)+'</h4><p>'+esc(x.rationale||"")+'</p>'+(x.indicators||[]).map(indicatorBlock).join("")+intelCountNote(x)+(x.falsification_criteria?'<div class="note no-note">证伪标准：'+esc(x.falsification_criteria)+'</div>':"")+'</article>'}"""
hyp_js_lines.append(render_small)

hyp_js_lines.append('function closeHyp(){document.getElementById("hypModal").classList.remove("open");currentMajor=null;currentMedium=null}')
hyp_js_lines.append('var currentMajor=null,currentMedium=null;')
hyp_js_lines.append('renderMajors();')

# ACH 排名面板渲染
ach_js = """
var ACH_DATA=""" + ach_json + """;
(function(){
  if(!ACH_DATA||!ACH_DATA.scoring)return;
  document.getElementById('achEmpty').style.display='none';
  var sc=ACH_DATA.scoring;
  var hyps=ACH_DATA.hypotheses||[];
  // 显示诊断时间
  var meta=document.getElementById('achMeta');
  if(meta){
    var upd=ACH_DATA.updated_at||ACH_DATA.updated;
    if(upd){
      var dt=new Date(upd);
      var local=isNaN(dt)?upd:dt.toLocaleString('zh-CN',{hour12:false});
      meta.textContent='诊断时间: '+local+' (UTC)';
    } else {
      meta.textContent='诊断时间: 未知';
    }
  }
  var rank=Object.keys(sc).map(function(id){
    var s=sc[id],h=hyps.find(function(x){return x.id===id})||{};
    var n=(s.evidence_total!==undefined)?s.evidence_total:((s.support||0)+(s.refute||0));
    return {id:id,title:h.title||id,posterior:s.posterior,support:s.support,refute:s.refute,
            prior:h.prior||0.5,n:n,rel:s.reliability||''}
  }).sort(function(a,b){return b.posterior-a.posterior});
  if(!rank.length)return;
  document.getElementById('achPanel').style.display='';
  // 可信度徽章：区分"有证据的判断"与"没被判断过的先验"
  function relBadge(r){
    if(r.rel==='none'||r.n===0){
      return '<span class="rel-badge rel-warn" title="零 C/I 证据：显示的是先验值，不是判断结果">无证据</span>';
    }
    if(r.rel==='extreme'){
      return '<span class="rel-badge rel-warn" title="证据量大但后验贴边界，LR 复利放大，结论需谨慎">极端值</span>';
    }
    if(r.rel==='weak'){
      return '<span class="rel-badge rel-dim" title="1-2 条证据，易被单条左右">样本少</span>';
    }
    return '';
  }
  var html=rank.map(function(r,i){
    var cls=i<3?'top':'';
    var scoreCls=r.posterior>=0.6?'high':r.posterior>=0.35?'mid':'low';
    var barCol=r.posterior>=0.6?'#16a34a':r.posterior>=0.35?'#d97706':'#dc2626';
    return '<div class="ach-rank'+(r.rel==='none'?' ach-none':'')+'" onclick="openMajor(\\''+r.id+'\\')">'
      +'<span class="rank-num '+(i<3?cls:'')+'">'+(i+1)+'</span>'
      +'<div class="rank-body">'
      +'<div class="rank-title">'+esc(r.title)+relBadge(r)+'</div>'
      +'<div class="rank-meta">支持 '+r.support+' · 反驳 '+r.refute+' · 共 '+r.n+' 条 · 先验 '+Math.round(r.prior*100)+'%</div>'
      +'<div class="ach-bar"><span style="width:'+Math.round(r.posterior*100)+'%;background:'+barCol+'"></span></div>'
      +'</div>'
      +'<div class="rank-score '+scoreCls+'">'+Math.round(r.posterior*100)+'%</div>'
      +'</div>'
  }).join('');
  document.getElementById('achRanks').innerHTML=html;
})();
"""

# 失业率历史时间序列渲染
unrate_js = """
var UNRATE_DATA=""" + unrate_json + """;
var UNRATE_CHART=null;
(function(){
  if(!UNRATE_DATA||!UNRATE_DATA.series)return;
  var empty=document.getElementById('unrateEmpty');
  var panel=document.getElementById('unratePanel');
  if(!panel)return;
  var s=UNRATE_DATA.series;
  var hasAny=Object.keys(s).some(function(k){return (s[k]||[]).length>0;});
  if(!hasAny){if(empty)empty.style.display='block';return;}
  if(empty)empty.style.display='none';
  panel.style.display='block';
  // 数据截至 + 断更提示（2026-10-13）：此前序列静默断更 2 个月，页面上毫无痕迹
  var asOf=document.getElementById('unrateAsOf');
  if(asOf&&UNRATE_DATA.latest_month){
    var txt='数据截至 '+UNRATE_DATA.latest_month;
    if(UNRATE_DATA.missing_months&&UNRATE_DATA.missing_months.length){
      txt+=' · <span style="color:#dc2626">缺 '+UNRATE_DATA.missing_months.join('、')+'</span>';
    }
    asOf.innerHTML=txt;
  }
  // 收集所有日期点
  var dateSet={};
  Object.keys(s).forEach(function(k){
    (s[k]||[]).forEach(function(p){dateSet[p.date]=true;});
  });
  var labels=Object.keys(dateSet).sort();
  function buildSeries(key,color,opts){
    var pts={};
    (s[key]||[]).forEach(function(p){pts[p.date]=p.value;});
    return {
      label: opts&&opts.label||key,
      data: labels.map(function(d){return pts[d]!==undefined?pts[d]:null;}),
      borderColor: color,
      backgroundColor: color+'20',
      borderWidth: opts&&opts.dashed?1.5:2,
      borderDash: opts&&opts.dashed?[5,5]:[],
      pointRadius: 2.5,
      tension: 0.25,
      spanGaps: false,
      fill: false,
    };
  }
  var datasets=[
    buildSeries('cn_youth_unrate_16_24','#dc2626',{label:'16-24岁 (不含在校生)'}),
    buildSeries('cn_unrate_25_29','#f59e0b',{label:'25-29岁'}),
    buildSeries('cn_unrate_30_59','#3b82f6',{label:'30-59岁'}),
    buildSeries('cn_unrate_total','#6b7280',{label:'总失业率'}),
    buildSeries('cn_youth_15_24_ilo_annual','#9ca3af',{label:'15-24岁 ILO参考 (年度)',dashed:true}),
  ].filter(function(d){return d.data.some(function(v){return v!==null;});});
  var ctx=document.getElementById('unrateChart');
  if(!ctx)return;
  if(typeof Chart==='undefined'){
    // CDN 失败,降级到简单文本列表
    var rows=labels.map(function(d){
      var line=d+': ';
      datasets.forEach(function(ds){
        var v=ds.data[labels.indexOf(d)];
        if(v!==null&&v!==undefined) line+=ds.label+'='+v+'% ';
      });
      return line;
    }).join('<br>');
    ctx.outerHTML='<div style="font-size:11px;font-family:monospace">'+rows+'</div>';
    return;
  }
  UNRATE_CHART=new Chart(ctx,{
    type:'line',
    data:{labels:labels,datasets:datasets},
    options:{
      responsive:true,
      maintainAspectRatio:false,
      plugins:{
        legend:{display:false},
        tooltip:{
          callbacks:{
            label:function(ctx){
              var v=ctx.parsed.y;
              return ctx.dataset.label+': '+(v===null?'N/A':v.toFixed(1)+'%');
            }
          }
        }
      },
      scales:{
        y:{title:{display:true,text:'失业率 (%)'},beginAtZero:false,grid:{color:'#e5e7eb'}},
        x:{grid:{display:false},ticks:{maxRotation:0,autoSkip:true,maxTicksLimit:12}}
      }
    }
  });
})();
"""

# 宏观指标面板渲染
macro_js = """
var MACRO_DATA=""" + macro_json + """;
(function(){
  if(!MACRO_DATA||!MACRO_DATA.indicators)return;
  var inds=MACRO_DATA.indicators;
  var cells=Object.keys(inds).map(function(id){
    var i=inds[id];
    var cls=i.stale?'stale':'';
    var valStr;
    if(i.value===null||i.value===undefined){
      valStr='—';
    } else {
      try { valStr=i.fmt.replace('{','').replace('}','').split(':')[0]?i.fmt.replace(/\\{.*?\\}/, String(i.value)):(''+i.value); }
      catch(e){ valStr=String(i.value); }
    }
    var precision=2;
    var m=i.fmt&&i.fmt.match(/\\{(\\d+)\\.(\\d+)f\\}/);
    if(m) precision=parseInt(m[2]);
    valStr=typeof i.value==='number'?i.value.toFixed(precision):(i.value||'—');
    var dateStr=i.date?'数据 '+i.date:'';
    var staleMsg=i.stale&&i.stale_reason?i.stale_reason:(i.stale?'stale':'');
    var srcStr=i.source?(i.source+(staleMsg?' ('+staleMsg+')':'')):'';
    return '<div class="macro-cell '+cls+'">'
      +'<div class="cat">'+esc(i.category)+'</div>'
      +'<div class="lab">'+esc(i.label)+'</div>'
      +'<div class="val">'+valStr+'</div>'
      +'<div class="meta">'+dateStr+'</div>'
      +'<div class="meta">'+srcStr+'</div>'
      +'</div>';
  }).join('');
  document.getElementById('macroGrid').innerHTML=cells;
  document.getElementById('macroPanel').style.display='';
  if(MACRO_DATA.updated_at){
    var dt=new Date(MACRO_DATA.updated_at);
    document.getElementById('macroMeta').textContent='最近抓取: '+dt.toLocaleString('zh-CN')+' · 共 '+Object.keys(inds).length+' 个指标';
  }
})();
"""
hyp_js_lines.append(ach_js)
hyp_js_lines.append(macro_js)
hyp_js_lines.append(unrate_js)
# 校准面板（P0-1）：Brier + Murphy 三分解 KPI + 十桶预测vs实际命中率
calibration_js = """
var CALIB_DATA=""" + calib_json + """;
(function(){
  var panel=document.getElementById('calibPanel');
  var empty=document.getElementById('calibEmpty');
  if(!panel)return;
  if(!CALIB_DATA||!CALIB_DATA.n_resolved){ if(empty)empty.style.display='block'; return; }
  if(empty)empty.style.display='none';
  panel.style.display='block';
  function f(v){return (v===undefined||v===null)?'--':v}
  document.getElementById('calibStats').innerHTML=
    '<div class="calib-stat"><b>'+f(CALIB_DATA.brier)+'</b><span>Brier ↓</span></div>'
   +'<div class="calib-stat"><b>'+f(CALIB_DATA.reliability)+'</b><span>可靠性(校准差) ↓</span></div>'
   +'<div class="calib-stat"><b>'+f(CALIB_DATA.resolution)+'</b><span>分辨度 ↑</span></div>'
   +'<div class="calib-stat"><b>'+f(CALIB_DATA.uncertainty)+'</b><span>不确定性</span></div>'
   +'<div class="calib-stat"><b>'+CALIB_DATA.n_resolved+'</b><span>已验证假设</span></div>';
  var bins=CALIB_DATA.bins||[];
  var maxN=Math.max.apply(null,bins.map(function(b){return b.n}).concat([1]));
  document.getElementById('calibBins').innerHTML=bins.map(function(b){
    var hPct=b.n?Math.round(b.n/maxN*100):0;
    var barCol=(b.avg_prediction!=null&&b.avg_outcome!=null)?((b.avg_outcome>=b.avg_prediction-0.05)?'#16a34a':'#d97706'):'#94a3b8';
    var label=(b.avg_prediction!=null)?('预测'+Math.round(b.avg_prediction*100)+'%<br>实际'+Math.round((b.avg_outcome||0)*100)+'%'):'无样本';
    return '<div class="calib-bin"><div class="calib-bin-bar"><span style="height:'+hPct+'%;background:'+barCol+'"></span></div>'
      +'<div class="calib-bin-lab">'+Math.round(b.lo*100)+'-'+Math.round(b.hi*100)+'%</div>'
      +'<div class="calib-bin-val">'+label+'</div></div>';
  }).join('');
  var meta=document.getElementById('calibMeta');
  if(meta){
    meta.textContent='n='+CALIB_DATA.n_resolved+' · 基准命中率 '+Math.round((CALIB_DATA.base_rate||0)*100)+'%'
      +(CALIB_DATA.usable===false?' · 校准不可用（样本不足或闭合异常，仅供参考）':
        (CALIB_DATA.sufficient?'':' · 样本不足，仅供参考'));
  }
})();
"""
hyp_js_lines.append(calibration_js)

# 估值分位面板
hyp_js_lines.append('var VALUATION_DATA=' + valuation_json + ';')
hyp_js_lines.append('''
function pctColor(p){
  if(p===null||p===undefined) return 'v-mid';
  if(p<0.25) return 'v-low';
  if(p>0.75) return 'v-high';
  return 'v-mid';
}
function pctLabel(p){
  if(p===null||p===undefined) return 'N/A';
  if(p<0.10) return '极低估';
  if(p<0.25) return '低估';
  if(p<0.40) return '偏低';
  if(p<0.60) return '合理';
  if(p<0.75) return '偏高';
  if(p<0.90) return '高估';
  return '极高估';
}
function renderValuation(){
  var p=document.getElementById('valuationPanel');
  var meta=document.getElementById('valuationMeta');
  if(!p)return;
  var d=VALUATION_DATA;
  if(!d||!d.indicators){
    meta.textContent='等待 valuation 数据';
    return;
  }
  p.style.display='';
  var grid=document.getElementById('valuationGrid');
  var order=['us_sp500_pe','cn_csi300_pe','hk_hangseng_pe'];
  var labels={us_sp500_pe:'S&P 500',cn_csi300_pe:'CSI 300',hk_hangseng_pe:'恒生指数'};
  var html=order.map(function(id){
    var v=d.indicators[id];
    if(!v)return '';
    if(v.stale){
      return '<div class="valuation-card"><div class="v-name">'+labels[id]+'</div><div class="v-val" style="color:var(--text-muted)">--</div><div class="v-pct" style="color:var(--danger)">'+esc(v.stale_reason||'stale')+'</div></div>';
    }
    var p=v.percentile_10y;
    var color=pctColor(p);
    var label=pctLabel(p);
    var pctText=p!==null?Math.round(p*100)+'% ('+label+')':'N/A';
    var barW=p!==null?Math.round(p*100):0;
    var barColor=p<0.25?'var(--success)':p>0.75?'var(--danger)':'var(--warning)';
    return '<div class="valuation-card">'
      +'<div class="v-name">'+labels[id]+'</div>'
      +'<div class="v-val '+color+'">'+v.value.toFixed(2)+' <span style="font-size:10px;color:var(--text-muted)">('+v.date+')</span></div>'
      +'<div class="v-bar"><span style="width:'+barW+'%;background:'+barColor+'"></span></div>'
      +'<div class="v-pct '+color+'">10y分位: '+pctText+'</div>'
      +'</div>';
  }).join('');
  grid.innerHTML=html;
  if(d.updated_at){
    var dt=new Date(d.updated_at);
    if(!isNaN(dt.getTime())){
      meta.textContent='数据源: '+Object.keys(d.indicators).map(function(k){return d.indicators[k].source;}).filter(function(v,i,a){return a.indexOf(v)===i;}).join(', ')+' · 抓取 '+dt.toLocaleString('zh-CN',{hour12:false});
    }
  }
}
renderValuation();

// 10 年历史走势 (Chart.js 多线)
function renderValuationChart(){
  var ctx=document.getElementById('valuationChart');
  if(!ctx||typeof Chart==='undefined')return;
  var d=VALUATION_DATA;
  if(!d||!d.indicators)return;
  var order=['us_sp500_pe','cn_csi300_pe','hk_hangseng_pe'];
  var colors={us_sp500_pe:'#dc2626',cn_csi300_pe:'#2563eb',hk_hangseng_pe:'#16a34a'};
  var labels={us_sp500_pe:'S&P 500',cn_csi300_pe:'CSI 300',hk_hangseng_pe:'恒生'};
  // 合并所有指数日期作为 X 轴
  var dateSet={};
  order.forEach(function(id){
    var v=d.indicators[id];
    if(v&&v.history_10y)v.history_10y.forEach(function(p){dateSet[p.date]=true;});
  });
  var dates=Object.keys(dateSet).sort();
  var datasets=order.map(function(id){
    var v=d.indicators[id];
    var hist={};
    if(v&&v.history_10y)v.history_10y.forEach(function(p){hist[p.date]=p.value;});
    return {
      label:labels[id]+' PE',
      data:dates.map(function(d){return hist[d]!==undefined?hist[d]:null;}),
      borderColor:colors[id],
      backgroundColor:colors[id]+'20',
      borderWidth:1.5,
      pointRadius:0,
      tension:0.2,
      spanGaps:true,
      yAxisID:'y',
    };
  });
  new Chart(ctx,{
    type:'line',
    data:{labels:dates,datasets:datasets},
    options:{
      responsive:true,
      maintainAspectRatio:false,
      interaction:{mode:'index',intersect:false},
      plugins:{legend:{display:true,position:'top',labels:{boxWidth:12,font:{size:10}}}},
      scales:{
        x:{ticks:{maxTicksLimit:8,font:{size:9}},grid:{display:false}},
        y:{ticks:{font:{size:9}},grid:{color:'#eee5'}}
      }
    }
  });
  // 强制 resize 让 Chart.js 读到父容器 240px 高度
  setTimeout(function(){try{Chart.getChart(ctx).resize();}catch(e){}},50);
}
renderValuationChart();
''')

# 超大假设 (mega) section 渲染
hyp_js_lines.append('var MEGA_IDS=' + mega_json + ';')
hyp_js_lines.append('''
function renderMegas(){
  var q=(document.getElementById('megaSearch')||{}).value||'';
  q=q.trim().toLowerCase();
  var list=MEGA_IDS.map(function(id){return byId[id];}).filter(function(x){return x&&(!q||(x.title+' '+(x.rationale||'')).toLowerCase().indexOf(q)>=0)});
  var empty=document.getElementById('megaEmpty');
  var grid=document.getElementById('megaGrid');
  if(!grid)return;
  if(!list.length){if(empty)empty.style.display='block';grid.innerHTML='';return;}
  if(empty)empty.style.display='none';
  grid.innerHTML=list.map(function(m){
    var inds=(m.indicators||[]).map(function(i){
      return '<div class="mega-ind"><b>'+esc(i.name)+':</b> '+esc(i.current_value||'\u672a\u77e5')+' (\u652f\u6301\u9608\u503c '+esc(i.threshold_support||'-')+' / \u53cd\u9a73\u9608\u503c '+esc(i.threshold_refute||'-')+') <span style="color:var(--text-muted)">\u2014 '+esc(i.source||'')+'</span></div>';
    }).join('');
    return '<div class="mega-card">'
      +'<div class="mega-level">\u8d85\u5927\u5047\u8bbe \u00b7 \u6218\u7565\u7ea7</div>'
      +'<div class="mega-conf">'+Math.round((m.confidence||0)*100)+'%</div>'
      +'<div class="mega-title">'+esc(m.title)+'</div>'
      +'<div class="mega-rationale">'+esc(m.rationale||'')+'</div>'
      +(inds?'<div class="mega-indicators"><b>\u9a8c\u8bc1\u6307\u6807</b>'+inds+'</div>':'')
      +'</div>';
  }).join('');
}
window.renderMegas=renderMegas;
renderMegas();
''')

# 情报流 section 折叠提示文字切换
hyp_js_lines.append('''
(function(){
  var sec=document.getElementById('intelSection');
  if(!sec)return;
  var hint=sec.querySelector('.section-toggle-hint');
  function upd(){if(hint)hint.textContent=sec.open?'点击收起 ▴':'点击展开 ▾';}
  sec.addEventListener('toggle',upd);
  upd();
})();
''')

hyp_js_lines.append('</script>')

parts.append('\n'.join(hyp_js_lines))

# Intelligence JS
intel_js_lines = []
intel_js_lines.append('<script>')
intel_js_lines.append('var D=' + i_json + ';var DTOP=' + itop_json + ';')
intel_js_lines.append("""var curSort="time";var curCat="";
var catNames={"macro":"宏观经济","finance":"金融市场","geopolitics":"地缘政治","energy":"能源安全","east_asia":"东亚","trade":"贸易","tech":"科技","social":"社会","health":"公共卫生"};
function buildCatBtns(){var cats={};D.forEach(function(i){var c=i.category_cn||"other";cats[c]=(cats[c]||0)+1});var html='<button class="btn active" onclick="filterCat(\\'\\')">全部</button>';Object.keys(cats).sort(function(a,b){return cats[b]-cats[a]}).forEach(function(c){html+='<button class="btn" onclick="filterCat(\\''+c+'\\')">'+(catNames[c]||c)+' ('+cats[c]+')</button>'});document.getElementById("catBtns").innerHTML=html;document.getElementById("intelCount").textContent="("+D.length+" 条)"}
function filterCat(cat){curCat=cat;R(cat)}
function itemHTML(i){var cc=i.category_cn||"other";var sc=((i.final_score||i.base_score)||0);var rv=sc>=0.6?5:sc>=0.35?4:sc>=0.15?3:0;var lang=(i.language||"en").toUpperCase();var pub=i.published_cn||"";if(!pub&&i.published_at){var pd=new Date(i.published_at);if(!isNaN(pd.getTime()))pub=pd.toLocaleDateString("zh-CN")}var ago=(function(){var pa=new Date(i.published_at||0);if(isNaN(pa.getTime()))return i.time_ago||"";var dm=(Date.now()-pa.getTime())/60000;if(dm<0)dm=0;return dm<1?"刚刚":dm<60?Math.round(dm)+"分钟前":dm<1440?Math.round(dm/60)+"小时前":Math.round(dm/1440)+"天前"})();var kf=(i.key_facts&&i.key_facts.length)?i.key_facts.join("; "):"";var hasOrig=i.content_full&&i.content_full.length>30;return '<div class="item"><div class="meta-row"><span class="cat cat-'+cc+'">'+cc+'</span><span class="badge">'+lang+'</span>'+(i.story_size>1?'<span class="badge story" title="聚类自同一事件(余弦'+(i.story_id||'').slice(0,8)+')">同事件×'+i.story_size+'</span>':'')+'<span class="rel rel-'+rv+'">R'+Math.round(sc*10)+'</span><span class="src">'+(i.source_name||"")+'</span></div><div class="meta-row"><span class="time-tag">'+pub+'</span><span class="time-tag">'+ago+'</span></div><div class="item-title">'+esc(i.cn_title||i.title||"")+'</div><div class="item-body">'+esc(i.cn_summary||"")+'</div>'+(kf?'<div class="kf">关键事实: '+esc(kf)+'</div>':'')+(i.impact?'<div class="impact"><span class="imp-label">公民</span>'+esc(i.impact)+'</div>':'')+(i.graduate_impact?'<div class="impact grad"><span class="imp-label grad-label">就业</span>'+esc(i.graduate_impact)+'</div>':'')+(i.dims?'<details class="dims"><summary>四维诊断</summary><div class="dims-body">'+Object.entries(i.dims).map(function(p){return '<div><b>'+({accumulation_node:'积累制度',spatial_layer:'空间修正',state_market_shift:'国家-市场',class_interest:'阶级利益'}[p[0]]||p[0])+'</b>：'+esc(p[1])+'</div>'}).join('')+'</div></details>':'')+(hasOrig?'<button class="expand-btn" onclick="tog(this)">展开原文</button><div class="orig">'+esc(i.content_full)+'</div>':'')+'</div>'}
function R(cat){
  var list=cat?D.filter(function(i){return i.category_cn===cat}):D;
  var byTime=list.slice().sort(function(a,b){return new Date(b.published_at||0)-new Date(a.published_at||0)});
  document.getElementById("il").innerHTML=byTime.map(itemHTML).join("");
  document.getElementById("cntLeft").textContent=byTime.length+" 条";
  // 右栏：24h 高分榜（后端 intel_top 产出；同样按分类按钮过滤）
  var top=cat?DTOP.filter(function(i){return i.category_cn===cat}):DTOP;
  var byScore=top.slice().sort(function(a,b){return ((b.final_score||b.base_score)||0)-((a.final_score||a.base_score)||0)});
  document.getElementById("ilTop").innerHTML=byScore.length?byScore.map(itemHTML).join(""):'<div class="empty-tip">近 24 小时暂无高分情报。</div>';
  document.getElementById("cntRight").textContent=byScore.length+" 条";
}
function S(s){return}
function toggleChat(){var p=document.getElementById("chatPanel");p.classList.toggle("open");if(p.classList.contains("open"))document.getElementById("chatInput").focus()}
function pushMsg(cls,text){var box=document.getElementById("chatMsgs");var div=document.createElement("div");div.className="chat-msg "+cls;div.textContent=text;box.appendChild(div);box.scrollTop=box.scrollHeight}
async function sendChat(){var inp=document.getElementById("chatInput");var q=inp.value.trim();if(!q)return;inp.value="";pushMsg("user",q);var box=document.getElementById("chatMsgs");var tip=document.createElement("div");tip.className="chat-msg ai typing";tip.textContent="参谋长研判中……";box.appendChild(tip);box.scrollTop=box.scrollHeight;try{var r=await fetch("/api/ask",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({q:q})});var d=await r.json();tip.remove();pushMsg("ai",d.answer||("出错: "+(d.error||"未知错误")))}catch(e){tip.remove();pushMsg("ai","请求失败: "+e)}}
document.addEventListener("keydown",function(e){if(e.key==="Enter"&&!e.shiftKey&&document.activeElement===document.getElementById("chatInput")){e.preventDefault();sendChat()}});
function toggleTheme(){var b=document.body;var isDark=b.classList.contains("dark");var next=isDark?"light":"dark";if(next==="dark"){b.classList.add("dark")}else{b.classList.remove("dark")}try{localStorage.setItem("osint-theme",next)}catch(e){}document.getElementById("themeToggle").textContent=next==="dark"?"暗":"亮"}
function manualRefresh(){
  var btn=document.getElementById("refreshBtn");
  var orig=btn.textContent;
  btn.disabled=true;
  btn.textContent="⏳ 抓取中...";
  fetch("/api/refresh",{method:"POST"}).then(function(r){
    if(r.status===202){pollStatus(btn,orig,0);return;}
    r.json().then(function(d){
      btn.textContent="失败: "+(d.error||"未知错误");
      setTimeout(function(){btn.disabled=false;btn.textContent=orig;},3000);
    });
  }).catch(function(){
    btn.textContent="网络错误";
    setTimeout(function(){btn.disabled=false;btn.textContent=orig;},3000);
  });
}
function pollStatus(btn,orig,attempt){
  fetch("/api/refresh/status").then(function(r){return r.json();}).then(function(d){
    if(d.status==="done"){
      btn.textContent=d.message;
      setTimeout(function(){location.reload();},1200);
      return;
    }
    if(d.status==="error"){
      btn.textContent="失败: "+(d.error||"未知错误");
      setTimeout(function(){btn.disabled=false;btn.textContent=orig;},5000);
      return;
    }
    btn.textContent="⏳ "+(d.message||"抓取中...");
    if(attempt<30){setTimeout(function(){pollStatus(btn,orig,attempt+1);},2000);}
  }).catch(function(){
    if(attempt<30){setTimeout(function(){pollStatus(btn,orig,attempt+1);},2000);}
  });
}
try{var saved=localStorage.getItem("osint-theme");if(saved){if(saved==="dark"){document.body.classList.add("dark")}else{document.body.classList.remove("dark")}document.getElementById("themeToggle").textContent=saved==="dark"?"暗":"亮"}}catch(e){}
function tog(btn){var c=btn.nextElementSibling;var open=c.style.display!=="block";c.style.display=open?"block":"none";btn.textContent=open?"收起原文":"展开原文"}
function esc(t){return String(t).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;")}
buildCatBtns();R("");""")
intel_js_lines.append('</script>')
# 2026-10-18 修时区显示：CI 侧 rebuild_data_ci 写的 generated_at 是无时区后缀的
# UTC 裸串，new Date() 会按浏览器本地时区（北京）解析，下面 timeZone:"Asia/Shanghai"
# 的换算恒等于原值 → 顶部"最近更新"恒显示 UTC 原文，看起来永远落后 8 小时。
# 无偏移后缀时补 Z 强制按 UTC 解析；已带后缀（本地北京串 +08:00 / 宏观 +00:00）不动。
intel_js_lines.append('<script>var _lastUpdate="' + generated_at + '";(function(){var el=document.getElementById("headerUpdated");if(!el)return;var s=_lastUpdate;if(s&&!/(z|Z)$|[+-]\\d{2}:?\\d{2}$/.test(s)){s=s+"Z";}var dt=new Date(s);if(isNaN(dt.getTime())){el.textContent="最近更新: "+_lastUpdate;return;}var local=dt.toLocaleString("zh-CN",{hour12:false,timeZone:"Asia/Shanghai"});el.textContent="最近更新: "+local;el.title="UTC: "+_lastUpdate;})();</script>')
# 新数据提示（2026-10-10）：页面 34MB，不能盲目自动重载。改为轮询轻量
# /api/version（mtime+size），后台刷新产出新面板时给出显式"点击刷新"横幅，
# 让用户一眼分清「没新新闻」和「页面是旧快照」。
# 云端只读版无后端，跳过轮询（否则每 3 分钟一次 404 噪音）。
if not CLOUD_MODE:
    intel_js_lines.append('''<script>(function(){
var base=null,banner=null;
function mk(msg){if(banner)return;banner=document.createElement("div");banner.style.cssText="position:fixed;bottom:20px;left:50%;transform:translateX(-50%);z-index:2000;background:var(--accent);color:#fff;padding:10px 18px;border-radius:8px;font-size:13px;cursor:pointer;box-shadow:0 4px 16px rgba(0,0,0,.25)";banner.textContent=msg;banner.onclick=function(){location.reload()};document.body.appendChild(banner);}
function check(){fetch("/api/version").then(function(r){return r.json()}).then(function(d){
  if(!d||!d.mtime)return;
  if(base===null){base=d.mtime;return;}
  if(d.mtime!==base){mk("有更新数据，点击刷新");}
}).catch(function(){});}
check();setInterval(check,180000);
})();</script>''')

parts.append('\n'.join(intel_js_lines))
parts.append('''
<div id="chatFab" onclick="toggleChat()" title="向参谋长提问 / 提出假设">问</div>
<div id="chatPanel">
  <div class="chat-head">参谋长 · 四维研判对话 <button onclick="toggleChat()">✕</button></div>
  <div id="chatMsgs" class="chat-msgs"><div class="chat-msg ai">我是你的参谋长。可以向我提问（"如果美联储9月降息对我意味着什么？"）或提出你的假设，我会按四维框架给你研判、行动向量与避坑提示。</div></div>
  <div class="chat-input-row">
    <textarea id="chatInput" placeholder="输入问题或假设，Enter 发送（Shift+Enter 换行）" rows="2"></textarea>
    <button onclick="sendChat()">发送</button>
  </div>
</div>
''')

# 云端只读版（2026-10-10）：静态托管无后端，隐藏依赖 /api 的聊天面板与"重建"按钮。
# 纯 CSS 覆盖（不改结构，本地版行为完全不受影响）。
if CLOUD_MODE:
    parts.append('''
<style>
#chatFab,#chatPanel,#refreshBtn{display:none !important}
</style>
<script>
/* 静态页无后端：给"最近更新"补一句说明，避免用户以为刷新坏了 */
(function(){var el=document.getElementById("headerUpdated");
if(el){el.title=(el.title||"")+" · 云端只读快照";}})();
</script>
''')
parts.append('\n</body>\n</html>')

html = ''.join(parts)

HTML_FILE.write_text(html, encoding='utf-8')

print(f"Dashboard generated: {len(html)} bytes")
print(f"Intelligence: {len(intel)}")
print(f"Hypotheses: {len(hyps)} (majors: {len(major_ids)})")
