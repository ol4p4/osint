# -*- coding: utf-8 -*-
r"""prune_evidence_log.py - 一次性裁剪 evidence_log（2026-12-29）

## 背景

`data/hypotheses/active_hypotheses.json` 涨到 **102.21 MB**，超过 GitHub
100 MB 单文件限制 → `commit_hypotheses()` 的 push 被 pre-receive GH001 拒绝
（实测 2026-12-29）。97,445 条 evidence_log 占文件 99.6%，且其中绝大部分
早已被诊断进 `ach_matrix.json`（11,038 行，权威记录）——树里继续存全量
只服务两个消费方：
  1. link_intel_hyp 去重（intel_ids/story_ids）
  2. find_undiagnosed 找未诊断证据（只关心**最近**的未诊断条目）

## 做法

每节点保留最近 `link_intel_hyp.EVIDENCE_LOG_KEEP`（300）条，被裁条目的
intel_ids/story_ids 移入节点级 seen_* 数组保住去重记忆。阈值**从生产代码
导入**（AGENTS.md 判据：清理脚本的阈值硬编码 = 埋雷）。

## 用法

    python tools/prune_evidence_log.py --dry      # 只报告，不写盘
    python tools/prune_evidence_log.py            # 写前自动备份 .bak_prune_<ts>
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from link_intel_hyp import HYP_FILE, EVIDENCE_LOG_KEEP, prune_node_evidence

BACKUP = HYP_FILE.with_suffix(".json.bak_prune_" + time.strftime("%Y%m%d_%H%M%S"))


def main():
    dry = "--dry" in sys.argv
    data = json.loads(HYP_FILE.read_text(encoding="utf-8"))
    before = HYP_FILE.stat().st_size
    pruned = seen_added = 0
    for h in data:
        n_ev = len(h.get("evidence_log") or [])
        n = prune_node_evidence(h)
        if n:
            pruned += n
            seen_added += len(h.get("seen_intel_ids") or []) + len(h.get("seen_story_ids") or [])
            print(f"  {h.get('id'):<30} {n_ev:>5} -> {len(h['evidence_log']):>4} (-{n})")
    out = json.dumps(data, ensure_ascii=False, indent=2)
    print(f"\nentries pruned: {pruned}, seen ids recorded: {seen_added}")
    print(f"size: {before/1024/1024:.1f} MB -> {len(out.encode('utf-8'))/1024/1024:.1f} MB "
          f"(keep={EVIDENCE_LOG_KEEP}/node)")
    if dry:
        print("dry run, not written")
        return
    BACKUP.write_bytes(HYP_FILE.read_bytes())
    HYP_FILE.write_text(out, encoding="utf-8")
    print(f"backup: {BACKUP.name}")
    print(f"written: {HYP_FILE}")


if __name__ == "__main__":
    main()
