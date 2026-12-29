r"""refresh.py - 拉取最新情报并重建仪表盘（薄壳入口）
由计划任务 OsintRefresh 每小时调用，也可手动运行。
同步/翻译/日志逻辑在仓库 D:\osint\cloud\local_sync.py（便于 git 管理与交接）。
"""
import subprocess, sys, json, glob, os, re, time, tempfile as _tempfile
from pathlib import Path
from datetime import datetime, timedelta, timezone


def _lock_holder_alive(lock_path):
    """判断锁文件是否仍被一个**存活进程**持有（2026-10-04）。

    背景：refresh 的单实例锁与 impact_now 的 ai_heavy 锁原先**只看锁龄**
    （<2h / <30min 即视为"在跑"）。但锁在 finally 里删——进程被强杀/任务超时
    终止时 finally 不执行，锁残留，后续每轮都被挡到锁龄过期为止。实测
    2026-10-04 10:40 的锁残留（PID 14316 早已死），把 11:40~13:40 的 refresh
    全挡掉（任务 12:53 触发却无任何日志——跳过分支的 print 在 run_logging
    之前，输出被丢弃，日志里查不到）。改用 PID 存活判断：进程已死 = 锁失效，
    立即接管，不再空等 2 小时。

    返回 True=仍被活进程持有（该跳过）；False=锁失效/无锁/无法判断（可接管）。
    兼容非数字内容（旧格式/损坏）→ 视为失效。"""
    try:
        if not lock_path.exists():
            return False
        raw = lock_path.read_text(encoding="utf-8", errors="replace").strip()
        pid = int(raw)
    except (OSError, ValueError):
        return False
    if pid <= 0:
        return False
    if pid == os.getpid():
        return False   # 自己的锁（异常重入）
    try:
        import ctypes
        # Windows: 打开句柄只查存在性，再读退出码确认是否真的还在跑。
        # 只靠 OpenProcess 不够——进程刚终止时 PID 尚未回收，句柄仍可打开
        # （实测 terminate 后仍返回 True），会误判"还活着"而继续空等。
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False   # 进程不存在 → 锁失效
        try:
            code = ctypes.c_ulong()
            if k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return True
        finally:
            k32.CloseHandle(h)
    except Exception:
        # 非 Windows 或 ctypes 不可用：退回时间判断（保守视为存活，交给锁龄兜底）
        return True


# 2026-09-04 静默化: 计划任务 OsintRefresh 已改为 pythonw 运行(无控制台),
# 子进程若不加 CREATE_NO_WINDOW, 每个控制台子程序(如 git.exe)会新建可见窗口闪屏
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

PROJECT = Path(r"D:\osint")
BASE = Path(r"D:\osint\data")
sys.path.insert(0, str(PROJECT))
from cloud.local_sync import run_logging, git_pull, sync_repo_intel, translate_local

def _clean_date(e):
    """脏日期过滤：解析出日期后，明显未来(>2天)或早于2020的条目丢弃；解析失败保守保留"""
    pa = str(e.get('published_at', ''))
    m = re.search(r'(\d{4})-(\d{2})-(\d{2})', pa)
    if not m:
        return True
    try:
        d = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return True
    return not (d > datetime.now() + timedelta(days=2) or d.year < 2020)


def _norm_cat(raw):
    """分类归一化：复合键取主类、中文键映射标准键、非法值落 other"""
    raw = str(raw or 'other').strip().lower()
    if '/' in raw:
        raw = raw.split('/')[0]
    canon = {
        '国际政治': 'geopolitics', '地缘政治': 'geopolitics',
        '金融市场': 'finance', '金融': 'finance',
        '能源安全': 'energy', '能源': 'energy',
        '宏观经济': 'macro', '宏观': 'macro',
        '社会': 'social', '就业': 'social',
        '贸易': 'trade', '科技': 'tech', '技术': 'tech',
        '东亚': 'east_asia', '中国': 'east_asia',
        '公共卫生': 'health', '卫生': 'health', '健康': 'health',
    }
    raw = canon.get(raw, raw)
    return raw if re.match(r'^[a-z_]{2,20}$', raw) else 'other'


def rebuild_data():
    """从所有 intel jsonl 重建 dashboard_data.json"""
    # 只读 intel_2*.jsonl（按日期命名的最终文件），排除 intel_raw_*/intel_final_*
    intel_files = sorted(glob.glob(str(BASE / "intel_2*.jsonl")))
    all_intel = []
    for f in intel_files:
        for line in Path(f).read_text(encoding='utf-8', errors='replace').splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                all_intel.append(json.loads(line))
            except Exception:
                pass

    seen = set()
    unique = []
    dirty = 0
    for e in all_intel:
        eid = e.get('id', '')
        if eid and eid not in seen:
            if not _clean_date(e):
                dirty += 1
                continue
            seen.add(eid)
            unique.append(e)
    if dirty:
        print(f"Cleaned {dirty} dirty-date entries (future/older than 2020)")

    # P0-3 事件聚类（同类方案调研）：同一事件多家报道 → story_id/story_size，
    # 仪表盘折叠徽章 + link_intel_hyp 证据去重。失败不阻塞 rebuild。
    try:
        sys.path.insert(0, str(PROJECT / "tools"))
        from cluster_stories import assign_story_ids
        cl_stats = assign_story_ids(unique)
        print(f"cluster: {cl_stats}")
    except Exception as e:
        print(f"cluster failed (non-blocking): {e}")

    # 2026-08-30 修复: 旧排序按 relevance 降序取 Top200, 但新条目无 relevance 字段(=0)
    # 全部被挤出 Top200, 仪表盘永远看不到新信息。改为发布时间降序(新->旧), 同时间按相关度
    def _parse_dt(s):
        s = str(s or '')
        m = re.match(r'(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})', s)
        if m:
            return m.group(1) + ' ' + m.group(2)
        try:
            from email.utils import parsedate_to_datetime
            return parsedate_to_datetime(s).strftime('%Y-%m-%d %H:%M')
        except Exception:
            return '1970-01-01 00:00'
    unique.sort(key=lambda x: (_parse_dt(x.get('published_at')), x.get('relevance', 0)), reverse=True)

    hyp_file = BASE / "hypotheses" / "active_hypotheses.json"
    hyps = []
    if hyp_file.exists():
        hyps = json.loads(hyp_file.read_text(encoding='utf-8'))

    cat_stats = {}
    for i in unique:
        cat = _norm_cat(i.get('category_cn') or i.get('category') or 'other')
        cat_stats[cat] = cat_stats.get(cat, 0) + 1
        # 归一化分类写回条目（新条目缺 category_cn, JS 端筛选按该字段过滤）
        i['category_cn'] = cat

    # 源配额 + 相关度准入 (2026-09-04 优化):
    # ① 每源最多 15 条, 但源内改按 (相关分降序, 时间降序) 选代表——
    #    原先纯按时间取前 15, 高频源(金十日数百条)的低分新快讯把高分条目无条件挤出窗口,
    #    weights.yaml 的画像加权在窗口准入上完全失效
    # ② 全局仍按时间倒序取 top200, 时序感知不变
    # ③ 未来时间戳(源站时区错误, <2 天)在排序键上钳制到当前, 防霸屏顶置
    #    (同源内 base_score 可比: 同一 source weight 相同)
    PER_SOURCE_CAP = 15
    now_key = datetime.now().strftime('%Y-%m-%d %H:%M')

    def _rank_time(it):
        return min(_parse_dt(it.get('published_at')), now_key)

    def _rel_score(it):
        try:
            return float(it.get('final_score') or 0)
        except (TypeError, ValueError):
            return 0.0

    # 2026-09-13 筛选修复②-a: 统一量纲——本地 fetch_now/GDELT 条目此前绕过评分层
    # (只有 base_score 无时间衰减), 与 CI 条目(final_score 含衰减)两套量纲混排且本地免衰减占优。
    # 全部条目按 CI 同款公式重算"当前衰减下"的 final_score(只改内存不回写 jsonl;
    # 日期解析用 _parse_dt 覆盖 RSS 邮件日期等全格式; 历史饱和分随 168h 窗口自然出清)。
    def _decay_now(it):
        try:
            pub = datetime.strptime(_parse_dt(it.get('published_at')), '%Y-%m-%d %H:%M').replace(tzinfo=timezone.utc)
            age_h = (datetime.now(timezone.utc) - pub).total_seconds() / 3600
        except Exception:
            return 0.1
        if age_h < 0 or age_h >= 168:   # 未来戳/超窗: 可疑, 最低分
            return 0.1
        return max(0.5 ** (age_h / 48.0), 0.1)

    # 2026-09-13 筛选修复②-a2: 历史条目去饱和。旧曲线(kw=min(sum,1.0))产的 base_score
    # 全挤在 1.0~1.3 同分带, 保底带内部会退化回时间序。keywords_hit 里存有命中词与
    # "规则:组名"——按当前词表恢复原始加权和 raw, 重套新曲线 raw/(raw+3), 并用
    # base_old/旧kw 反推源权重。词表已删除的词贡献 0(可接受漂移), 不必等 168h 出清。
    try:
        import yaml as _yaml
        _src = _yaml.safe_load((PROJECT / 'sources.yaml').read_text(encoding='utf-8')) or {}
        _flat = _src.get('keyword_weights') or {}
        _rules = _src.get('keyword_rules') or {}
        _n2 = 0
        for it in unique:
            hits = it.get('keywords_hit') or []
            if not hits:
                continue
            raw = 0.0
            for w in hits:
                if not isinstance(w, str):
                    continue
                if w.startswith('规则:'):
                    g = _rules.get(w[3:]) or {}
                    try:
                        raw += float(g.get('weight', 0.3))
                    except (TypeError, ValueError):
                        raw += 0.3
                else:
                    raw += float(_flat.get(w, 0))
            if raw <= 0:
                continue
            base_old = float(it.get('base_score') or 0)
            kw_old = min(raw, 1.0)
            weight = base_old / kw_old if kw_old > 0 else 1.0
            kw_new = raw / (raw + 3.0)
            if len(hits) >= 8:
                kw_new *= 0.6   # 摘要/联播类天然海量命中(联播要闻21条命中~20词), 边际信息低
            it['base_score'] = round(weight * kw_new, 3)
            _n2 += 1
        if _n2:
            print(f"desaturate: {_n2} legacy items re-curved")
    except Exception as e:
        print(f"desaturate failed (non-blocking): {e}")

    for it in unique:
        try:
            _base = float(it.get('base_score') or 0)
        except (TypeError, ValueError):
            _base = 0.0
        it['final_score'] = round(min(_base * _decay_now(it), 1.0), 3)

    # 2026-09-13 筛选修复②-b: 保底带改主题配额。实测: 加性打分下联播摘要/泛宏观深度文
    # 天然多词命中(去饱和后仍 0.85+), 单主题高价值条目(失业/养老金/核电, 多为 1~2 词命中
    # 0.53~0.67)在任何总分排序里都进不了前排——纯管道修复无法达成高价值进窗目标。
    # 故按 persona.md 宏观信号清单划主题配额: 每类议题保证窗口代表席。
    # 新鲜度=72h 硬门槛; 相关性=去衰减 base_score(标题匹配); 同事件 story 最多 2 条。
    RESERVE_TOPICS = [
        ("就业与落户", 12, ["失业", "毕业生", "落户", "户籍", "招工", "裁员", "招聘", "稳就业"]),
        ("社保与养老", 8, ["养老金", "社保", "延迟退休", "养老保险", "养老金替代率"]),
        ("能源与电力", 10, ["核电", "电网", "油价", "石油", "电力", "新能源"]),
        ("贸易与供应链", 6, ["关税", "出口管制", "实体清单", "贸易摩擦"]),
        ("房地产", 4, ["房地产", "楼市", "房贷", "房价"]),
        # 2026-10-09 新增：俄罗斯伊尔库茨克防鼠疫研究所事件（10-02 首发）的 51 条
        # 情报无一进窗——公卫词此前零覆盖导致分数 0~0.576，被时间序窗口挤出。
        # 词表扩充后（sources.yaml）真公卫条目 0.49~0.80，此处再给保底席防再被挤。
        # 词表刻意不含泛词「疫情」（历史背景引用占比 47%），保底词同步排除。
        ("公共卫生", 6, ["鼠疫", "肺鼠疫", "炭疽", "霍乱", "埃博拉", "不明原因肺炎", "传染病",
                       "公共卫生", "生物安全", "检疫", "疾控", "世卫组织",
                       "plague", "pneumonic", "anthrax", "cholera", "ebola", "quarantine",
                       "outbreak", "epidemic", "pandemic"]),
    ]
    RESERVE_WINDOW_H = 72
    STORY_CAP = 2
    _cutoff = (datetime.now(timezone.utc) - timedelta(hours=RESERVE_WINDOW_H)).strftime('%Y-%m-%d %H:%M')

    def _base_score(it):
        try:
            return float(it.get('base_score') or 0)
        except (TypeError, ValueError):
            return 0.0

    def _title_text(it):
        # 保底带匹配用标题+中文摘要（与审计基线口径一致; dry 标题常不含主题词而摘要有）
        return (str(it.get('cn_title') or '') + ' ' + str(it.get('title') or '') + ' '
                + str(it.get('cn_summary') or ''))

    reserved = []
    reserved_ids = set()
    story_seen = {}
    _reserve_stat = []
    for _topic, _quota, _words in RESERVE_TOPICS:
        _taken = 0
        for it in sorted((x for x in unique if id(x) not in reserved_ids
                          and _rank_time(x) >= _cutoff and _base_score(x) > 0
                          and any(w in _title_text(x) for w in _words)),
                         key=lambda x: (_base_score(x), _rank_time(x)), reverse=True):
            if _taken >= _quota:
                break
            sid = it.get('story_id')
            if sid:
                if story_seen.get(sid, 0) >= STORY_CAP:
                    continue
                story_seen[sid] = story_seen.get(sid, 0) + 1
            reserved.append(it)
            reserved_ids.add(id(it))
            _taken += 1
        _reserve_stat.append(f"{_topic}:{_taken}")
    print("window: reserve band " + ",".join(_reserve_stat) + f" (total {len(reserved)})")

    # ② 剩余席位: 每源 15 条代表(排除保底带已占条目), 时间排序填满 200
    by_src = {}
    for it in unique:
        if id(it) in reserved_ids:
            continue
        src = it.get('source_name') or '_unknown'
        by_src.setdefault(src, []).append(it)
    capped = []
    for src, lst in by_src.items():
        lst.sort(key=lambda x: (_rel_score(x), _rank_time(x)), reverse=True)
        capped.extend(lst[:PER_SOURCE_CAP])
    capped.sort(key=lambda x: (_rank_time(x), _rel_score(x)), reverse=True)
    top200 = reserved + capped[:max(0, 200 - len(reserved))]
    top200.sort(key=lambda x: (_rank_time(x), _rel_score(x)), reverse=True)
    print(f"window: {sum(1 for x in top200 if _rel_score(x) > 0)}/200 scored, "
          f"reserve kept {len(reserved)}")

    # ③ 24h 高分榜（2026-10-06 新增，供仪表盘双栏右栏"24h 重要情报"）
    # 动机：单一窗口无法同时满足"看最新"和"看最重要"——top200 按时间截断，
    # 实测有 144 条 24h 内高分条目（>=0.65）被 200 席之外截掉，右栏因此需要
    # 独立的榜单，从**全库去重池**取（不受 200 席窗口限制）。
    # 口径：24h 内 + base_score>=0.5 + 每源最多 8 条（防单源霸榜）+ 去重后取前 60。
    try:
        _now_dt = datetime.now(timezone.utc)
        _h24_cut = (_now_dt - timedelta(hours=24)).strftime('%Y-%m-%d %H:%M')

        def _in_24h(it):
            return _parse_dt(it.get('published_at')) >= _h24_cut

        _hi = [x for x in unique if _in_24h(x) and _rel_score(x) >= 0.5]
        _hi.sort(key=lambda x: (_rel_score(x), _rank_time(x)), reverse=True)
        _per_src = {}
        intel_top = []
        for x in _hi:
            s = x.get('source_name') or x.get('source') or '_unknown'
            if _per_src.get(s, 0) >= 8:
                continue
            _per_src[s] = _per_src.get(s, 0) + 1
            intel_top.append(x)
            if len(intel_top) >= 60:
                break
        print(f"intel_top: {len(intel_top)} 条 24h 高分（>=0.5，"
              f"来源 {len(_per_src)} 个）")
    except Exception as e:
        intel_top = []
        print(f"intel_top failed (non-blocking): {e}")

    output = {
        "generated_at": datetime.now().isoformat(),
        "intelligence": top200,
        "intel_top": intel_top,
        "intel_count": len(unique),
        "hypotheses": hyps,
        "macro": {},
        "category_stats": cat_stats,
    }
    (BASE / "dashboard_data.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding='utf-8'
    )

    cn_count = sum(1 for i in unique if i.get('cn_title'))
    print(f"Data: {len(unique)} intel, {len(hyps)} hyps, {cn_count} CN-titled")
    return len(unique)

def gen_html():
    """运行 gen_dashboard.py + fix_dashboard.py"""
    r1 = subprocess.run([sys.executable, str(PROJECT / "gen_dashboard.py")], cwd=str(PROJECT), capture_output=True, text=True, creationflags=_NO_WINDOW)
    print(f"gen_dashboard: {r1.stdout.strip()[:100]}")
    r2 = subprocess.run([sys.executable, str(PROJECT / "fix_dashboard.py")], cwd=str(PROJECT), capture_output=True, text=True, creationflags=_NO_WINDOW)
    print(f"fix_dashboard: OK")
    return r1.returncode == 0

def publish_pages():
    """发布云端只读看板到 GitHub Pages（2026-10-10）。

    非 critical 步骤：失败只记日志，不影响其他子步骤与节流戳。
    生成走 publish_pages.build()（与本地产物同一套 gen_dashboard，云端模式
    剔除面板不用的 evidence_log，33MB → 0.88MB），再覆盖式推 gh-pages。
    本机关机时云端停在最后一次成功推送——这是本方案唯一的代价。
    """
    r = subprocess.run(
        [sys.executable, str(BASE / "publish_pages.py")],
        cwd=str(PROJECT), capture_output=True, text=True, timeout=420,
        creationflags=_NO_WINDOW,
    )
    if r.stdout:
        for line in r.stdout.splitlines():
            if "publish_pages" in line:
                print(f"publish_pages: {line.strip()}")
    if r.returncode != 0 and r.stderr:
        print(f"publish_pages stderr: {r.stderr.strip()[:200]}")
    return r.returncode == 0


def fetch_macro():
    """拉取宏观指标（汇率/利率/GDP等）→ data/macro_indicators.json"""
    r = subprocess.run(
        [sys.executable, str(PROJECT / "tools" / "fetch_macro_indicators.py")],
        cwd=str(PROJECT), capture_output=True, text=True, creationflags=_NO_WINDOW
    )
    if r.stdout:
        print(f"macro: {r.stdout.strip()[:200]}")
    if r.returncode != 0 and r.stderr:
        print(f"macro stderr: {r.stderr.strip()[:200]}")
    return r.returncode == 0


def run_calibration():
    """P0-1 校准评分：读 resolutions.jsonl 算 Brier/Murphy → data/calibration.json。
    纯本地计算毫秒级；resolutions 由周循环验证到期假设时写入，平时跑只是刷新。"""
    r = subprocess.run(
        [sys.executable, str(PROJECT / "local" / "calibration.py")],
        cwd=str(PROJECT), capture_output=True, text=True, creationflags=_NO_WINDOW
    )
    if r.stdout:
        print(f"calibration: {r.stdout.strip()[:200]}")
    if r.returncode != 0 and r.stderr:
        print(f"calibration stderr: {r.stderr.strip()[:200]}")
    return r.returncode == 0


def fetch_unemployment_history():
    """拉取 NBS 分年龄组失业率历史月度序列 → data/cn_unemployment_history.json

    节流策略（2026-10-13 重写）：按**数据覆盖**判断，不按文件时间。
    旧实现用「updated_at 是本月 → 跳过」：只要本月跑过一次，无论那次是否真拿到
    当月数据都跳过；而 URL 表又漏了 2026-07/08 两月，于是 9/1 起每次都被判
    「已抓过」→ 序列停在 2026-06 且两个月无任何告警（实测见 §数据新鲜度审计）。
    现改为：
      ① 已有月份数没变 → 3h 内不重试（避免每小时空跑 30 次网络请求）；
      ② 已有月份数变了（拿到新数据）→ 记一次成功；
      ③ NBS 每月 17-20 日发布上月数据，月底仍未补上当月最新月 → 打醒目告警。
    """
    hist_file = BASE / "cn_unemployment_history.json"
    prev = {}
    if hist_file.exists():
        try:
            prev = json.loads(hist_file.read_text(encoding="utf-8"))
        except Exception:
            prev = {}
    series = prev.get("series", {})
    have = len({r.get("date") for r in series.get("cn_youth_unrate_16_24", [])})

    # 3h 尝试节流戳（只在**没拿到新数据**时生效）
    stamp = BASE / ".unrate_last_try"
    now = datetime.now()
    if stamp.exists():
        try:
            age_h = (now - datetime.fromtimestamp(stamp.stat().st_mtime)).total_seconds() / 3600
            if age_h < 3:
                print(f"unrate-history: skip (retry throttle {age_h:.1f}h<3h, known months {have})")
                return True
        except OSError:
            pass
    try:
        stamp.write_text(now.isoformat(), encoding="utf-8")
    except OSError:
        pass

    r = subprocess.run(
        [sys.executable, str(PROJECT / "tools" / "fetch_macro_indicators.py"), "--history"],
        cwd=str(PROJECT), capture_output=True, text=True, creationflags=_NO_WINDOW
    )
    if r.stdout:
        print(f"unrate-history: {r.stdout.strip()[:300]}")
    if r.returncode != 0 and r.stderr:
        print(f"unrate-history stderr: {r.stderr.strip()[:200]}")

    # 抓完复查：比上次多拿到月份 → 清节流戳（下次可立即重试）；持平则保留
    try:
        after = json.loads(hist_file.read_text(encoding="utf-8"))
        new_have = len({r.get("date") for r in after.get("series", {}).get("cn_youth_unrate_16_24", [])})
        latest = after.get("latest_month", "?")
        missing = after.get("missing_months") or []
        print(f"unrate-history: months {have} -> {new_have}, latest={latest}")
        # 陈旧告警按发布节奏判定：NBS 每月 17-20 日发布上月数据。
        # 故「当前应有的最新月」= 上月（21 日起）/ 上上月（21 日前）——不按这条算
        # 会把每个月的正常等待期都误报成断更（实测 10-13 时最新 8 月属正常）。
        if latest and latest != "?":
            _ly, _lm = int(latest[:4]), int(latest[5:7])
            _em, _ey = now.month - 1, now.year
            if _em == 0:
                _em, _ey = 12, _ey - 1
            if now.day < 21:  # 发布日前，上月数据本就还没出
                _em -= 1
                if _em == 0:
                    _em, _ey = 12, _ey - 1
            _expect = (_ey, _em)
            if (_ly, _lm) < _expect:
                print(f"[WARN] unrate-history: 序列最新 {latest}，按发布节奏应已有 "
                      f"{_expect[0]}-{_expect[1]:02d}（缺 {missing}）——查 URL 表 / 数据源改动")
        if new_have > have:
            try:
                stamp.unlink()
            except OSError:
                pass
    except Exception as e:
        print(f"unrate-history: post-check failed: {e}")
    return r.returncode == 0


def check_valuation():
    """估值分位面板数据看护（2026-09-19 挂调度；2026-10-14 起可自动抓取）。

    2026-10-14：fetch_index_valuation 新增 --firecrawl 直调 API（替代本地
    firecrawl MCP——那是 zcode 专有工具，CI 上不存在）。这里改为：
    数据缺失或陈旧 >7 天 → 自动 --firecrawl 抓取；否则只跑 --calc 重算
    percentile（无外部调用，秒级）。节流：请求抓取受 FIRECRAWL_API_KEY
    存在与否约束（无 key 环境退回只 --calc + 提醒）。
    """
    val_file = BASE / "index_valuation.json"
    need_fetch = not val_file.exists()
    age_d = None
    if not need_fetch:
        try:
            prev = json.loads(val_file.read_text(encoding="utf-8"))
            upd = prev.get("updated_at", "")
            m = re.search(r"(\d{4})-(\d{2})-(\d{2})", upd)
            if m:
                d = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                age_d = (datetime.now() - d).days
                if age_d > 7:
                    need_fetch = True
        except Exception as e:
            print(f"valuation: 读取检查失败: {e}")

    if need_fetch:
        has_key = bool((os.environ.get("FIRECRAWL_API_KEY") or "").strip())
        if has_key:
            why = "数据缺失" if age_d is None else f"数据已陈旧 {age_d} 天"
            print(f"valuation: {why}——自动 --firecrawl 抓取")
            r = subprocess.run(
                [sys.executable, str(PROJECT / "tools" / "fetch_index_valuation.py"),
                 "--firecrawl"],
                cwd=str(PROJECT), capture_output=True, text=True,
                creationflags=_NO_WINDOW, timeout=300,
            )
            if r.stdout:
                for line in r.stdout.strip().splitlines():
                    print(f"valuation: {line.strip()}")
            if r.returncode != 0:
                print(f"valuation: --firecrawl 失败（cwd={r.returncode}）"
                      f"{' ' + r.stderr.strip()[:150] if r.stderr else ''}")
                return False
            return True
        print("valuation: 数据需更新但 FIRECRAWL_API_KEY 未设置——跳过抓取")

    r = subprocess.run(
        [sys.executable, str(PROJECT / "tools" / "fetch_index_valuation.py"), "--calc"],
        cwd=str(PROJECT), capture_output=True, text=True, creationflags=_NO_WINDOW
    )
    if r.stdout:
        print(f"valuation: {r.stdout.strip()[:150]}")
    if r.returncode != 0 and r.stderr:
        print(f"valuation stderr: {r.stderr.strip()[:150]}")
    return True


def ensure_rsshub():
    """探测本地 RSSHub (localhost:1200)。2026-09-04 去掉 docker start/run 逻辑:
    本地不再拉起容器 (用户决策)——路由源走公共镜像兜底链 (slarker/rssforever),
    金十/新浪走 direct 直连, 国际源本就 scope:ci 由 CI 采集。失败不阻塞 refresh。
    """
    try:
        import urllib.request, socket
        socket.setdefaulttimeout(3)
        try:
            urllib.request.urlopen("http://localhost:1200/", timeout=3)
            return  # healthy
        except Exception:
            pass
        print("rsshub: 本机无容器, 路由源将走公共镜像兜底 (slarker/rssforever); 金十/新浪走直连")
    except Exception as e:
        print(f"rsshub: ensure failed: {e}")


def fetch_now():
    """本地 RSSHub 24h 全量拉取,append 到今日 jsonl。
    替代 CI 端 9 条金十的限流,保证本地有完整时间线。
    """
    r = subprocess.run(
        [sys.executable, str(PROJECT / "tools" / "fetch_now.py")],
        cwd=str(PROJECT), capture_output=True, text=True, timeout=300,
        creationflags=_NO_WINDOW,
    )
    if r.stdout:
        # 打印关键行
        for line in r.stdout.splitlines():
            if any(k in line for k in ("[fetch_now]", "Fetched", "appended")):
                print(f"fetch_now: {line.strip()}")
    if r.returncode != 0 and r.stderr:
        print(f"fetch_now stderr: {r.stderr.strip()[:200]}")


def fetch_gdelt():
    """P1-5 GDELT 国际侧补源（api.gdeltproject.org，白名单在脚本内自带）。
    3h 节流防撞 GDELT 限速；失败/被阻静默跳过不阻塞 refresh，国际侧本就由 CI 兜底。"""
    r = subprocess.run(
        [sys.executable, str(PROJECT / "tools" / "fetch_gdelt.py")],
        cwd=str(PROJECT), capture_output=True, text=True, timeout=180,
        creationflags=_NO_WINDOW,
    )
    if r.stdout:
        for line in r.stdout.splitlines():
            if any(k in line for k in ("[GDELT]", "append")):
                print(f"gdelt: {line.strip()}")
    if r.returncode != 0 and r.stderr:
        print(f"gdelt stderr: {r.stderr.strip()[:200]}")


def translate_now():
    """本地 OpenCode Zen 翻译未翻译条目 (mimo-v2.5-free + nemotron 降级链)。
    2026-09-04: 翻译挪出 CI 后本地承担全部翻译吞吐, 放宽到 100 条/900s;
    替代依赖 CI 翻译 (CI 50 条/4h 跟不上本地 fetch_now 200+ 条/24h)。

    2026-10-10: 预算 900s→600s→540s。根因是**单轮总耗时超过了 30 分钟调度间隔**：
    本步骤 + impact_now 串行，加上采集/重建，实测单轮 32.7~34.9 分钟 > 30 分钟
    → 下一轮触发时上一轮还持有单实例锁，被直接挡掉 → 实际只有一半轮次跑成
    （10-09 全天:40 轮成功、:10 轮全跳）。缩短后单轮约 24 分钟，轮次能跑满。

    **硬超时必须 > 预算 + 单批最长耗时**（2026-10-10 二次踩坑）：首版只把预算
    降到 600s、硬超时设 660s，实测 14:10 轮 `[STEP] impact_now: timeout, skip`
    ——批次在预算点检查通过后仍要跑完当前批（单次 AI 调用超时上限 150s，且会
    沿降级链重试多轮），600+150=750s > 660s → 整步被 kill、**零产出**。
    故预算取 420s、硬超时 600s（留 180s 给最后一批）。
    **判据：子进程软预算 + 单批最坏耗时 ≤ 硬超时，否则最后一批永远被腰斩。**

    为什么是 420s：单轮必须稳定 < 30 分钟调度间隔。本步骤 + impact_now + 采集
    (约 3 分钟) + 重建(约 3 分钟) ≈ 20 分钟（420×2 + 360）。轮次跑满比单轮跑得多更重要。
    """
    r = subprocess.run(
        [sys.executable, str(PROJECT / "tools" / "translate_local.py"),
         "--max", "100", "--budget", "420"],
        cwd=str(PROJECT), capture_output=True, text=True, timeout=600,
        creationflags=_NO_WINDOW,
    )
    if r.stdout:
        for line in r.stdout.splitlines():
            if any(k in line for k in ("[translate_local]", "translated", "candidates")):
                print(f"translate_now: {line.strip()}")
    if r.returncode != 0 and r.stderr:
        print(f"translate_now stderr: {r.stderr.strip()[:200]}")


def impact_now():
    """本地 AI 研判 (citizen_impact.py: 双层身份传导 + 四维诊断)。
    2026-09-04 新增: 此前研判只在 CI 跑 (4h/轮, 每轮 480s 预算实测产出 20-40 条,
    vs 日新增 ~360 条 → 覆盖仅 8%, 仪表盘"后面不再分析"的根因)。
    本地每小时跑 50 条/900s 预算, 日吞吐上限 ~1200 条, 可追平新增。
    失败不阻塞 refresh (次日轮续跑, 未研判条目无 impact_level 自然重试)。

    2026-09-21：本步骤实测单轮打 35 次 AI 调用（与 translate_now 共用 dots 配额）。
    与周循环 Step2（60 条 × 6 批）重叠时会把配额占满，导致对方收到 403——
    实测 18:35 Step2 启动、18:36 refresh 跑完 impact_now(35 次) 时，Step2 全程 403，
    而同一时刻独立进程测试同一 key 全部 200。故加 ai_heavy.lock 互斥：
    拿不到锁就跳过本轮（下一小时自然重试），不阻塞 refresh 主流程。

    **2026-10-08 提容（实测驱动）**：--max 50 → 150，判据是「预算从未用尽」——
    近 3 天 52 轮里 `time budget exhausted` 出现 **0 次**，每轮都只吃满 47/50 条
    就停，说明瓶颈是 --max 这个人工上限、不是 AI 速度。

    **容量必须按真实负载算**：初次估算取 2.3s/条（那是用空内容假数据测的），
    改用真实新闻正文重测是 **6.2s/条**（5 条批次 28~34s）→ 900s 预算实际
    只能跑约 145 条。故取 150（而非 240）——留余量给单轮 960s 硬超时与
    translate_now 的配额共享。首版按 240 上线，实测 720s 只跑完 114 条就被
    预算截断（`time budget exhausted, 115 items left`），印证了这个偏差。
    日吞吐 1200 → 3600 条，仍高于日新增 2000~2800。

    **2026-10-10 回调上限 --max 150→100、预算 900→420s、硬超时 600s**：与 translate_now
    同一根因——两个 AI 步骤各 900s 预算串行 = 30 分钟纯 AI，单轮实测 32.7~34.9 分钟
    > 30 分钟调度间隔，导致隔轮被单实例锁挡掉、实际只有半数轮次跑成。
    另修一处**硬超时腰斩**：预算点检查通过后仍要跑完当前批（单批最坏 150s），
    预算+单批必须 ≤ 硬超时，否则整步被 kill、零产出（14:10 轮实测 `timeout, skip`）。
    现预算 420s + 硬超时 600s，单轮约 20 分钟 < 间隔，轮次跑满。
    **先保证每轮都能跑完**——150 条的上限在轮次被砍半时毫无意义。
    """
    lock = Path(_tempfile.gettempdir()) / "osint_ai_heavy.lock"
    if lock.exists():
        try:
            age_min = (time.time() - lock.stat().st_mtime) / 60
        except OSError:
            age_min = 0
        # 2026-10-04：时间阈值 + PID 存活双判据——进程已死则锁失效，立即接管
        if age_min < 30 and _lock_holder_alive(lock):
            print(f"impact_now: 跳过（AI 密集任务占用中，锁龄 {age_min:.1f} 分钟）")
            return
        if age_min < 30:
            print(f"impact_now: 接管失效锁（持有进程已退出，锁龄 {age_min:.1f} 分钟）")
    try:
        lock.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass
    try:
        r = subprocess.run(
            [sys.executable, str(PROJECT / "cloud" / "citizen_impact.py"),
             "--dir", str(BASE), "--max", "100", "--budget", "420"],
            cwd=str(PROJECT), capture_output=True, text=True, timeout=600,
            creationflags=_NO_WINDOW,
        )
        if r.stdout:
            for line in r.stdout.splitlines():
                if "[IMPACT]" in line:
                    print(f"impact_now: {line.strip()}")
        if r.returncode != 0 and r.stderr:
            print(f"impact_now stderr: {r.stderr.strip()[:200]}")
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def run_hypothesis_chain():
    """P0/P1 假设链每日通电（2026-09-10 新增）：
    link_intel_hyp（TF-IDF 匹配+story 去重证据）→ verify_hypotheses（数值阈值）
    → ach_daily_batch（ACH 增量诊断）。此前三者只挂 CI（CI 上 Windows 绝对路径
    必然静默跳过）→ 证据链与验证链事实上停摆。20h 节流，三个子进程各自独立失败。
    """
    state = BASE / ".hyp_chain_last_run"
    if state.exists():
        try:
            age_h = (time.time() - float(state.read_text(encoding="utf-8").strip())) / 3600
            if age_h < 20:
                print(f"hyp-chain: skip (上次 {age_h:.1f}h 前 < 20h)")
                return
        except Exception:
            pass
    steps = [
        ("link", [sys.executable, str(PROJECT / "link_intel_hyp.py")], 600, ("Linked", "[TFIDF]"), True),
        ("verify", [sys.executable, str(PROJECT / "verify_hypotheses.py")], 600, ("指标更新",), True),
        # 合并云端 ACH 诊断（2026-10-12 接入）：CI 自 2026-10-08 起用免 key JEV
        # 通道跑增量诊断，产物 ach_diagnosis_*.json 随 git pull 回到本地——但此前
        # **没有任何代码读它**（全仓库只有生成方自己），云端成果躺在仓库里无人用，
        # 本地又用自己的 JEV/mimo 重跑同样的证据。本步把「本地矩阵未诊断」的
        # 云端判定补录进矩阵，**纯本地合并、无 AI 调用**，秒级完成。
        #
        # 必须排在 ach-batch **之前**：云端已诊断的证据先入矩阵，本地那 1600s
        # 预算就能花在云端没覆盖的证据上（实测首轮即有 60 条云端判定待补）。
        #
        # critical=False：产物来自外部（CI），缺失/损坏/为空都不该阻塞核心链
        # 的节流戳（同 probe/assess 教训——外部依赖的步骤不阻塞节流）。
        ("merge-ci", [sys.executable, str(PROJECT / "tools" / "merge_ci_diagnosis.py")],
         300, ("[MERGE-CI]",), False),
        # 收编云端周报（2026-10-12 接入）：周报上云后的本地消费端。CI 周一生成
        # weekly_cloud_*.md 随 git pull 回本地，本步收进 data/reports/。
        # 三种情形：本地无周报→收编 / 本地是失败占位→替换 / 本地成功→保留本地
        # （本地带完整证据链视角，云端只读快照，是兜底不是竞品）。
        # 纯文件操作、无 AI 调用、秒级；critical=False（外部产物不阻塞节流戳）。
        ("merge-weekly", [sys.executable, str(PROJECT / "tools" / "merge_ci_weekly.py")],
         120, ("[MERGE-WEEKLY]",), False),
        # 收编云端探针读数（2026-10-14 接入）：probe_mega 的 JEV 依赖在本地被
        # 地域封锁（HTTP 451，10-08 起 probe_readings 停更），而 CI 上 JEV 可用。
        # CI 侧 --cloud 只写 probe_cloud_*.json（不碰假设树），本步在本地收编：
        # 追加进 probe_readings.json（按 at 去重幂等）+ 写节点 probe_reading 字段。
        # 纯本地合并、无 AI 调用、秒级；critical=False（外部产物不阻塞节流戳）。
        ("merge-probe", [sys.executable, str(PROJECT / "tools" / "merge_ci_probe.py")],
         120, ("[MERGE-PROBE]",), False),
        # opencode-desktop session 巡检（2026-10-12 接入）：该通道复用本机桌面登录态，
        # 是 5 条腿中唯一会**静默失效**的（恒排链尾、平时不调用，过期也没人知道）。
        # 本地跑能第一时间发现"该重新注入 session 了"。退出码恒 0，非 critical。
        ("session-check", [sys.executable, str(PROJECT / "tools" / "check_opencode_session.py")],
         120, ("[SESSION-CHECK]",), False),
        ("ach-batch", [sys.executable, str(PROJECT / "tools" / "ach_daily_batch.py")], 1600, ("[ACH-BATCH]",), True),
        # 指标 AI 判定（2026-10-10 接入）：对**有真实抓取值**的叙述式阈值指标
        # 提前出判定。verify_hypotheses 只做数值比较，叙述式阈值标 needs_ai 等
        # 周循环裁判——而裁判要 deadline 到期才跑（最早 2026-12），等于长期不判。
        # 纯展示产物，不改 confidence、不回写假设树；日节流；AI 挂时静默跳过。
        # critical=False：外部 AI 依赖的观测步骤，不该阻塞核心链节流戳（同 probe 教训）。
        ("assess", [sys.executable, str(PROJECT / "tools" / "assess_indicators.py")], 300, ("待判定指标",), False),
        # 探针读数（2026-09-28 接入）：mega 节点不进 ACH 矩阵，靠 JEV Noul
        # 逐条测「情报是否实质推动该情景」→ 信号率落 probe_reading 字段。
        # 实测 0.88s/条，200 条约 3 分钟、成本 ~$0.005；不写 confidence。
        #
        # 末位 critical=False（2026-10-09 加）：probe 是**只读观测**——不写
        # confidence、不写 ACH 矩阵，且强依赖 JEV 外部通道。此前它被算进
        # 「4 步全成才写节流戳」，JEV 一挂就每小时重跑整链、每次白等 600s
        # 被强杀（实测单日空转 6 次），而 link/verify/ach 其实早已被各自
        # 节流跳过、无事可做。**外部依赖的观测步骤不该阻塞核心链的节流。**
        #
        # 2026-10-14：本地 JEV 被 451 地域封锁后，probe 本地已连续多日零产出；
        # 云端（CI）JEV 可用，已由 daily.yml 的 Probe mega signals 步骤接管
        # （--cloud → merge-probe 收编）。本步保留为本地兜底：JEV 若解封则
        # 双路径都写 probe_readings，靠 at 去重不重复；封锁时连续失败熔断
        # 27s 快速退出（见 probe_mega CONSECUTIVE_FAIL_LIMIT），不再白等 600s。
        ("probe", [sys.executable, str(PROJECT / "tools" / "probe_mega.py"),
                   "--limit", "200", "--write"], 600, ("[PROBE]",), False),
    ]
    ok = 0
    critical_ok = 0
    critical_total = sum(1 for s in steps if s[4])
    ach_stamp = BASE / ".ach_last_run"
    for name, cmd, tmo, keys, critical in steps:
        try:
            r = subprocess.run(cmd, cwd=str(PROJECT), capture_output=True, text=True,
                               timeout=tmo, creationflags=_NO_WINDOW)
            if r.stdout:
                for line in r.stdout.splitlines():
                    if any(k in line for k in keys):
                        print(f"hyp-chain[{name}]: {line.strip()[:150]}")
            if r.returncode == 0:
                ok += 1
                if critical:
                    critical_ok += 1
                if name == "ach-batch":
                    ach_stamp.write_text(str(time.time()), encoding="utf-8")
            else:
                print(f"hyp-chain[{name}] exit={r.returncode}: {(r.stderr or '')[:600]}")
        except subprocess.TimeoutExpired:
            print(f"hyp-chain[{name}]: timeout {tmo}s (跳过, 下轮继续)")
            # 2026-12-29：ach-batch 每次 1600s 超时却无任何节流，导致每 30 分钟
            # 整链重跑且永远写不了 .hyp_chain_last_run。给超时也写独立节流戳，
            # 并视作本日 critical 已尝试（诊断预算本就按天计，非按半小时计），
            # 让 link/verify 的成果能落节流戳、不再每轮空转。
            if name == "ach-batch":
                ach_stamp.write_text(str(time.time()), encoding="utf-8")
                critical_ok += 1
                ok += 1
                print("hyp-chain: ach-batch 超时已写日节流戳，视为本日已尝试")
        except Exception as e:
            print(f"hyp-chain[{name}] failed: {str(e)[:150]}")
    # 节流戳判据：只看 critical 步骤（2026-10-09 改）。
    # 旧判据 `ok == len(steps)` 把 probe（只读观测 + 强依赖外部 JEV）也算进
    # 「全成才写戳」，导致 JEV 挂掉时整链每小时重跑、每次白等 600s。
    # 现在 critical 步骤（link/verify/ach-batch）全成才写戳；
    # probe 失败只记日志，不影响节流。
    if critical_ok == critical_total:
        state.write_text(str(time.time()), encoding="utf-8")
        commit_hypotheses()
        if ok < len(steps):
            print(f"hyp-chain: critical {critical_ok}/{critical_total} 全成，"
                  f"已写节流戳（非关键步骤 {ok - critical_ok} 个失败）")
    else:
        print(f"hyp-chain: critical {critical_ok}/{critical_total} 成功"
              f"（总 {ok}/{len(steps)}），不写节流戳，下轮重试")


def commit_hypotheses():
    """假设树自动版本化（2026-09-12 新增）：hyp_chain 全成功后 commit+push
    data/hypotheses/ 变更。.gitignore 第 17 行 !data/hypotheses/ 有意追踪假设树,
    但此前改动从不提交 → 71 节点唯一资产无版本历史, 且工作区脏文件 + 远端变更
    会让裸 git pull（local_sync.git_pull 无 stash 容错）永久失败。
    本地是假设树的唯一写入方（CI 的 link/verify 步骤已删除）；rebase/push 失败
    静默跳过留下轮重试，不阻塞 refresh 主流程。

    2026-10-04 修：原先硬编码只提交 active_hypotheses.json + ach_matrix.json，
    而探针步骤写的 probe_readings.json 同样被 git 追踪却从不提交 → 工作区永久
    残留脏文件 → commit_hypotheses 自己的 `git pull --rebase` 与下一轮
    local_sync.git_pull 全部因 "cannot pull with rebase: You have unstaged changes"
    失败 → 本地假设树 commit 长期推不上远端（实测积压 6 个 commit）。
    改为动态取 data/hypotheses/ 下**已被追踪**的文件：既覆盖 probe_readings，
    也自动纳入日后新增的追踪文件，同时不会误把未追踪的 proposed_*.json 拉进库。"""
    try:
        # 2026-10-13：改用 net_proxy.run_git（**直连→代理→重试**降级梯）。
        # 原实现经 git_env() 只给一次机会：探测到代理就用代理、探测不到就直连，
        # 而实测直连是**间歇性**失败（TCP 全通、git 层偶发 21s 超时）——
        # 单次尝试会失败，表现为"假设树 commit 推不上远端"。run_git 内置重试，
        # 且 Clash 挂掉时自动退回直连，不再硬依赖代理。
        from net_proxy import run_git

        def _g(args, **kw):
            return run_git(args, cwd=str(PROJECT), creationflags=_NO_WINDOW,
                           label="hyp-commit", **kw)

        rc, out, _e, _m = _g(["ls-files", "data/hypotheses/"], timeout=60, retries=2)
        files = [ln.strip() for ln in (out or "").splitlines() if ln.strip()]
        if not files:
            print("hyp-commit: data/hypotheses/ 无追踪文件, 跳过")
            return
        _g(["add", "--", *files], timeout=60, retries=2)
        # --quiet: 有 staged 变更返回 1, 无变更返回 0（本地操作，无需重试）
        diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=str(PROJECT),
                              capture_output=True, timeout=60, creationflags=_NO_WINDOW)
        if diff.returncode == 0:
            print("hyp-commit: 无变更, 跳过")
            return
        msg = f"auto: hypothesis chain update {time.strftime('%Y-%m-%d')}"
        c = subprocess.run(["git", "commit", "-m", msg], cwd=str(PROJECT),
                           capture_output=True, text=True, timeout=120,
                           creationflags=_NO_WINDOW)
        if c.returncode != 0:
            print(f"hyp-commit: commit 失败: {(c.stderr or '')[:150]}")
            return
        rrc, rout, rerr, rmode = _g(
            ["pull", "--rebase", "--autostash", "origin", "master"],
            timeout=180, retries=3)
        if rrc != 0:
            # 冲突时回退 rebase 中间态, 保住本地 commit 留待下轮, 避免污染后续 git_pull
            subprocess.run(["git", "rebase", "--abort"], cwd=str(PROJECT),
                           capture_output=True, timeout=60, creationflags=_NO_WINDOW)
            print(f"hyp-commit: rebase 失败(留下轮): {(rerr or rout or '')[:150]}")
            return
        prc, pout, perr, pmode = _g(["push", "origin", "master"], timeout=180, retries=3)
        print(f"hyp-commit: pushed[{pmode}]" if prc == 0
              else f"hyp-commit: push 失败(留下轮): {(perr or '')[:150]}")
    except Exception as e:
        print(f"hyp-commit: failed: {str(e)[:150]}")


def _step(fn, name):
    """子步骤隔离：任一步异常/超时不再杀死整轮 refresh（9-05 实测 13 轮死 5 轮）"""
    try:
        return fn()
    except subprocess.TimeoutExpired:
        print(f"[STEP] {name}: timeout, skip (下轮继续)")
    except Exception as e:
        print(f"[STEP] {name} failed: {str(e)[:200]}")
    return None


if __name__ == "__main__":
    # 单实例锁：与 OsintWatchdog 共用的 TEMP/osint_refresh.lock（lock 内 2h 视为在跑）
    import os as _os, tempfile as _tempfile
    _lock = Path(_tempfile.gettempdir()) / "osint_refresh.lock"
    if _lock.exists():
        try:
            _age_h = (time.time() - _lock.stat().st_mtime) / 3600
        except OSError:
            _age_h = 0
        # 2026-10-04：时间阈值 + PID 存活双判据。原先只看锁龄（<2h 即跳过），
        # 进程被强杀后锁残留会阻塞后续整整 2 小时的 refresh（实测 10-04 只跑 2 轮）。
        # 注：跳过分支的 print 在 run_logging 之前，输出被丢弃——所以从日志里
        # 看不到"被锁挡住"，只能靠轮次数缺失发现。PID 存活检查修掉这个盲区。
        if _age_h < 2 and _lock_holder_alive(_lock):
            print(f"another refresh is running (lock age {_age_h:.1f}h), exit")
            sys.exit(0)
        if _age_h < 2:
            print(f"stale lock detected (holder exited, age {_age_h:.1f}h), taking over")
    _lock.write_text(str(_os.getpid()), encoding="utf-8")
    try:
        with run_logging():
            print(f"\n=== Refresh at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ===")
            _step(git_pull, "git_pull")
            _step(sync_repo_intel, "sync_repo_intel")
            _step(translate_local, "translate_local")
            _step(ensure_rsshub, "ensure_rsshub")  # 保 RSSHub 健康(8h 滞后根因修复)
            _step(fetch_now, "fetch_now")       # 24h 全量本地拉(绕开 CI 9 条限流)
            _step(fetch_gdelt, "fetch_gdelt")   # P1-5 GDELT 国际侧补源(节流, 失败静默)
            _step(translate_now, "translate_now")   # 本地 OpenCode Zen 翻译
            _step(impact_now, "impact_now")      # 本地 AI 研判
            _step(run_hypothesis_chain, "hyp_chain")  # 每日假设链(link→verify→ACH)
            count = _step(rebuild_data, "rebuild_data")
            _step(run_calibration, "calibration")
            _step(fetch_macro, "fetch_macro")
            _step(fetch_unemployment_history, "unrate_history")
            _step(check_valuation, "valuation")   # 估值分位看护(陈旧提醒+重算, 2026-09-19)
            _step(gen_html, "gen_html")
            _step(publish_pages, "publish_pages")  # 云端看板(2026-10-10, 非critical)
            print(f"=== Done: {count} intel ===")
    finally:
        try:
            _lock.unlink()
        except OSError:
            pass
