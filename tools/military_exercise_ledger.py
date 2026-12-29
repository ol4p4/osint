#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公开军演事件台账（只收公开宣布的演习）

**为什么需要台账**：`台海军演次数` 这类指标没有官方发布的连续统计序列。
媒体/智库各有口径（算不算实弹、算不算过中线、单日多批次算几次），直接
"搜一个数字"必然不可复算。本台账把每一次**公开宣布**的演习登记成一条
可追溯记录（日期、方别、名称、发布机构、原文链接、原文片段），计数由
台账按固定规则汇总，任何一次都能点回原文核对。

**收录规则（写入台账文件头，计数时强制执行）**：
- 范围：台海方向 / 台海周边
- 只收公开：官方发布（国防部、东部战区、中国海事局、台防务部门）或
  权威媒体明确转引官方通报；匿名消息、智库估算、未公开行动不收
- 收：联合演训、实弹射击、年度演习、联合演练；官方明确称为
  "演训/演习"的战备警巡
- 不收：日常巡航、外国军队过航（非演习）、仅有分析无官方公告的事件
- 去重：同一演习多次公告合并为一条；多日演习按一次计
- 计数：按 `date_start` 落在窗口内；年度同比用同期窗口（如 1/1-10/20）

用法：
    python tools/military_exercise_ledger.py --list
    python tools/military_exercise_ledger.py --count --year 2026 --until 2026-10-20
    python tools/military_exercise_ledger.py --stats
    python tools/military_exercise_ledger.py --import events.json
    python tools/military_exercise_ledger.py --add --side 大陆 --name "..." \
        --type 联合演训 --date-start 2026-04-01 --announced-by 东部战区 \
        --source-url "https://..." --quote "..."
"""
import argparse
import datetime
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEDGER_FILE = ROOT / "data" / "event_ledgers" / "taiwan_military_exercises.json"

RULES = {
    "scope": "台海方向/台海周边",
    "public_only": True,
    "include_types": [
        "联合演训", "实弹射击", "年度演习", "联合演练",
        "战备警巡（仅当官方明确称为演训/演习）",
    ],
    "exclude": [
        "日常巡航", "匿名消息", "智库估算", "未公开的军事行动",
        "外国军队过航（非演习）",
    ],
    "dedupe": "同一演习多次公告合并为一条；多日演习按一次计",
    "counting": "按 date_start 落在窗口内计数；年度同比用同期窗口",
}

SIDES = ("大陆", "台湾当局")
SIDE_CODE = {"大陆": "cn", "台湾当局": "tw"}


def load_ledger():
    if not LEDGER_FILE.exists():
        return {"updated_at": "", "rules": RULES, "events": []}
    data = json.loads(LEDGER_FILE.read_text(encoding="utf-8"))
    data.setdefault("rules", RULES)
    data.setdefault("events", [])
    return data


def save_ledger(data):
    LEDGER_FILE.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    data["rules"] = RULES
    tmp = LEDGER_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(LEDGER_FILE)


def _norm_name(s):
    return re.sub(r"[\s\-—·、，,。.（）()\[\]【】\"'“”‘’]", "", str(s or "")).lower()


def validate(e):
    errs = []
    if e.get("side") not in SIDES:
        errs.append("side 必须是 大陆/台湾当局")
    if not (e.get("name") or "").strip():
        errs.append("name 不能为空")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(e.get("date_start") or "")):
        errs.append("date_start 必须是 YYYY-MM-DD")
    de = e.get("date_end") or ""
    if de and not re.match(r"^\d{4}-\d{2}-\d{2}$", de):
        errs.append("date_end 必须是 YYYY-MM-DD")
    if de and de < e.get("date_start", ""):
        errs.append("date_end 早于 date_start")
    if not (e.get("type") or "").strip():
        errs.append("type 不能为空")
    if not (e.get("announced_by") or "").strip():
        errs.append("announced_by 不能为空（发布机构）")
    if e.get("include", True):
        if not e.get("public", True):
            errs.append("public 必须为 true（本台账只收公开军演）")
        if not re.match(r"^https://", str(e.get("source_url") or "")):
            errs.append("source_url 必须是 https 链接")
        if not (e.get("quote") or "").strip():
            errs.append("quote 不能为空（官方公告原文片段）")
    else:
        if not (e.get("exclusion_reason") or "").strip():
            errs.append("include=false 时必须给 exclusion_reason")
    return errs


def _next_id(events, side, date_start):
    code = SIDE_CODE[side]
    year = date_start[:4]
    prefix = f"me_{year}_{code}_"
    n = 0
    for e in events:
        if str(e.get("id", "")).startswith(prefix):
            try:
                n = max(n, int(str(e["id"]).split("_")[-1]))
            except ValueError:
                pass
    return f"{prefix}{n + 1:03d}"


def add_events(data, incoming):
    events = data["events"]
    seen = {(e.get("side"), e.get("date_start"), _norm_name(e.get("name"))) for e in events}
    accepted = rejected = dup = 0
    for raw in incoming:
        e = dict(raw)
        e.setdefault("public", True)
        e.setdefault("include", True)
        e.setdefault("added_at", datetime.date.today().isoformat())
        e.setdefault("note", "")
        e.setdefault("date_end", "")
        e.setdefault("location", "")
        errs = validate(e)
        key = (e.get("side"), e.get("date_start"), _norm_name(e.get("name")))
        if not errs and key in seen:
            dup += 1
            print(f"  跳过重复: {e.get('side')} {e.get('date_start')} {e.get('name')}")
            continue
        if errs:
            rejected += 1
            print(f"  拒收 {e.get('side')} {e.get('date_start')} {e.get('name')}: "
                  + "；".join(errs))
            continue
        if not e.get("id"):
            e["id"] = _next_id(events, e["side"], e["date_start"])
        events.append(e)
        seen.add(key)
        accepted += 1
        print(f"  收录 {e['id']} | {e['side']} | {e['date_start']} | {e['name']}")
    events.sort(key=lambda x: (x.get("date_start", ""), x.get("side", ""), x.get("name", "")))
    return accepted, rejected, dup


def window_counts(events, year, until):
    start = f"{year}-01-01"
    out = {"year": year, "from": start, "until": until,
           "大陆": 0, "台湾当局": 0, "合计": 0}
    for e in events:
        if not (e.get("include", True) and e.get("public", True)):
            continue
        d = e.get("date_start", "")
        if start <= d <= until and e.get("side") in SIDES:
            out[e["side"]] += 1
    out["合计"] = out["大陆"] + out["台湾当局"]
    return out


def prior_until(until, year):
    mmdd = until[4:]
    cand = f"{year - 1}{mmdd}"
    try:
        datetime.date.fromisoformat(cand)
        return cand
    except ValueError:
        return f"{year - 1}-02-28"


def print_events(events):
    for e in events:
        flag = "" if e.get("include", True) else f" [排除: {e.get('exclusion_reason', '')}]"
        print(f"{e.get('id')} | {e.get('side')} | {e.get('date_start')}"
              f"{('~' + e['date_end']) if e.get('date_end') else ''} | "
              f"{e.get('type')} | {e.get('name')} | {e.get('announced_by')}{flag}")
        print(f"    {e.get('source_url')}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--import", dest="import_file", metavar="FILE")
    ap.add_argument("--add", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--count", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--year", type=int, default=datetime.date.today().year)
    ap.add_argument("--until", default=datetime.date.today().isoformat())
    ap.add_argument("--no-compare", action="store_true")
    ap.add_argument("--side", choices=SIDES)
    ap.add_argument("--name")
    ap.add_argument("--type")
    ap.add_argument("--date-start", dest="date_start")
    ap.add_argument("--date-end", dest="date_end", default="")
    ap.add_argument("--location", default="")
    ap.add_argument("--announced-by", dest="announced_by")
    ap.add_argument("--source-url", dest="source_url")
    ap.add_argument("--quote")
    ap.add_argument("--note", default="")
    args = ap.parse_args()

    data = load_ledger()

    if args.import_file:
        try:
            raw = json.loads(Path(args.import_file).read_text(encoding="utf-8"))
        except Exception as e:
            print(f"读取失败: {e}")
            raise SystemExit(1)
        incoming = raw.get("events", []) if isinstance(raw, dict) else raw
        accepted, rejected, dup = add_events(data, incoming)
        if accepted:
            save_ledger(data)
        print(f"导入完成：接受 {accepted}，重复 {dup}，拒收 {rejected}")
        return

    if args.add:
        e = {
            "side": args.side, "name": args.name, "type": args.type,
            "date_start": args.date_start, "date_end": args.date_end,
            "location": args.location, "announced_by": args.announced_by,
            "public": True, "include": True,
            "source_url": args.source_url, "quote": args.quote,
            "note": args.note, "added_at": datetime.date.today().isoformat(),
        }
        errs = validate(e)
        if errs:
            print("拒绝写入：")
            for x in errs:
                print("  - " + x)
            raise SystemExit(1)
        accepted, rejected, dup = add_events(data, [e])
        if accepted:
            save_ledger(data)
        return

    if args.count:
        cur = window_counts(data["events"], args.year, args.until)
        print(json.dumps(cur, ensure_ascii=False, indent=1))
        if not args.no_compare:
            pu = prior_until(args.until, args.year)
            prev = window_counts(data["events"], args.year - 1, pu)
            print(json.dumps(prev, ensure_ascii=False, indent=1))
        return

    if args.stats:
        cur = window_counts(data["events"], args.year, args.until)
        pu = prior_until(args.until, args.year)
        prev = window_counts(data["events"], args.year - 1, pu)
        print(f"台账 {len(data['events'])} 条（含排除项）")
        print(f"{args.year} 同期（{cur['from']}~{cur['until']}）："
              f"大陆 {cur['大陆']} 次 / 台湾当局 {cur['台湾当局']} 次 / 合计 {cur['合计']} 次")
        print(f"{args.year - 1} 同期（{prev['from']}~{prev['until']}）："
              f"大陆 {prev['大陆']} 次 / 台湾当局 {prev['台湾当局']} 次 / 合计 {prev['合计']} 次")
        print()
        print_events(data["events"])
        return

    # 默认 --list
    print(f"台账文件: {LEDGER_FILE}")
    print(f"规则: 只收公开军演；{RULES['dedupe']}；{RULES['counting']}")
    print(f"共 {len(data['events'])} 条")
    print_events(data["events"])


if __name__ == "__main__":
    main()
