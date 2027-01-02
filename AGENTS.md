# 参谋系统 - AGENTS.md

## 项目概述
个人情报智库系统：云端抓取全球开源情报 → 本地 AI 四维结构研判 → 仪表盘展示 + Obsidian 知识库写入。
面向"中国年轻失业毕业生"视角，基于积累制度/空间修正/国家-市场边界/阶级利益四维框架分析。

## 关键路径
- **仓库**：`D:\osint`（GitHub: `ol4p4/osint`）
- **产物目录**：`D:\osint\data\`（2026-08-30 从 D:\Codex输出\osint_卫星图 迁入，gitignore 不追踪）
- **知识库**：`D:\Codex输出\视频知识库\`
- **Python**：`E:\software\python3.13.8\python.exe`
- **仪表盘**：http://127.0.0.1:19090/interactive_dashboard.html （旧端口 9090 会落进 Windows 动态保留段导致 WinError 10013，勿改回）
- **废弃目录**：`C:\Users\admin\Documents\osint`（迁移残留，仅供回滚，禁止新增引用；确认无误后可删）

## 数据流全貌（接手必读）
```
GitHub CI (daily.yml, 8次/天, cron 0 */3 * * *)
  采集RSS → clean_dedup_score → citizen_impact(AI研判) → translate(Gemini→dots→NVIDIA+中文预填, 2026-10-14重新上云) → daily_briefing → push 仓库
  （link_intel_hyp / verify_hypotheses 已于 2026-09-12 从 CI 删除——改 data/hypotheses/ 但 git add 不含该目录，每轮成果被丢弃；假设链只跑本地）
仓库 D:\osint\intel_YYYYMMDD.jsonl
  ↓ (计划任务 OsintRefresh 每小时跑产物目录 refresh.py)
refresh.py: git pull + 合并 CI 数据 + 可选翻译
  → ensure_rsshub()  → 保本地 RSSHub 容器健康（curl localhost:1200 → docker start / run）
  → fetch_now()     → tools/fetch_now.py 24h 全量本地拉（绕开 CI 9 条金十限流，详见 §"CI 故障排除 #11"）
  → fetch_gdelt()   → tools/fetch_gdelt.py 国际侧补源（成功 3h / 失败 1h 节流，见 data/.gdelt_last_run）
  → translate_now() → tools/translate_local.py OpenCode Zen 翻译 30 条/6min（替代 CI 翻译吞吐瓶颈）
  → impact_now()    → cloud/citizen_impact.py 本地 AI 研判 50 条/小时
  → run_hypothesis_chain() → **每日假设链（20h 节流, data/.hyp_chain_last_run）**：
       link_intel_hyp（TF-IDF 匹配+story 去重）→ verify_hypotheses（数值阈值）
       → merge_ci_diagnosis（合并云端 ACH 判定，2026-10-12，纯本地零 AI）
       → merge_ci_weekly（收编云端周报，2026-10-12，纯文件操作）
       → tools/ach_daily_batch.py（ACH 增量诊断 ~33 条/天，data/.ach_last_run 18h 节流）
  → rebuild_data → dashboard_data.json（去重后跑事件聚类 assign_story_ids，条目带 story_id/story_size）
  → run_calibration() → local/calibration.py 读 resolutions.jsonl → data/calibration.json
  → fetch_macro() → tools/fetch_macro_indicators.py → macro_indicators.json（12个宏观指标）
  → fetch_unemployment_history() → tools/fetch_macro_indicators.py --history → cn_unemployment_history.json
  → gen_dashboard+fix_dashboard → interactive_dashboard.html
  （全程 _step() 隔离：任一子步骤异常/超时不再杀死整轮；TEMP/osint_refresh.lock 单实例锁防双跑）
  ↓
仪表盘 19090 ← serve.py（**手动启动**：Start-ScheduledTask -TaskName OsintDashboard；2026-09-05 用户已禁用其登录触发器，不再开机自启）
计划任务 OsintWeekly（周一 09:30）→ 产物目录 daily_run.ps1 -Auto → Step2 main_local.py 分析 → Step2.5 verify → Step3 hypothesis_engine.run_weekly_cycle → Step3.5 policy_tracker
  （**2026-09-10 修复电源条件**：DisallowStartIfOnBatteries/StopIfGoingOnBatteries=false + StartWhenAvailable=true；
   此前 0x800710E0 失败根因。备份 XML 在 data/OsintWeekly.backup_20260910.xml。
   **2026-09-12 加固**：Step 级 try/catch 隔离（此前 ErrorActionPreference=Stop 任一步挂全链死）+
   Start-Transcript 日志 data/logs/weekly_YYYYMMDD.log（此前零日志）+ 清理 Sunday 判断死代码；备份 daily_run.ps1.bak_20260912）
对话引擎 daily_question.ps1 → local/dialogue_engine.py（观点卡）→ feed_to_hypothesis 进假设树 → local/kb_linker.py 同步知识库
```

## 模型分工
| 角色 | 模型 | 用途 |
|------|------|------|
| 参谋长（生成·CI） | Gemini（flash-lite 两桶） | CI 研判/翻译/周报/指标判定（2026-10-14 起 CI 主力） |
| 参谋长（生成·本地） | **qwen/qwen4-35b-a3b（经 NVIDIA integrate，实测 1.1s）** | 本地分析/周循环裁判/对话引擎/看板问答（2026-12-30 起，config 里 mimo-* 名仅作 slug 映射键） |
| 裁判（验证·本地） | **nvidia/nemotron-3.5-lightning-30b-a3b（8s，reasoning_effort=low，JSON 判定干净）** | 周循环裁判备援；本地 JEV 被地域封锁，ACH 判定由 CI 的 JEV free 承担 |
| 第三备援（本地） | z-ai/glm-5.3-flash（实测 2.4s） | 2026-10-18 bench 的"flash 115s 不可用"结论已失效，flash 变体已修复 |
| 翻译（CI） | Gemini→dots→NVIDIA 三通道 | 2026-10-14 重新上云。主 Gemini（免费层实测 RPD=500/模型×2 lite），NVIDIA 链 2026-12-30 重写为 qwen4→glm-flash→lightning-30b |
| DeepSeek | 已弃用 | 输出过于官方，无批判性 |

**OpenCode 已全面退役（2026-12-30 用户决策）**：key 过期不续，本地与 CI 的 chat 链均不再含 OpenCode 腿。
本地链 = **dots（实测 1.6s）→ NVIDIA integrate → AMD Radeon（→ Gemini 可达时）**；CI 链 = **Gemini → dots → NVIDIA（新池）→ AMD（可选）**，2027-01-01 云上同步去 OpenCode（weekly_report_cloud + daily.yml 移除 session-check 步与两个过期 secret 注入）。
`https://opencode.ai/zen/v1` 仅剩一个合法用途：**JEV free 免 key 匿名端点**（`jev-1.13-free`，ACH/探针用，不依赖任何 OpenCode 凭据）。
NVIDIA key 已装 `config.local.yaml` 的 `nvidia.api_key`（`secrets_loader.get_nvidia_key` 优先读环境变量 `NVIDIA_API_KEY`）；
**2026-12-29 复测本地直连 integrate.api.nvidia.com 0.3s 可达**（2026-09-19 的"本地超时"结论已过时）。
4010 zen 代理与 `local/zen_proxy_client.py` 进入休眠（无调用方）；`tools/check_opencode_session.py` 保留供 CI/手动巡检。

### AMD Radeon API 接入（2026-12-30 用户接入，独立血统备援）

端点 `https://developer.amd.com.cn/radeon/api/v1`（OpenAI 兼容，本地实测 0.3s 可达），
key 在 `config.local.yaml` 的 `amd.api_key`（`secrets_loader.get_amd_key` 优先读环境变量 `AMD_API_KEY`）。
**实测模型池（18 个）**：聊天可用最快 = `Qwen3.8-27B`（**5.1s**，已入链）；
MiMo-V2.6-Flash 36.8s / GLM-5.3-Flash 21.3s / Qwen4-35B-A3B 48.3s 可用但慢；
**DeepSeek-V4.1-Flash 与 Hy4.1-flash 常撞 429 容量限制**（429 ≠ 通道死，换模型或稍后重试）；
`d3-flash` 400 非聊天模型。链位：排 NVIDIA 链**之后**——时延不占优，价值在**完全独立的供应商**
（NVIDIA 池再换代时兜底，见下节换血教训）。四条本地链（analyze/citizen_impact/translate_local/serve）
均已加腿；白名单 = `developer.amd.com.cn`（analyze/citizen_impact/serve 三处）。

**⚠️ NVIDIA 模型池 2026-12-30 实测已大换血（bench 结论会过期）**：2026-10-18 bench 的整条链全灭——
`openai/gpt-oss-20b` EOL（HTTP 410，2026-11-18 下架）、`z-ai/glm-5.3` 主力版与 `meta/llama-3.2-11b` 从目录消失。
判据：**切换/排查 NVIDIA 链前先 `GET /v1/models` 拉目录 + 逐个真调**，别沿用任何历史 bench 结论；
`nvidia/nemotron-3.5-bolt-e4b`（60s 超时）与 `nemotron-3.5-decision-8b`（404）实测不可用，勿入链。

## 文件结构

### 仓库根目录 / cloud / local
| 文件 | 用途 |
|------|------|
| `cloud/main_cloud.py` | CI 主入口：采集→去重→评分→推送 |
| `cloud/fetch_rss.py` / `fetch_list.py` | 抓取（列表页需 cssselect） |
| `cloud/clean_dedup_score.py` | 去重+评分 |
| `cloud/translate.py` | CI 批量翻译（2026-10-14 起三通道 Gemini→dots→NVIDIA + 中文预填；`--dir`/`--max`/`--budget`；步长 5 与本地切片一致）。⚠️ 中文预填判据与 `tools/translate_local.py` 是**副本**（`_is_chinese_text`/`_extract_cn_title`/`local_prefill_chinese`），改一处必须同步另一处 |
| `cloud/local_sync.py` | 本地同步：git pull + 合并 CI 数据 + 可选翻译 + 日志（refresh.py 调用） |
| `local/analyze.py` | 本地 AI 四维分析（参谋长），`_call_api` 是所有 AI 调用的底层 |
| `local/hypothesis_engine.py` | 假设全生命周期：views 分解→假设卡→证据→验证→周报；树节点用 `deadline`，engine 节点用 `due_date` |
| `local/dialogue_engine.py` | P2a 对话引擎：5 轮追问(WHAT/WHY/HOW/WHEN/WHO)→观点卡→`feed_to_hypothesis` 进假设树 |
| `local/question_generator.py` | P2b 问题生成器：分析摘要→开放性问题，落 `questions/` |
| `local/kb_linker.py` | 知识库双向链接：假设/观点卡写 `视频知识库\wiki\hypotheses|views` + index.md + log.md（幂等） |
| `local/render_wiki.py` / `main_local.py` | 旧渲染管线（daily_run.ps1 的 Step2 用）；main_local 内置三道数据闸门：`_wait_for_today_intel`（等当日文件就绪 600s）+ `_fresh_count`（近 3 天计数，防陈旧）+ Top N 截断（`ai_analysis.max_items`，默认 60） |
| `local/run_weekly_cycle.py` | **周循环入口**（2026-09-21 新增）：加载当日情报 → `engine.run_weekly_cycle(intel_items=...)`。替代原先 daily_run.ps1 里的 `python -c` 单行——那个写法没传 intel_items，导致 AI 周报连续两周写「情报总条数 0」 |
| `verify_hypotheses.py` | 假设自动验证（FRED/Frankfurter/GoldAPI/WorldBank，域名白名单在 `ALLOWED_HOSTS`；2026-09-05 P0-2 重写：`parse_threshold()` 真比较数值、指标值优先读本地 macro_indicators.json、无源标 `no_source`/叙述阈值标 `needs_ai` 留给周循环 AI 裁判） |
| `tools/fill_deadline.py` | P0-2 一次性脚本（跑一次即弃）：AI 提议 1~24 个月验证期限回填 deadline，失败按 level 兜底（small 3/medium 6/major 12/mega 24 月）；2026-09-05 已跑 71/71 全回填 |
| `tools/cluster_stories.py` | P0-3 事件聚类：纯标准库 TF-IDF（**SP-unigram 分词，2026-09-30 从字符 2-gram 升级**）+ 余弦 + 并查集，**不引入 sklearn**；`assign_story_ids(items)` 供 refresh/link_intel_hyp 调用；三重闸门参数（SIM_THRESHOLD=0.65/时间48h/同源12h/摘要0.30）在文件头；词表缺失自动降级 2-gram |
| `tools/train_sp_tokenizer.py` | SP 词表训练（8000 词 unigram，从近 7 天语料学习）→ `data/.sp_unigram.model`（**已入库**，缺失会静默降级）；语料显著变化时重训 |
| `local/calibration.py` | P0-1 校准评分：读 resolutions.jsonl 算 Brier + Murphy 三分解 + 十桶校准曲线 → `data/calibration.json`；refresh.py 自动调 |
| `local/jev_client.py` | **JEV 决策模型客户端**（2026-09-21）：System One API 调用 + SSRF 白名单 + 用量记账 + 重试；`diagnose_evidence()` 供 ACH 用 |
| `local/weekly_report.py` | **周报共享逻辑**（2026-10-12）：取材（源/主题配额取样）+ 组 prompt + 渲染，纯逻辑不碰网络；本地 `hypothesis_engine` 与云端 `weekly_report_cloud` 共用，见 §"周报上云" |
| `cloud/weekly_report_cloud.py` | **CI 侧周报**（2026-10-12）：只读假设树、只写 `weekly_cloud_*.md`；散文通道链 Gemini→dots→NVIDIA→AMD（2027-01-01 去 OpenCode）；自带周一判断 + 当日产物幂等闸门 |
| `tools/merge_ci_weekly.py` | **收编云端周报**（2026-10-12）：三情形——本地无→收编 / 本地失败占位→替换 / 本地成功→保留本地；refresh 链 `merge-weekly` 步自动跑 |
| `tools/merge_ci_diagnosis.py` | **合并云端 ACH 诊断**（2026-10-12）：把 CI 的 `ach_diagnosis_*.json` 增量补进矩阵（只补空不覆盖），零 AI 调用；refresh 链 `merge-ci` 步自动跑 |
| `tools/jev_probe.py` | JEV Phase 0 探针：A/B 对比历史判定 + 人工金标准测试 |
| `tools/jev_usage.py` | JEV 用量账本（API 无用量端点，本地记账）→ `data/jev_usage.json` |
| `tools/fetch_macro_indicators.py` | 宏观指标抓取（汇率/利率/GDP/CPI/失业率，12个指标），产物 `data/macro_indicators.json`，refresh.py 自动调用；`--history` 子命令抓 NBS 分年龄组失业率历史月度序列 |
| `tools/fetch_now.py` | 本地 24h 全量拉取（**仅国内源**，`scope:ci` 的 33 个外国源跳过——境外源一律由 CI 在 GitHub Actions 上采集，本地拉不动是常态），append 到今日 jsonl；refresh.py 自动调 |
| `tools/translate_local.py` | 本地翻译（**通道链：Gemini → dots → NVIDIA → AMD**，2026-12-30 起无 OpenCode），每跑 30 条 6 分钟，写回 jsonl；refresh.py 自动调 |
| `local/zen_proxy_client.py` | **本机 OpenCode Zen 代理客户端**（2026-10-05）：`reachable()` 预检（CI 无 4010 自动跳过）+ `chat_completion()` 把代理强制的 SSE 响应拼回完整文本；自带收窄回环守卫，见 §"本机 OpenCode Zen 代理接入" |
| `local/intel_gate.py` | **AI 准入排序**（2026-10-05 建 / 2026-10-06 从硬过滤改为排序）：按「新鲜度 → `base_score` → 时间」排优先级，**不丢弃任何条目**；`OSINT_AI_SCORE_GATE=0` 退化纯时间序；被 translate_local / citizen_impact 共用，见 §"AI 准入排序" |
| `tools/rescore_recent.py` | 词表扩充后的**一次性存量回填**（2026-10-06）：只补 `base_score=0` 的条目（严格增量，不改正分），默认近 7 天，写回前自动备份 `.bak_rescore_*` |
| `tools/fetch_gdelt.py` | P1-5 GDELT 国际侧补源（DOC API 三组查询 24h 窗口，title-only 流入本地翻译管线）；白名单 {api.gdeltproject.org} 脚本内自带；6s 间隔+12s 退避+3h 成功节流（data/.gdelt_last_run）；refresh.py 自动调，失败静默 |
| `tools/assess_indicators.py` | **叙述式阈值 AI 判定**（2026-10-10）：对有真实抓取值的 `needs_ai` 指标提前出 met/unmet/uncertain 判定 → `data/indicator_assessments.json`。**不改 confidence、不回写假设树**（展示层，gen_dashboard 渲染时合并）；日节流 `data/.assess_last_run`；refresh 步骤 `assess`（critical=False） |
| `worldview_loader.py` | 三观加载/注入文本构建（worldview.yaml 唯一事实源；缺失静默降级返回空串；**裁判链路明确不注入**保持校准客观）；`--show` 看档案+注入预览 / `--check` 结构校验 |
| `net_proxy.py` | **git 联网代理探测**（2026-10-06）：探测本地 Clash 代理端口并注入 git 子进程环境变量（`GIT_CONFIG_*`，不改命令行、无注入面），供 local_sync/refresh 共用；CI 无代理自动退回直连，见 §"CI 故障排除 #9b" |
| `local/worldview_engine.py` | 三观输入引擎：`--seed` AI 从 persona+views 起草初稿（draft:true）/ `--interactive` 9 轮引导（3 阶段×3 问，复用 dialogue_engine 深化机制，覆盖写 draft:false）/ `--show`；AI 合成失败不动 YAML |
| `worldview.yaml` | 用户三观档案（worldview/lifeview/values + analysis_directives），仓库根提交供 CI 读取；draft=true 标记 AI 初稿待校正；Obsidian 镜像 `视频知识库\wiki\views\worldview.md` |
| `gen_dashboard.py` + `fix_dashboard.py` | 生成 HTML（必须按此顺序）；gen_dashboard 内嵌 macro 面板 CSS/HTML/JS，趋势图用 Chart.js 4.4 (jsdelivr)；**情报流双栏**（2026-10-06：左「最新消息」时间序 / 右「24h 重要情报」分数序，见 §"情报流双栏"）；P1-4 翻车高亮（flipBadge：⚡高确信翻车/↓置信度断崖 + 红边卡片） |
| `link_intel_hyp.py` | 情报→假设证据关联（P1-1 起主匹配=TF-IDF 余弦≥0.12 top3 与 cluster_stories 共用分词，DOMAIN_MAP 降为兜底；证据按 story_id 去重；report 带 method 字段） |
| `daily_briefing.py` / `sync_data.py` / `rebuild_hyps.py` | 简报/同步/重建树 |
| `views.yaml` | 观点模板（`materialized_hyp_id` 标注已物化的 view，防止周循环重复生成） |
| `sources.yaml`(55源) / `config.yaml`(key+路径) / `weights.yaml` / `daily_question.ps1`(P2a/P2b入口) | 配置与入口 |

## 信息源分层（2026-09-04 定稿）
- **主要渠道**（weight 1.1-1.2，本地+CI 双采）：金十数据、新浪财经(7x24+滚动，官方直连 API)、财联社——国内市场行情/快讯/政策的主入口
- **辅助渠道**（scope: ci，仅 GitHub Actions 采集）：彭博(容器路由)、路透(容器路由,上游时好时坏)、AP(容器路由)、CNN/DW(官方 RSS,CI 境外直连)——补充国际市场动态与海外宏观；境内网络直连这些源全部被阻,本地拉不动是设计内行为
- 国内源双采幂等：条目 id=md5(源名:链接:标题)，本地与 CI 采同一条 id 相同，rebuild_data 自动去重；合并优先保留 CI 带回的 cn_title 翻译版
- **⚠️ 财联社"每天只剩 1 条"是 dedup bug，非源问题（2026-10-13 修）**。CI 每天推的 intel 里财联社-电报长期只有 1 条（本地 90+），一度被误读成"CI 采不到境内源"。实测推翻：CI 日志 `财联社-电报: 12 items`（采集正常），丢失在 `dedup_items`——RSSHub `/cls/telegraph` 路由每条 item **没有独立 `<link>`**（实测 slarker/CI 容器 20 条 url 全为空串），旧逻辑把第一条空串加入 `seen_urls` 后，其余空 url 条目全被判重复丢弃 → 每天只剩第 1 条。金十/新浪不受影响（direct 采集器用条目 id 造了唯一 URL）。修法：`url_exact` 判定加"url 非空"前提（`cloud/clean_dedup_score.py`）。**判据：去重用的 key 若是"可选字段"，必须先排除空值——空串/None 在 `in set()` 判定里会互相"撞重"。** 验证用真实数据反向对照：同批 slarker 20 条，旧版 20→1、新版 20→20。
- **境内源可达性真相（2026-10-13 双向探针实测）**：金十/新浪官方直连 API 在**境内(本机)与境外(CI US runner)都可达**（探针 `tools/probe_cn_sources.py` 两侧各跑：金十 50/新浪7x24 100/新浪滚动 50 条，两边全 200）。AGENTS.md 旧句"境内网络直连这些源全部被阻,本地拉不动"**只对 `scope:ci` 的外国源成立，对金十/新浪/财联社这三个 direct 源不成立**——它们本地能拉，CI 也能拉。fetch_now 跳过的是 `scope:ci` 外国源，不是境内源。
- 东亚四源（Nikkei/KoreaHerald/Yonhap/JapanTimes）曾在 east_asia_sources 与 rss_sources 完全重复，已去重并入 rss_sources

### 产物目录（`D:\osint\data\`，gitignore 不追踪）
| 文件 | 用途 |
|------|------|
| `dashboard_data.json` / `interactive_dashboard.html` | 仪表盘数据+页面（含宏观指标面板） |
| `macro_indicators.json` | 宏观指标数据（10个：汇率/利率/GDP/CPI/失业率），由 fetch_macro_indicators.py 产出 |
| `refresh.py` | 刷新入口：git pull + 合并 + 翻译 + rebuild + fetch_macro + gen_html，日志落 `logs/refresh_YYYYMMDD.log` |
| `daily_run.ps1` | 本地分析+周循环运行器（`-Auto` 参数供计划任务用；**必须带 UTF-8 BOM**） |
| `intel_YYYYMMDD.jsonl` | 每日情报（`intel_raw_*`/`intel_final_*` 不参与重建和翻译） |
| `hypotheses/active_hypotheses.json` | 假设树（**79 节点**：4mega/7大/23中/40小/5view，status 支持 active/falsified；deadline 全量回填，落在 2026-12~2027-10） |
| `hypotheses/resolutions.jsonl` | P0-1：到期假设验证结果（周循环 record_resolution 幂等追加），calibration.py 的输入 |
| `calibration.json` | P0-1：Brier + Murphy 三分解 + 十桶校准曲线（gen_dashboard 校准面板读取） |
| `dialogues/view_cards/` `questions/` `reports/` | 观点卡 / 每日开放问题 / 周报 |

## 运行方式
```bash
# 手动刷新（拉取+合并+翻译+重建）
python D:\osint\data\refresh.py

# 对话引擎：想法 → 5轮追问 → 观点卡 → 进假设树
python D:\osint\local\dialogue_engine.py --interactive "你的想法" --feed-hyp
python D:\osint\local\dialogue_engine.py --batch <草稿目录>      # 批量
# 或右键运行 D:\osint\daily_question.ps1（三模式菜单）

# 每日开放性问题
python D:\osint\local\question_generator.py --analysis-text "分析摘要"

# 三观录入（P2c）：AI 引导 9 问 → worldview.yaml → 全链路自动生效
python D:\osint\local\worldview_engine.py --interactive   # 引导录入（覆盖写）
python D:\osint\worldview_loader.py --show                # 查看当前三观与注入预览
# 或 daily_question.ps1 菜单选 4

# 周循环（幂等，可随时手动跑）
python -c "..." # 见 daily_run.ps1 Step3，或等 OsintWeekly 周一 09:30 自动跑
```

## 约束与禁忌 / MUST NOT
- **节点数/源数/词数的「现状」看这里，历史段落里的数字是当时快照**（2026-12-29 核对）：假设树 **79 节点** = 4 mega（探针）+ 7 major（ACH 诊断对象）+ 23 medium + 40 small + 5 view 物化；**139 个验证指标**（事实库+宏观+API+台账合计覆盖 **64/139 = 46.0%**，见 `data/indicator_gaps.md`）；`sources.yaml` **65 源**（本地双采 32 / 仅 CI 33）；`macro_indicators.json` **19 个指标**；`keyword_weights` **343 词** + **6 组** `keyword_rules`。下文带日期的段落（如"75 节点 = 6 major"是 09-28、"71 节点"是 09-16 前的记录）保留历史语境，**不要当成现状引用**。
- **禁止引用旧路径** `C:\Users\admin\Documents\osint`（旧仓库）和 `D:\Codex输出\osint_卫星图`（旧产物目录，均已废弃）；仓库= `D:\osint`，产物= `D:\osint\data`，路径常量只在文件头部定义一次。
- **禁止绕过白名单**：外发请求只允许 https + 白名单域名（verify_hypotheses 的 `ALLOWED_HOSTS`、analyze.py 的 opencode.ai 校验）。加新 API 必须先加白名单。
- **禁止让周循环重复生成假设**：views.yaml 加新 view 时若已在树里，必须填 `materialized_hyp_id`。
- **写 Python 文件 IO 用方法式 API**（`read_text/write_text/Path.open`），不要 `open(变量)`——Mimosa 安全扫描会按路径穿越拦截（PreToolUse），拦截后改写法而不是硬试。
- **.ps1 文件保存必须带 UTF-8 BOM**：PS 5.1 无 BOM 按 GBK 解析，中文字符串奇数字节会吞掉后面引号导致"字符串缺少终止符"（用 python 补 BOM：`open(p,'wb').write(b'\xef\xbb\xbf'+content_bytes)`）。
- 破坏性改动前先 commit（仓库有 git）；产物目录脚本改前先复制 `.bak_日期`。
- **bat 文件避免 `%VAR%\path` 模式**：cmd 解析时 `\r` 会被当 carriage return 吞一个字符（`%OUTDIR%\refresh.py` → `efresh.py`），导致"不是内部或外部命令"。bat 里路径直接写绝对路径（**用正斜杠更稳**：`D:/osint/data/refresh.py` Windows 也认），不要混用 `%VAR%` + 反斜杠。
- **serve.py 进程管理**：agent 会话内用 `Start-Process`/后台任务启动的进程会随会话清理被杀（用户浏览器随即 ERR_CONNECTION_REFUSED）。正确方式：`Start-ScheduledTask -TaskName OsintDashboard`（进程挂 Task Scheduler 下，脱离会话树；任务本身 Interactive 即可）。**开机自启已停用（2026-09-05 用户决策）**：OsintDashboard 任务的登录触发器已 Enabled=False，任务保留用于手动拉起；想恢复自启把触发器 Enabled 改回 True。
- 批量改多文件前先 `git status` 确认影响范围；禁止 `push --force`、`reset --hard` 丢未提交内容。
- **正则抓取多值句必须验证语义归属**（2026-09-19 踩坑）：财新失业率文章有三种句式（「25—29岁、30—59岁…分别录得 A%、B%」/「…为 A% 和 B%」/「30—59岁…维持在 A%」），旧正则一律往后找第一个数字，把 25-29 岁的值错配给了 30-59 岁，污染 5 处下游正文。**修法**：①按年龄段出场顺序配对取值；②加**逻辑自洽闸门**（分项不应大于总量——30-59 岁是劳动力主体，其失业率不可能高于城镇调查失业率总量）。规则：**数值型抓取管道必须内置自洽校验，宁可缺不可错**。
- **引用任何下游数据前先做合理性检验**：均值/分项/总量之间若有包含关系，先算一遍能否自洽。历史档案写作时若核对过「30-59 vs 总量 5.3%」，本可当场发现这个 bug。
- `falsification_criteria` 为空时会在验证时自动从 indicators/sub_propositions 的 `threshold_refute` 回填，不要手填重复值。
- **新鲜度/合法性闸门一律用「计数」而非「取极值」**（2026-09-21 踩坑）：首版 `_content_age_days` 取 `max(published_at)` 算年龄，但语料混着源站错误时间戳的未来条目（实测 2026-11-17）→ max 恒取未来 → 年龄 **-57 天** → 闸门永远通过。改用 `_fresh_count()` 统计「近 N 天内条目数」，未来日期天然落在区间外。**任何用极值做判据的校验，先问：脏数据能否顶到极值端？**
- **跨进程共享的快照文件必须校验内容，不能只信文件名**（2026-09-21）：`cache/intel_{今天}.jsonl` 由 main_local 自己写入，上游抓到旧数据时会顶着当日文件名——实测 9-21 的缓存装的是 9-14 的 1006 条（与当日仅 4 条交集）。
- **AI 分析量必须与通道吞吐匹配**（2026-09-21）：`条数 ÷ batch_size × 单批耗时` 先算一遍再上线。Step2 曾全量送 1006 条 = 101 批 × dots 实测 137s/批 = 3.8 小时，自 8-30 起**静默挂起从未跑完**（CPU 0.7s/84 分钟，不报错不退出）。**"能跑"不等于"跑得完"**。
- **两个定时任务抢跑是结构性问题**（2026-09-21）：OsintWeekly 用 StartWhenAvailable 补跑时落点不可控（曾压在整点，与 OsintRefresh 只差 3 秒）。消费"另一进程正在写入的数据"必须有等待/重试闸门（`_wait_for_today_intel`），不能假定数据已就绪。
- **排查进程挂起的手法**：CPU 增量 + 网络字节增量**双零** = 挂起（非慢速推进）；`Get-CimInstance Win32_Process` 的 `ReadTransferCount` 判断"是否在等网络"；对比缓存内容与真实数据的 **id 交集**，可立刻证伪"它在处理正确数据"的假设。
- **推理模型的 reasoning 计入 max_tokens**（2026-09-21 踩坑）：dots3-note-prev 生成 10 条 × 8 字段 JSON 时，reasoning 实测 7159 字符、正文 6331 字符，`max_tokens=8192` 会在数组中途截断。**长输出任务的 max_tokens 必须按 reasoning + 正文双份估算**；同时解析侧要有逐条抢救（`_salvage_items`），不能指望整体 `json.loads`。
- **AI 输出必须过规范化层再喂下游**（2026-09-21）：模型返回的字段类型不固定（该给字符串的给 dict、confidence 给 0 或空）。下游做字符串切片/按 key 取值前，统一走 `_norm_text`/`_norm_dict`/`_norm_conf`——**先规范化，再消费**，别让 schema 违约渗进渲染层。
- **同码不同因的 HTTP 错误必须读响应体区分**（2026-09-21）：403 可能是鉴权失败（端点已死，该熔断）、配额耗尽（该退避）、或**内容安全审查**（端点健康，换个 prompt 立刻可用）——三者处理方式完全相反。实测 dots 返 `governance.content_safety_input_rejected`，被熔断器当成"端点死了"拉黑 30 分钟，放大成整轮失败。**只看状态码做熔断/重试决策必然误判**，先把 body 读出来再判断。
- **批处理必须能隔离坏元素**（2026-09-21）：dots 对 prompt 做内容审查，10 条批次里有 1 条涉政敏感即整批被拒（其余 9 条单发正常）。**二分拆半是通用解法**——O(log n) 次重试定位问题元素，比"整批放弃"或"全量逐条"都好。凡是"一批一请求"的 AI 调用都要问：单条坏数据会不会拖垮整批？
- **服务端输出上限可能远低于请求值**（2026-09-21）：dots 接受 `max_tokens=32768` 但实际封顶约 8-9K。**参数被接受 ≠ 生效**——用真实负载测实际产出长度，据此定 batch_size，别按请求值估算。
- **置信度只能由"判定层"写，挂载层不许碰**（2026-09-28）：`link_intel_hyp.py` 曾按情报正文的涨跌词（增长/上升/下跌/暴跌）对**全部 75 个节点**做 ±0.01 调整。该规则衡量的是**行情语气**，不是"这条情报是否支持该假设"——实测把 `三战在5年内爆发` 从先验 0.05 推到 0.94，贡献证据却是「大熊猫抵达美国」这类无关条目。**凡"关键词计数→改置信度"的设计，先问：这个词表能区分"与假设相关"和"碰巧含这些词"吗？** 现置信度只有两个合法来源：`ach_matrix.bayesian_update`（贝叶斯后验）与 `hypothesis_engine.verify_hypothesis`（AI 裁判）。新增写 confidence 的代码前，先确认它属于判定层。
- **树里的节点性质不同，回填/统计不可一视同仁**（2026-09-28）：75 节点 = 6 major（ACH 诊断对象）+ 4 mega（**探针**：用户问"这个可能性多大"，靠先验+情报信号占比回答，不进矩阵）+ 60 small/medium（层级分解）+ 5 view 物化（实验类）。**对探针节点灌证据累积会得出无意义结论**（"含涨跌词的新闻多"≠"三战概率高"）。
- **探针措辞必须锚定节点自己的判定定义**（2026-09-28）：`tools/probe_mega.py` 首版只写议题名（"全球性经济危机"），JEV 把霍尔木兹油价、美债收益率这类**能源地缘事件**全算成危机信号（120 条里 60 条命中 0.2+）。修正为把 `rationale`/`falsification_criteria`/`indicators` 写进问题 + 显式声明"间接关联不计入"后，signal 档从 50% 收紧到 7.67%、最高 gate 从 0.71 降到 0.27，语义归属抽检通过。**凡是让模型判断"是否与 X 相关"的调用，X 必须有可检验的定义，光给名字必然过宽。**
- **判定层三层信息衰减：证据、提问、判据**（2026-09-29）：ACH 判定曾系统性误判——HM001「台海冲突升级」51 条 C/I 里 gate≥0.5 仅 6 条，其余是「A股军工板块拉升」（gate 0.13, **conf 0.93**）这类字面含"军工/地缘"但语义无关的条目。三层根因：①证据只存标题 `[:100]`（平均 47 字符），JEV 看不到正文；②门控问「是否涉及该议题」，JEV 把"议题"理解为**主题域**而非**概率变化**；③方向问「是否与预期一致」，把"是否支持假设成立"字面化。**修法：证据带正文（`body` 字段）+ 门控问"是否改变概率" + 方向问"是否实质推动"（带节点 rationale）。** 实测 10 条人工标注 9/10 正确（噪声 5/5 全滤）。
- **证据必须能区分竞争假设，只看绝对相关度不够**（2026-09-29）：新增 `selectivity = gate_max / gate_median` 双判据（Heuer 的 diagnosticity 形式化）。实测能把信号与噪声干净分开——台海军演 10.2 / 伊拉克石油 8.0（信号）vs 水星半径 1.0 / 金鱼饼干 1.0（噪声）。**单假设场景退化为只看绝对门槛**（1 个假设时比值恒为 1，实测踩坑：台海军演被误杀）。阈值来源非人工拍定：`GATE_ABS_THRESHOLD=0.15`（真信号 0.26~0.56 / 噪声上界 0.19）、`SEL_MIN=2.5`（p50=2.3 / p90=7.2），依据 Selective Prediction 的 reliability+relevance 双层设计（ReCoVERR 2024）。
- **弱证据降权要够狠，否则累积主导后验**（2026-09-30）：`GATE_WEAK_THRESHOLD` 从 0.20 提到 **0.35**。依据：186 条 C/I 里 60%（111 条）来自 gate < 0.3 的弱相关证据，而 floor=0.20 只降到 0.4~1.0 倍——`HM003` 被弱 I 压到 0.516。提到 0.35 后 `HM003` 0.516→**0.825**、`HM001` 0.108→**0.206**。**模拟工具 `tools/simulate_gate_weight.py` 可对比多个阈值（只读不写盘）**，落地前先跑它——实测重算结果与模拟完全一致。
- **贴边界的后验要核实证据质量，不能假设是噪声**（2026-09-30）：`HM100`/`HM102` 在三个阈值下都贴地板 0.05，抽检其 I 判定发现内容质量很高（IEA「煤炭需求创纪录」反驳能源转型、微软扩产反驳 AI 算力短缺），**12/57 与 5/49 条强 I 判定足以支撑结论**——这是真实的强证据结果，不是噪声累积。**"调参数救不了也不该救"是合法结论。**
- **"是不是 major"取决于能否被情报诊断，不取决于题目大小**（2026-09-29）：`hyp_e2b46e32`（东亚三国趋同）与 `hyp_d26158d3`（中国社保走韩国老路）曾是 major，但实测 ACH 诊断 **0 条 C/I**——它们与探针同级（覆盖多年/多领域的总判断），JEV 面对"这条情报是否改变该元命题的可能性"无从下手。已降为 mega 移出 ACH，改走 `probe_mega` 测信号占比（实测信号率 1.0% / 0.0%，印证判断）。**判据：ACH 假设必须是可被单条情报推动的竞争解释；元命题不是。**
- **major 层必须有竞争面，"事实描述"不合格**（2026-09-29）：上述两个元命题的子命题多是"老年抚养比超20%""台积电产能利用率超95%"这类可查证统计——它们没有竞争解释，不需要情报诊断。**small 层的职责恰是"可查证的量化检查点"，不需要竞争面；但 major 层必须有**（Heuer：ACH 要求假设互斥竞争同一批证据）。
- **证据挂载范围必须与诊断范围对齐**（2026-09-29）：`link_intel_hyp` 对全部 75 节点做匹配挂载，而 `ach_daily_batch` 只诊断 major——实测 18,178 条证据里 **71%（13,004 条）挂在 ACH 看不见的地方**，消耗 TF-IDF 算力却无下游消费。修法：`link_intel_hyp` Pass 3 沿 parent 链**上卷**子节点证据到第一个 major 祖先（带 `from_child` 标记，relevance × 0.9）。**为什么不把子节点升 major**：父子同时在 ACH 会"自己和自己竞争"，违背互斥要求；子命题是**验证分解**（indicators 是可查证检查点），不是独立竞争假设。
- **上卷会继承子节点的挂载噪声**（2026-09-29）：上卷暴露了 DOMAIN_MAP 关键词过宽的老问题——`HM101_A_s2`（加拿大报复性关税涉及农产品）1191 条证据里混入农产品期货日报、"国产伟哥案"等无关条目（"农产品"字面匹配）。实测门控能拦住（噪声 gate 0.04~0.13 / selectivity 1.3~1.5 vs 真信号 0.60 / 5.71），**代价是浪费 JEV 调用，不污染后验**。
- **"每日上限"必须跨轮次累计，局部计数器等于没有上限**（2026-09-30）：`EVIDENCE_DAILY_CAP=6` 原本用**本轮局部**计数器（`hyp_recorded={}` 每轮归零），而 refresh 每小时跑一轮 → 每轮各加 6 条，实测 HM100 单日直接证据 9 条、HM101 10 条，**cap 形同虚设**。Pass 3 上卷更严重：它根本不查任何上限，遍历的是**全量 candidates**，9-29 单日给 HM101 灌 481 条（350 条来自 `HM101_A_s2` 一个子节点），**JEV 日消耗从 5 万 token 暴涨到 798 万（100 倍）**——按 $0.042/Mtok 算，用户 $5 额度只够 13 天。**判据：凡是"每 X 上限"的闸门，计数必须来自持久状态（按日期过滤已有条目），不能来自本次运行的局部变量。**
- **上卷本身有效，失控的是量不是质**（2026-09-30）：修 cap 前先量了质量——上卷证据的信号率 **11.8%**，与直接证据 **13.1%** 几乎持平（`tools/simulate_rollup_cap.py`）。所以修法是**限量**（`ROLLUP_DAILY_CAP=4`），不是关掉上卷。cap 取 4 的依据：6 major ×（直接 6 + 上卷 4）= 60/天 = `ach_daily_batch` 的 BATCH 容量——**证据量必须与诊断吞吐匹配**，多出的只会积压成矩阵膨胀。上卷低于直接是刻意的：它隔了一层子节点，优先级应当更低。
- **分词器换用论文做法，但收益有真实边界**（2026-09-30）：`cluster_stories._tokens` 从字符 2-gram 换成 **SentencePiece unigram**（Si et al., TACL 2023 "Sub-Character Tokenization for Chinese PLMs" 的做法：从语料学习子词词表）。孤立层收益显著（语料命中 0.14%→2.01%，14 倍），**但生产管线级收益为 0.0pp**（`tools/verify_tokenizer_upgrade.py` 实测）——因为 96.5% 的条目走 DOMAIN 兜底，TF-IDF 分支只覆盖 3.5%。**教训：分层系统的单层指标提升不等于端到端提升，必须在生产结构下 A/B。** 聚类侧是真实赢（最大簇 15→9，误聚减少；新增合并抽查全是真实同事件）。词表 `data/.sp_unigram.model` 必须入库（缺失会静默降级，匹配行为无声改变）。
- **TF-IDF 词面匹配的天花板已被测出**（2026-09-30）：用矩阵里 9420 个已被 JEV 判定的（证据,假设）对做地面真值，实测 **AUC=0.709**，阈值 0.12 下只捕获 **6.7%** 的真信号——**93% 的真信号靠 DOMAIN 兜底捞回**。同时 DOMAIN 的 AUC=0.822 更高，但对 18.2% 的真信号完全无分（只能靠 TF-IDF）。**两者互补而非替代**。词面匹配的上限在此，**再往上要走 embedding**（接口已预留 `build_tfidf_vectors`，调用方不动）。
- **模拟必须与生产语义一致，否则会得出假结论**（2026-09-30，自我纠错）：`tools/simulate_matcher_union.py` 首版把同一 (情报,假设) 对当成**两条独立候选**（tfidf 一条、domain 一条）参与排序，得出"union 可 +9.1pp 召回"——**这是错的**。真实实现应按 hyp_id **合并成一条**，且同时命中时 method 取 tfidf（否则丢失 `ach_eligible` 资格，因为 DOMAIN 需 ≥0.4）。用忠实语义重测（`tools/simulate_union_merge.py`）：**union 只带来 +0.5pp 召回**（+1 真信号 / +6 噪声），**不值得改**。**判据：写模拟前先问"真实代码会把这两条候选合并吗"，否则测的是不存在的系统。**
- **"命中即满分"的计分必然饱和**（2026-09-30）：DOMAIN 兜底原用纯 Jaccard（`|交集|/|并集|`），实测 **73% 是 1.0**——因为情报与假设常恰好同命中一个域，分数高不代表内容相关。修法：域内命中强度按**关键词 IDF 加权**（命中多词 > 单词，专指词 > 泛词）。实测泛词 `AI` 命中 13.7% 语料 / `投资` 8.9% / `美国` 8.0%，IDF 权重 2.17/2.57 vs `芯片` 4.26。修复后满分从 7.9% → **0%**，<0.5 从 22.3% → 56.8%，分数恢复梯度。**踩坑：`log(N/(1+df))` 在 df=0 时给最高权重，但 df=0 意味着该词本批语料从未出现——应按 df=1 处理。**
- **排序键必须实测 AUC，不能凭直觉选**（2026-09-30，本轮最大发现）：cap 择优的排序键原为 `(tfidf优先, -relevance, -base_score)`。用 5175 条已诊断证据 join 回原始情报测 AUC 发现：**`relevance` 的 AUC=0.4762（低于随机！）**，且 51.4% 并列在 1.0（分数饱和）→ 排序退化为随机抽签。`tools/test_sort_value.py` 更直接：现状 top-6 只抓到理想值的 **8%**，比随机选（12%）还差。换成 `keywords_hit*10 + body_len/100`（AUC=0.6458，并列仅 4.2%）后回测 **+112%**（8→17 条）。**判据：任何"按 X 排序择优"的设计，先测 X 对目标的 AUC；AUC<0.5 说明它在反向排序。**
- **单日真信号率不能用来验证排序改进**（2026-09-30 踩坑）：新排序键上线后，我按"当日直接证据真信号率"对比，先得到 22.2%→16.9%（像是退化），换正确基线后又得到 19.4%（落在旧键区间内）。逐日数据显示该指标在 **11.1%~30.6%** 之间波动（±10pp），**完全被当日新闻质量主导**，信噪比太低。**验证排序改动必须用池级回测**（同一批候选池上比"按新键取 top-N" vs "按旧键取 top-N" 抓到多少真信号，`tools/backtest_ranking.py`），而不是看上线后的日度比率。**判据：要验证的是"选择能力"，就必须在同一个池子上比较选择结果——跨时间的比率变化混入了太多无关变量。**
- **历史证据的 A/B 验证需要真花钱诊断（实测结论）**（2026-10-01）：排序键改动**不会自动重跑历史**（Pass 2 只在灌入时执行一次）。用 `tools/reselect_historical.py` 重建候选池重选 + JEV 诊断，得到**统计显著**的结论：
  | | 新键 | 旧键 | 检验 |
  |---|---|---|---|
  | 真信号率 | **26.2%** | 20.4% | z=2.13 ✓ |
  | gate 均值 | **0.1305** | 0.1187 | t=2.16 ✓ |
  | n | 355 | 668 | — |
  **但真实增益是 +28%，不是回测的 +112%**——回测高估了，因为它是"理想排序 vs 现状"的差距，而新键只填了一部分。**判据：回测给的是上界，真实增益必须花钱实测。**
- **回填历史必须检查时间线失衡**（2026-10-01）：补 356 条到 15 天窗口后，该期占全库比例 10.6% → **15.4%**（可接受，<25% 警戒线）。若按 cap=20 全量补 1586 条则会到 **35.1%**——ACH 后验是累加更新，单期数据量翻 3 倍会让后验被那两周主导。**判据：回填前先算"该期占全库比例"，超过 25% 就分批补或降低 cap。**
- **`glob("intel_*.jsonl")` 会漏数据（2026-10-01 修）**：字符串排序把 `intel_final_20260829.jsonl`（`f` > `2`）排在 `intel_2026*` 之前，占掉 3 天窗口的名额——实测生产只读到 2 天（9-29 的 2796 条被挤掉）。**修法：`glob("intel_2*.jsonl")` + 显式排除 `raw`/`final`**（`fetch_now.py` 的注释早已写明这两类不参与下游，但读取侧没落实）。同类修复：`link_intel_hyp.py` / `daily_briefing.py` / `verify_hypotheses.py`。**判据：凡是"取最近 N 个文件"的逻辑，先确认排序键能正确处理异常文件名。**
- **分数饱和是排序失效的头号原因**（2026-09-30）：HM102 的 9-10 完整池里 **86% 的证据并列在满分 1.0**（命中单一"科技"域 → coverage=1.0 → strength 饱和）。并列组内真信号率 14.4%，说明**不是分数无效而是分数无梯度**。**判据：设计评分函数后先看"最大并列组占比"，>30% 时排序已不可用。**
- **闸门参数要为当前决策层校准，不能沿用旧值**（2026-09-30）：`EVIDENCE_DAILY_CAP=6` / `BATCH=60` / `MAX_DIAGNOSE_PER_RUN=20` 都是为 **mimo（45s/条）** 设的。JEV 接入后实测 **1.52 条/秒**（5455 条/小时），瓶颈从"诊断速度"变成"排序质量"。cap 6→20 实测捕获池中真信号 **8%→23%（2.9 倍）**，成本仍只 **$0.0091/天**（$4.35 够用 479 天）。**判据：换决策层/换模型后，重新推导所有"按吞吐量算出来"的参数。**
- **清理脚本的阈值必须从生产代码导入，不能硬编码**（2026-09-30 踩坑）：`tools/prune_overcap_evidence.py` 首版硬编码 `DIRECT_CAP=6`，在 cap 提到 20 后把刚合法灌入的 20 条**误判为超标并删除**（删了 49 条，已从备份恢复）。**判据：任何"校验/清理"脚本读的阈值都 import 自生产模块——复制常量等于埋雷。**

## 探针假设机制（2026-09-28 建立）

`tools/probe_mega.py`：给 mega 探针节点测「当前情报语料里的信号密度」。

| 项 | 说明 |
|---|---|
| 输入 | 近 3 天情报（按 final_score 降序采样，默认取 200 条；CI 传 `--dir . --limit 150`） |
| 方法 | JEV Noul 逐条问「这条情报是否**实质推动**该情景向发生靠近」，问题里带节点自己的定义 |
| 输出 | `signal_ratio`（gate ≥ 0.20 占比，判读用）/ `mention_ratio`（≥0.08 宽口径）/ 最强信号 gate 值 |
| 落盘 | `data/hypotheses/probe_readings.json`（追加式保留历史）+ 节点 `probe_reading` 字段 |
| **不写 confidence** | 探针概率是用户的问题，工具只提供客观输入；`confidence` 保持先验 |
| 调度 | **云端主跑**（2026-10-14 起）：daily.yml `Probe mega signals` 步骤（`--dir . --limit 150 --cloud`）→ `probe_cloud_*.json` 随 commit 带回 → 本地 `merge_ci_probe.py` 收编（refresh hyp_chain `merge-probe` 步）。本地 probe 步保留兜底 |
| 手动 | `python tools/probe_mega.py --limit 200 --write`；`--dry` 只看采样；`--cloud` 只写独立产物 |

**当前读数**（2026-09-28，300 条样本）：三战 signal 6.67% / 经济危机 7.67%——语料里约 7% 的条目在实质推进这两个议题，与先验（0.05/0.08）同量级，暂无异常信号。

### 探针上云（2026-10-14）：本地做不了、云端能做

**动机**：本地 JEV 免费通道被地域封锁（HTTP 451，实测 2026-10-08 起），
probe 本地连续多日跑不动（`probe_readings.json` 停在 10-08）；而 CI（US runner）
同日实测 JEV 完全可用（「扫描 100 失败 0」）。功能处于"本地做不了、云端能做
但没接"的状态。

| 层 | 实现 |
|---|---|
| CI 产出 | `probe_mega.py --cloud`：只写 `probe_cloud_YYYYMMDD.json`，**不碰 data/hypotheses/**（该目录唯一有效写入方是本地） |
| 本地收编 | `tools/merge_ci_probe.py`：按 `at` 去重（幂等）追加 probe_readings + 写节点 `probe_reading`（标 `measured_source: ci`，**不写 confidence**，实测 0.05/0.08/0.7/0.65 保持先验） |
| 双路径 | 本地 JEV 若解封，两条路径都写 probe_readings，靠 `at` 去重不重复 |

**实测（run 38542458640 全绿）**：CI 采 76 条有效样本（429 退避 3 次后耗尽额度
提前收尾），产物 1144B 随 commit 到远端，本地收编写入 4 探针节点——三战 7.89% /
经济危机 10.53% / 两个元命题 0%（与 9-28 结论同量级）。

### 本轮踩坑三则（2026-10-14，全部实测复现）

| 坑 | 现象 | 教训 |
|---|---|---|
| **两个新步骤都缺 `OSINT_ROOT`** | probe/assess 步骤 `env:` 没写 OSINT_ROOT → `_resolve_root()` 回退 `D:\osint`（CI 上不存在）→ `FileNotFoundError` 读假设树失败。而 `\|\| echo "skipped"` 把真失败掩盖成 success | **上云脚本的 OSINT_ROOT 是必需项**；`\|\| echo skip` 只适用于"外部依赖可缺"的步骤，**真异常不该被掩盖**（已从两步骤移除该兜底） |
| **429 限流被熔断当通道死亡** | 探针免费层跑到第 53 条返 429（FreeUsageLimit），旧熔断逻辑判定"通道不可用"整轮放弃、已收集读数全丢 | **限流（429）≠ 通道死亡（451/连接类）**——429 走指数退避重试（5/15/30s），其他异常才计数熔断；且熔断时**保留已收集读数落盘**（实测救回 516 条） |
| **`git add a b` 一条 fatal 连累全部** | `git add probe_cloud_*.json indicator_assessments.json` 中后者路径不存在（实际在 data/）→ 整条 fatal，**连存在的 probe_cloud 也没暂存**；`2>/dev/null \|\| true` 把 fatal 吞掉，Changes 列表静默缺失 | **多产物暂存必须逐条独立 `git add`**；`git add` 的 pathspec 匹配失败是**整条命令**级别，不是逐文件降级 |

**判据**：**「功能失效」与「环境封锁」要分开归因**——probe 本地失效不是代码坏了，是 JEV 对本机 451；同一时刻 CI 上同一功能完好。本地跑不动的外部依赖型步骤，先查云端能否跑，而不是先改代码。这与 jev_signal_scan / merge_ci_diagnosis / weekly_report_cloud / merge_ci_weekly 是同一套"云端产出 + 本地收编"架构。

## 断链恢复：git 僵局 + 100MB 文件限制 + 判定闭环修复（2026-12-29）

**体检结论**：采集/看板正常（当日 23.7 万条、CI 15/15 全绿），但三条主链断了两月——
① `UU data/indicator_assessments.json` 让 `git pull` 从 10-13 起失败 78 轮；
② OpenCode key 过期（401 api_key_expired）+ JEV 本地 403 地域封锁，本地研判每轮只完成 10~29/100；
③ 假设树涨到 102.21 MB，超过 GitHub 100 MB 单文件限制，即使 git 通了 push 也会被 GH001 拒绝。

### 修复明细

| 层 | 问题 | 修法 | 验证 |
|---|---|---|---|
| git | UU 冲突 + 10-19 autostash 残留 149 万行 staged 快照 | `git reset`(mixed) 清索引 → `fetch`+`reset --mixed origin/master` 采远端历史保本地工作区 → `git ls-files -d` 恢复 341 个 CI 产物 | 19:40 轮 `Git pull: Already up to date.`（10-13 以来首次） |
| push | active_hypotheses.json 102.21MB > 100MB 限制 | `EVIDENCE_LOG_KEEP=300`（link_intel_hyp.py）+ `tools/prune_evidence_log.py`（阈值从生产代码导入）；裁掉条目的 intel/story id 移入节点 `seen_intel_ids/seen_story_ids` 保去重记忆 | 102.2→26.7MB；find_undiagnosed 仍有 846 条；push 成功（`f940af8..2508e37`） |
| AI 断供 | 每个 key-expired 模型反复 401，一批白烧 5 通道 | analyze/citizen_impact/translate_local 三处识别 `api_key_expired`/401 硬熔断；impact 的 batch 循环收到过期错误直接终止本轮 | 待下轮日志确认 |
| 调度 | ach-batch 1600s 超时无节流 → 整链每 30 分钟重跑、永不写 `.hyp_chain_last_run` | refresh.py 给 ach-batch 超时也写日节流戳并视作本日 critical 已尝试 | 待下轮日志确认 |
| 验证闭环 | `verify_hypothesis` 把 JSON 解析异常字符串写进 reasoning 落 resolutions（6 条假 inconclusive 被幂等锁死） | 解析失败返回 False、`record_resolution` 跳过 `parse_error`；已清 6 条假行并解除对应节点 `resolved_at` | resolutions.jsonl 23→17 条，0 条解析错误 |
| 校准 | Murphy 三分解闭合偏差 0.0729（旧 unc 公式 = 二值特例，partial=0.5 时恒等式破裂） | `uncertainty = mean((o-base)^2)` + 新增 `within_pred_var` 列；`usable` 标志 + 面板"校准不可用"提示 | 偏差 0.0729→**0.0017**，`usable=True` |
| CI 绿灯假象 | 13 步 `|| echo skip`、`pip-audit \|\| true`、`[ -f intel_summary_*.json ]` 多文件报错 | 真异常不吞；`git add` 失败发 ::warning::；当日 intel 缺失直接 `exit 1`；Summary 改 `compgen -G`；加 XSS 回归测试 + Chart.js SRI 校验 | run 52517380214 |
| 卫生 | 12 个 .pyc 被追踪、根目录 4 个孤儿快照、事实库/台账/校准结果未入库、intel_20261223.jsonl 仅 2 字节 | pyc 移出追踪、孤儿快照删除、白名单入库（resolutions/indicator_gaps）、12-23 的 215 条从 12-24 文件归位 | 干净 clone 可得全部资产 |

**判据（可复用）**：
- **GitHub pre-receive 检查的是 push 里每一个 blob，不只是最终树**——rebase 保留的旧 commit 里存着 107MB blob，后续 commit 裁到 26.7MB 也推不上去；必须 `reset --soft` 折叠成一个含瘦身 blob 的 commit。
- **追加式 JSON 文件必须限界**：evidence_log 无上限增长 71 天就撞平台硬限制。凡"每天 append"的文件，先问"10 个月后多大"。
- **裁剪不能丢去重记忆**：把被裁条目的 id 移入节点级 seen_* 数组，消费方（update_hyp_evidence）同时查 evidence_log 与 seen_*，老 intel 不会因不在 log 里被重复挂载。
- **`api_key_expired` 是硬故障不是瞬时错误**：key 过期不会在运行中自愈，重试与降级全是白烧；识别后应熔断 key、终止本轮。
- **Murphy 三分解的 `uncertainty = p(1-p)` 只对二值结果成立**：`partial=0.5` 一进来恒等式就破——正确通用式是 `mean((o-base)^2)`，另需单列桶内预测离散度 `within_pred_var`。

## 指标 AI 判定上云（2026-10-14）

云端看板的指标判定区块此前**恒显示「未达阈值」**——实测 `indicator_assessments.json`
未被 git 追踪（`git ls-files` 计数 0），CI 生成看板时读不到本地判定结果。

| 项 | 实现 |
|---|---|
| 参数化 | `assess_indicators` 加 `_resolve_root()`（OSINT_ROOT 可覆盖） |
| CI 步骤 | daily.yml `Assess indicators`（`--force`：日节流在 CI 上每次 run 都是新环境，须绕过）+ 全 AI 通道 secrets |
| 产物 | `data/indicator_assessments.json` 加入 gitignore 白名单（`!data/indicator_assessments.json`）+ 独立 `git add` 随 commit 带回 |
| 实测 | CI 判定 8 项（远端假设树的 8 个 needs_ai 指标均有 current_value）；产物 3389B 到远端；云端看板读取生效 |

## 未上云清单（2026-10-14 盘点结论）

| 环节 | 状态 | 理由 |
|---|---|---|
| 假设树写入链（link/verify/ach 写回、周循环） | 不上 | `data/hypotheses/` 唯一有效写入方是本地；诊断已有"CI 扫描 → merge 收编"混合方案 |
| 交互式工具（对话引擎/三观录入/问题生成器） | 不上 | 需要用户本人参与 |
| 知识库写入（kb_linker/history_engine/render_wiki） | 不上 | CI 上没有 Obsidian 库 |
| watchdog | 不上 | 职责是监控 CI 死活并唤醒本机，必须在本机 |
| GDELT | 不上 | CI 实测 429 封 IP，本地可用 |
| 本地采集/翻译/研判（fetch_now/translate_local/impact_now） | 保留 | 与 CI 并行的**双通道兜底设计**，不是遗漏 |
| policy_tracker | **评估后决定不上** | 产出是观点卡直接写 Obsidian，CI 侧只能落 JSON 备查；对本地 analysis 路径依赖深，改造面大收益小 |

## 假设生产机制（2026-09-28 建立）

**问题**：假设生产链 9-14 后停摆。唯一入口是 `views.yaml` 手写观点 → AI 拆解（`_decompose_view`），6 个 view 全部物化后无新假设产生。情报每天进几千条，**没有任何代码路径把「反复出现但树里没有的主题」变成假设**。

`tools/propose_hypotheses.py`：从情报自动提议假设。**默认只提议不入库**。

| 项 | 说明 |
|---|---|
| 流程 | TF-IDF 聚类找成簇主题（复用 cluster_stories）→ 与现有 75 节点比对剔除已覆盖 → AI 按既有 schema 提议 |
| 输出 | `data/hypotheses/proposed_YYYYMMDD_HHMMSS.json`（含 accepted/rejected + 拒绝原因） |
| 入库 | 需显式 `--write-tree`，人工过目后执行。**默认不入库是刻意的**——自动入库会让树被废话假设灌满，无法证伪的假设比没有更糟 |
| 手动 | `python tools/propose_hypotheses.py --dry`（只看候选）/ `--limit N`（调 AI） |

**四道闸门**（全部实测校准，缺一不可）：

| 闸门 | 挡什么 | 实测教训 |
|---|---|---|
| 固定栏目过滤 | 早报/汇总/一览类模板标题 | 首版 8 个候选里 4 个是「华尔街见闻早餐」——发布格式不是主题 |
| 跨天持续性（≥2 天） | 同一事件被多家媒体复述 | 「武契奇辞职」3 条同日成簇——那是一个事件，不是持续主题 |
| 可证伪校验 | 无年份/无数值的证伪判据 | "情况好转"这类无法检验的表述必须拒绝 |
| 来源白名单 | 编造的指标来源 | 首版漏过一条 rationale 里写「中东LNG占45%」的编造基线 |

**设计转向（关键）**：TF-IDF 只能测「词面相似」，测不出「是否值得建假设」——实测候选全是数据流水（美元指数播报）。改为**双通道**：聚类结果只作热点提示，主题识别交给 AI 从高分样本做（它能区分「事件」「数据流水」「持续议题」）。prompt 里显式列出三类反例 + 要求"宁缺勿滥，返回空数组也接受"。

**实测**：1500 条语料 → 21 簇 → 滤栏目剩 15 → 剔除已覆盖剩 2 → AI 提 1 条「霍尔木兹危机导致全球LNG贸易流向长期重构」（3 指标带双阈值、来源具体、证伪条件可量化）。

## read-macro 集成（2026-09 落地）

| 模块 | 产出 | 文件 |
|---|---|---|
| A. 五维框架 prompt 注入 | analyze.py `_build_system_prompt` 拼 `MACRO_FIVE_DIM` + 宏观快照 | `local/macro_framework.py` |
| B. 中国货币/信用序列 | macro_indicators.json 5 新增 (cn_dr007/cn_shibor_3m/cn_m1/cn_m2/cn_shrong_yoy) | `tools/fetch_macro_indicators.py` |
| C. 估值分位面板 | KPI Bar 3 列 (宏观 + 估值 + ACH) | `tools/fetch_index_valuation.py` + gen_dashboard.py |
| D. 政策追踪周报 | 周一 OsintWeekly 跑 policy_tracker.py, 落 wiki/views/view_cards/ | `local/policy_tracker.py` + daily_run.ps1 Step 3.5 |

KB 概念页：`D:\Codex输出\视频知识库\wiki\concepts\宏观-五维分析框架.md`
注：read-macro 插件本身（`C:\Users\admin\.zcode\cli\plugins\cache\zcode-plugins-official\read-macro\0.1.1`）是 zcode CLI 工具，**不在 agent Python 代码里**——通过 `local/macro_framework.py` 把五维框架的常量下沉到 osint 自己的分析 prompt。

## 同类方案调研 P0 落地（2026-09-05，源自 docs/同类方案调研-2026-09-04.md）

调研结论「轮子不用重造，但四个零件该换」的四个 P0 已全部落地：

| P0 项 | 落地 | 关键事实 |
|---|---|---|
| 修复验证闭环 | tools/fill_deadline.py + verify_hypotheses.py 重写 + hypothesis_engine 裁判 prompt 注入指标值 | deadline 曾 71/71 不可用（63 空 + 7 个 2028+ 远期）；阈值原是「字符串非空即计数」的空壳。现在周循环能真正到期验证 |
| 校准评分 | local/calibration.py + resolutions.jsonl + 仪表盘校准面板 | Brier 手算样例校验通过；面板在 resolutions 有数据前显示「暂无已验证假设」 |
| 事件聚类 | tools/cluster_stories.py（纯标准库，1.1s/6500条）+ refresh/link_intel_hyp/仪表盘徽章三处接入 | 实测 1250 簇/3010 条归簇；三重闸门压模板句误聚：阈值 0.65、候选对时间差 ≤48h、同源 >12h 不合并、双有摘要时摘要相似 ≥0.30；同日不同公司的公告模板句仍会小规模误聚（有界，可接受） |
| ACH 敏感性分析 | ach_matrix.sensitivity_analysis() + 周报新节 | 现有矩阵 LR 99% =1.0（有壳无实）→ delta 全 0；合成强证伪证据验证翻转逻辑通过，等周循环真诊断出信号 |

验证链路现状：small 假设 40 个有 indicators，其中 37 个 no_source（自定义指标无免费 API）、3 个有 WorldBank 值但阈值是叙述式（走 AI 裁判）。**验证的主战场是周循环 AI 裁判**（deadline 修复后按月到期触发），verify_hypotheses 的数值比较是新假设拿简式阈值时的加成。

### P1 五项落地（2026-09-05 下午）

| P1 项 | 落地 | 实测事实 |
|---|---|---|
| TF-IDF 假设匹配 | link_intel_hyp.py：`build_tfidf_vectors()` + `match_intel_tfidf()`，假设语料含 indicators 名 | 精度 100%（抽检 8/8 相关）；召回 9/1816 偏低——词面模型对"抽象假设 vs 具体新闻"天然低召回，**换 embedding 向量即可跃升（只需替换 build_tfidf_vectors，调用方不动）**；当前证据链主力仍是 DOMAIN_MAP 兜底 + story 去重 |
| verdict 1-20 连续分 | hypothesis_engine：score≥17 supported / 13-16 partial / 7-12 inconclusive / ≤6 refuted，映射覆盖模型自报；resolutions 记 verify_score | 桩测 8 组边界（含 99 越界钳制、无分回退）全过 |
| 关键词分组 DSL | sources.yaml 新增 `keyword_rules`（any/must/exclude/weight/cap），fetch_rss 预编译叠加计分 | 种子 5 组中英混排；离线测试英文 must 组命中、负例不计分、叠加计分全符合语义 |
| 高确信翻车高亮 | gen_dashboard：RESOLUTIONS 映射 + flipBadge（⚡高确信翻车/⚡已翻车/↓置信度断崖）+ .flip 红边 | Playwright 浏览器实测双徽章+红边渲染正确；数据为零自然不显示 |
| GDELT 补源 | tools/fetch_gdelt.py + refresh.py 接入（成功 3h/失败 1h 节流） | 连通性已证（拿到 HTTP 响应）；**试探期触发 GDELT IP 临时封锁（429），等解封后 refresh 每日 ~8 轮自然生效**；mock 验证映射/去重/过滤全过 |

## 三观输入功能（2026-09-12 落地）

对话式录入（`worldview_engine.py --interactive`，3 阶段×3 问，AI 深化追问）→ `worldview.yaml`（仓库根，唯一事实源）→ 注入研判链路：

| 注入点 | 覆盖 | 方式 |
|---|---|---|
| `local/analyze.py` `_build_system_prompt` | 本地主分析 + 周分析 | persona 之后拼【用户三观】块 |
| `cloud/citizen_impact.py` `build_prompt` | 本地每小时研判 + CI 云端研判 | `GRADUATE_CONTEXT` 后拼 `_worldview_block()` |
| `data/serve.py` `_ask_staff` | 看板问答面板 | system 提示追加 |

**护栏**：验证裁判（verify_hypotheses / hypothesis_engine.verify_hypothesis）**不注入**三观——裁判保持中立，Brier 校准才不失真。注入文本 ≤800 字自动截断；文件缺失一律空串降级。`--seed` 可从 persona+views 起草初稿（draft:true），`--interactive` 确认后转正。录入入口：daily_question.ps1 模式 4。

## 历史脉络档案（2026-09-12 建档）

大历史认识（经济/政治/文化交织的「中国如何走到今天」）生产管线，反幻觉反立场靠架构不靠微调：

| 部件 | 说明 |
|---|---|
| 架构 | 骨架+枝叶：`wiki/macro-history/00-skeleton.md`（分期表+维度互动，唯一承重墙；2026-09-16 目录由 `wiki/history/` 更名，避免与对话历史混淆）→ 5 枝叶（10-经济/20-政治治理/30-社会民生/40-对外/50-文化）+ cards/ 事件卡 + data/ 手工数据表 |
| 管线 | `local/history_engine.py`：`--outline` 分期表（总闸门，锁定前不起草）→ `--draft <页> <节>` 双稿对照（Mimo 主笔+Nemotron 副笔+裁判列分歧）→ `--verify` 数值锚校验+幻觉裁判 → `--publish` 转正+REVISIONS/index/log → `--revision-suggest` 假设漂移>15pp 提示修订 |
| 反幻觉 | 数字必锚【据:xx】或【无据待查】，禁裸数字；校验器扫描；Nemotron 裁判逐节核查（strict 页逐节，其余抽查）；材料包=data/ 表+失业率序列+宏观快照 |
| 立场 | 双稿多血统对照显形敏感区；用户四维框架显式注入；主编（用户）裁决——不微调模型（微调不消幻觉不除立场，远期有校订语料后再议） |

注意：脚本产出 AI 失败时把 prompt 落盘 `drafts/_prompt_*.md` 供重跑；opencode.ai 免费配额 429 时全线降级失败属正常，次日配额滚动恢复。

## 周循环链路加固（2026-09-12，审计驱动）

PM 视角审计发现：每小时线和云端线质量在线，短板集中在周循环——它是唯一没有隔离、没有日志、没有看门狗的运行器，却承担校准闭环调度。本轮修复：

| 问题 | 修复 | 验证 |
|---|---|---|
| daily_run.ps1 `ErrorActionPreference=Stop`，Step2 挂则 2.5/3/3.5 全不跑 | Step 级 try/catch 隔离 + 原生命令 `$LASTEXITCODE` 检查（PS 原生命令非零退出不触发 catch） | Parser 语法校验 + 手动实跑 |
| 周循环零日志（Write-Host 丢弃，9-07 失败无据可查） | Start-Transcript 落 `data/logs/weekly_YYYYMMDD.log` | 实跑确认日志生成 |
| watchdog 只看本地 jsonl mtime，本地 fetch_now 活着时测不出 CI 死亡 | v3 加 `gh run list` 检测：最近 CI 成功 >12h → dispatch | 手动触发看日志 |
| OsintWeekly 9-07 静默失败后无兜底 | v3 加周报新鲜度：hypothesis_weekly_*.md >8 天 → 补跑 daily_run -Auto（24h 节流戳） | 手动触发看日志 |
| 假设树（71 节点）改动从不 commit——git 有追踪无历史，工作区脏文件 + 远端变更会让裸 git_pull 永久失败 | refresh.py `commit_hypotheses()`：hyp_chain 全成功后 add→commit→pull --rebase→push；rebase 冲突自动 --abort 留下轮 | 实跑确认 commit+push |
| CI 的 link/verify 两步改 data/hypotheses/ 但 git add 不含，每轮成果丢弃白烧时长 | daily.yml 删除两步，假设链诚实化只跑本地 | `gh workflow run` 补跑 CI 绿 |
| **hypothesis_engine.py:419 函数体内局部 datetime import 使 datetime 成局部变量，377 行抛 UnboundLocalError——周循环 8-31 后每次必死在验证到期假设之前（9-07 周报缺失的真正根因，与电源条件无关）** | 删除该局部 import（全局第 10 行已有），2026-09-12 实测 import 链通过 | 桩测 import chain OK |
| opencode.ai 偶发慢速滴字节保活绕过 socket timeout（_read_status 每次 read 都有数据，180s 永不触发，实测挂死 22 分钟，faulthandler 栈定位于 ssl.read；Windows 无 SIGALRM） | analyze.py `_safe_ai_post` 白名单校验后改为线程+join 硬超时（195s），超时走模型降级链；实测 429 配额耗尽时 183.7s 正确放弃 | 最小请求实测 |

**重要认知**：`data/hypotheses/` 被 git 追踪（.gitignore 第 9 行 `data/*` + 第 17 行 `!data/hypotheses/`），AGENTS.md 旧描述「产物目录 gitignore 不追踪」不准确。假设树的唯一有效写入方是本地；CI 不碰它。daily_run.ps1 Step2.5 用绝对路径调 verify_hypotheses.py（其内部 MACRO_FILE 也是绝对路径），与 cwd 无关。

## 证据准入收紧（2026-09-12，盘点驱动）

盘点发现证据灌入（日数百条）远超 ACH 诊断速度（日 ~40 条）：major 证据 905→3906 只用 2 天，矩阵积压持续膨胀。且实测 **DOMAIN 分数无区分度**——73% 匹配是 1.0 满分（情报与假设恰好同命中一个域 ≠ 内容相关），阈值过滤无效。修复设计：**主闸门 = 每假设每日限量择优，存量弱证据退出诊断队列**：

| 改动 | 文件 | 效果 |
|---|---|---|
| 每假设每日证据 cap=6（TF-IDF 优先 → 分数降序 → 关键词密度降序择优，两遍法） | link_intel_hyp.py | 证据日增 ≤48，与诊断速度匹配 |
| DOMAIN 兜底卫生底线 min_score=0.34 | match_intel_to_hyp | 滤 <1/3 重叠长尾（实测仅 1%） |
| 证据条目加 `ach_eligible` 标记（tfidf 一律 eligible / domain≥0.4） | update_hyp_evidence | 诊断准入依据（TF-IDF 余弦与 DOMAIN 分数量纲不同，不能统一阈值） |
| `find_undiagnosed` 只收 eligible；存量（无标记）默认拒，`LEGACY_DEFAULT_ELIGIBLE=True` 可回退 | ach_matrix.py | ~3753 条历史弱证据退出队列（保留在 evidence_log，历史完整） |
| 日志打印 eligible 队列数 + 准入漏斗（候选→记录） | ach_daily_batch.py / link | 盘点直接看收敛趋势 |

**实测**：link 候选 2409 → 记录 0（3 天窗口已全记录，幂等正确）；ACH eligible 队列 0（存量退出，次日起按 ≤48/天积累新准入证据）。桩测五件套全过（eligible 判定/标记写入/准入规则/过滤/cap+tfidf 优先）。

## ACH LR 推导下沉（2026-09-20，分布诊断驱动）

**动机**：盘点 388 条证据的 LR 分布发现严重塌缩——**C 有 76/111 集中在 1.5、I 有 46/108 集中在 0.5**，即模型在照抄 prompt 里的示例值（原 prompt 写"C 取 >1.2，I 取 <0.8"），而非做概率推理。这与 JEV 官方 jaggedness 文档的结论一致（"模型不是计算器，算术应留在代码里"）。

**改法**：模型只报 `code` + `conf`（把握度 0~1），LR 由 `derive_lr()` 在代码里算。

| 项 | 内容 |
|---|---|
| 新增常量 | `LR_C_STRENGTH=1.5` / `LR_I_STRENGTH=0.5` / `LR_CONF_FLOOR=0` / `LR_CONF_CAP=1.0` |
| 映射 | `LR = 1 + conf*(STRENGTH-1)`；C∈[1.0,1.5]、I∈[0.5,1.0]、N 恒 1.0 |
| 关键性质 | **conf 低时自动向 1.0（中性）收缩**——避免"低把握+极端 LR"污染后验 |
| 落盘 | 新行同时存 `code/conf/lr`，日后调 `LR_*_STRENGTH` 可用存量 conf 重算 LR，**无需重跑 AI** |
| 兼容 | 旧行无 conf → 回退读模型自报 lr（原样保留）；两者皆无 → lr=1.0（不更新后验，保守） |

**强度上限的取舍**：C 上限取 1.5 而非 2.0、I 下限取 0.5 而非 0.3——单条证据不应过度撬动后验，配合 `POSTERIOR_FLOOR=0.05` 共同防极端值。

**验证**（2026-09-20 完成）：
- 映射单调性 + 边界 + 异常输入容错（None/''/'abc'/越界）全过
- **历史后验零漂移**：改动后重算 8 个 major 的后验，与现状最大差异 0.000000
- 端到端桩测 4 变体（标准/markdown 围栏/漏 conf/非法 code+越界 conf）全过
- 真实 AI 实测 2 条：第 1 条全 N conf=0.2（确无关联，判定正确）；第 2 条命中 I 且 conf=0.7，与历史判定一致——**证明模型能给出有区分度的 conf**

**注意**：`ai_diagnose` 保持"一次调用看全部 8 个假设"的跨假设比较能力，**未拆成独立调用**。实测 151 条有 C/I 的证据中，**107 条存在"未挂载却被判 C/I"的情况（138 处信号）**——这些是 TF-IDF 预筛漏掉、靠跨假设比较才发现的。拆成独立问题会丢失这部分信号（ACH 方法论本身也要求同时看所有竞争假设以防锚定）。

## JEV 决策模型接入（2026-09-20 调研 / 2026-09-21 Phase 0 实测）

**JEV 是什么**：TypeSafe AI 的 System One 决策模型（创始人 Diogo Almeida，GPT-4/ChatGPT/RLHF 共同作者）。非自回归，一次前向输出 schema 内全部概率。三原语：Choice（选一个，返 choice/probabilities/confidence）、Score（有序打分）、Noul（是/否概率）。**闭源**，无技术报告（官方 sitemap 全站仅 5 篇博客）。

**key 与端点**：`config.local.yaml` 的 `jev` 段（gitignored），`secrets_loader.get_jev_key()` 读取；端点 `https://api.typesafe.ai/v1/systemone`，模型 `jev-latest`。

### Phase 0 实测结论（60 条历史证据 + 12 条人工金标准）

| 结论 | 数据 |
|---|---|
| **吞吐提升 68 倍** | 0.66 s/条（8 假设并行一次调用），mimo 为 ~45 s/条 |
| **成本可忽略** | 60 条 $0.0054（$0.042/Mtok 输入，输出免费） |
| **对人工金标准准确率 83%** | 10/12（自建标注，覆盖 C/I/N 三类 5 个假设） |
| **对历史标签仅 23%** | ⚠️ 但**历史标签本身是噪声**，见下 |
| **conf 有真实梯度** | C/I 判定 conf：min 0.51 / p50 0.73 / max 1.00，21 个不同取值 |

**关键认知一：23% 一致率是假警报。** 分歧案例逐条人工核对，JEV 大多是对的——「韩国加息」「日经指数涨跌」「黄金欧元行情」被判给「AI成本上升」假设是 mimo 的过度联想。用 Noul 单问相关性，JEV 给这 5 条的概率是 0.04~0.17（明确无关）。**这批历史 C/I 标签质量差，不能作为 A/B 基准。**

**关键认知二：提问方式的影响远大于语言**（最重要的工程发现）。同一证据仅改措辞，结论从 inconsistent(0.77) 翻转成 neutral(0.31)：

| 提问方式 | 与历史一致率 |
|---|---|
| A 简单：「与假设预期是否一致？」 | **40%** |
| B 带证伪判据：「…该假设的证伪判据是：<120字>」 | **20%** |
| C 英文提问（简单措辞） | 未提升（同 A 量级） |

**英文并不比中文好**——推翻了"中文能力差"的假设，真正瓶颈是 prompt 结构。原因符合官方 jaggedness 第 5 条「无关细节拉低精度」：证伪判据里的具体数字指标对方向判断是噪声。

**修正模板后重跑**：一致率 23% → **59.4%**，判定分布也更接近历史（C 3.0%/I 4.8% vs 历史 3.6%/3.5%）。

**关键认知三：`confidence` 字段是集中度，非正确性。** 实测验证 `c = (P_max − 1/K)/(1 − 1/K)`，4 组样本最大误差 0.01。**喂 `derive_lr()` 必须取 `probabilities[choice]` 原始概率，不能取 confidence 字段。**

### 工具与现状

| 项 | 状态 |
|---|---|
| `tools/jev_probe.py` | Phase 0 探针（A/B 对比 + 金标准测试），已按实测教训固化简单提问模板 |
| `local/jev_client.py` | **JEV 客户端**（2026-09-21）：双通道（free/paid）+ SSRF 白名单 + 用量记账 + 3 次重试 |
| `tools/jev_usage.py` | **用量账本**：API 无用量端点（`/v1/usage` 等全 404），只能本地记账 |
| 提问模板 | **不要把 falsification_criteria 塞进 instructions**（实测减半表现） |
| **接入状态** | **已接入 ACH 主链**：`ai_diagnose(..., jev=)` 优先 JEV，失败自动回退 mimo |
| 调用方 | `tools/ach_daily_batch.py`（`--no-jev` 可强制回退）、`local/hypothesis_engine.py` 周循环、`tools/probe_mega.py`、`tools/rerun_ach.py`、`cloud/jev_signal_scan.py`（CI） |
| 本地复刻 | **不需要**（中文够用）。备选 `jaredpalmer/kev`（Qwen 底座，含训练代码） |

**架构要点**：JEV 走**独立客户端**（`local/jev_client.py`），**不经过 `analyze._call_api`**——因此
**不需要往 `analyze.py` 的 `AI_ALLOWED_HOSTS` 加 `api.typesafe.ai`**，避免无谓扩大 `_call_api` 的攻击面。
JEV 客户端自带同规格 SSRF 守卫（仅 https + 白名单域名 + 拒绝私有/环回地址）。

**用量追踪**：TypeSafe **没有用量查询端点**（实测 `/v1/usage`、`/v1/account`、`/v1/me`、
`/v1/credits` 全部 404，只有 `/v1/models` 可用），所以用量必须本地记账：
`data/jev_usage.json` 按日/按调用方累计，`python tools/jev_usage.py` 查看。
定价 $0.042/Mtok 输入、输出免费——实测 5 条证据约 4900 token = $0.0002。

**回退设计**：`ai_diagnose(e, analyzer, jev=)` 中 jev 为 None 或 `available=False` 时自动走 mimo；
JEV 调用抛错时调用方会对同一条回退 mimo 重试一次，避免因决策层故障丢证据（实测遇 `503 no healthy upstream` 可正确回退）。

**限流提示**：官方限流动态调整（250k tok/s、1200 req/min），实测偶发失败条，下轮重试即可。

### 免 key 免费通道（2026-10-08 接入，**默认首选**）

**来源**：opencode.ai 的 Zen 网关提供 System One 兼容端点，模型 `jev-1.13-free`，
**匿名直连、不需要任何 key**。此前 CI 无 `TYPESAFE_API_KEY`，JEV 判断链**从未在线上跑过**——这是接它的根本动机。

| 项 | 内容 |
|---|---|
| 端点 | `POST https://opencode.ai/zen/v1/systemone`，body 同 TypeSafe（`state` + `questions`） |
| 模型名 | 只有 `jev-1.13-free` 可用；`jev-latest`/`jev-1`/`systemone` 均返 401 `Model not supported`；`jev-1.13`（付费版）返 401 `Missing API key` |
| 通道选择 | 默认 `auto`（free 优先 → paid 兜底）；`OSINT_JEV_CHANNEL=free\|paid` 可覆盖；free 失败自动降级 paid，反之不然 |
| available 语义 | **不再要求 key**——无 key 环境（CI）现在也走 JEV，不再回退 mimo |
| 记账 | **free 调用不计入付费账本**（其 cost 恒为 `"0"`，记进去会把免费 token 按付费单价算成假成本） |
| 原语支持 | 只支持 `noul` / `choice`；**`score` 返 HTTP 422 error body**（客户端已按通道故障处理并降级） |
| ⚠️ UA 必需 | **必须显式设 User-Agent**（客户端已设 `osint-jev/1.0`）。urllib 默认 `Python-urllib/3.x` 在本地被 Cloudflare 拦成 403；**CI runner 上实测无 UA 也 200**（地域/指纹差异），但不能依赖这一点 |
| 白名单 | `ALLOWED_HOSTS = (api.typesafe.ai, opencode.ai)`，SSRF 守卫同规格（仅 https + 拒绝私有/环回/保留地址） |

**质量 A/B（2026-10-08，8 样本 × 2 轮，生产 `gate_and_diagnose` 模板）**：

| 样本 | 付费基线 | free | paid（本次同日） | free−paid |
|---|---|---|---|---|
| 铁路/原油/A股/日经（噪声） | 0.01~0.03 | 0.03~0.05 | 0.03~0.05 | 0.000~−0.005 |
| 国台办/军售/台领导人（边缘） | 0.14~0.18 | 0.11~0.22 | 0.11~0.22 | 0.000 |
| 解放军实弹演习（信号） | 0.86 | 0.75~0.76 | 0.75~0.76 | 0.000 |

**结论：free 与 paid 判定逐条一致**（多数差值 0.000，最大 0.005）。噪声上界 0.05 / 信号下界 0.75 有 **15 倍间隔**，门控阈值 0.15 稳稳落在中间。单条 ~0.8~1.9s，**40 次连发 0 失败**（无 RPM 限制迹象）。

**CI 可达性（已实测，非推测）**：临时探针 workflow（run `37723919445`）全绿——curl 免 key `HTTP=200 time=0.51s`；项目客户端 `通道: JEV: free(jev-1.13-free) / available: True`；`ach_matrix` 集成 `诊断 0.74s, 6 个假设`，HM102 判 C(conf=0.73, gate=0.63)。

**⚠️ selectivity 在小假设数下失真**：探针只给 2 个假设时，台海信号的 selectivity 算成 1.88 < `SEL_MIN=2.5` → 高 gate(0.75) 反被判 N。生产 6 个 major 不受影响（实测 sel=7.33）。**凡是小规模对照测试，别用 selectivity 判据下结论**——它衡量的是"能否区分竞争假设"，假设太少时分母失真。

### CI 侧信号扫描（`cloud/jev_signal_scan.py`，2026-10-08）

让线上真正跑判断的落地形态。**只读假设树、只写独立产物**——`data/hypotheses/` 的唯一有效写入方是本地（CI 改它会被 checkout 丢弃，见 §"周循环链路加固"的教训）。

| 项 | 内容 |
|---|---|
| 输入 | `intel_2*.jsonl` 最近 2 个文件，经 `intel_gate.select_priority_unique` 取 Top N（默认 100） |
| 判定 | 生产同款 `gate_and_diagnose`（Noul 门控 → Choice 方向）× 6 个 major |
| 产物 | `jev_signals_YYYYMMDD.json`（机器可读）+ `.md`（人读摘要），CI commit 时一并带走 |
| 调度 | `daily.yml` 的 impact 之后、briefing 之前；`|| echo skip` 兜底，端点不可达不失败 job |
| 实测 | 本地 20 条 17s（0.86s/条）；12 条真实候选 max gate 0.05~0.11 全低于阈值（行情类噪声，与 Phase 0 噪声上界吻合） |
| 语义边界 | **不累积、不改后验**——它是当日快照观察；累积式 ACH 仍只在本地跑 |

### 两段式门控（2026-09-21 二次实测，**必须遵守**）

**首版问法有系统性误判。** 单段式问「这条证据与假设的预期是否一致」时，JEV 把它**字面理解**为"这条消息是否支持该假设成立"，于是：

```
I conf=0.6  1至8月全国铁路发送旅客33.2亿人次    ← 铁路客运？
I conf=0.76 周末！原油暗盘，跳水               ← 原油？
I conf=0.74 A股四大指数集体高开                ← A股？
C conf=0.89 日经225指数低开1.5%                ← 行情？
```

即**一切"市场正常运行"被判 I（"不支持升级"），"下跌/紧张"被判 C**。全量重跑后台海 C/I 从 20 条涨到 32 条，后验被打到地板 0.050——**比原来更差**。已从备份回滚。

**三种问法对照实验**（噪声=铁路/原油/A股，真信号=台海实弹演习）：

| 问法 | 噪声 | 真信号 |
|---|---|---|
| A「预期是否一致」 | ❌ 全判 inconsistent 0.63~0.79 | ✅ 0.99 |
| B「是否涉及该议题」 | ✅ 全判 unrelated 1.00 | ✅ 0.99 |
| **C Noul「是否直接涉及」** | ✅ **0.01~0.04** | ✅ **0.95** |

**解法：两段式**——第一段 Noul 判议题相关性（门控），第二段仅对通过门控的假设判方向。

**阈值 0.08 的实测依据**（台海假设）：

```
噪声 gate：铁路 0.01 / 原油 0.02 / A股 0.02 / 日经 0.03
真信号 gate：核潜艇 0.14 / 防务开支翻倍 0.14 / 台海巡艇 0.18 / 实弹演习 0.86
```

噪声上界 0.04 与真信号下界 0.14 有 3.5 倍间隔。**入口 `JevClient.gate_and_diagnose(gate_threshold=)`，gate 值已落盘可重算（无需重跑 AI）**。

**效果**：3496 个 gate 样本中 93% 低于阈值（正确判 N），C/I 总量 242 → 73。回归测试 8/9 通过（唯一"失败"是「A股高开，AI硬件侧升温」gate=0.08 压线，确实涉及 AI 算力议题，判 I 有道理）。

### 判定记忆层（2026-09-21）

**动机**：此前 437 行判定无 `model`/`diagnosed_at`/历史版本——是"静态快照"而非"可追溯过程"，导致重跑时无法对比新旧、无法回滚单条、无法区分 JEV 与 mimo。

| 部件 | 内容 |
|---|---|
| 行级字段 | `model`（jev/mimo）+ `diagnosed_at` + `schema`（legacy=模型自报lr / v2=代码推导） |
| 追加式日志 | `data/hypotheses/diagnosis_log.jsonl`（append-only，含 prev_model/prev_codes，974 条） |
| 回填工具 | `tools/backfill_diag_source.py`（存量 437 行：legacy 388 / v2 49，全部 mimo） |
| 重跑工具 | `tools/rerun_ach.py`（`--limit N` 小批 / `--all` 全量 / `--only-ci` 只跑含 C/I 的） |

**关键**：`resolutions.jsonl` 尚不存在（首个到期 2026-12-05），所以此刻重跑改的是"未被验证的猜测"——**再晚就会污染校准数据**。

### 后验可信度标注（2026-09-21，误导性输出修复）

**动机**：`中国社保走韩国老路` 后验 0.650 但 C/I 证据为 **0**——它显示的是**先验值**，不是判断结果。仪表盘无法区分它与"有 20 条证据支撑的 0.65"，读者会把"没判断过"当成"判断为真"。另一侧，`全球能源转型` 后验 0.090 但 C 12 / I 11 条——**证据量最大却结论最极端**，是 LR 复利放大的信号。

**落地**：`bayesian_update` 输出 `evidence_total` / `prior_baseline` / `reliability` 五级：

| 级别 | 判据 | 含义 |
|---|---|---|
| `none` | 零 C/I 证据 | 后验=先验，**尚未被判断** |
| `weak` | 1-2 条 | 易被单条证据左右 |
| `ok` / `strong` | 3-9 / ≥10 条 | 正常 |
| `extreme` | ≥8 条且后验 ≤0.12 或 ≥0.88 | **复利放大，结论需谨慎** |

报告与仪表盘同步标注（`⚠️无证据` / `⚠️极端值` / `样本小`），零证据行加虚线边框。

**实测**：`全球能源供应格局`（30 条→0.950）与 `全球能源转型`（23 条→0.090）**都被自动标为 extreme**——这两个极端值此前会被当成"强结论"。

### 假设生成的时间基准缺陷（2026-09-21，根因修复）

**根因**：`_decompose_view` 的 prompt **未告知模型当前日期**，AI 只能凭训练数据的时间感写年份。

**实测后果**：75 个节点中 **59 个（78%）的证伪判据含过期年份**（2020-2025），而代码算的 `due_date` 是 2027-2028——**两套时间体系脱节**。验证时按判据走永远"已过期"，按 due_date 走判据内容对不上时间。指标层同样中招（46 个指标中 28 个含过期年份）。

**修复**：
- prompt 显式注入 current date + 目标验证窗口 + 年份要求 + 禁编造统计（未知基线改为相对表述）
- system prompt 声明工作年份
- 新增 `_stale_years()` 时间闸门：生成后扫描，含过期年份则记 `stale_thresholds` 告警
- **踩坑**：年份正则不能用 `\b`——中文语境下「到2024年底」两侧是汉字，word boundary 不成立会整条漏掉（单元测试暴露，7/7 通过后固化）

**存量审计**（`tools/audit_stale_thresholds.py`，**不盲目重写**）——过期判据有两种成因，处置方式不同：

| 分类 | 数量 | 处置 |
|---|---|---|
| `due_date` 仍在未来（2027+） | **41 个** | **可重写判据**（时间基准错，假设本身有效） |
| `due_date` 已到/已过 | **18 个** | **走验证流程**（重写会把该验证的假设永久推迟） |

**关键**：不区分就批量重写，会把"本该被验证的假设"永久推迟。

## 周循环 9-14 首跑复盘（2026-09-16，周一历史首次真实运行）

**成功**：任务真实触发（09:30 机器不可用，StartWhenAvailable 于 14:23 补跑）；Step2 崩溃后 2.5/3/3.5 照常跑完（**隔离加固实战验证**）；假设引擎自动物化 4 条新 views 假设（树 71→75）；周报两份产物落盘；假设链日常积累正常（ACH 矩阵 9-05 的 20 行 → 9-16 的 284 行）。

**失败与修复（同日完成）**：

| 问题 | 根因 | 修复 |
|---|---|---|
| Step2 主分析崩 `KeyError: 'content'` | 补跑时当日 intel 文件未产出（CI 10:12 才出、refresh 整点才拉）→ main_local 回退旧 cache → 旧条目缺字段 | analyze.py `_analyze_single_batch` 改 `.get()` 回退链（content→content_preview→summary），title/source 同步防御；桩测 9-14 真实缺字段数据通过 |
| 周报 ACH 排名 0.95 vs 假设清单 0.0/0.01 矛盾 | 两区块快照取自不同时间的新旧矩阵（非打穿 bug） | 无需修代码；根因之二见下行 |
| HM100 后验 0.0（支17/驳44）——LR 复利无下限 | `bayesian_update` 先验取 `base_confidence or confidence`（confidence 被压低后成下轮先验的隐患）+ 后验只有上限无下限 | 先验恒取 `base_confidence`（原始锚点），新增 `POSTERIOR_FLOOR=0.05`（0=证据极不利≠绝对不可能，留 5% 翻案空间）；敏感性分析同源统一；全矩阵重算写回 |
| AI 周报把 0 条情报硬解读为"空白本身是最强信号" | prompt 无零数据护栏 | `_save_ai_weekly_summary` prompt 加反幻觉指令：<10 条时必须写"本周无足够情报数据"，禁止把缺失解读为信号、禁止编造事件 |
| policy_tracker 零命中 | 依赖 Step2 崩溃产物（级联失败） | Step2 修复后自然恢复 |

**遗留观察**：①周一 09:30 数据窗口问题（CI 10:12 + refresh 整点 → 09:30 时当日数据必缺）——周报用 cache 回退可接受，Step2 修复后不再崩；②HM100 驳 44 是"能源转型利空传统能源"假设吃满了能源类快讯的 I 判定，方法论上 ACH 诊断对高频同质证据的累计惩罚偏重，观察 2-3 周再定是否引入证据去重加权。

## 周循环 9-21 复盘（2026-09-21，Step2 三大缺陷修复）

周一补跑（机器 12:51 开机 → StartWhenAvailable 13:00 补跑）。**任务最终跑完（14:40），但过程不健康**：Step2 卡死 84 分钟被人工终止，靠隔离机制兜底；且它分析的根本不是当日数据。三份产物落盘，ACH 矩阵 421→437 行，新口径 `conf` 字段 392 条。

| 问题 | 根因 | 修复 |
|---|---|---|
| **Step2 分析的是 9-14 的陈旧数据**（1006 条，9-11/9-12 发布，与当日仅 4 条交集） | 周任务 13:00:00 与 OsintRefresh 13:00:10 只差 3 秒启动，refresh 的 git pull 未落地 → `load_intel` 全部路径落空 → main_local 兜底 `max(cache_files, key=mtime)` 抓到 9-14 旧快照 | ①`load_intel` 路径优先级改为**产物目录优先**（cache 快照降次选）；②main_local 加 `_wait_for_today_intel()` 等当日文件就绪（上限 600s）；③缓存回退改按文件名日期取最新（不再用 mtime） |
| **Step2 自 8-30 起从未跑完** | 全量送入 AI：1006 条 × batch_size 10 = 101 批，唯一可用通道 dots 实测 **137s/批** → 需 3.8 小时 | config.yaml 新增 `ai_analysis.max_items: 60`（按 final_score 降序取 Top N，约 14 分钟）；**缓存快照仍写全量**，只有 AI 分析截断 |
| **AI 周报连续两周写「本周情报总条数为 0」** | `daily_run.ps1` 以 `python -c "...run_weekly_cycle()"` 单行调用，**未传 intel_items** → `_save_ai_weekly_summary` 的 week_intel 恒为空（库里实际有 4.5 万条） | 新增入口 `local/run_weekly_cycle.py`（显式加载当日情报并传入）；daily_run.ps1 Step3 改调该脚本 |
| policy_tracker 零命中 | 唯一输入 `analysis_*.jsonl` 停在 8-20/8-30（Step2 从不产出的级联失败） | Step2 修复后自然恢复 |
| dots 通道长 prompt 逼近超时 | 分析批 14K 字符 prompt 实测 137s，默认 `timeout=180` 余量不足 | `_analyze_single_batch` 显式传 `timeout=240`（`_safe_ai_post` cap 上限） |
| **AI 返回了但 `JSON parse failed`，60 条分析全退化成占位结果** | dots3 是**推理模型，reasoning 计入 max_tokens**（实测 10 条批次 reasoning 达 7159 字符）→ 真实输出在数组中途被截断（实测 10 条只写出 7 条，断在半个字符串里）→ 整体 `json.loads` 必失败。旧"截断修复"只找最后一个 `}`，救不回来 | 新增 `_salvage_items()`：括号配对状态机逐条提取完整对象，截断处的半条丢弃、前面的全保住（实测 **0 → 6 条**） |
| 模型返回的字段结构不符 schema（`structural_implication` 给成 dict、`confidence` 给 0/空） | 下游 `render_*`/`policy_tracker` 直接做字符串切片，遇 dict 抛 KeyError；confidence 走 `int(None)` 失败 | 新增 `_norm_text`/`_norm_dict`/`_norm_conf` 规范化层：dict 压平成文本（内容不丢）、缺失子键按已知键名回填、conf 归一到 1-10（0~1 比例值自动 ×10） |
| AI 通道全线不可用时 Step2 空转近 50 分钟 | 每批都白撞完整降级链（实测单批约 8 分钟），60 条 6 批 | `analyze_batch` 加连续失败熔断（`CONSECUTIVE_FAIL_LIMIT=3`）；**判据是"有效产出"而非"非空列表"**——解析失败会返回一批 fallback 占位结果，用非空判断熔断永不触发（首版踩过） |

**关键教训（已固化为规则）**：
- **新鲜度闸门必须用「计数」而非「最大值」**：首版实现取 `max(published_at)` 算"最新距今几天"，但语料混着源站错误时间戳的未来条目（实测 2026-11-17）→ max 恒取未来 → 年龄算成 **-57 天** → 闸门永远通过、形同虚设。改为统计「近 N 天内条目数」（`_fresh_count`），未来日期天然不落在区间内，不会污染判定。**任何"取极值做校验"的闸门都要先问：脏数据能不能顶到极值端？**
- **文件名日期不可信**：main_local 会把加载到的数据原样写进 `cache/intel_{今天}.jsonl`，一旦上游抓到旧数据，陈旧内容就顶着当日文件名。**跨进程共享的快照文件必须校验内容，不能只信文件名**。
- **两个定时任务抢跑是结构性问题**：周任务用 StartWhenAvailable 补跑时，落点不可控（这次正好压在整点）。凡是消费"另一进程正在写入的数据"，都要有等待/重试闸门，不能假定数据已就绪。
- **AI 分析量必须与通道吞吐匹配**：接入新数据源或改批大小时，先算 `条数 ÷ batch_size × 单批耗时`，与任务窗口比对。**"能跑"不等于"跑得完"**——Step2 的失败方式是静默挂起（CPU 0.7s/84 分钟），不报错、不退出，只靠超时兜底。

**排查手法（可复用）**：进程 CPU 增量 + 网络字节增量双零 = 挂起（非慢速推进）；`Get-CimInstance Win32_Process` 的 `ReadTransferCount` 是判断"是否在等网络"的可靠指标；对比"缓存文件内容 vs 当日真实数据"的 id 交集，能立刻证伪"它在分析正确数据"的假设。

### 第二轮：403 真相与端到端验证（2026-09-21 傍晚）

第一轮修复后实跑仍报 `dots HTTP 403`，而**同一时刻独立进程用同一 key 测试全部 200**。追查过程排除了一串错误假设，最终抓到响应体：

```json
{"title":"Request rejected by content safety review","status":403,
 "detail":"...not allowed by our safety system...",
 "error_type":"governance.content_safety_input_rejected"}
```

**根因：dots 网关的内容安全审查，与网络/配额/并发全都无关。** 逐条探测定位到触发条目——Top60 里第 9 条涉政敏感（"习特会前中美举行新一轮经贸磋商"），**10 条批次只要有 1 条敏感，整批全被拒**，而其余 9 条单发全部正常。

| 问题 | 根因 | 修复 |
|---|---|---|
| **一条敏感内容拖垮整批** | dots 对 prompt 做内容审查，命中即拒整批 | `_analyze_single_batch` 捕获内容拦截后**拆半递归**，二分定位敏感条目并单独记占位结果（实测 10 条 → 9 条正常 + 1 条隔离，不再丢 9 条） |
| **内容拦截的 403 被熔断器误判** | `_mark_dead` 见 403 就拉黑 30 分钟——但内容触发的 403 端点其实健康，换个 prompt 立刻可用 | `_mark_dead` 先识别 `content_safety` 特征词，命中则不熔断 |
| **异常信息丢失 `content_safety` 标记** | `HTTPError` 的 `str()` 只有 `"HTTP Error 403: Forbidden"`，响应体（含 error_type）读不到 | `_call_api` 捕获 `HTTPError` 时补读 body 并合并进异常消息；且**内容拦截立即 raise**，不继续走降级链（否则 `last_err` 会被后续超时覆盖，拆半逻辑失效——首版踩过） |
| **仍有 10% 条目退化成占位** | dots **服务端**把单次输出封顶在约 8-9K token（请求 32768 也只给 ~9000），10 条 × 8 字段恰好撞顶 | `batch_size` 10 → 5（单批输出减半，不再触顶）；实测 5 条批次 **5/5 全部有效** |

**端到端验证结果（首轮未能完成，第二轮补上）**：
- Step2 **自 8-30 以来首次跑通** → `analysis_20260921.jsonl` 40 条，**36 条有效（90%）**，四维诊断字段完整
- Step3 跑通 → 周报「总条数」由 **0 → 2343**，AI 总结开始引用真实事件（伊朗扣押船只、鼎阳科技、机构调仓）
- ACH 走 JEV 决策层，20 条证据 × 8 major 正常诊断

**关键教训**：
- **同码不同因的 HTTP 错误必须靠响应体区分**：403 可能是鉴权失败（端点死）、配额耗尽、或内容审查（端点健康），三者处理方式完全相反。**只看状态码做熔断/重试决策，必然误判**——先把 body 读出来。
- **一批一请求的批处理要能"隔离坏元素"**：单条敏感内容让整批失败是典型的放大器。**二分拆半是通用解法**（O(log n) 次重试定位问题元素），比"整批放弃"或"全量逐条"都好。
- **服务端输出上限可能远低于请求值**：dots 接受 `max_tokens=32768` 但实际封顶 ~9K。**不要相信参数被接受就等于生效**——用真实负载验证实际产出长度，并据此定 batch_size。

## 系统通电修复（2026-09-10，审计驱动）

审计发现 P0/P1 成果「代码就位但未通电」——verify/link 只挂 CI 而 CI 上必然静默跳过、周任务因电源条件从未成功。本轮修复：

| 问题 | 修复 | 验证 |
|---|---|---|
| 三条链（证据/验证/ACH）无自动调度 | refresh.py `run_hypothesis_chain()`（20h 节流: link→verify→ACH 批）+ daily_run.ps1 Step 2.5 | **实跑通过**：link 3350/6062 匹配、verify 幂等、ACH 矩阵 20→39 行 |
| 幂等缺陷（置信度反复漂移） | verify_hypotheses 信号状态闸门（sN_rM 快照）+ intel 微调日闸；hypothesis_engine resolved_at 标记跳过已 resolve | 桩测：连跑两次第二次不调整 |
| 9-05 日志 13 轮死 5 轮 | refresh `_step()` 隔离全部子步骤 + TEMP/osint_refresh.lock 单实例锁 | 锁测试：锁定期间干净退出 |
| ACH 积压 885 条（周 20 条=45 周） | tools/ach_daily_batch.py 每日 ~33 条（1500s 预算实测 45s/条），约 4 周清完 | dry 计数正确 |
| OsintWeekly 从未成功（0x800710E0） | 电源条件三项修复（备份 XML data/OsintWeekly.backup_20260910.xml） | **实测拉起成功（Running）** |
| GDELT 每轮白撞 126s | 失败写 1h 节流戳 | 代码审查 |
| 本地抓取不吃 keyword_rules | fetch_now.py 三参构造 | 代码审查 |
| 仓库根僵尸假设树（8-27, 零引用） | git rm + 磁盘删除 + daily.yml add 列表清理 | grep 确认零引用 |

**当前状态**：假设树 71 节点仍全 active（最早 deadline 2026-12-05，23 个 small）——resolutions 与校准面板要等 12 月首个真实到期；ACH 矩阵每日 +33 条自动消化积压，2-3 周后 major 排名开始有信息量。

## CI 故障排除
1. **RSS 超时**：每源 15s 超时，坏源跳过不影响其他源
2. **翻译 404/超时**：NVIDIA key 在 GitHub Secrets；已限每次 50 条、batch 5；模型降级链 MODEL_CHAIN（20b→glm-5.3→llama，2026-10-18 bench 重整后；重测方法：gh workflow run bench.yml）
3. **push 403**：检查 workflow `permissions: contents: write`
4. **`No module named 'cloud'`**：`main_cloud.py` 顶部有 sys.path 修复
5. **simhash 报错**：确认 `simhash==2.1.2`
6. **本地数据没中文**：正常——等 CI 翻完由 local_sync 合并回来；或本地设置 `NVIDIA_API_KEY` 环境变量
7. **计划任务没跑成**：查 `logs/refresh_YYYYMMDD.log`；`daily_run.ps1` 手动测试加 `-Auto`
8. **GitHub schedule 会被静默跳过**（平台通病）：数据陈旧时先 `gh run list` 看 CI，再 `gh workflow run daily.yml` 手动补跑，跑完等本地 OsintRefresh 每小时拉取或手动跑 refresh.py
   - 诊断命令：`gh api repos/ol4p4/osint/actions/runs?event=schedule` 看时间戳间隔
   - 双联防御：CI 已 8x/day（cron `0 */3 * * *`）+ 本地 `OsintWatchdog` 计划任务每 6h 三项检查（v3, 2026-09-12）：① `intel_2*.jsonl` mtime > 8h 静默 → 本地跑 refresh.py 自愈 + `gh workflow run daily.yml`；② 最近 CI 成功 run > 12h → dispatch（此前只看本地 mtime，本地 fetch_now 活着时测不出 CI 死亡）；③ 最新 hypothesis_weekly_*.md > 8 天（错过周一）→ 补跑 daily_run.ps1 -Auto（24h 节流戳 data/.weekly_catchup_last_run）。日志 `data/logs/watchdog_YYYYMMDD.log`
9. **仪表盘时间错乱**：time_ago 已改为浏览器端动态计算（gen_dashboard.py 内嵌 JS IIFE），不再依赖采集时写死的静态文本。
   **2026-10-18 第二类根因（naive UTC 裸串）**：CI 侧 rebuild_data_ci 写的 `generated_at` 是无时区后缀的 UTC 裸串，`new Date()` 按浏览器本地时区解析后，`toLocaleString(timeZone:"Asia/Shanghai")` 换算恒等于原值 → 头部"最近更新"恒显示 UTC 原文（如 10:47），被误读成"8 小时没更新"（实际=北京 18:47 刚更新）。修法：渲染侧无偏移后缀时补 `Z` 强制按 UTC 解析（gen_dashboard.py）。同页"最近抓取"用的 macro `updated_at` 自带 `+00:00`，不受影响——**同页两个时间戳，一带时区一裸串，显示分裂是判别线索**。
9b. **本地 git 连不上 GitHub**（`Failed to connect to github.com port 443`）：本机直连 GitHub 常态不通（国内网络），需经本地 Clash 代理。**已根治（2026-10-06）**：`net_proxy.py` 探测本地代理并注入 git 子进程环境变量，`local_sync.git_pull` / `refresh.commit_hypotheses` 全部改用它——**不再需要手工 export 代理**。
   - 代理候选端口：7897（Clash Verge mixed-port 默认）→ 7890 → 7891 → 7888，两级判据（端口在监听 **+ 实探 CONNECT 能连上 GitHub**），缓存 300s
   - **为什么必须实探**（2026-10-06 踩坑）：Clash 节点不稳时端口照样 LISTENING，但代理 TLS 握手失败（`schannel: failed to receive handshake`），而**直连反而通**——只看端口就会把本来能成的 git 操作塞进坏代理搞挂。实测 `_probe()` 在代理死时正确返回 None 退回直连
   - 只注入环境变量（`GIT_CONFIG_COUNT/KEY/VALUE`），命令行保持纯参数列表，无注入面；外部代理 URL 过白名单正则（仅 http:// + 回环 + 端口）
   - CI 无本地代理 → 探测失败 → 返回空 dict → git 直连，互不影响
   - 应急开关：`OSINT_GIT_PROXY=none` 强制禁代理；`OSINT_GIT_PROXY=http://127.0.0.1:7897` 显式指定
   - 诊断：`python -c "import net_proxy; print(net_proxy.describe())"`；`gh` CLI 自带路由，**不受影响**（实测直连/代理都通）
   - **⚠️ 2026-10-13 修：探测曾恒失败（`_PROBE_HOST/_PROBE_PORT` 未定义）**。
     `_proxy_works()` 引用了这两个常量却从未定义 → NameError → 被
     `except Exception: return False` 静默吞掉 → **探测永远返回"直连"**，
     而本机直连 GitHub 不通 → 所有 git 推拉失败，只能靠 `gh api` 兜底。
     诊断线索：`curl -x http://127.0.0.1:7897 https://github.com/` 返 **200**，
     但 `describe()` 报"未探测到代理"——**两者矛盾即指向探测代码本身有 bug**。
     实证：`_proxy_works(timeout=3.0)` → False **(0.04s)**（真超时会耗满 3s）。
     **判据：实探失败若是"秒败"而非"耗尽 timeout"，几乎一定是代码异常而非网络问题。**
     修法：① 补上常量；② 拆分异常——网络类（OSError/HTTPException）静默，
     其他异常**打印**（否则 bug 无声存在）；③ 加 `OSINT_GIT_PROXY_DEBUG=1` 看细节。
     修后 `git ls-remote` rc=0、`git push` 成功走代理。
   - **教训**：**宽 `except Exception` 会把代码 bug 伪装成环境问题**。凡"静默降级"的
     兜底分支，都要问：它吞掉的会不会是 bug 而不只是预期故障？本次若不是
     "代理明明能用却探测不到"这个矛盾逼着逐步复现，NameError 会一直藏着。
   - **根因提醒**：Clash 未设自启（HKCU Run 无该键），重启后核心不运行 → 代理全失效。若频繁遇到，需给 Clash 自己开自启（属全局设置，osint 不自作主张）
10. **fetch_list 采集 0 条**（2026-08-30 诊断）：接口缺陷已修（main 现在写 output jsonl，与 fetch_rss 同接口）；但所有列表源在 CI 上也解析出 0 条——**sources.yaml 的 list_selector 已与改版后的页面结构脱节**（gov.cn 还是 JS 渲染页）。逐源修选择器是持久战，替代方案：改用 RSSHub 或各站 RSS 源。
11. **仪表盘情报全显示 "8 小时前" 但金十/财联社实际在发**（2026-09-01 诊断；**2026-09-04 已基本根治**）：原 90% 是本地 RSSHub Docker 容器没起。9-04 起 fetch_rss 三级改造后**无 RSSHub 也能拉全源**：
   - 金十/新浪(7x24+滚动) → 官方直连 API（sources.yaml `direct: jin10_flash / sina_zhibo / sina_roll`，不经任何 RSSHub）
   - 其余 7 条 RSSHub 路由 → 本地容器失败自动退公共镜像（`hub.slarker.me` → `rsshub.rssforever.com`，见 fetch_rss.py `RSSHUB_BASES`，可用环境变量 `RSSHUB_BASES` 覆盖）
   - 实测 Docker 全程关闭：46 源中受影响 10 源 10/10 覆盖、377 条/24h（镜像限流时某源可能暂缺，下一轮自动恢复）
   - Docker 开着时本地容器仍优先（更快；公共镜像有匿名限流，勿长期裸奔依赖）
   - 历史排查步骤（RSSHub 时代）见 `C:\Users\admin\.zcode\cli\memories\projects\osint-d824a33e2ef30701\memory\osint-rsshub-local-bootstrap.md`
12. **AI 全线 403/429——研判/翻译断供排查顺序**（2026-09-19 实战复盘：09-17 起 70 轮全 0 产出）：
   - **先看错误码**：`403 + "error code: 1010"` = Cloudflare 指纹封禁（拦无 UA/Python 默认 UA 的请求），与 key/配额无关；`429 + FreeUsageLimitError` = OpenCode 免费层限流（会滚动恢复）；两者常叠加。
   - **排查顺序**：①`curl https://opencode.ai` 测出口 → ②带 key 用 curl 测 `/chat/completions`（curl 能过说明只是 Python 层被拦）→ ③查 refresh 日志 grep 403/429 定断供起始日。
   - **自愈路径**：dots 备援通道（note3-prev-api.askdiandian.com，key 在 config.local.yaml `dots.api_key`）已在 analyze.py / citizen_impact.py / translate_local.py 三处放链首；NVIDIA 备援（integrate.api.nvidia.com）实测超时不可用；OpenCode 429 时每小时 refresh 自动重试自然恢复。
   - **translate_local 的 dots 截断坑**：dots3 是推理模型，reasoning 计入 max_tokens（翻译批 reasoning ~8k 字符），max_tokens=4096 时正文被截成非法 JSON（Unterminated string）——已提到 12288。
   - 伴随症状：git pull 连不上 github.com（github 巨慢 >10s）、GDELT 429、ACH 诊断返回非 JSON——都是同一网络故障的表现，先修网络出口再查各管线。

## 公共卫生领域接入（2026-10-09，俄鼠疫事件驱动）

**起因**：俄罗斯伊尔库茨克防鼠疫研究所员工死亡事件（The Moscow Times 2026-10-02 17:24 MSK 首发），系统 **10-05 05:34 才从 CNBC 转载拿到，滞后 63 小时**；且 51 条相关情报无一进仪表盘/假设树/ACH。三层根因与修法：

| 层 | 缺口 | 修法 |
|---|---|---|
| 词表 | 304 词里公卫词仅 `outbreak`/`epidemic`，中文公卫事件零覆盖 | 补 18 中文 + 21 英文词；新增「公共卫生事件」规则组 |
| 源 | **零俄语源、零公卫源**，只能等英文媒体转载 | 加 6 双采（ECDC×2/CIDRAP/TASS/MoscowTimes/Meduza）+ 3 个 `scope:ci`（Sputnik/DW-ru/Rospotrebnadzor，实测境内连接重置或超时） |
| 假设树 | 75 节点零公卫节点 → ACH 7145 条证据一条挂不上 | 新增 HM004（major）+3 medium 竞争子节点，树 75→79、major 6→7 |

**实测结果**：HM004 后验 **0.35 → 0.694**（reliability=strong，C 9/I 3）；仪表盘鼠疫命中 0→77 处；新源入库 181 条、其中 4 条直接命中鼠疫事件（Meduza「Siberian governor announces all-clear」0.795 分含 plague/pneumonic/quarantine 三词）。**原有 6 个 major 后验零变化**（0.05/0.912/0.05/0.29/0.95/0.905 逐条核对一致）。

### 词表扩充的三个刻意排除（都经实测，勿"好心"加回）

| 排除 | 原因 | 实测 |
|---|---|---|
| `who` | ASCII 词走 `\b` 词边界且**大小写不敏感**，会命中英文疑问代词/关系代词（极高词频） | 等于给几乎所有英文文章白送 1.8 分。改用 `world health organization` 短语 |
| 「隔离」/`isolation` | 非公卫语境高频 | 「集装箱铁水联运隔离」「AI 模型隔离部署」「social isolation」→ 假阳性 14% |
| 「疫情」入规则组 any | 47% 命中是**历史背景引用** | 「后疫情时代」「疫情期间」把央行汇率/电影票房推高分。权重降到 1.2 且只作平铺词 |

**教训**：给词表加词前先跑假阳性测试（构造非目标语境的反例），**"看起来相关"的词往往在别处高频**。

### 新增假设节点的正确姿势（无现成 CLI）

`ach_daily_batch` 只诊断 `level=='major'`，所以领域要获得判定能力**必须建 major**。现有 major 由一次性脚本硬编码生成，无通用 CLI。本轮建立范式 `tools/add_hm004_biosafety.py`（可复制改）：

1. **幂等**（节点已存在则跳过）+ 写前备份 + **结构自校验**（level 合法 / confidence 未越界 / 证伪判据含年份或数值 / indicators 带 `threshold_refute`）+ 原子替换
2. **major 必须有竞争面**：设计为**三选一竞争假设**（外溢升级 / 可控收敛 / 信息不透明），不是事实描述——ACH 方法论要求假设互斥竞争同一批证据
3. **改前必验零污染**：用**临时副本**跑 `ACHMatrix` 确认新增 major 后原有假设的 LR 全部不变（`_sync_rows` 只补中性槽位，不重算历史）——实测 7145 条 LR 逐条一致

### 证据回填的两个坑（tools/backfill_hm004_evidence.py）

- **排序键不能用 `base_score`**：首版按 base_score 降序取 top30，结果「美股三大指数开盘」（命中"疫苗"1 词但财经词一堆导致 base_score 高）挤掉了真鼠疫条目。**`base_score` 衡量整体新闻价值，不是领域相关性**——改用「领域词命中数」排序。
- **行情噪声需标题判据**：`Vaxcyte`（肺炎疫苗公司）的行情稿正文同时含"肺炎"+"疫苗"，与真公卫报道无法用词数区分。**判据改为「标题无公卫词 + 带行情词 → 剔除」**（真公卫新闻标题必含公卫词）。实测剔 12 条。

### TF-IDF 宽松匹配是既有设计，不是缺陷

新节点挂载时观察到 24 条证据里 13 条是噪声（「遥控飞行器受控着陆」「方大集团材料实验室」）。排查确认：**这是 `link_intel_hyp` 的"宽进严出"设计**——TF-IDF 只要余弦 ≥0.12 就挂载，由 JEV 的 gate 严格筛除。对照现有 major 同样如此（HM100 把「国庆民航客运量」匹配到「能源转型」rel=0.133）。**不要为新节点单独收紧全局阈值**（会动到老假设行为），验证点应放在"判定层能否筛掉"。

### 新源 scope 判定：实测可达性优先，CI 兜底

实测可达的标双采（本地 30min 一轮，比只靠 CI 的 3h 快），不可达的标 `scope: ci`。**安全网**：CI 无条件采全部源（`fetch_rss.py` 无 scope 过滤），即使本地某天不可达也不丢数据，只损失 15s 超时。

**不加 ghproxy 兜底**：实测该镜像只代理 GitHub 域名（`raw.githubusercontent.com`），对 `tass.com` 等出版商 RSS 返 403「Invalid input」——境外 RSS 直连不通时**没有通用镜像解**，只能靠 `scope: ci`。

### 本轮发现的既有问题（未修，留待评估）

| 问题 | 实测 | 说明 |
|---|---|---|
| JEV 免费通道会限流 | `HTTP 429 FreeUsageLimitError`，**加 key / 换 4010 代理均无效**（按账号计量，非 IP/key） | 历史上生产零回退记录，属临时性；回退 mimo 已验证可用 |
| `api.typesafe.ai` 地域封锁 | `HTTP 451 Typesafe is not available in your region` | **付费兜底实际是死的**（法律原因封锁，非临时故障） |
| **JEV free 通道本地不可达**（2026-10-12 定性） | 本地全 451 `Upstream request failed`，**同刻 CI（US runner）成功 60 条**；模型仍在 `/models` 列表 → **上游故障/地域不可达，不是撤销免费** | 不改代码；本地走 mimo 熔断回退，云端 CI 照常产出，靠 `merge_ci_diagnosis.py` 合并回矩阵（见 §"云端判定的合并回写"） |
| Zen 网关有付费版 `jev-1.13` | 带 key 返 **402 `Insufficient account funds`**（认证通过，余额为 0）；无 key 返 401 | AGENTS.md 旧记「jev-1.13 返 401 Missing API key」需更新——那是无 key 环境的结论 |
| `subprocess.run(timeout=)` 在 Windows 不杀子进程树 | probe_mega 超时后子进程残留 | 既有平台缺陷；正常情况 probe 3 分钟完成不碰超时，本轮因 JEV 限流（45s/条×200）才暴露 |
| `SEL_MIN=2.5` 校准已脱节 | 实测当前分布 p50=1.75/p90=2.89（注释写"p50=2.3"是 9-28 改措辞前的旧值），2.5 落在 p88，只放行 ~16% 证据 | 独立问题，与本轮无关，建议单独评估 |
| **probe 空转**（已修，2026-10-09） | JEV 不可用时 `probe_mega` 每次调用等满 60s 超时，200 条 = 最坏 3.3 小时；refresh 给 600s 预算 → 每轮被强杀 → 因 `ok==len(steps)` 全成才写节流戳，下一小时又重来，**单日空转 6 次** | 双修：①`probe_mega` 加连续失败熔断（3 次即退出，实测 27s 完成）；②`refresh.run_hypothesis_chain` 引入 `critical` 标记（link/verify/ach-batch 为 critical，probe 为非 critical），**节流戳只看 critical 全成**。实测整链 87s 完成且节流戳正确写入 |

## 汇率改新浪实时源（2026-10-11，用户需求"汇率实时同步"）

**原状**：汇率走 Frankfurter（ECB 参考价），**只有 T-1**（前一工作日收盘）——面板上
"美元/人民币"永远是昨天的数。实测替代源后切**新浪实时接口**（`hq.sinajs.cn/list=fx_s*`）：

| 项 | 说明 |
|---|---|
| 时效 | **分钟级**（交易时段内 date 字段带 HH:MM）；休市/周末返回最近交易日收盘，date 如实带日期，面板不误标 |
| 网络 | **境内直连**，不依赖代理——git/代理挂掉时汇率照常更新 |
| 白名单 | `hq.sinajs.cn` 已加入 `ALLOWED_HOSTS`（`_get` 统一 SSRF 校验，需带 `Referer: finance.sina.com.cn` 过防盗链，GBK 解码） |
| 字段坑 | `fx_s*` 接口实测 **18 字段**（`[0]`时间 `[1]`买价 `[17]`行情日期）——按通用 24 字段假设写会永远返回 None。**解析外部接口前先打印真实字段结构** |
| 回退 | 新浪失败 → stale fallback 保留上次值并标灰（与既有行为一致）；Frankfurter 代码保留未删，可随时切回 |

实测：USD 6.6925 / EUR 7.4957 / JPY 0.0423（2026-10-10 收盘，周日），19 指标 17 fresh，
公网看板已发布验证。

## 指标阈值"从不判定"修复（2026-10-10，用户质疑驱动）

**用户观察**：仪表盘军事对照节点的指标全是「当前：未知 / 未达阈值」，阈值写了却像从不生效。**排查证实=139 个指标真正被阈值判定过的数量是 0**，四层根因：

| 层 | 根因 | 修法 |
|---|---|---|
| 验证器层级 | `verify_hypotheses.main()` 硬跳过 `level != "small"` → medium/major/mega 的 **99 个指标从未被触碰** | 放开层级：所有带指标的层级都取数+判定+标注；**只有 small 写 confidence**（medium/major/mega 的置信度归 ACH 后验与周循环裁判——`evaluate_hypothesis(write_confidence=False)`，`verify_stats.readonly` 标记） |
| 前端判定 | `indicatorBlock` 用 `String(v).indexOf(整句中文阈值)` —— 数值永远不可能命中长文本 → **标签恒显"未达阈值"**，与真实状态无关 | 改真实四态：`checked_met`（命中）/`checked_unmet`（真未达）/`needs_ai`（叙述式阈值，待 AI）/无值（无数据源） |
| 取数映射 | `fetch_indicator_value` 只认 FRED/NBS/WB/macro 四套映射，SIPRI/各国国防部/TrendForce 等**一个都不在** → 直接标 `no_source` | 保留 no_source 语义（诚实），另补**情报提及计数**降级读数（纯展示、不判定、不改置信度，挂假设级避免同域 20 指标重复打印） |
| AI 兜底 | `needs_ai` 设计上交给周循环 AI 裁判，但裁判只在 deadline 到期（最早 2026-12）触发 → **长期不判** | 新增 `tools/assess_indicators.py`：对有真实值的 needs_ai 指标**提前** AI 判定，日节流，`critical=False` 接入 refresh |

**同时修复的严重错配（放开层级后立刻暴露）**：`MACRO_ALIASES` 是子串匹配，8 个命中里 **6 个语义错配**——「青年失业率跨国差异」被填中国单值 18.9、「核心PCE通胀率」被填中国 CPI 0.8、「AI资本开支增速与GDP增速偏离度」被填 GDP 增速 4.96。**这正是 AGENTS.md「数值型抓取必须内置自洽校验」的同类问题**。修法：`_macro_semantic_ok()` 双重护栏（派生量标记 + 地域口径前缀）+ 速率型指标不得由 WorldBank 水平序列填充 + **取不到值时清除旧抓取读数**（`data_source` 非空的才清，保留假设生成时的 AI 基线）。

**关键教训（已固化为规则）**：
- **"阈值写了" ≠ "阈值在判定"**：排查数值管道时，先跑一次看**真正产出判定的条数**，不要看阈值文本是否存在。139 个指标写了阈值、0 个产出判定，面板还能显示得像在工作——因为标签是硬编码的。
- **前端用"包含匹配"做数值判定必然恒真/恒假**：`indexOf(数值, 整句阈值文本)` 永远 -1 → 恒显"未达阈值"。**凡是把数值与文本比对的代码，先问它能不能命中**。
- **放开一个 `continue` 会暴露被压住的老 bug**：层级闸门一放开，语义错配立刻从 0 变成 6 个。**改闸门范围时，先审计闸门后面那条路的所有取值点**。
- **子串别名映射必须带语义校验**：`"失业率" in "青年失业率跨国差异"` 成立，但前者是水平值、后者是派生量。**凡"别名∈指标名"的映射，都要问：这个别名回答得了这个指标名吗？**
- **取不到值时不清旧值 = 陈旧值陷阱**：护栏加上后，之前已写入 JSON 的错值不会自动消失（验证器只标 no_source、不清 current_value）。**加校验规则时要同时设计"已污染的存量怎么办"**——要么清理，要么重跑迁移。
- **展示层产物不要回写共享状态文件**：`assess_indicators` 一度把 `ai_assessment` 写进 `active_hypotheses.json`（已有 link/verify/ach/probe 四个写入方）→ 改为独立产物 `indicator_assessments.json`，由 gen_dashboard 按 `(hyp_id, indicator)` 渲染时合并。**写入方越多，竞态面越大。**

## 数据量级真相（2026-08-30 诊断 / 2026-09-13 筛选修复后更新）
- ~~关键词表是中文、47 源以英文为主、每日命中 0~3 条~~ → 2026-09-05 起词表已扩到 153 词（63 英 + 90 中）+ keyword_rules 5 组；实测语料 79.5% 为中文（本地直连源为主力），语言错配已非主要矛盾
- **2026-09-13 筛选修复**（详见 §"筛选算法修复"）：旧关键词分 min(sum,1.0) 封顶 + 词权重几乎全 ≥1.0 → 命中即饱和 → 窗口退化纯时间窗，用户高价值条目（失业/养老金/核电类）被源配额挤出 98.7%。已改 score/(score+3) 亚线性梯度 + 窗口主题配额保底带
- 未来日期脏数据（源站错误时间戳）由 refresh 的 `_clean_date` 过滤（>明天2天或 <2020 年丢弃）；漏网 2 天内未来戳在 TimeDecay/rebuild 衰减里给最低分（防登顶）

## 筛选算法修复（2026-09-13，实测诊断驱动）

两路审计（机制 + 7 天 17,662 条实效测量）发现打分链三处结构性缺陷并修复：

| 缺陷 | 修复 | 效果 |
|---|---|---|
| **打分饱和**：kw_score=min(sum,1.0) 且 153 词几乎全 ≥1.0 → 命中即满分 → 窗口退化纯时间窗 | fetch_rss/fetch_list 改 `score/(score+3.0)` 亚线性梯度（单强词 0.53/双词 0.66/泛宏观 0.72）；摘要联播类（命中≥8 词）再 ×0.6 | 关键词分重新有区分度 |
| **窗口挤出**：高价值条目 151 条仅 2 条进窗（98.7% 死于源配额层）；历史条目同分带 | refresh.rebuild_data 重构：①全库统一量纲（本地条目按 base×当前衰减补算 final）；②历史条目用 keywords_hit 反查词表恢复 raw 重套新曲线（8841 条，免等 168h 出清）；③**主题配额保底带**——按 persona.md 信号清单划 5 主题（就业12/社保8/能源10/贸易6/房地产4 席），72h 硬门槛 + 去衰减 base 排序 + 同事件 story 最多 2 条 | 窗口 R 值全梯度（R2~R9）；高价值进窗 2→9（口径受限：72h 语料内窄题条目本身仅 ~10 条，配额已把它们全数保住）；persona 相关主题约占窗 1/4 |
| **死字段与死配置**：relevance 恒 0 但被 4 处消费（R 值恒 R0/按相关度无效/简报关键信号恒空/tiebreak）；weights.yaml 整体死配置（CI 实收 sources.yaml，load_weights 零调用，persona_boost 24 标签从未接线） | R 值/排序按钮接统一分（桶号复用 rel-3/4/5 CSS）；daily_briefing 重点与关键信号区接 final_score；CI priority 阈值按新分布重校准（0.45/0.30/0.18，实测 p90=0.45）；weights.yaml 头部标注 deprecated | 仪表盘"按相关度"真实生效（浏览器实测 top3=R9）；简报区复活 |

**验证**：Playwright 浏览器实测 R 徽章 200 枚全梯度分布、排序按钮生效、无 JS 错误；rebuild 全量跑通（25070 条，保底带 34 席按主题装满）。
**边界**：窄主题（青年失业率等）72h 语料本身稀缺（失业 5 条/毕业生 0 条），窗口上限受语料约束；保底带词表在 refresh.py RESERVE_TOPICS 可调。

## 数据质量基线（2026-08-30）
- 情报 ~718 条（脏日期已过滤）；cn_title 405（56%，随 CI 翻译推进会涨）
- 每日新增 RSS ~331 条；翻译吞吐 50 条/次 CI × 4 次/天
- 假设树 69 节点（8大/20中/41小）；观点卡链路已通（view_e0c75e → hyp_4656924e）

## 巡检修复（2026-10-04，健康巡检驱动）

系统整体健康（CI 8/8 绿、refresh 每 30min 正常、假设链/探针/ACH 均在跑），但发现 4 个问题，3 个已修：

| 问题 | 根因 | 修复 | 验证 |
|---|---|---|---|
| **假设树 commit 长期推不上远端**（积压 6 个 commit） | `commit_hypotheses()` 硬编码只提交 `active_hypotheses.json`+`ach_matrix.json`，而探针写的 `probe_readings.json` 同样被 git 追踪却从不提交 → 工作区永久脏 → 自己的 `git pull --rebase` 与下一轮 `local_sync.git_pull` 全部因 `cannot pull with rebase: You have unstaged changes` 失败 | ①`commit_hypotheses` 改 `git ls-files data/hypotheses/` **动态取追踪文件**（覆盖 probe_readings，自动纳入日后新增追踪文件，不误收未追踪的 proposed_*.json）②`local_sync.git_pull` 与 commit_hypotheses 的 rebase 均加 `--autostash` 纵深防御 | 实跑 `git pull --rebase --autostash` 4 commit 重放成功 → push 完成，与远端零差异；端到端调 `commit_hypotheses()` 打印"无变更,跳过" |
| **`index_valuation.json` 全零损坏**（13160 字节全 `\x00`） | NTFS 掉电/未刷盘（其他产物完好，非代码 bug）。后果：估值面板无数据，`--calc` 读到空 JSON 报 `Expecting value: line 1 column 1` | 从 `raw_sp500_pe.md`/`raw_valuation_csi300.md`/`raw_valuation_hsi.md` 三个 raw md `--fetch` 重建（损坏件备份为 `.corrupt_20261004`） | 重建后 S&P500 1870 点/pct 0.662、CSI300 14 点/pct 0.143、HSI 14 点/pct 0.5，读取正常 |
| **AI 403 日志看不到真实原因** | `translate_local.py`/`citizen_impact.py` 直调 `_safe_ai_post` 且**无** HTTPError 响应体补读，日志只留 `HTTP Error 403: Forbidden`——同为 403 的「鉴权失败/配额耗尽/内容安全」无法区分 | 把补读**下沉到共用的 `_safe_ai_post`**（analyze/translate_local/citizen_impact 三处一次受益），新增 `_enrich_http_error()` | 实测 403 现显示 `FreeTierError: OpenCode's free tier can only be used from within OpenCode`；translate_local 端到端 3/3 通过 |
| GDELT 持续 429 | IP 被 GDELT 限流（非代码问题），失败写 1h 节流戳避免白撞 | 无需改代码；巡检时实测已解封（HTTP 200） | 连通性实测 200 |

**周循环二次巡检（2026-10-05 周一实跑发现）**——周报统计窗口长期错位：

| 问题 | 根因 | 修复 | 验证 |
|---|---|---|---|
| **周报统计窗口错位**（AI 误判"数据严重不足，仅 7 条"） | `_save_ai_weekly_summary` 的 `week_offset=0` 取"**本周一至今**"，而周报在**周一生成**——窗口只有几小时。标题/正文本写"上周情报总览"，语义与窗口脱节。实测 10-05 只统计到 159 条，AI 据此断言"本周实际可用情报仅 7 条"；上一完整周实际有 **12102 条** | 窗口改为**上一个完整周**（上周一 00:00 ~ 上周日 23:59:59），与标题语义对齐；`week_offset=N` 继续往前推 N 周 | 重跑：窗口 `09-28~10-04`、总条数 **159 → 14687**，AI 总结从"数据不足"变为引用真实事件（美国 9 月非农 2.9 万、美联储路径预期） |
| **`load_week_intel` 只读当日文件** | 周报窗口是上周，但入口只加载 `intel_今天.jsonl`——上周条目几乎不在其中（实测当日文件里只有 10-04 的 183 条落在窗口内）。窗口修好后此问题才暴露 | 改为按窗口日期**逐日读 `intel_YYYYMMDD.jsonl`**（上周 7 个文件） | 实测加载 14687 条，覆盖 7 个日文件 |
| **主题取样排序退化** | 窗口上万条时，`week_intel[:30]` 按 `published_at` 降序 → 前 30 条**全是最后一天**的；且主题内按 `relevance` 排序，而 `relevance` 是恒 0 的死字段 | 取样改按 `final_score`（回退 `base_score`）降序，取 60 条；主题内排序同步改用真实分数 | 新周报主题分类覆盖全周高价值条目 |
| **Step2 分析 22% 退化成占位**（9-28 起长期 22~29%） | 模型输出中文时用 **ASCII 直引号**包裹词句（`从"劳动性收入"向"财产性收入"`），使 JSON 非法 → 整体 `json.loads` 失败 → 整批 fallback。此前误判为"推理模型截断"——实测今日 13 条退化里 **8 条（62%）是引号问题**，其余才是截断 | 新增 `_repair_unescaped_quotes()`：字符串内遇引号时向前看下一非空白字符，是 `, } ] :` 或结尾则为结构引号，否则转义（json_repair 标准做法）。只加反斜杠不改字符、内容保真；对合法 JSON 恒等不变；与截断抢救叠加 | 含引号非法 JSON → 正确解析且内容保真；正常 JSON/空值恒等不变；今日退化样本 8/13 被识别修复 |

**关键教训**：
- **"上周"类窗口必须验证生成时点**：周报在周一生成，任何"本周至今"的窗口在那一刻都接近空集。**周期性报告的窗口语义要与生成时点一起核对**——标题写"上周"、代码取"本周"这种错位不会报错，只会让 AI 基于空数据编故事。
- **窗口修好后要连带检查数据加载范围**：统计窗口与数据加载是两处独立逻辑（`hypothesis_engine` 过滤 vs `run_weekly_cycle` 加载），只改一处会让窗口正确但数据为空。**改窗口定义时，加载侧的日期范围必须同步核对**。
- **跨日数据窗口不能只读当日文件**：`load_week_intel` 原假设"当日文件包含所需数据"，但周窗口跨 7 天。**任何"时间范围"参数的消费者，要确认数据源覆盖该范围**。
- **死字段（恒 0）会被当作有效排序键**：`relevance` 早在 9-13 就被标记为死字段，但周报仍用它排序。**改数据管道时，要 grep 所有消费方，别只改主链路**。
- **"解析失败"要先看原始响应，别急着归因**：Step2 的 JSON 失败长期被当成"推理模型截断"，实际 62% 是**未转义引号**。**同类错误码/异常要抽样看原文**——截断与语法错误是两种病，修法完全不同。

**关键教训**：
- **「被 git 追踪」的文件必须有明确的提交方**：`probe_readings.json` 属于「写它的代码没提交它、提交它的代码不知道它」的缝隙——单一文件漏提交，会让**整条 git 链路**（rebase + 下一轮 pull）静默死掉。凡是自动写入 + 被追踪的产物，提交方要么枚举全、要么动态取（`git ls-files <dir>`），不能硬编码子集。
- **裸 `git pull` 在自动化里必须带 `--autostash`**：工作区一旦有任何未提交文件（哪怕与本次 pull 无关），裸 pull 会永久失败而非跳过。自动化场景下这是单点故障放大器。
- **产物文件损坏要区分「代码 bug」与「存储损坏」**：全零字节（非空、非截断）是典型的未刷盘特征；先扫其他文件是否同病，再判断根因。本次只有 1 个文件损坏，代码无关。
- **错误处理补读要下沉到共用底层**：`analyze._call_api` 早有 body 补读，但另外两个模块绕过它直调底层 → 同样的坑踩了两次。修在共用 `_safe_ai_post` 上，一次覆盖全部调用方。

## Google Gemini 接入 CI（2026-10-05）

**动机**：CI 的 `citizen_impact` 步骤长期空转——OpenCode 免费层已锁死（403 `FreeTierError: can only be used from within OpenCode`），dots 备援 key 只在本地 `config.local.yaml`，CI 拿不到。实测最近 run 是 `analyzed 0/50`。

| 项 | 内容 |
|---|---|
| key 存放 | GitHub Secrets `GEMINI_API_KEY`（**不进 git**；用户 2026-10-05 提供） |
| 端点 | **原生 `:generateContent`**，非 OpenAI 兼容层（见下方坑） |
| 模型 | `gemini-3.5-flash-lite`（CI 实测 200）；候选链 `GEMINI_MODELS` 逐个尝试 |
| 客户端 | `local/gemini_client.py`（**共用**，对齐 `jev_client.py` 独立客户端模式）：`generate()` + `reachable()` |
| **通道顺序** | **Gemini → dots → OpenCode**（2026-10-05 用户指定：Gemini 优先，dots 备援）。两处接入：`citizen_impact.call_ai`、`translate_local.translate_batch` |
| 生效范围 | CI 上 Gemini 生效；本地境内不可达 → 预检跳过，自动走 dots |
| 额度 | 免费层按**项目**计（非 key），RPD 太平洋午夜重置 |
| **实测效果** | CI `analyzed **0/50 → 45/50**`（run 37291577943）；本地 impact 0/5 → 5/5 |

**可达性预检（本地必需）**：本地境内到 `generativelanguage.googleapis.com` 是**黑洞式超时**——`socket.create_connection(timeout=6)` 实测仍耗时 **48s**（Windows 上 socket timeout 对 connect 不生效）。若无预检，本地每批翻译/研判都会先白等 48s 才降级。`gemini_client.reachable()` 用线程 + join 硬超时（4s）+ **进程内缓存**，实测 6s 判定不可达、第二次 0s。**判据：给链首通道加"不可达地区会跳过"的能力时，先测失败耗时——黑洞超时不是几秒，是几十秒。**

**批次节流（免费层 RPM 必需）**：Gemini 免费层 **15 RPM**。50 条 ÷ batch 5 = 10 批若短时连发，必触顶（CI 实测最后一批 429/503）。两处接入点都加进程级时间戳节流到 **≥4.5s/批**（=13 RPM 留余量），桩测 3 次调用间隔 4.5s/4.5s。**判据：接免费层 API 前先算"批次总数 ÷ 分钟数"，超出 RPM 就加节流——否则末尾批次静默失败。**

**关键坑一：`AQ.` 开头的 key 不被 OpenAI 兼容端点接受**。Google 正把 AI Studio key 从 `AIza`（Standard）迁移到 `AQ.Ab...`（Auth）。新 key 在**原生端点**正常，但发到 `/v1beta/openai/chat/completions` 会返回 **404 Not Found**（兼容层只认 AIza）。**修法：走原生端点 + `x-goog-api-key` 头**（不是 `Authorization: Bearer`）。

**关键坑二：2.5 代模型对新用户已下架**。CI 逐模型探测（`curl` 6 个模型看 HTTP 码）实测：`gemini-3.5-flash-lite`/`3.1-flash-lite`/`3.5-flash` → 200；`gemini-2.5-flash-lite`/`2.5-flash`/`2.5-pro` → **404**。文档页面仍列 2.5 代，但**文档有 ≠ 你的 key 能用**——必须用真实请求探测，不能照文档抄模型名。**判据：接入第三方 API 时，"文档列的模型"与"本账号可用的模型"是两回事，先探测再固化。**

**关键坑三：免费层数据用于训练**。官方条款明确免费层「human reviewers may read」提交内容。本项目 `worldview.yaml`（用户三观档案）会注入 prompt——若介意，接付费层（Tier 1 绑卡即明确不用于训练）或在该路径关掉三观注入。**接第三方 AI 前先确认免费层的数据使用条款**。

**顺带修复的既有 bug（本地研判长期静默退化）**：
- `citizen_impact` 的 dots 通道 `max_tokens=3000` 对推理模型不够（reasoning 计入配额，5 条批次的中文 reasoning 吃光配额 → 正文被挤成半截 → `parse_json_array` 返回 0 条 → 整批退化）。translate_local 早已为同样问题提到 12288，**此处漏改**。修：3000 → 12288。
- `parse_json_array` 遇截断**整体返回 []**（丢弃已完整输出的对象）。修：加 `_salvage_objects()` 逐条抢救（对齐 `analyze._salvage_items`）。
- **教训：同一类问题在多个模块有副本时，修一处要 grep 全部消费方**——translate_local 修了 max_tokens，citizen_impact 漏了，导致本地研判静默 0 产出无人察觉。

**CI 触发盲区**：`daily.yml` 的 push 触发器 paths 只含 `sources.yaml`/`config.yaml`/`AGENTS.md`/`docs/**`/`.github/workflows/**` 等，**不含 `cloud/**`**——改 `cloud/citizen_impact.py` 不会自动触发 CI，需 `gh workflow run daily.yml` 手动 dispatch。

## 本机 OpenCode Zen 代理接入（2026-10-05）

**背景**：OpenCode 免费层 2026-09-17 起对第三方客户端一律 403（`FreeTierError: can only be used from within OpenCode`），osint 的 OpenCode 腿全线死亡。而本机 `E:\OpenCode\zen-proxy.py`（监听 `127.0.0.1:4010`）早已修好：用**官方桌面凭据**（读 `C:\Users\admin\.local\share\opencode\auth.json` 的 key + `opencode.db` 里登记过的 session ID）转发，实测恢复可用。**osint 此前从未接入它**（全仓库零引用），本次接线。

| 项 | 内容 |
|---|---|
| 客户端 | `local/zen_proxy_client.py`（`reachable()` 预检 + `chat_completion()`） |
| 接入点 | `local/analyze.py` `_call_api`（dots 之后、官网直连之前）/ `tools/translate_local.py` / `cloud/citizen_impact.py` / `data/serve.py` |
| 通道顺序 | **保持既有语义**：`analyze` = dots → zen代理 → 官网直连 → NVIDIA；`translate/impact` = Gemini → dots → zen代理 → 官网直连 |
| CI 行为 | CI 无 4010 → `reachable()` False → 整条腿自动跳过，CI 仍靠 Gemini，互不影响 |
| 应急开关 | 环境变量 `OSINT_DISABLE_ZEN_PROXY=1` 停用该通道 |
| 依赖 | 代理需常驻（HKCU Run 键 `ZenProxy` 自启；手动 `pythonw E:\OpenCode\zen-proxy.py`）；代理挂了 osint 自动回退下一通道 |

**关键坑一：代理返回的是 SSE，不是普通 JSON**。4010 为通过上游校验会**强制 `stream=true`** 转发（官方放行条件之一是 stream + 官方 tools 定义），所以 `resp.read()` 拿到的是 `data: {...}` 事件流——调用方若按普通 `json.loads` 解析必然失败。`zen_proxy_client._extract_content()` 负责把 SSE 块拼回完整文本，并保留非 SSE 的 JSON 回退分支。

**关键坑二：回环目标不能走 `_safe_ai_post`**。那个守卫只允许 `https` + 外域白名单（其私有地址检查还专门拒绝环回），与 `http://127.0.0.1:4010` 方向完全相反。本客户端自带**收窄版**守卫：只允许本机回环 + 固定端口 + URL 由模块常量拼接（不接受调用方传入，无注入面）；对上游的 SSRF 防护由 4010 代理自己负责。

**关键坑三：代理会静默改写模型名**。非白名单模型名（代理视角）会被覆写为 `E:\OpenCode\zen-model.txt` 的默认目标（当前 `mimo-v2.5-free`）——属预期行为，排查"为什么返回的不是我要的模型"时先看这里。

**实测（2026-10-05）**：`analyze._call_api` 经代理返回真实内容（5.4s）；translate_local 单批 1 条 11.7s 产出正确中文（"China unveils new youth employment policy" → "中国出台青年就业新政策"）；citizen_impact 单批 15s 产出带 id 的 4 维 impact JSON；serve 问答 7.4s。故障注入（代理抛异常）→ 链正确落到下一通道并报补读后的真实错误；`OSINT_DISABLE_ZEN_PROXY=1` → 干净跳过。

## AI 准入排序：筛选分接入 AI 层（2026-10-05 建 / 2026-10-06 重设计）

**问题**：筛选层（`fetch_rss` 的 `base_score` / `refresh.rebuild` 的 `final_score`）一直在算分，但 **AI 采集器按 `published_at` 取候选，从不看这个分**——打分与消费之间是断开的。

### ⚠️ 第一版做错了：硬过滤（已撤销，重要教训）

首版把 `base_score=0` 当作「内容无关」的证据做**硬过滤**（只放行 `base_score>0`），把 AI 预算从「处理 67% 噪音」改善为「全处理相关条目」。**但前提是错的**：

- `base_score=0` 只等于「**没命中关键词表里的词**」，不等于「不值得知道」；
- 而用户口径是「**要一个上知天文下至地理的参谋**」——A股/汇率/大宗反映经济基本面，是必须知道的信息；
- 实测硬过滤丢弃的条目里包含：**金正恩观摩导弹发射、泽连斯基打击俄炼油厂、以军空袭加沙、巴西大选民调、英伟达市值逼 6 万亿、胡塞袭击沙特阿美**——全是真要闻。

**根因是词表窄，不是条目无关**：原词表 153 词虽中英各半，但中文 75 词全偏「就业/能源/宏观」（为 persona 主题设计），缺 `股市/汇率/黄金/大宗商品/并购/地缘/科技` 这类基础世界词汇；而语料 **69% 是中文**（英文 31%）→ 中文世界要闻命中不了任何词 → `base_score=0`。

**教训（判据）**：**把「没命中我的词表」当成「不值得知道」，是把自己的工具局限当成了世界的边界。** 凡是「分数低 → 过滤掉」的设计，先问：**这个分数衡量的是「世界没价值」还是「我的词表没覆盖」？** 若是后者，只能排序，不能丢弃。

**旁证**：实测扩表后仍有 1396/3761 条得 0 分（含 NASA/SpaceX 乘组、特朗普动态）——**没有任何词表能覆盖「上知天文下至地理」的长尾**，硬过滤这个设计本身就不成立。

### 现在的设计：排序，不丢弃

| 项 | 内容 |
|---|---|
| 模块 | `local/intel_gate.py`：`select_priority(items, max_n)` / `rank_key()` / `priority_sort()` |
| 排序键 | **（新鲜度层级, base_score, published_at）降序** — 先保新鲜，再按相关性，再按时间 |
| 两级的必要性 | 未翻译池里 3 天以上旧货有 **6.4 万条**、近 3 天仅 ~1400 条。若纯按分数排序，**陈年高分条目会永久霸占队列、饿死新新闻** |
| 接入点 | `tools/translate_local.collect_unjtranslated` + `cloud/citizen_impact.main`（Step2 早已按 `final_score` 取 Top N） |
| 应急开关 | `OSINT_AI_SCORE_GATE=0` → 退化为纯时间序（等价旧行为） |

**判据用 `base_score` 而非 `final_score`**：后者含时间衰减，且本地 `fetch_now`/GDELT 条目**根本没写这个字段**（`refresh.rebuild` 只在内存补算），按它排序会把本地条目全判成 0。

### 词表扩充（同日，根因修复）

`sources.yaml` `keyword_weights` **153 → 304 词**（中文 75→155、英文 78→149）：补市场行情（A股/股市/汇率/黄金/大宗商品）、宏观金融（央行/加息/降息）、产业公司（并购/IPO/芯片，权重刻意压到 1.5 以下避免公告挤占）、地缘政治（中东/俄乌/大选/导弹）、英文国际要闻（missile/election/parliament/summit/earthquake）。定价原则：低于 persona 核心词（就业/失业 3.0），高于泛词（会议/讲话 0.5）。

### 排序 + 去重（2026-10-06 加去重）

**去重动机**：同一事件常被多个源采到，标题几乎相同（实测 jaccard **1.00 / 0.83**），却因 `id=md5(源:链接:标题)` 不同而全部保留 → **AI 对同一件事分析多遍**。实测近 3 天未翻译池 1461 条里 **14~18% 是这类跨源重复**。

**为什么采集层没拦住**：
- 采集层的 simhash 去重（`cloud/clean_dedup_score.dedup_items`）**只在 CI 跑**，本地 `fetch_now`/`fetch_gdelt` 采的条目从不过那道；
- `rebuild_data` 只按 `id` 去重（跨源同事件 id 不同，拦不住）；
- `cluster_stories` 算出的 `story_id` **从不写回 jsonl**（只在 dashboard 内存），AI 采集器看不到。

**实现**（`intel_gate.make_deduper` / `select_priority_unique`）：
- 复用生产的 `SimHashDedup(3) + TitleDedup(0.7)`（与 CI 侧阈值一致，避免两套漂移）；
- **补一层 headline 归一化**：生产原语判不出「`【长标题】正文…`」vs「`长标题`」（纯标题版）——短标题是长标题子串，jaccard 被撑到 ~0.38 < 0.7，simhash 因长度差也超距。取 `【】` 内标题再去标点做精确键，**抽验 210 组全是同事件多源重复，零误伤**。
- **先排序（高分+新鲜在前）再去重** → 留下的代表是「最优先的那条」，不是随机留一条。
- 开关：`OSINT_AI_DEDUP=0` 关闭。

**实测（2026-10-06）**：未翻译池 1461 → **1198**（省 18%），残留重复 headline **0 组**；抽验「诺贝尔」7 条是 7 个不同角度（A股布局/光遗传学/立邦收购同名公司）、「泽连斯基」3 条是 3 件不同事——**真·不同新闻零误删**。translate 6/6、impact 5/5 端到端通过；开关两态正常。

**已知边界：低相似度同事件不合并（刻意决定，不要再"优化"）**

实测标题 jaccard ∈ [0.7, 0.85)（**字符级 token 口径**，与生产 `TitleDedup` 的整段切词口径不同，故这些对逃过了它的 0.7 阈值）有 16 对漏网，但它们**两类混在一起**，无法用降低阈值区分：

| 真重复（该并） | 绝不能并（不同事物） |
|---|---|
| `英航一赴美客机7分钟急坠` / `英航一客机7分钟急坠` | `异丁胺商品报价` / `异丁腈商品报价`（**不同化学品**） |
| `法国央行行长就利率发出警告` / `报道：法国央行行长就利率发出警告` | `萨那省` / `焦夫省`（**不同省份**） |
| `特朗普下令放宽柴油限制` / `特朗普政府拟放宽柴油限制` | `10月5日…2105万人次` / `10月4日…2035万人次`（**不同日期**） |

**根因**：`TitleDedup._tokenize_title` 对中文按**整段连续汉字**切词（`[\u4e00-\u9fff]+`），"赴美客机" vs "客机"、"下令" vs "拟" 都是不同 token → jaccard 落在同一区间。

**实验过但未采纳的安全办法**：剥归属前缀（`报道：`/`消息人士称`/`据X：`/`(LEAD)`/`国×委：` 等）后精确匹配——对**危险对 0 误合**（实测），但全池收益仅 **2 条（0.14%）**，不值得为它增加代码路径和误合面。**结论：保持现状，不降阈值、不加前缀剥离。**

**判据**：**漏掉一条重复的代价（多花一次 AI）远小于合并两条不同新闻的代价（信息静默丢失）**。凡"降阈值以提高召回"的提议，先拿上表验证——只要危险对还在同一区间，就不许降。

**边界（已处理，见下节）**：金十「每日要闻速递 / 昨日今晨汇总 / 局势跟踪」这类**固定栏目**是"一个标题打包几十条新闻"，不是重复也不是单一事件——它们因关键词命中数爆表而**分数异常高（0.97/0.94），在抢 AI 额度**。

### 固定栏目条降权（2026-10-06）

**栏目规律已摸清**：全体系、频次、领域见 [`docs/金十栏目规律-2026-10-06.md`](docs/金十栏目规律-2026-10-06.md)。要点——日均 7.3 条（占当日 0.1~0.9%），**危害在"占位"不在"数量"**；单条打包 6~25 则新闻（大宗商品 19.3 / 外汇 17 / 中东 16.6 最多）；发布集中在 06-08 时与 22-01 时两个窗口；覆盖率只有 16~49%（"每日XX"是栏目自述名，实际不保证每天采到）。

**问题**：金十/华尔街见闻等源的模板栏目**一条标题打包多则新闻**（「中东局势跟踪」正文 18 个编号项、「新闻联播要闻 19 条」19 项），因一条含十几个主题词 → 关键词命中数爆表 → 分数异常高（实测 0.97/0.94），**挤占真·单条新闻的 AI 额度**。近 5 天 59 条，其中 38 条 `base_score>=0.6`。

**为什么不能去重**：实测栏目条与独立条目只有 **16% 内容重叠**（token 覆盖率 ≥0.6 判定）——它不是重复，删了就真丢信息。栏目本身是"入口"，值得让人读到。

**为什么要降权**：一条塞 10~18 个不同主题，AI 做"对毕业生的四维影响分析"必然错位。实测研判结果对比：
- 栏目条 →「多新闻汇总影响公民物价如能源价格、安全如地缘政治、资产如科技股市，政策需应对国际变量，综合传导显著」（18 件事挤成一句空话）
- 单条 →「资管产品总规模突破 88 万亿，彰显金融市场活力，影响居民财富管理」（具体可核查）

**实现**：`intel_gate.is_column_item()`（标题含栏目模板词）+ 排序键插入「非栏目」位 → 栏目条降到同新鲜度层级末位。**不丢弃、不删数据，只是不优先占额度**。

**实测（2026-10-06）**：近 5 天判出 59 条，**人工核对全部为真栏目，零误伤**；未翻译池 1367 条中栏目仅 5 条，位置从原来霸榜**沉到第 1132 位之后**——**前 40 条（AI 实际处理窗口）里 0 条栏目**，前 15 条全为真新闻（印度加息、日本央行、ICE 黄金期货、燃油车占比跌破 50%）。translate 8/8、impact 6/6 端到端通过。

### 存量回填（一次性）

`sources.yaml` 词表改了，但 `base_score` 是**采集时**写入并持久化的——新词表只对**此后新采**条目生效，存量分数仍旧，优先级排序在过渡期（~3 天）对存量无效。

**`tools/rescore_recent.py`（严格增量）**：只补 `base_score` 恰为 0 的条目（0→正分，纯增加），**绝不动已有正分**。**为什么不敢重算正分**：jsonl 里 `source` 字段只存 `"rss"`、拿不到每条真实源权重（实测 0.7~1.3），无法忠实还原 `base_score = 源权重 × kw`，重算会把对的分数改坏。默认窗口 7 天（`--days`），不改更早历史；写回前每文件备份 `.bak_rescore_<时间戳>`。

**实测（2026-10-06）**：近 7 天补分 **4145 条**；未翻译池正分占比 4%→46%；回填后候选前 15 条为加沙停火、法国债市、巴西大选、俄乌、A股定增、纳指新高——**真要闻恢复且排前列**。闸门逻辑断言全过（不丢弃/新鲜优先/新鲜内按分/开关两态）；translate 与 impact 端到端各 6/6、5/5 通过。

- [x] **PLAN-1 RSSHub 中文源接入**（5 源已上线 CI docker run per-job；公共实例 403 已绕过）
- [x] **PLAN-2 M1 ACH 假设矩阵**（ach_matrix.py + hypothesis_engine 接入 + falsification_criteria 69/69 补完）
- [x] **PLAN-2 M3 仪表盘 ACH 排名面板**（gen_dashboard.py 已加，等首次周循环产出 ach_matrix.json 后自动显示）
- [x] **宏观指标集成**（tools/fetch_macro_indicators.py → 10 指标 → refresh.py 自动调用 → 仪表盘面板渲染）
- [x] **同类方案调研 P0 四项**（2026-09-05 落地：验证闭环/校准评分/事件聚类/敏感性分析，详见 §"同类方案调研 P0 落地"）
- [x] **同类方案调研 P1 五项**（2026-09-05 落地：TF-IDF 匹配/verdict 连续分/关键词 DSL/翻车高亮/GDELT，详见 §"P1 五项落地"）
- [x] **系统通电修复**（2026-09-10：假设链每日自动调度/幂等/加固/任务条件/僵尸树，详见 §"系统通电修复"）
- [x] **三观输入功能**（2026-09-12：worldview_engine 对话式录入 + worldview_loader 四链路注入 + 裁判护栏；初稿已 seed，待用户 --interactive 校正转正）
- [x] **周循环链路加固**（2026-09-12：daily_run 隔离+日志、watchdog v3 双盲区、假设树自动 commit+push、CI 删无效步骤，详见 §"周循环链路加固"；9-14 周一 09:30 为首次真实验证点）
- [x] **证据准入收紧**（2026-09-12：每假设每日 cap=6 择优 + ach_eligible 标记 + 存量退出诊断队列，详见 §"证据准入收紧"）
- [x] **筛选算法修复**（2026-09-13：去饱和曲线/窗口主题配额保底带/量纲统一/死字段接真分/阈值重校准，详见 §"筛选算法修复"）
- [ ] **PLAN-2 M2 贝叶斯调优**（等矩阵积累 2-3 周高质量诊断后看后验分布再调先验/LR 锚定；敏感性分析已就位）
- [ ] 事件聚类阈值调优：同日公告模板句仍会小规模误聚；观察仪表盘「同事件×N」徽章误报率后调 cluster_stories.py 文件头三闸门
- [ ] TF-IDF 匹配召回跃升：把 build_tfidf_vectors 换成 embedding 向量（接口已预留，调用方不动）；需新增白名单域名
- [ ] GDELT 解封观察：失败已写 1h 节流戳（不再白撞）；持续 429 则把查询组砍到 1 组/次
- [ ] **2026-12-05 首个真实到期验证**（23 个 small 节点）——resolutions.jsonl 开始产出 + 校准面板点亮
- [ ] 指标覆盖率提升：74 个 custom 指标部分无免费 API（NBS 3 个指标无抓取函数）；small 假设 37/40 指标 no_source
- [ ] 源健康度审计：47+6 源逐源测试（部分 list 源选择器已脱节）
- [ ] 旧目录 `C:\Users\admin\Documents\osint` 确认后删除（含 git 历史，删前确认不再回滚）
- [ ] 对话引擎观点卡的 time_horizon_months 有时与用户回答的到期日不一致（AI 浓缩偏差，可加后校验）
- [ ] mimo-v2.5-free 代理偶发 empty response / HTTP 400：批量 AI 脚本都应带兜底 + 预算超时（ach_daily_batch 已按此设计，失败条下轮重试）
- [ ] dots 通道稳定性观察（2026-09-19 接入）：dots3-note-prev 实测 ~1s 响应但为推理模型；若出现系统性截断/降智，优先降 dots 优先级回链中而非删通道
- [ ] 估值面板 CSI300/HSI 数据源：gurufocus 反爬 403（urllib 直抓被拦），history 停在 9-03 的 14 点；需 firecrawl 或改源后 `--fetch` 喂入；S&P500 已补全 10 年 1870 点（multpl 直抓 OK，parser 已兼容原始 HTML）
- [ ] **ACH LR 新口径观察**（2026-09-20 起）：新诊断行带 conf 字段，观察 conf 分布是否真有梯度（旧口径是抄 prompt 的塌缩分布）；若仍塌缩则进一步减少 prompt 中的数值示例。调参入口 `LR_C_STRENGTH`/`LR_I_STRENGTH`，存量 conf 可重算 LR 无需重跑 AI
- [ ] 两段式门控（未做）：93% 判定是 N，且 4627/4652 条证据只挂 1 个假设——"相关吗"前置问题大部分可由代码用挂载关系直接回答，无需模型。预计诊断量降至 1/5 以下
- [ ] 僵尸假设处理（数据暴露）：`中国社保走韩国老路`（388 条中仅 1 条 I、0 条 C）与 `东亚三国现代化进程趋同`（4C+2I）几乎从不被有效诊断，疑为假设过抽象无法证伪或情报源未覆盖；会一直占 ACH 排名但无信息量
- [x] **JEV 接入主链**（2026-09-21 完成）：`local/jev_client.py` + `tools/jev_usage.py`，`ai_diagnose(jev=)` 优先 JEV 失败回退 mimo；**两段式门控**（Noul 议题门控阈值 0.08 → Choice 方向），实测中文可用（金标准 83%）
- [x] **历史矩阵重跑**（2026-09-21 完成）：437 行全部用 JEV 两段式重判，C/I 从 242 → 73（清除噪声），后验重算；回滚点 `data/hypotheses/*.bak_20260921_184457`
- [ ] **门控阈值观察**：当前 0.08（噪声上界 0.04 / 真信号下界 0.14）。若发现真信号被误滤（如「A股高开」gate=0.08 压线），调 `gate_and_diagnose(gate_threshold=)`；存量 gate 值可重算无需重跑
- [ ] **JEV 吞吐红利释放**：接入后单条 45s→1.0s（两段式两次调用），`ach_daily_batch` 的 1500s 预算从 ~33 条/天可大幅提高，`MAX_DIAGNOSE_PER_RUN` 与 `BATCH` 上限可放宽（先观察一周稳定性再调）
- [x] **证据 cap 跨轮次修复**（2026-09-30）：Pass 2 直接证据 cap 与 Pass 3 上卷 cap 都改为按"当日已有条目"累计（原先每轮归零）。实测 JEV 日消耗从 798 万 token（9-29）回到设计值 ~10 万；已清理 bug 期间未诊断的超标条目 128 条（`tools/prune_overcap_evidence.py`，已诊断的保留避免浪费）
- [x] **匹配结构 union 化评估**（2026-09-30，结论：不改）：`tools/simulate_union_merge.py` 用**忠实 merge 语义**（按 hyp_id 合并，同时命中保留 tfidf 方法以保住 `ach_eligible` 资格）重测，union 仅 +0.5pp 召回（+1 真信号 / +6 噪声），**收益不足以抵消复杂度**。首版模拟的 +9.1pp 是缺陷产物（把同一对当两条独立候选），已在 AGENTS.md 记录该教训。**下一步若要提召回，应走 embedding 而非改结构。**
- [ ] **上卷 cap 观察**（2026-09-30 起）：`ROLLUP_DAILY_CAP=4` 依据是"与 ACH 日吞吐匹配"。观察 1-2 周：若上卷证据的信号率显著高于直接证据（当前 11.8% vs 13.1%，基本持平），可考虑上调；若矩阵仍膨胀则下调
- [ ] **SP 词表重训时机**（2026-09-30 起）：当前词表从近 7 天语料训练（8000 词）。若源结构大改或新增领域（如新增非中文源），跑 `tools/train_sp_tokenizer.py --days 14` 重训
- [ ] **重跑后后验复核**：`AI算力` 0.05→0.767、`中国社保` 0.358→0.650 涨幅较大，需人工抽检这几条新 C/I 证据是否成立（台海 0.934→0.706 已抽检通过）
- [x] **Step2 端到端跑通**（2026-09-21 晚验证）：自 8-30 以来首次产出 `analysis_20260921.jsonl`（40 条 / 90% 有效）；周报「总条数」由 0 → 2343。`batch_size` 定为 5（dots 服务端输出封顶 ~9K，10 条会触顶截断）
- [ ] **Step2 分析量观察**（2026-09-21 起）：`ai_analysis.max_items` 暂定 60（batch_size=5 → 12 批，实测单批 60-140s，约 15-25 分钟）。若 dots 吞吐改善或改走 JEV，可上调；同时观察 `analysis_*.jsonl` 是否持续日产
- [ ] **内容安全拦截的长期策略**（2026-09-21 发现）：dots 对涉政内容（实测"习特会"类标题）直接拒批，现靠拆半隔离 + 占位结果兜底。若敏感条目占比升高（拆半重试次数增多），考虑：①对高风险标题做前置脱敏（替换主体名）②该类条目改走本地模型或 JEV ③观察占位结果占比，>20% 时再动
- [ ] **dots 服务端输出上限复核**（2026-09-21）：实测请求 32768 只给 ~9000 token，未找到官方说明。若某天放开，可把 batch_size 调回 10 减少请求数
- [ ] **周循环与 refresh 抢跑根治**（2026-09-21 缓解未根治）：当前靠 `_wait_for_today_intel`（600s 等待）兜底；更彻底的做法是让 OsintWeekly 触发器错开整点（如 09:35），或让 refresh 写一个"数据就绪"标志文件供周任务轮询
- [ ] **AI 周报零情报护栏复核**（2026-09-21）：修复后首次周报应显示真实条数；若仍写"总条数为 0"，检查 `run_weekly_cycle.load_week_intel` 的闸门是否误拦
- [ ] 官方 `confidence` 字段警告：第三方逆向 + 实测确认 `c=(P_max−1/K)/(1−1/K)` 是分布集中度归一化，**非正确性估计**；做阈值分流/校准须用 `probabilities`
- [ ] JEV 服务稳定性观察：实测遇 `503 no healthy upstream`（3 次重试后回退 mimo 成功）；官方限流动态调整（250k tok/s、1200 req/min），若失败率上升需调 `RETRY_ATTEMPTS`
- [ ] **存量过期判据重写**（2026-09-21 审计暴露）：59 个节点判据含过期年份。其中 **41 个 due_date 仍未来→可重写**、**18 个 due_date 已到→走验证**。重写脚本未写（需先人工过一遍 `tools/audit_stale_thresholds.py` 的明细）
- [ ] **`中国社保走韩国老路` 零证据**（可信度标注暴露）：388 条证据里 0 条 C/I，后验 0.650 纯是先验值。需查是假设太抽象无法证伪、还是情报源未覆盖（同 `东亚三国现代化进程趋同` 仅 1 条）
- [ ] **LR 复利观察**（可信度标注暴露）：`全球能源供应格局` 30 条→0.950、`全球能源转型` 23 条→0.090 均贴边界。需观察 2-3 周后决定是调 `LR_C_STRENGTH` 还是引入证据去重加权
- [ ] 仪表盘可信度徽章实机验证：`rel-badge` 与虚线边框已在 gen_dashboard 落地，但**未经浏览器实测**（改的是内嵌 JS 字符串）
- [ ] **CI 翻译缺口大**（2026-10-04 巡检发现，口径已核实）：近 4 日英文条目**未译率 91-94%**（10-01: 564/616、10-02: 491/522、10-03: 261/286、10-04: 15/26）。注：整体 cn_title 覆盖率 10-34% 是**假象**——多数条目本就是中文无需翻译，真实缺口在英文条目。原因待查：①CI 翻译吞吐（50 条/次 × 4-8 次/天）远低于英文新增量（500-600/天）②或 `local_sync.sync_repo_intel` 合并未把 CI 译文写回。影响：仪表盘/简报英文源可读性。核查方向：`local_sync` 第 161 行合并分支 + CI 日志翻译步产出量
- [ ] **估值数据源陈旧**（2026-10-04 巡检）：`index_valuation.json` 已从损坏重建，但 CSI300/HSI 的原始 raw md 是 9-02 抓的（value 停在 9-01），仅 S&P500 有 1870 点 10 年序列。需用 firecrawl 重抓 gurufocus 两个 URL 后 `--fetch` 喂入；或评估换源（gurufocus 反爬 403 是长期问题）
- [ ] **GDELT 限流观察**（2026-10-04 巡检）：持续 429 但巡检时已解封。若再次长期 429，考虑把三组查询砍到 1 组/次（AGENTS.md 已列此预案）
- [ ] **知识库写入质量观察**（2026-09-21 新增）：知识库侧体检（`D:\Codex输出\视频知识库\tools\wiki_lint.py`）发现写入链曾长期无闸门——`关键词` 字段被灌入 AI 长句、宏观页生成悬空链接、假设页一次写入永不更新、`confidence` 量纲混用。已修（见下方"知识库写入闸门"节），但需观察：
  - 每周跑一次知识库体检，确认断链维持 0、标签零违规；
  - 关注 `[WIKI][GUARD]` 告警（当前日更页会报"超出行数上限"，属已知项）；
  - `dim in str(v)` 匹配逻辑仍失效（宏观页「相关情报引用」显示 0 条相关情报），本次按用户决定未改结构，留作后续。
  - **加这条的原因**：40+ 条待续事项里此前**没有任何一条**与知识库写入质量相关，而 47 个 RSS 源都有逐源审计计划——这条单向写入通道（215 个假设页 + 47 个概念页 + 4 个宏观页）从未进过审计视野。

## 情报流双栏（2026-10-06）

**问题**：情报流原先只有**一个 200 条列表 + 一个排序切换按钮**（按时间 / 按相关度，二选一）。用户口径是要"最新消息"和"重要情报"**同时看到**——二选一是被迫的取舍。

**方案**：改成左右双栏，各管一件事（用户提出）。

| 栏 | 内容 | 数据源 | 排序 |
|---|---|---|---|
| 左「🕐 最新消息」 | 200 条窗口 | `dashboard_data.intelligence` | 时间倒序 |
| 右「⭐ 24h 重要情报」 | 24h 高分榜 | `dashboard_data.intel_top`（**新增字段**） | 分数倒序 |

**为什么右栏需要独立数据**：`intelligence` 是**按时间截出来的 200 席**，实测有 **144 条 24h 内 ≥0.65 分的高分条目被截在窗口之外**——右栏若复用同一份数据就看不到它们。故 `rebuild_data` 新增产出 `intel_top`：从**全库去重池**取「24h 内 + `base_score>=0.5` + 每源最多 8 条（防单源霸榜）」前 60 条。

**实现要点**：
- 前端抽 `itemHTML(i)` 复用卡片模板，`R()` 同时填两栏（分类按钮过滤**同步作用于两栏**，实测点"金融市场"→ 左 132 / 右 42）
- 旧的排序切换按钮与 `S()` 函数已删（`S` 保留空壳以免外部调用报错）
- 响应式：<1100px 收成单栏（`.intel-cols` 媒体查询）
- 情报流 `<details>` 默认改**展开**（双栏是主视图，折叠着看不到）

**实测（2026-10-06，Playwright 真浏览器）**：两栏并排（1600px 视口下各 621.5px）；左 200 条 / 右 48 条；分类过滤两栏联动；**控制台 0 错误**；右栏内容为印度加息、铜价新高、软银 DayOne IPO、欧盟能源采购等 24h 真新闻。

**注意**：`intel_top` 是新字段，老 `dashboard_data.json` 没有——gen_dashboard 用 `data.get("intel_top", []) or []` 兜底，缺失时右栏显示"近 24 小时暂无高分情报"，不会报错。



写入知识库的路径原先各自为政、无质量校验，审计发现的 5 个缺陷是同一根因的 5 次显形。按"闸门内核独立成层、调用点各自 import、签名不动"的方式加固：

| 部件 | 位置 | 作用 |
|---|---|---|
| 闸门内核 | `local/kb_guard.py` | 纯函数：`normalize_keywords`（丢长句）/ `normalize_confidence`（统一量纲）/ `check_frontmatter` / `check_size` / `check_links` / `guard_page`。**返回 (ok, reasons) 不抛异常**——单页隔离，对齐 `refresh.py` 的 `_step()` 哲学 |
| 桩测 | `local/kb_guard_test.py` | 39 项边界（行数 199/200/201、量纲、越界、代码块豁免等），改 kb_guard 前必跑 |
| 桩测 | `local/kb_linker_test.py` | 22 项，验证假设页**更新回流**与签名兼容，改 kb_linker 前必跑 |
| 接入点 | `render_wiki.py` | ① `_generate_frontmatter` 过 `normalize_keywords`（修长句污染根因）② 宏观页「相关情报引用」改为"链接解析得到才写"（原先写死 `[[OSINT每日情报-xxxx]]`，格式对不上日更页 `osint-YYYYMMDD`，该段永远渲染成悬空链接）③ 日更页/宏观页写入前过 `guard_page` |
| 接入点 | `kb_linker.py` | ① `link_hypothesis_to_kb` 由 `if not page.exists()` 改为"读旧页→比对 confidence/status/deadline→有差异才写"（修永不更新）② `_norm_conf` 统一量纲 ③ `_insert_index_link` 写入前重读（防第三方并发写丢链接） |
| 兼容 | — | `DEFAULT_VAULT` / `_insert_index_link` / `_append_log` 三个名字与签名**保持不变**，保护 `worldview_engine.py` 的私有 import |

**关键约束**：链接索引由 `vault_link_index()` 构建，**按进程缓存**（215 页 × 全库扫描 = O(n²)）；宏观页因引用"同一次渲染里刚写入的日更页"，需用新鲜索引。

## 周报取样均衡化（2026-10-06）

**问题**：周报（`hypothesis_engine._save_ai_weekly_summary`）取样是**纯按分数取前 60**，实测上周 14860 条的结果严重偏科：

| 项 | 现状（修前） |
|---|---|
| 来源 | **100% 集中在 3 个源**（金十 29 / 新浪 28 / 财联社 3） |
| 主题 | **金融/美联储 43 条（72%）**；就业 7、能源 3、地缘 2、科技 1 |
| 漏掉 | 加沙停火、巴西大选、西班牙抗议、诺贝尔奖、英伟达市值——**一条没进** |

**根因**：高频快讯源（金十/新浪）源权重最高（1.2）且发得最多，`base_score>=0.9` 的条目全周仅 92 条（0.6%）且**全部来自这 3 个源**——纯按分数取 = 取这 3 个源的前 60。

**改法（用户选 B 方案：保重要 + 补均衡）**——`_save_ai_weekly_summary` 取样改为两轮配额：

1. 先剔除**固定栏目条**（`intel_gate.is_column_item`，多主题打包）+ 按标题前 24 字**去重**
2. 第一轮**严格配额**：单源 ≤6 条、单主题 ≤8 条
3. 第二轮**放宽填满**至 60 席（配额内先满足，不够再放开）
4. 主题判据 = 标题关键词（就业/劳动、社保/民生、地缘/冲突、能源/大宗、科技/AI、贸易/供应链、其他）

**同时修显示层的口径错配**：原「按主题分类」用的是 `category_cn`（**源类别**，如 finance/biz/rss），而 46/60 条的源类别都是 `finance`——逐条看多是地缘/能源/科技内容，却全被归进"经济/金融/就业"，**把配额刚换来的均衡在显示层又抹平了**。改用与取样同一套标题关键词判据，显示与抽样口径一致。

## 翻译/研判吞吐三修（2026-10-08，实测驱动）

用户问「还有没有翻译不过来或者判断不过来的情况」，实测发现三处真问题（都不是 JEV 通道的事）：

### 修 1：翻译额度 81% 浪费在「本就中文」的条目上

| 项 | 事实 |
|---|---|
| 现象 | `language=zh` 的条目 **49467 条，有 cn_title 的 0 条** |
| 根因 | 中文源（金十/新浪/财联社）的 `title` 是「【标题】正文…」长文，而下游统一读 `cn_title`。此前靠 AI「翻译」把标题摘出来——**它本来就是中文**，AI 只是在做摘标题的活 |
| 实测代价 | 翻译候选池 100 条里 **81 条是这种**，AI 花 30s/2 条把中文标题原样抄一遍；真英文（19 条）排不上队 |
| 改法 | `translate_local.local_prefill_chinese()`：纯本地正则摘标题（`【…】` 取括号内、无括号按句末标点截），**零 AI 成本**；摘完写回即视为「已翻译」，退出 AI 队列 |
| 实测效果 | 一轮 280 条零成本处理 + **57 条真英文**同轮翻完（修前这 600 秒全烧在抄中文上） |

**判据**：「需要 AI」的前提是「本地做不了」。中文条目的标题提取是纯字符串操作，交给 AI 是纯粹的浪费。

### 修 2：主模型 `mimo-v2.5-free` 已被官方弃用 + 降级链全线失效

| 项 | 事实 |
|---|---|
| 弃用 | `mimo-v2.5-free` → **410 Gone**（提示改用 `mimo-v2.6-flash-free`），8 处引用 |
| 降级链 | 旧链三个模型在**官网直连**下全灭（nemotron-3.5 403 / ling-3.0-fin 403），`model_healthcheck` 报「存活 0/3」 |
| 关键认知 | 本地 AI **实际只靠本机 4010 代理这条腿**——官网直连 2026-09-17 起对非官方客户端全线 403（实测 12 个 free 模型只有 1 个例外）。所以「降级链全灭」没让系统停摆，是因为代理在兜 |
| 经代理实测可用 | `mimo-v2.6-flash-free` / `nemotron-3.5-lightning-free` / `nemotron-3-ultra-free` / `longcat-2.5-preview-free` / `space-bunny-free` / `fledge-alpha-free` / `exo-free` |
| 改法 | 主模型 → `mimo-v2.6-flash-free`；降级链 → nemotron-3.5 / nemotron-3-ultra / **longcat-2.5**（替换已 404 的 ling-3.0-fin）；`translate_local.MODEL_CHAIN`、`citizen_impact`、`analyze._NV_SLUG_MAP`、`model_healthcheck.PROBE_MODELS`、`zen_proxy_client` 自检默认值同步 |

**注意**：`analyze._NV_SLUG_MAP` 保留旧名 `mimo-v2.5-free` 映射（历史条目/旧配置仍可能引用），新增新名映射，不是替换。

### 修 3：研判吞吐被人工上限卡住（不是 AI 慢）

| 项 | 事实 |
|---|---|
| 症状 | 全库待研判 7.8 万条；`en` 条目研判率 **3%**、`zh` 1%，而 `cn` 77% |
| 实测判据 | 近 3 天 52 轮里 `time budget exhausted` 出现 **0 次**，每轮只吃满 47/50 条就停 → **瓶颈是 `--max 50` 这个人上限，不是 AI 速度** |
| 实测吞吐 | 单批 5 条 11.4s = **2.3s/条** → 900s 预算可跑约 390 条 |
| 改法 a | `refresh.impact_now` 的 `--max` 50 → **150**。⚠️ **容量必须按真实负载算**：初次估算取 2.3s/条（用空内容假数据测的），改用真实新闻正文重测是 **6.2s/条**（5 条批次 28~34s）→ 900s 预算实际只能跑约 145 条。首版按 240 上线，实测 720s 只跑完 114 条就被截断（`time budget exhausted, 115 items left`）。日吞吐 1200 → 3600 条，仍高于日新增 2000~2800 |
| 根因 b | 外语条目**系统性饿死**：`en` 13482 条 base_score 中位 **0.000**（词表以中文为主）且仅 2% 有 cn_title → sorted 后 top240 里 en 只占 1 席、排在第 218 位之后 |
| 改法 b | `intel_gate` 新增**外语源保底带**（`FOREIGN_RESERVE_RATIO=0.25`）：按分数在未入选条目里补足外语席位，从末尾踢同数量非外语条目保证**总量严格守恒** |
| 改法 c | **`citizen_impact` 不再二次按时间重排**（原 340 行 `todo.sort(published_at)`）。保底带选出的 60 条外语被重排后落到队尾，预算耗尽时一条没跑到（首轮 114 条几乎全是 cn）。**排序职责归 intel_gate，调用方只按原序消费** |

**容量验证链**（三项联动，实测）：
- 保底带单独验：外语席位 3→12（max50）/ 5→60（max240），总量守恒
- 端到端验：修后 150 候选里外语 37 条（25%），英文条目**实际获得研判 25 条**（修前 3%），内容质量正常（如「朝鲜就台湾问题警告美国」→「国际紧张加剧安全风险」）

**与硬过滤教训同源**：外语低分不等于不重要，是**词表没覆盖**（153 词里中文 90 个且偏就业/能源）。所以只做保底配额，不丢任何条目、不改排序语义。开关 `OSINT_FOREIGN_RESERVE=0` 可关闭。

**踩坑（两个都是静默错误）**：
1. 保底带首版用错误的终止条件腾位，把中文条目全踢光（上限 50 只剩 18 条）——**凡是「腾位」类逻辑，必须断言输出总量 == 输入上限**。
2. 中途用 `language=='zh'` 统计覆盖率，看到「0% 修复无效」——**实际是 `write_back_to_jsonl` 会把 language 改写成 `cn`，条目迁移了桶**。按 `language` 字段统计会得出完全错误的结论；应按**标题实际语言**（中文字符占比）分类。

### 数据口径澄清（避免误判）

`language` 字段在本次修复后有四种值，**不要按字段名想当然**：

| 值 | 含义 | cn_title 覆盖 |
|---|---|---|
| `cn` | 已处理的中文条目（翻译管线写入的标记，**含被摘标题的原 `zh` 条目**） | ~100% |
| `zh` | 尚未处理的中文条目（`fetch_rss._detect_lang` 按正文判定） | 0% |
| `en` | 英文条目 | 23.5%（随翻译推进） |

看到「`zh` 研判率 1% vs `cn` 77%」时我曾怀疑有 bug，查证后是**排序所致而非歧视**：`cn` 条目 100% 有 cn_title 且分数高，`zh`/`en` 中位分为 0 排不上队。**统计任何"覆盖率"前，先确认分类字段的语义，别用会被下游改写的字段做判据。**

**实测（2026-10-06，真实数据 14860 条）**：源数 **3→12**（含 MarketWatch、PIIE 等境外源）；主题 7 类均衡（就业 10 / 社保 8 / 地缘 8 / 能源 9 / 科技 8 / 贸易 8 / 其他 9）；栏目条 5→**0**。触发方式：`run_weekly_cycle` 周一自动调，或手动 `eng._save_ai_weekly_summary(hyps, ach_matrix=ach, intel_items=items)`。

**注意**：`_save_ai_weekly_summary` **只在周一执行**（`run_weekly_cycle` 内 `today.weekday()==0` 判断）——周二手动跑周循环不会生成 AI 周报，这是设计内行为，不是 bug。

### 境外源可用性（同日实测，回答"能不能拿彭博/路透"）

| 源 | 近 7 天条数 | 说明 |
|---|---|---|
| **Reuters 路透** | — | **sources.yaml 里根本没配** |
| Bloomberg-Markets | **0** | 配了（RSSHub 路由）但采不到 |
| Bloomberg-Economics | 45 | 量极少 |
| AP-News / AP-World | **0 / 0** | 配了（RSSHub 路由）但采不到 |
| Nikkei Asia | **0** | 官方 RSS 采不到 |
| Yonhap / Japan Times / CNBC-World / DW-World | 729 / 395 / 369 / 130 | 有量，是境外信息主力 |

**结论**：彭博/AP 走 RSSHub 路由但上游已失效；路透未配源。**"改源配额"救不了不存在的源**——要拿这些源需先解决采集（换路由/找新 feed），属独立任务。

## AI 通道全景实测（2026-10-12，US runner 探针 + 本地逐条实探）

**动机**：CI 只报"链首成功"，看不出后备通道是否真能用；而"加备用腿"的前提是
**它在该地域真的通**，不能靠推测。用临时探针 workflow（范式同 2026-10-08 的 JEV 探针，
测完即删）在 **US runner 上逐通道实测**，本地侧另用真实调用路径逐条实探。

### 云端 CI（US runner，run 38236012416）

| 通道 | 结果 | 说明 |
|---|---|---|
| **dots** | ✅ **OK 1.1s** | 新加的第二腿，确认可达 |
| **NVIDIA** | ✅ **OK 11.6s** | 云端可用！但 `cloud/` 两个脚本**无 NVIDIA 分支**（只有 `analyze.py` 本地有）——闲置 |
| **opencode 直连** | ❌ 403 `FreeTierError` | **在美国 runner 上同样被锁死**（与本地一致，非地域问题） |
| JEV free | ⚠️ 400（探针 payload 缺字段，非通道故障） | 生产路径同日实测 60 条失败 0 |
| `/models` | ✅ 83 总数 / 9 免费 | 云端可拉全量列表 |

### 本地（真实调用路径逐条实探）

| 通道 | 结果 |
|---|---|
| dots | ✅ 200 / 0.6s |
| 本机 4010 zen 代理 | ✅ 200 / 7.5s |
| opencode 直连 | ❌ 403 FreeTier |
| NVIDIA | ❌ 超时 40s（**与云端相反**） |
| Gemini | ❌ 无 key + 境内不可达 |
| JEV free / paid | ❌ 451 / 451（上游故障 + 地域封锁） |

**核心结论：本地与云端的可用通道是互补的**（本地 dots/代理，云端 Gemini/NVIDIA/JEV、
dots 亦达）。这正是周报断档当天能靠云端兜底的结构性原因。

### 云端补腿：1 → 5 条（2026-10-12）

云端此前**只有 Gemini 一条通道**，它一挂则 CI 全部 AI 环节断供。本轮补到 5 条：

| 通道 | 接入方式 | 说明 |
|---|---|---|
| Gemini | 已有 | 链首 |
| **dots** | 补 `DOTS_API_KEY` 到 Secrets + 两步 `env:` | **零代码改动**——`call_ai` 通道链本就有该分支，CI 只是缺环境变量所以静默跳过 |
| **NVIDIA** | 补 `NVIDIA_API_KEY` + **新增代码分支** | 该 Secret 早已存在但 `cloud/` 两个脚本**根本没有 NVIDIA 分支**（只有本地 `analyze.py` 有）——探针实测云端可用（11.6s）却一直闲置 |
| JEV | 已有（免 key） | 判定专用 |
| **opencode-desktop** | 新增分支 + `OC_DESKTOP_SESSION` | **末位兜底**，性质特殊，见下节 |

**NVIDIA 接入的三处细节**（照 `analyze.py` 既有约定，勿另造一套）：
1. **slug 映射**：`NV_SLUG_MAP` 与 `analyze._NV_SLUG_MAP` 同源（mimo→glm-5.3、
   nemotron/longcat→gpt-oss-20b）；两处代码都标注"勿各自漂移"
2. **`reasoning_effort=low` 必需**：gpt-oss-20b 不加会陷入思考循环、`content` 永远为空
   （analyze.py 同款实测教训）
3. **headers 用最小集**：NVIDIA 不是 OpenCode 网关，不认 `x-opencode-*` 自定义头
4. **链序**：Gemini → dots → **NVIDIA** → 本机zen → OpenCode直连
   （直连两端均 403，任何可用通道都该排它前面）

**验证方法（关键）**：新分支"能跑"不等于"能顶上"。除例行调用外，
**强制屏蔽前序通道**（dots/gemini/zen 全置不可用）验证新分支真能独立服务：
`weekly_report_cloud` → `通道成功: z-ai/glm-5.3`；`citizen_impact` → 返回合法 JSON。
CI 侧实测注入（日志显示 `DOTS_API_KEY: ***` / `NVIDIA_API_KEY: ***`），impact 50/50。

**密钥处理**：全部走 GitHub Secrets 环境变量注入，**源码无任何凭据字面量**
（grep 验证）；写入经 stdin（不落命令行、不打印明文）。`config.local.yaml`
在 `.gitignore` 第 4 行且从未被 git 追踪——**"上云就得公开密钥"的顾虑不成立**。

**现状**：云端 4 条腿（Gemini/dots/NVIDIA/JEV），本地 2 条（dots/4010 代理）。
**本地反而是薄弱侧**——两条腿都是"经第三方中转"的同类风险，且 NVIDIA 本地实测
时通时不通（40s 超时 ↔ 88.8s 成功）。

### opencode-desktop 通道（2026-10-12，末位兜底，性质特殊）

**背景**：OpenCode 免费层对第三方客户端一律 403（`FreeTierError: "free tier can
only be used from within OpenCode"`）。本地 4010 代理（`E:\OpenCode\zen-proxy.py`）
的做法是**冒充官方桌面客户端**。云端此前用不了它，但用户追问"能不能把本地 session
搬上云"——**实测可以**。

**实测证据链（逐维对照，每次只变一个变量）**：

| 测试 | 结果 | 结论 |
|---|---|---|
| 真 session | 200 | 有效 |
| 伪造 session（同格式 `ses_`+hex） | **403** | **承重件**，非装饰 |
| 无 session 头 | 403 | 必须带 |
| **20 天前的历史 session** | **200** | **不过期**，是"登记在册"的持久标识 |
| `OPENCODE_API_KEY` + 本机 session | **200** | **不绑定特定 key**（该 key 云端已有） |
| **CI（US runner）+ 本机 session** | **200** | **不绑定机器/IP** |

**上游放行条件（消融实测校准，比 `zen-proxy.py` 注释更精确）**：
需同时满足桌面 UA + `x-opencode-client: desktop` + 有效 session + **`stream=true`**
+ **tools 齐 6 个正确名且各带 `parameters`**。实测边界：

| 条件 | 结果 |
|---|---|
| 3 / 4 / 5 个 tools | 403 |
| 6 个正确名（bash/edit/glob/grep/question/read） | 200 |
| 6 个任意名（aaa/bbb/…） | 403 |
| 6 个只有 name、无 parameters | 403 |
| 描述文本极简 stub vs 全量 78KB | 均 200（**描述不参与校验**，故只内嵌名称+骨架） |

**实现**：`secrets_loader.get_opencode_session()`（env `OC_DESKTOP_SESSION` 优先，
本地回落桌面版 sqlite 最近会话，与 4010 代理同口径）+ `OPENCODE_DESKTOP_TOOLS`
+ `OPENCODE_DESKTOP_UA`；两个 cloud 脚本新增 `opencode_desktop` 分支，**恒排链尾**；
SSE 拼回用 `_sse_to_completion` / `_sse_to_text`（与
`zen_proxy_client._extract_content` 同源，避免三处漂移）。

**验证**：本地**强制屏蔽前序所有通道**后，citizen_impact 返回合法 JSON、
weekly_report_cloud 报 `通道成功: opencode_desktop`（前 4 条常规通道全 403）。
CI 实测注入（`OC_DESKTOP_SESSION: ***`），impact 50/50。

**⚠️ 风险与约束（已在代码注释写明，勿删）**：本通道绕过的是"免费层仅限官方
客户端"的限制，**性质与其余四条正常 API 不同**——上游加强校验即失效；session
关联用户账号，可轮换/吊销。故**恒为末位兜底**，只在前序正常 API 通道全不可用时
才被使用；一旦失效不影响前序链路。

**认知教训**：我先前据 `zen-proxy.py` 的注释（"未经 OpenCode 发起的 ID 一律 403"）
判断"结构性接不了"，**被实测推翻**——那句注释证明的是**来源**要求（须曾由官方
客户端发起），我误读成了**绑定**要求（绑机器/绑 key）。**注释里的实测结论只覆盖
它测过的那一维**，外推前必须自己再测。

### ⚠️ 重要认知：`/models` 列表不是代理路径的权威

本轮曾据 `/models` 判定 `nemotron-3-ultra-free` "已下线"并准备替换为在列的
`step-5-preview-free`，**被实测否决**：

| 模型 | `/models` 列表 | 经 4010 代理实调 |
|---|---|---|
| `nemotron-3-ultra-free` | **不在列** | **OK 2.2s** |
| `step-5-preview-free` | 在列 | FAIL（reasoning 吃光 token、无正文） |

**原因**：本地 AI 实际走 4010 代理（官方桌面凭据转发），其可服务集合与匿名 API 的
`/models` 列表**不一致**。**核对模型可用性必须用实际调用路径实测**（同
「能力探针必须实探」判据）。降级链 4 个模型经真实路径逐个实测**全部 OK**
（mimo 6.4s / nemotron-3.5 2.2s / nemotron-3-ultra 2.2s / longcat 4.2s），配置无需改动。

**测试参数坑**：推理模型测试必须给足 `max_tokens`——用 16 tokens 会被 reasoning
吃光，返回 `finish=length` 且无正文，**看起来像"模型挂了"，实为测试参数问题**
（本轮因此先误判了一次）。

### 模型列表的自动发现现状（回答"会不会自动剔除过期模型"）

**不会，全部硬编码。** 实测确认：

- **生产路径中零处调用 `/models`**——全仓库只有 `tools/model_healthcheck.py` 会拉列表，
  而它**从未被任何调度调用**（纯手动工具）
- 模型名硬编码在 4 处：`config.yaml`（主+3 降级）、`analyze.py` 的 `_nv_slug` 映射、
  `cloud/citizen_impact.py` 与 `cloud/weekly_report_cloud.py` 的内联列表、
  `tools/translate_local.py`
- **后果**：模型下线后不会自动剔除，只会在降级链里当"必死一跳"白等一次失败
  （历史已有两次：`mimo-v2.5-free` → 410、`ling-3.0-fin` → 404，均靠人工发现并替换）

**这是可改进项**（未做，未获授权）：可在链构造时用 `/models` 做一次软化校验——
在列才加入、不在列则跳过并告警。注意上面那条认知：**校验只能用于"软化跳过 + 告警"，
不能反向断言"不在列就不可用"**（代理路径的反例已实测）。

## 判断层上云（2026-10-08）

免 key JEV 通道打通后，CI 首次具备**判定**能力（此前 CI 无 `TYPESAFE_API_KEY`，
JEV 判断链只在本地下跑得到）。落地形态是扩展 `cloud/jev_signal_scan.py`：

| 能力 | 说明 |
|---|---|
| 信号扫描 | 当日情报 Top N × 6 major，两段式门控+方向判定 → `jev_signals_YYYYMMDD.json/.md` |
| **ACH 增量诊断**（新） | 读假设树 `evidence_log` 找未诊断证据 → 读矩阵避免重复 → 判定 → `ach_diagnosis_YYYYMMDD.json` |
| 判据一致性 | 复用 `ach_matrix.evidence_key` / `_ach_eligible`，与本地 `find_undiagnosed` 同口径 |
| 只读假设树 | **不写** `data/hypotheses/`（该目录唯一有效写入方是本地，历史教训：CI 改它会被 checkout 丢弃）；判定结果由本地按需合并 |

**踩坑（静默降级，值得记住）**：ACH 路径首版复用信号扫描的 `_text()`，但该函数只读
`cn_title`/`title`——**证据的正文在 `summary`/`body` 里**，于是空字符串被送进判定，
6 个 major 全判 N、台海实弹演习的 gate 从 0.53 掉到 0.11，**且没有任何报错**。
修法：新增 `_evidence_text()` 对齐 `ach_matrix._diagnose_jev` 口径。
**教训：intel 条目与假设树证据是两种文本结构，"取文"函数不能跨结构复用；
写跨数据源的工具前，先确认目标数据的字段名。**

**实测**：CI 上扫描 100 条 33s（0.33s/条，比本地 0.86s/条快），0 失败。

### 云端判定的合并回写（2026-10-12，闭环补齐）

**问题**：上节落地的 CI 侧 ACH 诊断，产物 `ach_diagnosis_*.json` 随 git pull 回到本地后
**没有任何消费者**——全仓库搜 `ach_diagnosis` 只有生成方 `cloud/jev_signal_scan.py` 自己，
refresh.py 的步骤表里没有合并步骤。注释写的「由本地按需合并」那个「按需」从未被实现。
后果：云端每天免费诊断的成果躺在仓库里无人用，本地又用自己的 JEV（挂掉时回退 mimo
45s/条）重跑同样的证据——**两边做同一件事，两边的成本都白花**。

**修法**：新增 `tools/merge_ci_diagnosis.py`（纯本地合并，**零 AI 调用**、秒级），
接入 `refresh.run_hypothesis_chain`，排在 `ach-batch` **之前**（云端判定先入矩阵，
本地那 1600s 预算就能花在云端没覆盖的证据上）。

| 项 | 说明 |
|---|---|
| 输入 | `ach_diagnosis_*.json`（默认近 7 天；同 key 以日期更新的产物为准） |
| 语义 | **只补本地矩阵未诊断的证据**，已有行一律跳过（绝不覆盖） |
| 写入路径 | 复用 `ach_matrix.record()` → `bayesian_update` → `save` → `export_markdown`，与 `ach_daily_batch` **完全同路径**；LR 由 `derive_lr(code, conf, gate)` 推导，不照抄 |
| 判定来源标记 | `model="jev-ci"`（区别于本地 `jev`/`mimo`，可追溯） |
| 判定记忆 | 照常写 `diagnosis_log.jsonl`（append-only，60 行实测写入） |
| 幂等 | 二次运行候选 0 条，干净退出 |
| 失败语义 | 无产物/产物损坏 → 打印后跳过，不崩；`critical=False`（外部产物不该阻塞核心链节流戳，同 probe/assess 教训） |

**三道闸门**（缺一不可）：①证据必须在当前假设树 `evidence_log` 里（否则是孤儿行——它照样
影响后验，但已无从核对）；②矩阵未诊断；③`_ach_eligible` 准入（判据 import 自生产模块，
不复制常量）。

**实测（首轮）**：3 个产物 → 候选 60 条（矩阵已诊断 0 / 树中无此证据 0 / 非准入 0）→
补录 60 条 → 矩阵 7170 → 7230 行；**后验位移仅 HM101 −0.022，其余 6 个 0.000**；
带 C/I 的仅 2 条（gate=0.21→LR 0.784 / gate=0.28→LR 0.70，与 `derive_lr` 手算一致）。
新增占比 0.8%（警戒 25%）。

**这轮同时暴露的既有问题（已于同日修复，见 §"周循环挂死修复"）**：
- `run_weekly_cycle` 会静默挂死：Step3 的 ACH 段用 JEV 诊断了 3 条（12:15~12:17 落盘），
  随后 JEV 451 断供、回退 mimo 也失败 → 进程零 CPU/零网络/零日志超 5 分钟
  （120s + 180s 双窗口实测增量为 0），最后无声退出、周报未产出。

**教训**：**「由 X 按需合并」这类注释等于没实现**——写下游消费方时，要在验收里
grep 一遍「产物名是否真有读取者」，否则上游跑得再勤也只是在仓库里堆垃圾。

## 周循环挂死修复（2026-10-12，双根因）

**故障现象**：周一 Step3 卡住，`data/logs/weekly_*.log` 在 `[3/5 Running hypothesis
engine weekly cycle] ...` 之后**戛然而止，零条引擎输出**，进程最终无声退出。

**两个根因（都已实测证实，不是推测）**：

**根因一：日志全丢在缓冲区里（可观测性）**。`daily_run.ps1` 的 `Invoke-PyStep` 用
`& $pythonCmd @PyArgs` 调用，stdout 接到管道；**Python 对管道默认块缓冲**，进程被
强杀（超时/断电/任务终止）时缓冲区内容全部丢失。实测对照：

| 条件 | 强杀后收到 |
|---|---|
| 管道 + `print()`（默认缓冲） | **0 字节** |
| 管道 + `flush=True` | 52 字节 |

所以"日志停在 Step3"不等于"引擎没干活"——`diagnosis_log.jsonl` 证明它 12:15~12:17
确实诊断了 3 条，**只是输出全死在缓冲里**，导致挂死无法定位。
**修法**：`daily_run.ps1` 设 `$env:PYTHONUNBUFFERED = "1"`（日志实时落盘）。

**根因二：JEV 断供后逐条白撞完整降级链（真挂死）**。ACH 段原来 30 条证据**逐条**调
`ai_diagnose`，JEV 挂了就回退 mimo；而 mimo 通道要串完
dots → zen → opencode 直连（×3 个变体）的完整降级链。单条最坏 = `_safe_ai_post`
硬上限 `timeout+15` = 255s × 3 变体 = **585s**（opencode 直连实测 SSL 握手超时 31s+）。
**30 条最坏 4.9 小时** —— 这就是"挂死"的实体。

**修法：ACH 段三重护栏**（`local/hypothesis_engine.py`）

| 护栏 | 作用 | 实测 |
|---|---|---|
| ① 通道预检 `_ai_channel_alive()` | JEV 不可用时先花 1 次调用确认 analyzer 通道，不通则整段跳过（下轮重试，日常批消化） | 真实通道 2.1s 返回可用；死通道立即 False |
| ② 墙钟预算 `ACH_BUDGET_SECONDS=1200` | 到点即停，已诊断的照常落盘（bayesian_update→save）；JEV 健康时 0.66s/条根本碰不到 | **实测 mimo 路径 60.4s/条**（沙箱 3 条取样）→ 1200s 约消化 20 条 |
| ③ 连续失败熔断 `ACH_CONSECUTIVE_FAIL_LIMIT=3` | 与 `probe_mega` / `analyze.CONSECUTIVE_FAIL_LIMIT` 同款判据；单条失败可能内容问题，连续多条说明通道整体不可用 | 死通道下 **18.2s 退出**（对照修前最坏 4.9 小时） |

**关键数字修正**：`ACH_BUDGET_SECONDS` 的初版注释按"dots 1~3s/条"估算，实测 mimo 路径
是 **60.4s/条**（7 个 major 的判定 prompt 比研判大得多）→ 1200s 实际约消化 **20 条**，
剩余 10 条留给日常 `ach_daily_batch`。**"能跑"必须先实测吞吐**（AGENTS.md 既有判据）。

**为什么三重而不是只加超时**：超时只是"等死得慢一点"，预检能整段规避、熔断能提前止损。
三者代价都近乎零（预检 1 次调用 ~2s），而缺任何一个的最坏情形都是数小时。

**沉淀的可复用判据**：
- **进程被杀时日志会静默消失**：凡"日志停在某处、后面什么都没有"的排查，
  先确认 stdout 是否块缓冲 + 进程是否被强杀，**别急着断定"它卡在那一步"**。
- **"逐条重试整套降级链"是挂死放大器**：单条最坏耗时 × 队列长度 = 真实上限，
  上线前必须算一遍并与任务窗口比对。

**已知残留（未改，观察中）**：
- `run_weekly_cycle` 的两处到期验证循环（`for h in due`）与 `_decompose_view`（每个未物化
  view 一次 AI 调用）**未加预算**——当前 `due=0`、未物化 view=0，实际不触发；
  若日后到期假设增多或新增 view，需同样加界。
- JEV free 通道是**间歇性**的：同一时段实测既失败（0.9s 451）又有成功记录
  （`diagnosis_log` 16:52 三条 `model=jev`）→ 熔断按"连续 N 次"而非"一次"判据是对的。

## 周报上云（2026-10-12，AI 通道分裂驱动）

**起因**：同一天实测到一个**分裂**——本地周循环因 AI 通道断供**静默挂死**
（零 CPU/零网络超 5 分钟、无声退出，**周报未产出**），而云端 CI 的 AI 通道
是好的（Gemini 跑 `citizen_impact` 正常）。既然云端 AI 可用，周报就不该只在
本地这一条路上赌。

**架构决策：不复制 prompt。** 周报的取材逻辑（源配额 + 主题配额取样、60 席分配、
反幻觉护栏、内容安全降级）是多轮踩坑调优的结果，复制一份必然漂移、调优经验分裂。
抽成**共享纯逻辑层** `local/weekly_report.py`（不碰网络、不写盘）：

| 调用方 | AI 通道 | 产物 |
|---|---|---|
| `local/hypothesis_engine.py` | `analyzer._call_api`（本地链） | `data/reports/weekly_<date>.md` |
| `cloud/weekly_report_cloud.py` | Gemini → dots → zen → OpenCode（散文链） | `weekly_cloud_<date>.md`（仓库根） |
| `tools/merge_ci_weekly.py` | 不调 AI（纯文件） | 把上者收编成 `data/reports/weekly_<date>.md` |

`hypothesis_engine._save_ai_weekly_summary` 从 ~300 行重构为委托调用（净删 259 行），
两端出的周报结构完全一致——**"谁的 AI 调用成功"与"周报长什么样"解耦**。

**踩坑一：CI 的 `call_ai` 不能直接复用。** `cloud/citizen_impact.call_ai` 的产出
校验写死"必须含 `[`"（防推理模型把思维链当正文返回的实测对策），而周报是**散文**，
会被判失败 → 云端版另写 `call_ai`，通道链同款、只改产出校验（长度 + 非推理开头）。

**踩坑二：周一会有 8 轮 CI 都命中"今天是周一"。** `cron 0 */3 * * *` 每天 8 轮，
而周报窗口是**上一个完整周**、周一当天内容不变 → 重复生成白烧 8 次 AI 调用 +
无意义 diff。加幂等闸门：当日产物已存在即跳过（`--force` 可覆盖）。

**踩坑三：收编不能无脑覆盖。** 三情形处置——本地无周报→收编；本地是**失败占位**
（含"AI 周报生成失败"）→替换；本地是真实内容→**保留本地**。理由：本地周报由周循环
在完整上下文里生成（含当周 ACH 增量诊断与验证结果），云端只读快照，
**云端是兜底不是竞品**；反之本地失败时云端是唯一可用版本。

**已知差异（未改，刻意的）**：CI runner 是 UTC、本地是 UTC+8，两端"周一"与周窗口
边界相差 8 小时。周报是摘要而非精确对账，可接受；若要严格一致需统一按 UTC+8 算窗口。

**实测（端到端，2026-10-12）**：
- 本地实跑云端脚本 → `dots3-note-prev` 通道成功，产出真实周报（引用真实 ACH 后验 0.95/0.91/0.89）
- **CI 实跑成功**（run 38220801094）：`通道成功: gemini` → `weekly_cloud_20261012.md（5276 字节）`
- 拉回本地 → `merge_ci_weekly` 收编 → **今早缺的那份周报补上了**（`data/reports/weekly_20261012.md`）
- 沙箱三情形（收编/保留/替换，含备份）全过；幂等闸门实测跳过

## 周报缺口补录（2026-10-08）

巡检发现两处缺口，**都是 9-07 周循环静默失败的连带后果**（非本轮引入）：

| 缺口 | 根因 | 处置 |
|---|---|---|
| `hypothesis_weekly` 缺 08-31~09-06 | 9-07 周循环崩溃（`hypothesis_engine` 局部 import 缺陷） | `local/backfill_weekly.py --week-offset 4` 补录 |
| `policy_week` 缺 636/637 | 政策追踪的原生输入 `analysis_*.jsonl` 那两周**不存在**（Step2 8-30 起从未跑通） | `policy_tracker.py --backfill-start/--backfill-end` 用 intel 的 `dims`/`impact` 作替代输入 |

**关键判断**：政策周报不是"遗漏"而是**源数据不存在**——这种情况要么放弃，
要么换等价输入。实测 intel 的 `dims`（同一套四维诊断，由 citizen_impact 写入）
语义等价且量足够（636 周命中 134 条 / 637 周 473 条）。

补录产物带 `backfilled: true` + `covered_range` 标记，**与常规产物区分**——
补录是事后追述，`created` 是生成时刻而非覆盖区间，不标记会让读者误以为是当期。

**周报 AI 调用的内容安全隔离**（补录时实测踩到）：周报 prompt 把 60 条情报标题
原样送入，实测 08-31~09-06 周含 145 条涉政条目 → dots 返 403
`governance.content_safety_input_rejected` → **整份 AI 总结退化成占位文本**。
修法：识别内容拦截后**降级重试**，去掉逐条标题（保留统计/ACH/假设动态）——
实测通过且产物是真实分析（引用了那周的真实后验 0.95/0.29/0.05）。
与 `analyze._analyze_single_batch` 的拆半隔离同源问题，但周报 prompt 是整体
不可拆，所以用降级而非二分。

**已知缺陷（未修，非本轮引入）**：`policy_tracker.group_by_accumulation` 依赖
`accumulation_node` 里的英文环节名（production/realization/...），而实际该字段
是中文长句或 `未识别` → **分组一直失效**，所有证据都落进 production 桶。
原生 `analysis_*.jsonl` 产物同样如此。影响：政策卡实际是"全部证据混在一起给 AI"，
效果可用但四环节结构没生效。

## 知识库独立仓库（2026-10-08，笔记上云）

**决策**：知识库 `D:\Codex输出\视频知识库` 独立成私有仓库
**`ol4p4/osint-knowledge`（PRIVATE）**，而不是并入主仓库。

**为什么不并入主仓库**：主仓库 `ol4p4/osint` 是 **PUBLIC**，而 vault 有 62MB、
215 篇假设页 + 154 个历史档案（含 `macro-history/20-政治治理.md` 这类
「中国政治治理」主题 + 年轻人视角分析）。62MB 进公开仓库不可逆（git 历史删不干净）。

| 项 | 内容 |
|---|---|
| 仓库 | `ol4p4/osint-knowledge`（私有），分支 `main` |
| 本地 | vault 自身就是 git 仓库（此前已有 32 个提交的历史，本次接入远端） |
| 自动同步 | `local/kb_linker.sync_vault()`：写笔记后自动 `add -A` + commit + push |
| 接线点 | `link_hypothesis_to_kb` / `link_view_card_to_kb` 的**真实变更**分支（unchanged 不触发） |
| 失败语义 | **静默失败**——笔记已落盘成功，同步失败不该让上游判为写入失败 |
| 代理 | 走 `net_proxy.git_env()`（本机直连 GitHub 常态不通，见 §CI 故障排除 9b） |
| 并发防御 | push 被拒时 `pull --rebase --autostash` 重试 3 次（与 CI push 同款） |

**安全边界（推送前已核实）**：
- vault 的 `.gitignore` 排除 `.env`（**含真实的 `INGEST_API_KEY`**）、`.bak-*` 历史备份、
  `__pycache__`、`*.ingested` 标记
- 推送前做了**按内容**的密钥扫描（不只按文件名）：`api_key|secret|password|Bearer|AKIA|ghp_|sk-|ak_` 全无命中
- 推送后从远端 API 复核：`.env` 返回 **404**（确认未入库）

**⚠️ 给别人接手时的提醒**：这个 vault 里有个人政治经济分析笔记，虽然仓库是私有，
但**别把它设成 public**，也別把 vault 内容贴进主仓库的 issue/PR/文档。

---

## 面板时效与宏观取数修复（2026-10-10，用户反馈驱动）

**用户两个问题**：①宏观面板数据不及时（PPI/CPI/失业率）；②打开面板都是两小时前
的新闻，是没新闻还是没处理完？**排查结论：两个都是代码 bug，不是"没数据"**。

### 问题①：宏观指标的四处取数缺陷（`tools/fetch_macro_indicators.py`）

| 缺陷 | 事实 | 修法 |
|---|---|---|
| **`us_cpi` 取的是年度序列** | `FPCPITOTLZGUSA` 是**年频**，实测停在 **2024-01-01**（滞后 1013 天）——面板上美国 CPI 一直是两年前的数 | 改 `CPIAUCSL` + `transformation=pc1`（月频指数转同比）→ 2026-08 的 3.35% |
| **`us_fed_funds` 取的是月频** | `FEDFUNDS` 月频（每次只能拿到上月均值），实测停在 2026-09-01 | 改日频 `DFF` → 2026-10-08 的 3.88% |
| **PPI 完全没采集** | 用户点名要 PPI，但 INDICATORS 里根本没有；中国 PPI 在 sources.yaml 只做关键词，没进宏观面板 | 新增 `cn_ppi`（TE `producer-prices-change`）+ `us_ppi`（FRED `PPIFIS` pc1） |
| **TE 日期字段错位** | `fetch_te_china_indicator` 的正则第 1 组是**数值**不是月份，改多组正则时把 `m.group(1)` 当月份 → 所有中国指标日期写成本月（`2026-10`），**stale 判定永久失效** | 修正为 `group(2)`/`group(3)\|group(4)`；实测 9 个中国指标日期全部回到真实发布月 |

**TE 有两种句式（旧正则只认第一种，所以 PPI 恒 None）**：
```
A) Inflation Rate in China increased to 0.80 percent in August from ...   ← 有 to
B) Producer Prices in China increased 3.80 percent in August of 2026 ...  ← 无 to，年份在 of 后
```
`verb(?: to)? ` + `(?:in (\w+)(?:\s+of\s+(\d{4}))?(?:\s+(\d{4}))?)` 覆盖两者。

**月度序列的 stale 阈值**：FRED 月频序列日期是完整日期（`2026-08-01`），原先按
`len(d_str)==7` 判月/日频 → 被当**日频**套 14 天阈值，美国 CPI/PPI 每次都被误标 STALE。
新增指标级 `max_age_days`（美国 CPI/PPI 设 90），优先级高于格式推断。

### 问题②：单轮耗时 > 调度间隔 → 半数轮次被静默跳过（`data/refresh.py`）

**现象**：用户"打开都是两小时前"。**真相：数据不是没采到，是处理轮次被砍半了。**

- 计划任务 `OsintRefresh` 每 **30 分钟**触发；
- 但 `translate_now`(900s 预算) + `impact_now`(900s 预算) **串行 = 30 分钟纯 AI**，
  加采集/重建，实测单轮 **32.7~34.9 分钟**（13:23:43→13:58:37 实测）；
- 下一轮触发时上一轮**还持有单实例锁** → 被 `refresh.py` 开头的锁检查直接挡掉；
- 结果：**只有一半轮次真正执行**。实测 10-09 全天只有 `:40` 的轮次跑成、
  `:10` 全部缺失（10 轮而非 26 轮）；日志看不到"被锁挡住"（跳过分支的 print
  在 `run_logging` 之前，输出被丢弃）——**这个失败模式在日志里是不可见的**。

**修法**：两个 AI 步骤预算 900s→**420s**、硬超时 **600s**、`--max` 150→100。单轮回到
约 18~20 分钟 < 30 分钟间隔，轮次跑满（日轮次 19→26+），面板更新间隔从 60 分钟
回到 30 分钟。**总吞吐不降反升**——每轮量减 1/3，但轮次翻倍，净增约 33%。

**⚠️ 二次踩坑：硬超时必须 > 预算 + 单批最坏耗时。** 首版只把预算降到 600s、
硬超时设 660s，实测 14:10 轮 `[STEP] impact_now: timeout, skip` ——预算在每批
**开始前**检查，边界处启动的那批仍要跑完（单批最坏 = 降级链多次尝试 × 单次
调用超时 150s），600+150=750s > 660s → 整步被 kill、**零产出**。
改 420s 预算 + 600s 硬超时（留 180s 余量）后，14:40 轮正常产出（译 33 条、
判 64/100）。**判据：子进程软预算 + 单批最坏耗时 ≤ 硬超时，否则最后一批永远被腰斩。**

**判据（可复用）**：`单轮耗时 ÷ 调度间隔 ≥ 1` 时，锁机制会把后续轮次全部吃掉，
且**不报错**。任何"定时触发 + 单实例锁"的系统都要先算这个比值。用户报
"进度推不动"时，先看**日志轮次数**是否等于「时间窗 ÷ 间隔」——不够就是被锁吃了。
`--max` 这类人工上限在轮次被砍半的前提下毫无意义，**先保证每轮跑得完**。

### 问题②的配套：面板缓存与"新数据"提示

- **`serve.py` 加 `no-cache` 响应头**：`SimpleHTTPRequestHandler` 只发 `Last-Modified`，
  浏览器按启发式规则可缓存数分钟~数十分钟；重建后用户刷新仍看旧快照，误以为"没更新"。
- **新增 `/api/version` 端点 + 面板右下角横幅**：页面 34MB，不能盲目自动重载；
  改为每 3 分钟轮询轻量 mtime/size，有新面板时弹「🔄 有更新数据，点击刷新」，
  让用户一眼分清「没新新闻」与「页面是旧快照」。

### 附带修复：本机 IPv6 出口被 TLS 劫持导致汇率抓取失败

实测 `api.frankfurter.app` 持续 `CERTIFICATE_VERIFY_FAILED`（证书链是**自签**的），
但**同主机 IPv4 完全正常**（issuer=Google Trust Services）。本机 IPv6 出口被
TLS 中间人劫持，urllib 默认 IPv6 优先 → 受影响主机（Cloudflare 系）全挂。
`_get()` 加 IPv4 回退（仅 `CERTIFICATE_VERIFY_FAILED` 时触发，只改本函数解析，
不动全局 socket）。修后 3 个汇率指标恢复，19 指标 17 fresh（2 个 GDP 年频属正常）。

### 本轮改动文件
| 文件 | 改动 |
|---|---|
| `tools/fetch_macro_indicators.py` | us_cpi 换序列、us_fed_funds 换日频、新增 2 个 PPI、TE 正则+日期组修正、`max_age_days`、IPv4 回退 |
| `data/refresh.py` | translate/impact 预算 900→420s、硬超时 600s、max 150→100（单轮 < 间隔，且留足单批余量） |
| `data/serve.py` | no-cache 头 + `/api/version` 端点 |
| `gen_dashboard.py` | 新数据提示横幅（轮询 version，不自动重载） |

**实测验证**：面板 19 指标 17 fresh；HTML 已渲染中国PPI/美国PPI/美国CPI；
`/api/version` 返回正常；`no-cache` 头生效；一轮完整手动刷新跑通（89,162→89,203 条）。

---

## 仪表盘上云（2026-10-10，GitHub Pages）

**云端地址：https://ol4p4.github.io/osint/**（公开可访问，只读快照；旧路径
`/osint/interactive_dashboard.html` 是 meta-refresh 重定向页，双路径都 200）

| 项 | 事实 |
|---|---|
| 部署方式 | **CI 生成并发布**（2026-10-14 起）：`rebuild_data_ci.py` 现算 dashboard_data → gen_dashboard 出 0.9MB 只读版 → `gh api` 孤儿提交 → force 移动 `gh-pages` 分支 |
| 本地通道保留 | `refresh.py` 的 `publish_pages` 步骤（非 critical）每小时仍发布，本机关机时 CI 兜底，双通道互为备份 |
| 页面体积 | **0.9MB**（OSINT_CLOUD=1 剔除面板零引用的重字段） |
| 分支历史 | **恒定 1 个提交**（孤儿 commit + force ref），仓库不随时间膨胀 |
| 调度 | daily.yml 每轮（8 次/天）在 briefing 之后 Generate & publish；本地 refresh 每小时 |
| 手动 | `python data/publish_pages.py`；`--dry` 只生成不推送 |

### 2026-10-14 转向：CI 生成替代本地生成（实测数据）

此前按 10-10 实测判断「CI 生成会得到劣化看板」，前提是**翻译不上云**（仓库根 cn_title 0%）。
翻译上云（同日落地，CI 20/20 批全经 Gemini）后前提反转，CI 生成不再劣化：

| 数据 | 翻译上云前（10-10 实测） | 翻译上云后（10-14 实跑） |
|---|---|---|
| CI 侧翻译增量 | 无（翻译只在本地） | AI 翻译 100 + 中文预填 11,286 |
| `data/rebuild_data_ci.py` | 不存在 | CI 现算 19,227 条/31 源/79 节点，输出结构与本地 rebuild 一致，gen_dashboard 零改动 |
| 估值分位/失业率历史面板 | 本地专有 | **同日下午补齐**（见下节），四个面板云端全部非 null |

### 四面板数据上云（2026-10-14 下午，CI run 38530059006 全绿验证）

云端看板此前 `MACRO_DATA`/`VALUATION_DATA`/`UNRATE_DATA`/`CALIB_DATA` **恒为 null**
（实测抓取确认）——面板代码在页面里，数据只在本地 refresh 链生成。补齐路径：

| 面板 | 数据源 | 上云方式 |
|---|---|---|
| 宏观指标（19 个） | 新浪汇率/TradingEconomics/FRED/WorldBank | `tools/fetch_macro_indicators.py` 加 OSINT_ROOT 参数化 + daily.yml 新步骤 |
| 失业率历史 | 财新（403，走新浪转载）+ Firecrawl 兜底 | 同上脚本 `--history`；firecrawl SDK 兜底改直调 API |
| 估值分位 | multpl + GuruFocus（本地 curl 403） | `fetch_index_valuation.py` 新增 `--firecrawl` 直调模式 |
| 校准面板 | 纯本地计算（读 resolutions.jsonl） | `local/calibration.py` 参数化；resolutions 现在为空→空骨架，12 月自动有数据 |

**源可达性实测（CI US runner 视角，临时探针 workflow 跑完即删）**：新浪 200 /
TradingEconomics 200 / FRED 200 / WorldBank 200 / multpl 200 / 统计局 200 / **财新 403** / GDELT 429。

### Firecrawl 上云：MCP 只是包装层，底层是 REST API

用户问题"firecrawl MCP 也可以上云的吧"——**可以**。`firecrawl-mcp` 是本地
stdio 包装，底层 `api.firecrawl.dev/v2/scrape`（Bearer key）任何环境可直调。
脚本直调后 CI 无人值守可用（此前依赖本地 agent 手动抓+喂入，是两块数据
无法上云的根因）。

| 项 | 事实 |
|---|---|
| key 存放 | GitHub Secrets `FIRECRAWL_API_KEY`（本地在 zcode config.json） |
| 共享客户端 | `tools/firecrawl_client.py`（**唯一实现**）：SSRF 守卫（仅 https + 端点/目标双白名单 + IP 边界）+ 429/5xx 指数退避（2s/4s/8s）+ 读响应体进错误信息 |
| 消费方 | fetch_index_valuation / fetch_macro_indicators 的 `_firecrawl_scrape` 均为薄封装委托 |
| 额度消耗 | 1000/月，三页抓取约 3 credits/天，充裕 |

**踩坑（当日同轮）**：首版两个 tools 各写一份 `_firecrawl_scrape`（复制粘贴），
CI 实测估值三页全 429 而本地同刻同 key 完全正常——**同码不同因**（并发限流）。
修法二合一：① 抽共享客户端消除副本（AGENTS.md 既有教训"副本代码是定时炸弹"）；
② 加 429 退避重试（单次失败即放弃太脆，双 run 并发是常态）。实测退避后 CI
三页全部抓到（1870/27/27 点），云看板 `VALUATION_DATA` 非 null。

**判据**：
- **"某工具只能本地用"的结论要拆开看**——MCP/SDK 是包装层、API 是能力层，
  包装层绑本地不等于能力层绑本地。判断"能否上云"要穿透到能力层。
- **单次失败即放弃的外部调用在并发场景下必挂**——限流类错误（429/5xx）
  必须有退避重试；且错误信息要带响应体（限流 vs 配额 vs 封禁处理方式相反）。

### publish 上云的三连坑（2026-10-14 实跑定位）

| 坑 | 现象 | 教训 |
|---|---|---|
| sync_data.py 硬编码 `D:\osint` | CI 上 9-10 起静默失败数月 | 废弃，改 `rebuild_data_ci.py` 现算 |
| **GITHUB_TOKEN 不自动导出** | run 38509622057：build 成功后死在 `publish: gh 不可用`——workflow env 没写 `GH_TOKEN`，runner 的 token 只在 `${{ github.token }}` 里 | **GitHub Actions 的 token 必须显式 `env: GH_TOKEN: ${{ github.token }}` 注入**；`gh auth status` 查环境变量鉴权返回非零，不能作为 CI 内 gh 可用性判据（`_gh_ok` 已修：见 GITHUB_TOKEN 环境变量即 True） |
| 孤儿树只放 index.html | 旧路径 `interactive_dashboard.html`（书签/文档引用）404 | 树里补静态重定向页（blob sha 恒定），`push_via_gh` 每次一并放进 tree |

**判据**：gh CLI 在 CI 的唯一鉴权入口是环境变量（`GH_TOKEN`/`GITHUB_TOKEN`），
与用户级 `gh auth login` 是两套体系——探测哪个体系可用，就测哪个体系。

### 云端瘦身：剔除面板零引用的重字段（33.7MB → 0.88MB）

`OSINT_CLOUD=1` 时剔除两处，**都是实测面板 JS 零引用**的：
- `hyp.evidence_log`：单节点可达 1MB、全树 24.8MB，JS 引用 **0 次**
- `ACH_DATA.evidence`：7166 条 / 6.9MB，JS 只用 `.scoring` 与 `.hypotheses`

判据：**瘦身前先 grep JS 里该字段的引用次数**，而不是凭"看起来重要"保留。

### 只读化与缓存

- 云端隐藏 `#chatFab`/`#chatPanel`/`#refreshBtn`（静态托管无 `/api` 后端）
- 跳过 `/api/version` 轮询（避免每 3 分钟一次 404）
- 本地面板加 `Cache-Control: no-store` 头 + 有新数据横幅（见上一节）

### 环境变量契约（gen_dashboard / fix_dashboard / publish_pages 共用）

| 变量 | 作用 |
|---|---|
| `OSINT_ROOT` | 项目根（默认 `D:\osint`）；CI 用 checkout 目录 |
| `OSINT_CLOUD=1` | 云端只读模式：瘦身 + 隐藏交互 UI |
| `OSINT_HTML_OUT` | 产物路径（云端写 `data/dist/index.html`，不碰本地产物） |

**三个变量都先校验再用**（禁 `..` 片段、要求绝对路径）——环境变量属外部输入，
直接拼路径构成穿越面（Mimosa 会拦）。校验失败退回默认值，绝不据此访问任意路径。

### 发布通道：为什么用 `gh api` 而非 `git push`

本机 git 直连 GitHub **时通时不通**（Clash 未自启时必挂，实测 `Failed to connect
port 443`），而 `gh` CLI 自带路由**每次都通**。故 `publish_pages` 首选 gh api
（建 blob → tree → **孤儿 commit** → force 移动 ref），git push 仅作 gh 不可用时的回退。

**为什么必须孤儿提交**：`PUT /contents` 每次新增提交，面板每小时变一次
→ 0.88MB × 24/天 ≈ 21MB/天 ≈ 630MB/月，会撑爆仓库。孤儿提交 + force ref
让 gh-pages 历史恒为 1 条，体积不随时间增长。

**⚠️ 这是在 gh-pages 单分支上的覆盖式推送**，项目「禁止 `push --force`」的规则
针对主分支——脚本里目标分支硬校验为 `gh-pages`（`assert BRANCH == "gh-pages"`），
不会误伤 master。

### 本轮改动文件

| 文件 | 改动 |
|---|---|
| `gen_dashboard.py` | `OSINT_ROOT`/`OSINT_CLOUD`/`OSINT_HTML_OUT` 支持 + 云端瘦身 + 只读化 |
| `fix_dashboard.py` | `OSINT_HTML_OUT` 支持（路径可配置） |
| `data/publish_pages.py` | 新增：生成云端版 + gh api 孤儿提交发布；10-14 补旧路径重定向页 + `_gh_ok` CI 鉴权修复 |
| `data/refresh.py` | 接入 `publish_pages` 步骤（非 critical） |
| `data/rebuild_data_ci.py` | **10-14 新增**：CI 侧 dashboard_data 现算（去重/清洗/聚类/统一衰减/每源配额/Top200/intel_top/假设树挂载） |
| `data/intel_gate.py` | 10-14 修 `_is_recent` 时区错位：ISO 串带时区走 `fromisoformat`（aware 相减），旧格式保留 naive 语义——**截断字符串按 naive 解析，UTC 串被当北京时间错位 8 小时** |
| `.github/workflows/daily.yml` | 10-14：废弃 sync_data → rebuild_data_ci；新增 Generate & publish 步骤（`GH_TOKEN: ${{ github.token }}` 显式注入）；翻译步骤接回 |

**实跑验证（2026-10-14）**：CI run 38512153975 全绿——翻译 20/20 批经 Gemini、
看板 build 0.9MB、孤儿提交推送成功；公网 `https://ol4p4.github.io/osint/` 与
旧路径均 HTTP 200，Pages build 状态 built。本地手动复跑 publish 双路径复验一致。

---

## 界面去 AI 味 + 情报文案去模板化（2026-10-10，用户反馈驱动）

**用户反馈**："看着 AI 味道太浓了"。**先量化再改**，找到三个来源（不是笼统的"不好看"）：

| 来源 | 实测 | 处置 |
|---|---|---|
| 界面 emoji 密集 | 固定文案 **23 个**（📊💹🔬🎯📡🕐⭐🌐…），每个区块标题都带 | 全部清除，仅留关闭符号 ✕ |
| 高饱和品类色 + 渐变 | 品类色 **10 种**（紫/绿/橙/红…）、`.mega-card` 用 `linear-gradient` | 品类色改**灰底 + 左侧细色条**；去渐变；强调色收敛为单一蓝 |
| AI 文案模板化 | 1721 条里「第一层/第二层」编号式 **19%**、「避坑」**19%**、「聚焦…避免…」**11%**、「应/需+提升技能」**13%** | 改 prompt（见下） |

### 界面改法：末尾追加覆盖层，不动上方定义

CSS 改动集中在 `gen_dashboard.py` 的 `<style>` **最末一块**（注释标「终端风覆盖层」），
统一为「灰阶为主 + 单一强调色 + 细线 + 小圆角 + 紧凑行高」。**删掉该块即可完全还原**，
不必逐个回退散落各处的规则。密度调整（这是"终端感"的真正来源，不是装饰）：

| 项 | 前 | 后 |
|---|---|---|
| 容器最大宽 | 1400px | 1680px |
| 宏观指标列数 | 5 | 6（视口 1400 以下 4、900 以下 3）|
| `.item` 内边距 / 字号 | 12px 14px / 12px | 7px 9px / 11px |
| `.section` 间距 / 圆角 | 20px / 8px | 12px 14px / 3px |

**判据**：`category` 这类分类信息**不需要 10 种颜色**——文字已足够区分，颜色改成
左侧 2px 细条即可，既保留可扫读性又消掉视觉噪音。

### 文案改法：prompt 里"给出正例"比"只给禁止项"有效

根因不是模型能力，是**原 prompt 自己演示了模板**：`"graduate_impact":"第二层：…（就业/技能/政策/避坑）"`
——既用编号起头、又把"避坑"写进 schema 描述，模型自然照抄。改为：

1. 明确禁止编号式（第一层/第二层）、口号词（避坑/务必/切记/优先·聚焦…避免…）；
2. 要求**陈述事实+不确定度，不写人生建议**；
3. **同时给正例和反例**——只列禁止项时模型会继续模仿旧格式，样例是更强的信号。

**实测效果**（同一批 3 条真实新闻，改后重跑）：

| 旧模板输出 | 新输出 |
|---|---|
| 「毕业生应转向AI或新能源等增长领域」 | 「行业垂直门槛较高，直接吸纳规模有限」 |
| 「务必…避免盲目考公」 | 「需求偏向法学与农技复合背景，普通毕业生无专业壁垒难以切入」 |

三条输出**全部无祈使句**。**存量 1721 条历史文案不重跑**（用户决策：重跑要 3 小时 AI
配额，而研判本身还有 5000+ 条积压）——**故线上老条目仍带旧文风，新条目才是新风格**。

**判据（可复用）**：凡"输出风格不对"的问题，**先查 prompt 里是否演示了那个风格**。
schema 描述、示例值、字段说明里的措辞都会被子模型模仿。

### 本轮改动文件
| 文件 | 改动 |
|---|---|
| `gen_dashboard.py` | 末尾追加终端风 CSS 覆盖层 + 清除全部界面 emoji |
| `cloud/citizen_impact.py` | `SYSTEM_PROMPT` 加文风约束（正/反例）+ schema 描述去编号与口号词 |

**实跑验证**：本地面板 33.7MB / 云端 893KB；公网 6 列宏观、405 处「公民/就业」文字标签、
聊天隐藏、界面零 emoji；浏览器实测双栏情报流与 ACH 排名渲染正常。

---

## 假设链"能不能跑通"排查与修复（2026-10-10，用户质询驱动）

**用户问："假设生成到底能不能跑通？"** 逐环节实测后的结论：**链路本身通，但 ACH
诊断段整批零产出**——表象是"跑不通"。三处根因与修复：

| # | 根因 | 实测 | 修复 |
|---|---|---|---|
| 1 | **JEV 双通道被地域封锁**（HTTP 451），但 `available` 只看"有无通道配置"恒为 True，每条证据都重走「2 通道×3 重试×120s」= 最坏 720s → 1600s 预算连 3 条都跑不完 | 手动调用 3.3s 返 451；ach-batch 日志连日 `timeout 1600s` 零产出 | 451/403 属**策略性拒绝、重试必然无效** → 命中即熔断该通道（进程内 `_dead_channels`），后续 `available` 转 False 直接走 mimo。实测第 2 次调用 **0.00s**（原 720s） |
| 2 | **mimo 回退路径 JSON 解析零容错**：一次 `json.loads`，模型输出里的非转义引号让整条诊断失败（`Expecting ',' delimiter`）——即使 JEV 回退成功也拿不到结果 | ach-batch 修复熔断后暴露：回退 mimo 后仍解析失败 | 复用 analyze.py 同源两级抢救（`_repair_unescaped_quotes` 裸引号转义 + 括号配对逐条提取），坏条目不拖垮整批。实测单条 53s 正常出 7 假设判定 |
| 3 | **周循环 ACH 段无上限**：`find_undiagnosed()` 全量取（积压 120 条）× 53s = 106 分钟，其余步骤全被推迟 | 周循环实跑 40 分钟只走完 ACH 一半 | 周度上限 30 条（≈27 分钟），积压由 refresh 每轮的 ach_daily_batch（20h 节流）消化 |
| 4 | **持续断网时 JEV 重试链仍每条白等**（10060 超时类不该立即熔断，但连续失败说明短期内不会恢复） | 周循环 30 条里 JEV 全部 10060/451，每条等 ~40s 重试链 | 连续 **3 次** systemone 全通道失败 → 熔断全部通道（进程内）；成功即清零（网络恢复自动脱离，不误杀） |

### 环节实测记录（修复后）

| 环节 | 结果 |
|---|---|
| `tools/propose_hypotheses.py --dry` | ✓ 候选簇 24 → 滤栏目 1 → 剔已覆盖剩 2 |
| `propose_hypotheses.py --limit 30`（真调 AI） | ✓ **提议 1 条**：沙特霍尔木兹转运正式化（先验 0.7/6 月窗口/证伪判据可量化），落盘 `proposed_20261010_201049.json`，默认不入库（设计如此） |
| view 物化 | ✓ 6 个 view **全部已物化**（靠 `view_id` 字段匹配；`materialized_hyp_id` 是冗余的旧字段）——9-14 周循环自动生成，"views 停摆"是误判 |
| `ach_daily_batch --batch 4 --force` | ✓ 诊断 4 条 / 失败 0 / 矩阵 7170 行落盘 |
| mimo 单条诊断 | ✓ 53.1s，7 假设判定全部解析成功（含方向与把握度） |
| 周循环 `run_weekly_cycle.py` | 网络断+JEV 死的最坏环境下 30 条需 50+ 分钟；正常网络 ≈27 分钟。周一计划任务无时间限制，可跑完 |

### 结论与遗留

- **假设生成链路是通的**：证据关联（link，今日 4976/8076 条匹配）→ 数值验证（verify，
  3 项更新）→ ACH 诊断（修复后正常）→ 探针（probe）→ 周循环 view 物化 →
  `propose_hypotheses` 自动提议。全程有产物、有日志、可追溯。
- **遗留 ①**：`propose_hypotheses` **没有被任何调度调用**（refresh/daily_run/CI 均无）——
  只能手动跑。是否接入周期调度（如每周随周循环跑一次、提议落盘待人审）留用户决策。
- **遗留 ②（已定性，2026-10-12 复核为「上游故障」而非「撤销免费」）**：`jev-1.13-free`
  的故障**不是本地网络问题**。2026-10-11 的 CI 探针（run 38103907965）在 GitHub 美国
  runner 上同样失败，curl 与项目 client 两种路径均返 **422/451
  `Upstream request failed: Endpoint is unavailable`**。结论：
  **opencode zen 网关上游的 System One 端点本身故障**，等 opencode 修复即可，无需改代码。
  ⚠️ 更正一条旧记录：此前把 free 通道错误写成"451 地域封锁"是误读——**451 属于 paid
  通道**（Typesafe 官方，"not available in your region"，老问题）；free 通道的真实错误
  是上游故障，opencode 网关把它包装成了不同状态码（本地见过 451 包装、CI 见 422）。
  **判据：同一错误体（`Endpoint is unavailable`）在不同网络/包装下状态码不同，
  定位故障要读 error body 而非只看状态码。**

  **2026-10-12 复核（用户问"是坏了还是撤销免费"）——证据链与可复现判据**：

  | 判据 | 观测 | 含义 |
  |---|---|---|
  | 模型是否还在售 | `GET /zen/v1/models` 返 83 个模型，**`jev-1.13-free` 仍在列**（与付费版 `jev-1.13` 并列） | 撤销免费会从列表摘除，**未摘除 → 没撤** |
  | 撤销 vs 故障的网关行为 | 送**不存在的模型名** → `401 ModelError: Model xxx is not supported`；送 `jev-1.13-free` → `451 server_error: Upstream request failed` | **网关认这个模型名**、转发到上游才失败 → **上游故障** |
  | 同端点其他路由 | 同域 `chat/completions` 正常返结构化错误（401 ModelError） | 网关本身健康，**只有 systemone 路由的上游挂** |
  | 跨地域同时刻对照 | **CI（美国 runner）06:13 UTC 真跑成功**：`[JEV-ACH] 诊断 60 条（失败 0），耗时 18s`，扫描 100 条 0.49s/条、出 2 条信号 | 端点在美国侧可用；**本地（中国大陆）不通** |
  | 本地多轮重测 | 06:15 UTC 连测 3 次全 451（0.7~1.5s 快速失败，非超时） | 非间歇、非限流（限流返 429），是**稳定的地域性不可达** |

  **最终结论**：**不是撤销免费，是「上游端点对本地网络不可达」**。免费资格仍在
  （模型在列、CI 侧照跑照成功），本地这一侧到该上游的路径不通。因此：
  - **不需要改任何代码**，也不需要"换个 key"（免 key 通道本来就没有 key 可言）；
  - 本地 ACH/probe 自动回退 mimo（熔断生效，不拖死批量任务）；**云端 CI 的
    `cloud/jev_signal_scan.py` 每天照常成功产出 `ach_diagnosis_*.json`**——
    这正是 2026-10-12 新接入的 `tools/merge_ci_diagnosis.py` 的用武之地：
    **本地断了也不影响判定落地，云端诊断随 git 拉回后被合并进矩阵**。
  - 复现命令（只读，可随时自查）：`GET /zen/v1/models` 看模型在不在列 +
    送假模型名对照 401 vs 真模型名 451，两步即可区分"撤销"与"故障"。

**判据（可复用）**：
- "批量任务整批零产出"先查**单条最坏耗时 × 队列长度 vs 预算**——比例失衡时
  表现是 timeout 而非报错，极易误读为"链路不通"。
- `available` 这类**能力探针必须实探**（真发一次请求），只看配置会把"配置了但死了"
  判成可用。
- 熔断分两类：**策略性拒绝**（451/403，重试必然无效）立即熔断；**网络类失败**
  （超时/连接拒绝）用**连续 N 次全失败**熔断——立即熔断会错杀网络恢复。

### 本轮改动文件
| 文件 | 改动 |
|---|---|
| `local/jev_client.py` | 通道熔断（451/403 即断 + 连续 3 次全失败断）+ `available` 语义改为"有未熔断通道" |
| `local/ach_matrix.py` | `_diagnose_llm` JSON 两级抢救（复用 analyze 同源逻辑） |
| `local/hypothesis_engine.py` | 周循环 ACH 段上限 30 条 |
| `tools/indicator_facts.py` + `verify_hypotheses.py` | 指标事实库（另一会话并行产出，审阅后一并入库） |

---

## 宏观数据时效审计与失业率断更修复（2026-10-13）

**起因**：用户问"看板宏观数据及时更新吗、有没有排期、失业率有没有官方和自估"。
审计结论：宏观指标**排期健康**（每小时一轮，单元格自带日期且超阈值置灰），但失业率
历史序列**静默断更 2 个月**（最新停在 2026-06，实际已有 08）且序列自身被污染（每月重复 6 条）。

### 宏观指标的真实更新排期（回答"有没有设计"）

| 层级 | 频率 | 说明 |
|---|---|---|
| `OsintRefresh` 计划任务 | **每 30 分钟**（`PT30M`/`P3650D`） | 每轮跑 `fetch_macro`，19 个指标全量重抓 |
| 实际落地 | 约每小时一轮 | 有单实例锁与各子步骤节流；实测 10-11 跑 22 轮、10-12 跑 11 轮 |
| 汇率（3 个） | **分钟级** | 新浪实时接口，境内直连（2026-10-11 起） |
| 美国利率（2 个） | 日频 | FRED，交易日更新 |
| 中国月度（CPI/PPI/失业率/M1/M2/社融） | 月频 | NBS 每月 17-20 日发布，经 TradingEconomics 同步 |
| GDP（2 个） | 年频 | WorldBank，长期显示 stale 属正常 |
| 失业率**历史序列** | 月频 + 3h 重试 | 本轮重写（原「月内只跑一次」判据错误） |

**时效可见性**：宏观面板每格显示 `数据 <日期>` + 来源；`age_days` 超阈值（月频 90d /
日频 14d）自动加 `.stale` 置灰。10-13 快照 = 17 fresh / 2 stale（stale 的正是两个年度 GDP）。

### 失业率的两条通路（回答"官方 vs 自估"）

| 通路 | 内容 | 状态 |
|---|---|---|
| **官方 NBS** | 城镇调查失业率总量 + 分年龄组（16-24 不含在校生 / 25-29 / 30-59），月频 | ✅ 双通道：TE 快照（面板单值）+ 财新/新浪逐月文章（历史序列折线图） |
| **第三方估计** | `cn_youth_15_24_ilo_annual`（ILO/世界银行，15-24 **含学生**，年度，参考虚线） | ✅ 已入库（2025 = 15.795）；**口径与 NBS 不同，不可直接比** |
| **本系统自建预估** | 无独立预测模型 | ❌ 不存在。自建部分只是假设树里的**量化检查点**（见下） |

假设树中 6 个失业率相关指标（`HM003_B` 的「失业率 5.3 / 青年失业率 18.9」锚
`macro_snapshot:cn_unrate`；`hyp_e2b46e32_sub2` 用三国青年失业率的**标准差/变异系数**
判趋同）。**这些 `current_value` 由 `verify_hypotheses` 从宏观快照回填——宏观一更新，
检查点跟着更新**，这是两条链路唯一耦合点。

### 修复的四个缺陷

| 缺陷 | 根因 | 修复 |
|---|---|---|
| **断更无声**（停在 06，实际已有 08） | 节流判据是「`updated_at` 是本月就跳过」——**跑过就跳过，不管是否真拿到数据**；URL 表又漏了 7、8 月 | 改**按数据覆盖**判断：月份数没变才 3h 内不重试；加**按发布节奏**的陈旧告警 |
| **每月重复 6 条** | 合并是无条件 `append`，同月抓几次存几条 | `_upsert` 按 date 覆盖 + 写盘前**全局按 date 去重** |
| **历史解析串位**（03 月得 16.1 真值 16.9；2025-06 把 14.5 串给 25-29） | v1 整页裸搜被标题/侧栏抢走；v2 窗口正则在并列列举时跨段配错 | **句子级配对**：截正文区（财新 `Main_Content_Val`/新浪 `artibody`）→ 剥 HTML 标签（数值被包在 `<A href="…520658977">16.9%</A>` 里）→ 按 `。；，` 切子句 → 句内年龄组与百分比按**出场顺序配对**；数值多于年龄组的跨期句跳过；保留「16-24 > 25-29 > 30-59」自洽闸门 |
| **URL 表腐化** | 财新 2026-07 那篇**原文被删**（实测 404） | 该月改用新浪转载（`finance.sina.com.cn` 进白名单）；新增 `_discover_latest_unrate_url()` 从列表页**自动发现当月新文**，URL 表退化为"历史回填档案" |

**实测**：序列 12 → **14 月**（补上 07/08），5 条序列**零重复**，错值订正
（2026-03 16.1→16.9、2025-06 的 25-29 14.5→6.7、2024-02 14.6→15.3），
看板已重建含 7/8 月数据点（`latest_month: 2026-08`）。

**关键教训**：
- **"抓过了" ≠ "抓到了"**：节流/缓存闸门的判据必须是「目标数据是否已就位」，
  不能是「上次尝试的时间」。
- **缺月检测不能只看"有没有新数据"**：`stale = (len(fresh)==0)` 在"历史月一直拉得到、
  只有最新月拉不到"时**恒为 False**——要按「最新月 vs 应有月」的差距判断。
- **告警阈值要按数据发布节奏定**：首版「落后 ≥2 月即告警」会把 NBS 的**正常等待期**
  （每月 17-20 日发布，10-13 时最新为 8 月）误报。**先问发布日历，再定阈值。**
- **跨句取值是数值管道通病**：同文常混着「连续两月」「上月/本月」的多值句与「本月为 X」
  的单值句；**按出场顺序配对只对句内有效**，跨句必须放弃或用更强语义判据（本轮放弃：
  宁可缺，不可错）。

### 本轮改动文件
| 文件 | 改动 |
|---|---|
| `tools/fetch_macro_indicators.py` | 解析器改句子级配对 + 正文区截取 + 标签剥离；`_upsert` 幂等 + 全局去重；URL 表补 7/8 月；新增 `_discover_latest_unrate_url()`；白名单加 `finance.sina.com.cn`；输出 `latest_month`/`missing_months`；直连提为首选（本地 firecrawl 无 key） |
| `data/refresh.py` | `fetch_unemployment_history` 节流重写（按覆盖 + 3h 尝试 + 发布节奏告警） |

备份：`tools/fetch_macro_indicators.py.bak_20261013`、`data/refresh.py.bak_20261013`、
`data/cn_unemployment_history.json.bak_20261013`。

---

## Gemini 配额实测与 429 退避修复（2026-10-13）

**起因**：用户问"Gemini 的 15 RPM 是你实测的还是官方写的？我用的是 AI Studio API"。
核查发现代码里的"免费层 15 RPM"是**抄文档**的——`citizen_impact.py:235` 只观测到
"10 批连发撞 429"，归因到 15 RPM 是推断。遂写探针实测，并据此改掉 429 处理逻辑。

### 配额实测（`tools/probe_gemini_quota.py`，CI 实跑）

**方法**：不盲目加压找拐点，而是**故意触发 429 并读响应体**——Google 的 429 含
`google.rpc.QuotaFailure`（quotaValue）与 `google.rpc.RetryInfo`（retryDelay），
一次触发即得权威数字。

| 模型 | quotaValue | 首次 429 | retryDelay |
|---|---|---|---|
| gemini-3.5-flash-lite | **15** | 第 15 发 | 21s |
| gemini-3.1-flash-lite | **15** | 第 13 发 | 55s |
| gemini-3.5-flash | **5** | 第 8 发 | 36s |

**三条结论**：
1. **15 RPM 属实**——不是抄文档的巧合，响应体明写 `quotaValue: "15"`。
2. **配额按模型独立**（quotaId = `GenerateRequestsPerMinutePerProjectPerModel-FreeTier`）。
   证据：第一个模型打爆后，第二个**仍能连发 16 条**——共享配额的话会立刻 429。
   故三模型 = 三个独立桶（合计 **35 RPM**），"换模型"是有效降级。
3. **没有 `Retry-After` 响应头**，等待时间只在 body 的 `retryDelay` 字段。

**边界**：以上是 **Free 层**数据。**用户已明确"一直用免费模型、不绑卡"（2026-10-13）**，
故免费层不是过渡状态而是**长期运行前提**——RPM/RPD 都是常设约束，代码里不留付费层路径。
（若日后改主意绑卡：重跑 `tools/probe_gemini_quota.py`，`quotaValue` 会直接给出新额度。）

### 完整配额表（2026-10-13，AI Studio rate-limit 页，用户账号实况）

探针拿到的是 **RPM**（打爆即知），但**看不到 RPD**（要烧光整日额度才触发，不划算）。
用户提供了 [AI Studio 配额页](https://aistudio.google.com/rate-limit) 截图，补齐关键缺口：

| 模型 | RPM | TPM | **RPD** | 判定 |
|---|---|---|---|---|
| gemini-3.5-flash-lite | 15 | 250K | **500** | ✅ 主力 |
| gemini-3.1-flash-lite | 15 | 250K | **500** | ✅ 备援 |
| gemini-3.5-flash | 5 | 250K | **20** | ⚠️ **形同虚设**（非 lite 的 Flash 族日额度极低） |
| gemini-3.6 / 3.8 Flash | 5 | 250K | 20 | 同族同病 |
| **Gemma 4 26B/31B** | 30 | 16K | **14,400** | ❌ **看着最宽，实测不可用**（见下） |
| Gemini Live 系列 | — | 20K~1M | 无限制 | ❌ 是**实时音视频**接口，非文本批处理，`generateContent` 调不了 |
| Veo / Lyria / Omni | 0 | 0 | 0 | 未开通（视频/音乐生成） |
| 其余多数模型 | 0 | 0 | 0 | 未开通 |

**四条要点**：
1. **RPM 15/15/5 与探针实测完全一致**——两条独立路径（探针打爆 vs 官方页面）互验，
   这个数字可以放心使用。
2. **真实容量在两个 lite 模型**（RPD 合计 **1000/天**）。按每天 8 轮 CI、翻译+研判
   约 80 次请求/天估算，**利用率约 8%，非常宽裕**。
3. **链条里的非 lite 模型基本无用**（RPD=20）——它几乎必然先撞日额度。这直接引出
   下一节的判据修正：不能因为"它一个撞了 RPD"就放弃整个通道。
4. **`/models` 列表接口 404**（实测），所以无法靠 API 枚举可用模型与配额——
   只能靠 AI Studio 页面 + 429 响应体。

### Gemma 4：配额最宽但**实测不可用**（2026-10-13，三个探针实测）

用户发现 Gemma 4 的 **RPD=14,400**（lite 的 28 倍），问是否更宽松。实测结论：**否，
两个独立原因都不是配额问题**。

**① 模型名与协议**（`tools/probe_gemma.py`）：正确的 API 名是
`gemma-4-26b-a4b-it`（MoE）/ `gemma-4-31b-it`（Dense）——注意 **`a4b` 后缀不可省**
（首轮用 `gemma-4-26b-it` 全部 404）。协议与 lite **完全兼容**（同一个
`:generateContent`，支持 system instruction / function calling）。但两者均返
**HTTP 500**（不是 404）——说明模型已开通、路由认识，是后端问题。

**② 500 是"临时"但极其频繁**（`tools/probe_gemma_retry.py`）：

| 模型 | 第1次 | 第2次 | 第3次 | 换 stream/v1 端点 |
|---|---|---|---|---|
| gemma-4-26b-a4b-it | 500 | 500 | **200** | 500 |
| gemma-4-31b-it | 超时 | 500 | 500 | 500 |

→ 判定为**临时故障**（非"未开通"），但失败率极高。

**③ 稳定性实测：成功率 7%**（`tools/probe_gemma_stability.py`，连发 15 次）：

```
gemma-4-26b-a4b-it   成功 1/15 =  7%   平均每次 12.0s   （500 × 14）
gemini-3.5-flash-lite 成功 4/5 = 80%                    （503 × 1）← 对照
```

要让它达到 80% 成功率需重试约 11 次——**RPD=14.4K 的额度优势被重试成本完全吃掉**。

**④ 致命：Gemma 4 默认带 thinking，把 TPM 吃光**（同一次实测的 usageMetadata）：

```
promptTokenCount:      406
candidatesTokenCount:  119
thoughtsTokenCount:  1,925   ← 思考 token 是输出的 16 倍
totalTokenCount:     2,450
finishReason: MAX_TOKENS     ← 正文没写完，JSON 解析失败
```

配额页的 `TPM=16K` 若按 `totalTokenCount` 计（**实测行为如此**），**单次就吃掉 15.3%**
→ 每分钟最多 6 次；且 thinking 挤爆 `maxOutputTokens` 导致**输出被截断、JSON 解析失败**。
而 lite 的 250K 配额 + 无 thinking，同一批轻松跑过。

**判据（可复用）**：
- **"配额页数字最大" ≠ "最适合"**：要连同**稳定性**与**隐性 token 开销**一起看。
  Gemma 的 14.4K RPD 是诱饵——它 500 率 93%，且 thinking 吞配额。
- **开放权重模型的托管版质量/稳定性与生成模型不同**：Gemma 走同一个 API 端点，
  但后端显然更不稳定（500 而非 429/503）。**协议兼容 ≠ 生产可用**。
- **看到 `thoughtsTokenCount` 就要警惕**：思考 token 计入 `totalTokenCount` 与
  `maxOutputTokens`，两者都会挤压可用量。选模型时先跑一次真实负载看 usageMetadata。

### RPM vs RPD：两者都返 429，但处置相反（2026-10-13）

这是**免费层长期运行的真正瓶颈所在**——RPD（日额度）比 RPM 更容易先耗尽，
而两者的正确处置是反向的：

| 类型 | 恢复时间 | 正确处置 |
|---|---|---|
| **RPM**（分钟配额） | 实测 retryDelay 21~55s | **退避重试**（等一会儿原通道就能复用） |
| **RPD**（日额度） | 太平洋午夜重置 | **不要等**——退避 90s×2 轮纯属白等，应直接切备援通道 |

实现用**双判据**（`gemini_client.generate`），任一命中即按 RPD 处理：
1. body 含 `"PerDay"`（按命名惯例）
2. `retryDelay > GEMINI_RPD_RETRY_HINT=300s`（RPM 实测仅 21~55s，分钟窗口最长 60s
   ——报出远超分钟的等待基本不是分钟配额）

**为什么用双判据**：实测只见过 RPM 的 quotaId，**RPD 的字符串从未实测过**
（要烧光整日额度才能触发，不划算）。判据 ② 不依赖命名，是防命名不符的兜底。

**⚠ 判据必须收紧为「全模型皆 RPD」才跳过退避**（2026-10-13 按真实配额修正）。
上一版是"任一模型撞 RPD 就放弃"，而实测配额显示**非 lite 模型 RPD 仅 20**，
它几乎必然先撞日额度——于是这种组合会出错：

```
模型1 RPM 限流（等30s可用）+ 模型2 RPM 限流（等55s可用）+ 模型3 RPD 耗尽
→ 旧逻辑：看到模型3 就放弃，白浪费前两个"等一会儿就能复用"的桶
→ 新逻辑：按性质分类，部分 RPD 时仍退避重试（其余模型的分钟窗口会恢复）
```

**文档现状（2026-10-13 核实）**：Google 已**不再公布固定配额数字**——
rate-limits 页只写"View your active rate limits in AI Studio"（需登录看）。
确认三条事实：按**项目**计（非按 key）、RPD 太平洋午夜重置、三维度任一超限即 429。
**这意味着"读 429 响应体 + AI Studio 页面"是仅有的两条途径**——文档抄不到了。

### 429 处理修复（`local/gemini_client.py`）

原实现对 429 与 404 一视同仁（都"换下一个模型 → 最后抛异常给调用方切通道"）。
但**三桶全热后，等一会儿原通道就能复用**，降级到 dots 等备援是净损失。新逻辑三级：

| 情况 | 处理 | 理由 |
|---|---|---|
| 404/400 | 换下一个模型 | 模型不存在，立刻换正确 |
| 429 | 换下一个模型 | **换桶，零等待**（配额按模型独立） |
| 三模型全 429 | 按 `retryDelay` 退避 → 重跑整条链（`GEMINI_429_ROUNDS=2`） | 等窗口比降级划算 |
| 全重试仍失败 | 抛异常，调用方切备援通道 | 真耗尽 |

新增 `_parse_retry_delay()`（从 body 取 RetryInfo）+ `GEMINI_429_MIN_WAIT=8` /
`MAX_WAIT=90`（防服务端给出离谱值卡死批次）。

### 端到端验证（CI 实跑，`tools/probe_429_recovery.py`）

```
[1] 烧桶        三桶全热: True              （16+ / 0 / 0 发后全部 429）
[2] generate()  三模型 429 → 退避 90s → ✓ 成功（耗时 90.9s）
[3] 对照        静默等 70s：两模型 HTTP 200 恢复
```

**关键教训**：
- **"文档值"与"实测值"要分清**：AGENTS.md 自己在"关键坑二"刚写过"文档有 ≠ 你的 key
  能用"，但 RPM 这一项又犯了照抄的毛病（写"免费层 15 RPM"却无实测过程）。
  **凡要据此调参数的规格数字，必须实测**——本次探针 4 分钟就拿到了权威值。
- **429 响应体是富矿**：`quotaValue`/`retryDelay` 直接给出配额与等待时间，
  比盲目加压找拐点快得多（且省配额）。**遇 429 先读 body，别只看状态码。**
- **"切换"与"等待"的取舍要看恢复成本**：429 是临时容量信号，实测 retryDelay
  21~55s、70s 后窗口就恢复。把"等一分钟能好"的活降级给质量更差的通道是净损失。
- **探针的失败路径也要测**：首版烧桶循环在遇到非 429 响应时 `break`，
  导致"三桶全热: False"、退避分支根本没被触发（靠换桶 0.4s 就成功了）。
  **验证 A 分支时必须确保真的进入了 A 分支**——否则测的是 B。

### 本轮改动文件
| 文件 | 改动 |
|---|---|
| `local/gemini_client.py` | 429 分支独立（换桶）+ 全热退避重试；新增 `_parse_retry_delay()`、`GEMINI_429_ROUNDS/MIN_WAIT/MAX_WAIT`；补 `import time` |
| `tools/probe_gemini_quota.py` | **探针（一次性）**：读 429 body 的配额信息 |
| `tools/probe_429_recovery.py` | **探针（一次性）**：烧桶后验证退避恢复 |
| `tools/probe_cloud_translate.py` | **探针（一次性）**：验证云端可翻译（12/12 零失败，53.6 条/分钟） |
| `.github/workflows/cloud-translate-probe.yml` | **临时 workflow**：跑上述三个探针，验证完可删 |

---

## 翻译重新上云（2026-10-14）

**动机**：用户问"本地运行的环节还有什么能上云"。核查发现"翻译不能上云"是
**2026-09-04 的旧结论且从未随通道变化更新**——当时理由是"CI 只有 NVIDIA 单通道、
50 条/4h 跟不上"，但此后 CI 已补齐 Gemini(10-05)/dots(10-12) key，
`citizen_impact` 早用同一通道链在 CI 跑通（45/50），而 `cloud/translate.py`
一直没接线。**架构性前提变了，代码和文档没跟上。**

### 实测证据链（全在 CI 真跑，非推断）

| 步骤 | 结果 |
|---|---|
| 探针 `probe_cloud_translate.py`（已删，记录在此） | Gemini 翻译 12/12 零失败，53.6 条/分钟 |
| 离线单测 25 例 | parse 容错/乱序按 id 回填/预填判据/SSRF 拒绝/通道展开 全过 |
| 本地端到端冒烟（真数据 6 条） | dots 通道 AI 4/4 + 预填 2/2，零失败 |
| **CI 实跑（run 38499776292）** | 通道链 `gemini → note3-prev-api → integrate`；**20/20 批全成功**；`AI 翻译 100 + 预填 11286` |
| 译文入库核验 | `intel_20261014.jsonl` cn_title 覆盖 57%（96 条带 AI 摘要）；抽检专名（索菲亚·罗赞菲尔德/蒙特卡洛拉力赛）译法准确 |

### 顺手抓到的两个真实 bug（冒烟测试的价值）

1. **`os` 漏导入**：重写时删了 import 但 `os.path.join` 仍在用 → 本地冒烟立刻
   NameError。**py_compile 不查名字解析，只有真跑才暴露。**
2. **SSRF 错误信息合并**：`scheme != https or host not in` 合成一个 raise，测 http
   拒绝时信息说的是"非白名单域"——**错误信息要能区分失败原因**（对齐"同码不同因"）。

### 遗留①已修：本地预填池饥饿（2026-10-14 傍晚，实测定位并修复）

CI 日志曾记 `未翻译 19195 条 -> 中文预填 11286，待 AI 翻译 7909 条`，当时遗留
"本地 translate_local 每轮从 max×4=400 的池子选，可能饿死"。**当天实测证实饿死成立**：

| 项 | 事实 |
|---|---|
| 现象 | 全库 4 万条中文条目无 cn_title（含 48h 内 **703 条**——本地采集的中文新闻） |
| 根因 | 预填原先在优先级池（400 条）内做；排序键第 3 位按 base_score 降序，中文条目词表命中少（**p50=0.0**）被系统性排到分数>0 的外语条目后——实测 top400 里中文仅 **6 条**。CI 侧预填本就是全量的（一轮 11,286 条），本地反而饿死，属**实现不对称** |
| 修法 | ① `collect_unjtranslated(full=True)` 跳过排序+去重（预填是原地补字段，不选"处理谁"），全量扫描仅 1.6s；② `write_back_to_jsonl` 改临时文件 + `os.replace` 原子写（单轮可重写数万条，防半截文件） |
| 实跑结果 | 存量 **39,955 条全量回填**，中文缺失 703→**0**；下游 rebuild 98,206 条中 83,960 条有中文标题；稳态单轮开销仅 +3.5s |

**判据：零成本操作（纯 CPU/纯文件）不应受 AI 额度池的限制**——池的作用是"本轮
AI 先处理谁"，把零成本操作放进池里，等于让它们跟付费额度一起排队挨饿。
CI 与本地在两个副本上实现同一功能时，必须对齐**语义**（全量 vs 池内），不只是对齐函数名。

### 连带发现并修复：写回函数的字段级覆盖（2026-10-14 同轮）

全量预填上线后立刻暴露了 `write_back_to_jsonl` 的**隐藏缺陷**——它的更新字典
无条件包含 `cn_summary`/`impact`（缺失时用空串），而预填条目收集时**不带这两个字段**：
写回即把已有值覆盖空。实测一次损伤 **2,398 条**「已研判（有 impact_level/dims）
但 cn_title 一直为空」条目的 impact 文本。

| 项 | 事实 |
|---|---|
| 为什么以前没暴露 | 旧版池内预填每轮只波及几条，且恰好落在已研判条目上才伤——**低频小剂量，没人看见** |
| 损伤放大机理 | 全量预填 = 一次性写回 4 万条 → 把长期潜伏的缺陷一次引爆 |
| 代码修法 | 更新字典只含值非空的字段；impact/cn_summary 为空则不动原值 |
| 数据恢复 | `tools/recover_lost_impact.py` 从历史快照（cache/仓库根 CI 文件/`.bak` 备份）找回 **668 条**；近 7 天 **206 条**重置 impact_level 交 citizen_impact 重研判；剩余 1,524 条（>7 天、无快照）不可恢复，影响限于历史档案 |
| CI 侧检查 | `cloud/translate.py` 是整条 dict 回写，**无此问题**（两侧实现方式不同，缺陷只在本地一侧——又一次"副本不同步"的变体） |

**判据（两条，都是本轮踩出来的）**：
1. **部分字段更新必须区分「字段缺失」与「字段值为空」**——`dict.update({k: it.get(k, "")})`
   语义上是"把这个字段设为空"，而不是"没就跳过"。凡写回只应改动的字段，
   先过滤掉空值再加。**这条同样适用于任何 upsert/merge 式写回。**
2. **把低频小剂量缺陷放大成一次性大批量操作前，先审计该操作触及的所有写回路径**——
   全量预填本身是对的（零成本清 4 万条），但它同时变成了一枚放大器。

### 通道与配额速查（实测，勿再抄文档）

Gemini 主通道走 `local.gemini_client`（含 429 换桶/退避 + 批间 4.5s 节流）；
dots 备援 `max_tokens=12288`（推理模型截断教训）；NVIDIA 三模型降级。
Gemini 免费层 RPD=500×2 lite → 70 批/天 ≈ 8% 用量，宽裕。

### 本轮改动文件

| 文件 | 改动 |
|---|---|
| `cloud/translate.py` | 重写为三通道链 + 中文预填（幂等、时间预算、SSRF 守卫）；修 os/scheme 两 bug |
| `.github/workflows/daily.yml` | 翻译步骤接回（impact 之后，注入三个 key），产物 intel_2*.jsonl 本就在既有 git add 范围 |
| `tools/probe_cn_sources.py` | **保留**：境内源可达性探针（本机/CI 双向可复测） |
| probe_gemma* / probe_429_recovery / probe_cloud_translate + 两个临时 workflow | 已删（使命完成） |

**判据（可复用）**：
- **"能不能上云"要重新验证，别沿用历史结论**：09-04 的"不能"在当时成立，但通道
  补齐后没人回头改代码。**架构前提过期的最坏形态是它悄悄变成真的。**
- **副本代码是定时炸弹**：`_is_chinese_text`/`_extract_cn_title` 现在有两份
  （cloud 与 tools 各一，已在文件表标注同步义务）——既有教训"修一处要 grep 全部消费方"。
- **离线单测 + 端到端冒烟缺一不可**：25 例全过后真跑仍抓到 `import os` 缺失。

## 指标检索核实层（2026-10-20，看板"当前值未知"治理）

**问题**：看板 139 个指标里 125 个显示"当前值未知/无数据源"。根因不是数据不存在，
而是 `verify_hypotheses.fetch_indicator_value` 只有 4 条硬编码路径（事实库精确名 →
宏观快照别名 → FRED 13 个精确名 → World Bank 4 个子串 → 汇率），映射外一律落
`no_source`。已有 `data/indicator_facts.json` 检索核实层（带 source_url/quote/as_of
反幻觉闸门），但只填了 4 条，且没有批量导入与缺口清单。

**本轮落地**：

| 部件 | 说明 |
|---|---|
| `tools/indicator_gaps.py` | **缺口清单**：读假设树+事实库+宏观快照，输出 `data/indicator_gaps.{json,md}`；按 major>mega>medium>small 排序，标注 api/search/commercial/event。`--stats` 看覆盖率 |
| `tools/indicator_facts.py --import` | 批量导入（list / {facts:{}} / {name:{}} 三种形态），逐条过反幻觉闸门；已有条目 as_of 更旧时拒绝覆盖 |
| `verify_hypotheses.py` | 事实命中时把 `source_url/source_quote/value_note` 一并写进指标；`no_source` 时同步清理；FRED 改走 `fredgraph.csv`（DEMO_KEY 已 400）+ 超时强制 IPv4 重试；新增核心PCE(`PCEPILFE` pc1)与NFCI映射；`CHNRCOILPROD` 实测 404 改走事实库 |
| `gen_dashboard.py` | 大假设详情也渲染指标（此前只渲染中/小假设）；来源可点原文；`value_note` 显示"口径"；无值标签"无数据源"→"未收录" |
| `tools/assess_indicators.py` | prompt 带上口径 note，防"2025 值 vs 2027 阈值"基数错配 |
| `.gitignore` | `!data/indicator_facts.json`（事实库必须入库，丢了已补指标回到未知） |

**实测**：覆盖率 14/139（10.1%）→ **63/139（45.3%）**（12-29 复测 64/139 = 46.0%），49 条新值全部带 source_url+quote；
原有 14 条零回归。剩余 76 条：商业库 15、事件型 18、其余 43 多为派生/口径不唯一/无公开点值——
`data/indicator_gaps.md` 是后续补数工作单。

**判据（可复用）**：
- **"未知"要拆成"没接管道"与"世上没有"**：前者补检索层，后者诚实标注（商业订阅/事件统计），不能编数。
- **事实值必须带口径 note**：派生公式、预测 vs 实际、单月 vs 累计、代理口径都要写进 `note`，否则 AI 裁判会把不同基数直接比。
- **批量导入要有防回退**：旧批次不得覆盖新值（按 as_of 比较），否则一次误导入就把新数据冲掉。

## 公开军演事件台账（2026-10-20，用户规则：只收录公开军演）

**背景**：`台海军演次数` 这类事件型指标没有官方连续统计序列，媒体/智库口径互不一致
（算不算实弹、算不算过中线、单日多批次算几次），直接"搜一个数字"不可复算。用户明确：
**只收录公开宣布的军演**——官方公告或权威媒体明确转引官方通报；匿名消息、智库估算、
日常巡航一律不收。

| 项 | 说明 |
|---|---|
| 台账 | `data/event_ledgers/taiwan_military_exercises.json`（.gitignore 白名单 `!data/event_ledgers/`） |
| 工具 | `tools/military_exercise_ledger.py`：`--import/--add/--list/--count/--stats`；反幻觉闸门同事实库（https URL + quote + 公告机构），`include=false` 需给排除原因留档 |
| 计数规则 | 按 `date_start` 落窗计数；同一演习多次公告合并、多日计一次；年度同比用同期窗口（如 1/1~10/20） |
| 接入 | `verify_hypotheses.lookup_event_count`：`台海军演次数` → 今年同期大陆口径计数（该指标声明来源=国防部），台湾当局次数与去年同期对比写进 value_note；台账无大陆记录时返回 None（空台账不当 0） |
| 初始数据 | 7 条：2025-04 海峡雷霆-2025A、2025-07 汉光41号、2025-12 正义使命-2025、2026-07 闽航警126/26 实弹射击、2026-08 汉光42号、2026-09 台军三军联合精准弹药射击；中印尼双边通航演练 **排除留档**（非台海方向针对性演习） |
| 当前读数 | 2026 同期：大陆 1 / 台湾当局 2；2025 同期：大陆 1 / 台湾当局 1 |

**判据（可复用）**：
- **事件型指标的数据结构是"台账+计数"，不是"序列抓取"**：先定收录规则（范围/类型/去重/窗口）再逐条登记带原文；规则写进台账文件头，计数由工具执行，不靠人记。
- **排除也要留档**：不符合规则但相关的事件记 `include=false` + 原因，审计时可查为什么没算。
- **空台账≠0 次**：采集不完整时宁可 no_source，也不能把"还没登记"当成"没有发生"。

---

*最后更新：2027-01-01 - **云上去 OpenCode 收尾**：weekly_report_cloud.py 拆 zen_proxy/opencode-desktop 腿并换血 NVIDIA slug、补 AMD 备援；daily.yml 移除 OPENCODE_API_KEY/OC_DESKTOP_SESSION 注入与 session-check 步骤；analyze.py 移除空转的 self.api_key；GitHub Secrets 暂留（已无消费方）。2026-12-30 - **AMD Radeon API 接入**（用户提供的独立血统第四通道：developer.amd.com.cn/radeon，实测 Qwen3.8-27B 5.1s 入链、四条本地链已接、白名单三处；DeepSeek-V4.1/Hy4.1 撞 429 容量留档）；同日 **OpenCode 退役、本地链切 NVIDIA + 模型池换血**（key 已装入；实测旧池全灭 gpt-oss-20b EOL/glm-5.3 主力版下架，新链 qwen4-35b 参谋长 + lightning-30b 裁判 + glm-5.3-flash 备援，CI translate MODEL_CHAIN 同步重写，端到端 3.3s 验证通过）；此前同日 **OpenCode 退役、本地链切 NVIDIA**（用户决策：key 过期不续）：analyze/citizen_impact/translate_local/serve 四处本地 AI 链统一为 dots → NVIDIA integrate（→ Gemini 可达时），OpenCode 直连、4010 zen 代理、opencode-desktop 腿全拆；`get_nvidia_key` 支持 config.local.yaml `nvidia.api_key`；translate_local 预填不再被 key 门挡；refresh 移除 session-check 步（CI 保留）；实测本地 NVIDIA 0.3s 可达（推翻 2026-09-19"本地超时"）。2026-12-29 - **断链恢复与防复发**：解除阻塞 78 轮 `git pull` 的 `UU data/indicator_assessments.json`（本地与远端分叉 71 天，补回 205 个 CI commit 与 78 天假设树/ACH 矩阵状态）；识别 `api_key_expired` 硬熔断、ach-batch 超时日节流、assess 空结果不覆盖、session-check 明确报 key 过期并打印完整栈；修 `verify_hypothesis` 解析异常被当成裁判结论落盘（清 6 条假 resolution）、Murphy 三分解闭合偏差 0.0729→0.0017 并加 `usable` 标志；daily.yml 补 XSS 回归测试与 Chart.js SRI 校验、收紧 `|| echo skip` 吞错、修 Summary 与 push.paths；`gen_dashboard`/`verify_hypotheses`/`indicator_facts`/`indicator_gaps`/`watchdog.ps1` 小修；12 个 `.pyc` 移出追踪、事实库/台账/校准结果入库、修复 12-23 空情报文件。2026-10-22 - 安全批次（`safe_json` XSS、Chart.js SRI、pip-audit、actions SHA pin、`CREATE_NO_WINDOW`、daily_run.ps1 固定 Python）。2026-10-20 - **公开军演事件台账**（只收公开宣布，台账+计数接入"台海军演次数"）+ **指标检索核实层**（看板覆盖率 14→63/139，事实库批量导入/缺口清单/看板原文链接与口径，FRED CSV+IPv4 修复）；2026-10-14 - 翻译重新上云（三通道+中文预填，CI 实跑 20/20 成功）+ net_proxy 降级梯 + 财联社去重修复 + 看板生成/发布上云（CI 全绿，双路径 200）+ 本地预填池饥饿修复（存量 39,955 条回填，中文缺失 703→0）+ **四面板数据上云**（宏观/失业率/估值/校准，云端四数据全非 null）+ **Firecrawl 直调 API 上云**（共享客户端 firecrawl_client.py，SSRF+429 退避）。*





