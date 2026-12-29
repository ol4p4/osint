#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""指标缺口清单（只读）

回答一个问题：假设树里哪些指标没有当前值、为什么、能不能补。

设计要点：
- **精确名**：事实库（data/indicator_facts.json）按指标名精确匹配，清单里的
  name 可直接用于 `tools/indicator_facts.py --add` / `--import`。
- **可填性分类**：api（已有自动映射）/ search（公开可检索）/ commercial（商业库）/
  event（事件统计或政策文本，没有稳定时间序列）。
- **优先级**：major > mega > medium > small，同层按节点 id。ACH 只诊断 major，
  它们的指标值会直接进周循环 AI 裁判，先补。

用法:
    python tools/indicator_gaps.py             # Markdown 摘要（stdout）
    python tools/indicator_gaps.py --json      # 机器可读（stdout）
    python tools/indicator_gaps.py --stats     # 只打覆盖率
    python tools/indicator_gaps.py --write     # 写 data/indicator_gaps.{json,md}
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

HYP_FILE = ROOT / "data" / "hypotheses" / "active_hypotheses.json"
FACTS_FILE = ROOT / "data" / "indicator_facts.json"
OUT_JSON = ROOT / "data" / "indicator_gaps.json"
OUT_MD = ROOT / "data" / "indicator_gaps.md"

LEVEL_ORDER = {"major": 0, "mega": 1, "medium": 2, "small": 3, "view": 4}

# 商业/付费数据源（没有公开同口径序列，需要订阅或替代源）
COMMERCIAL_MARKERS = (
    "Bloomberg", "彭博", "Wind", "万得", "TrendForce", "集邦", "IDC", "Gartner",
    "Crunchbase", "PitchBook", "CB Insights", "S&P Capital IQ", "标普",
    "MSCI", "BloombergNEF", "BNEF", "路孚特", "Refinitiv", "麦肯锡",
    "世界半导体贸易统计组织", "WSTS", "Demographia", "SMM", "上海有色",
)

# 事件/政策/叙述型（有公开报道，但没有稳定时间序列）
EVENT_MARKERS = (
    "次数", "事件", "案件", "公告", "军演", "演习", "审批", "配额", "立法",
    "制裁", "通报数", "公开度", "覆盖群体", "扩展速度", "是否", "进展",
    "活动频率", "摩擦事件", "事故报告", "防控措施", "安全事件", "外交摩擦",
    "资本开支增速与", "背离度", "联动性", "同步性", "同步变动", "收敛度",
)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_facts():
    """复用 indicator_facts 的加载口径，避免三处副本漂移（2026-12-29）。"""
    from indicator_facts import load_facts as _load_facts
    return _load_facts()


def classify(name, source, facts, vh):
    """返回 (class, reason)。顺序即判定优先级。

    商业源常写在 declared_source 里（如指标名「全球储能装机容量」+ 来源
    「BloombergNEF」），所以 name 与 source 合并后一起匹配。
    """
    if (facts.get(name) or {}).get("value") is not None:
        return "fact_ready", "事实库已有值，等待 verify 写回"
    try:
        if vh.lookup_macro(name):
            return "api_ready", "现有宏观快照可取值，下次 verify 即可写入"
    except Exception:
        pass
    # 2026-12-29：补认 FRED_TRANSFORMS 与公开事件台账，与 verify_hypotheses 对齐
    if vh.FRED_SERIES.get(name) or vh.FRED_TRANSFORMS.get(name):
        return "api_fred", "FRED 映射已存在但本次未取到值"
    for key, code in vh.WB_MAPPING.items():
        if code and (key == name or key in name):
            return "api_wb", "World Bank 映射已存在但本次未取到值"
    if name == "台海军演次数" and getattr(vh, "EVENT_LEDGER_FILE", None) and vh.EVENT_LEDGER_FILE.exists():
        return "event_ledger", "公开军演事件台账已接入，按 date_start 计窗"
    text = f"{name} {source}"
    for mk in COMMERCIAL_MARKERS:
        if mk in text:
            return "commercial", "依赖商业/付费数据库"
    for mk in EVENT_MARKERS:
        if mk in name:
            return "event", "事件/政策型指标，无稳定时间序列"
    return "search", "公开可检索，需接数据源或事实库"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="输出 JSON 到 stdout")
    ap.add_argument("--stats", action="store_true", help="只打覆盖率")
    ap.add_argument("--write", action="store_true", help="写 data/indicator_gaps.{json,md}")
    args = ap.parse_args()

    import verify_hypotheses as vh  # 复用映射表，避免复制常量

    hyps = load_json(HYP_FILE)
    facts = load_facts()

    items = []
    total = valued = 0
    by_level = {}
    by_class = {}
    for hyp in hyps:
        level = hyp.get("level") or "view"
        for ind in (hyp.get("indicators") or []):
            total += 1
            name = ind.get("name") or ""
            val = ind.get("current_value")
            by_level.setdefault(level, {"total": 0, "valued": 0})
            by_level[level]["total"] += 1
            if val is not None and str(val).strip() != "":
                valued += 1
                by_level[level]["valued"] += 1
                continue
            cls, reason = classify(name, ind.get("source") or "", facts, vh)
            by_class[cls] = by_class.get(cls, 0) + 1
            items.append({
                "hyp_id": hyp.get("id"),
                "hyp_title": hyp.get("title"),
                "hyp_level": level,
                "indicator": name,
                "threshold_support": ind.get("threshold_support") or "",
                "threshold_refute": ind.get("threshold_refute") or "",
                "declared_source": ind.get("source") or "",
                "class": cls,
                "reason": reason,
                "verify_status": ind.get("verify_status") or "",
            })

    items.sort(key=lambda x: (LEVEL_ORDER.get(x["hyp_level"], 9), x["hyp_id"] or "", x["indicator"]))
    stats = {
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "total": total,
        "valued": valued,
        "missing": len(items),
        "coverage_pct": round(valued * 100.0 / total, 1) if total else 0.0,
        "by_level": by_level,
        "by_class": by_class,
    }

    if args.stats:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return

    payload = {"stats": stats, "items": items}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    lines = [
        "# 指标缺口清单",
        "",
        f"生成时间：{stats['generated_at']}",
        f"覆盖率：**{stats['valued']}/{stats['total']}（{stats['coverage_pct']}%）**，"
        f"缺口 {stats['missing']} 条",
        "",
        "| 可填性 | 数量 | 含义 |",
        "|---|---:|---|",
    ]
    meaning = {
        "fact_ready": "事实库已有值，等 verify 写回",
        "api_ready": "现有宏观快照可取值",
        "api_fred": "FRED 映射已存在但未取到",
        "api_wb": "World Bank 映射已存在但未取到",
        "search": "公开可检索，需补事实库",
        "commercial": "商业/付费库",
        "event": "事件/政策型，无稳定序列",
    }
    for cls in ("search", "commercial", "event", "fact_ready", "api_ready", "api_fred", "api_wb"):
        if by_class.get(cls):
            lines.append(f"| {cls} | {by_class[cls]} | {meaning[cls]} |")

    lines += ["", "| 层级 | 已值/总数 |", "|---|---|"]
    for lv in ("major", "mega", "medium", "small", "view"):
        if lv in by_level:
            d = by_level[lv]
            lines.append(f"| {lv} | {d['valued']}/{d['total']} |")

    for lv in ("major", "mega", "medium", "small", "view"):
        rows = [x for x in items if x["hyp_level"] == lv]
        if not rows:
            continue
        lines += ["", f"## {lv}（{len(rows)} 条缺口）", ""]
        for x in rows:
            lines.append(
                f"- [ ] **{x['hyp_id']}** `{x['indicator']}` — "
                f"来源: {x['declared_source'] or '未填'} | {x['class']} | "
                f"支持: {x['threshold_support'][:60] or '—'} | "
                f"证伪: {x['threshold_refute'][:60] or '—'}"
            )

    text = "\n".join(lines) + "\n"
    if args.write:
        OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        OUT_MD.write_text(text, encoding="utf-8")
        print(f"已写 {OUT_JSON} 与 {OUT_MD}")
        print(f"覆盖率 {stats['valued']}/{stats['total']}（{stats['coverage_pct']}%），缺口 {stats['missing']}")
    else:
        print(text)


if __name__ == "__main__":
    main()
