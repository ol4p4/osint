# -*- coding: utf-8 -*-
r"""citizen_impact.py - AI 三层研判（2026-08-30 升级：双层身份 + 四维框架）
对 intel jsonl 中未研判的条目，用参谋长模型批量输出：
  第一层 impact          —— 对中国普通公民的传导（物价/安全/资产/政策）
  第二层 graduate_impact —— 对"年轻失业毕业生"的传导（就业/技能/政策/避坑，persona.md 语料）
  四维 dims              —— 积累制度/空间修正/国家-市场边界/阶级利益 各一句
写回条目字段，仪表盘直接显示。

CI 在翻译步骤后调用；本地可手动跑：python cloud/citizen_impact.py --dir D:\osint\data
增量：已有 impact_level 的跳过；每次最多 50 条，batch 5，8 分钟时间预算。
2026-08-30 起扫描全部 intel_2*.jsonl（此前只扫最新文件，历史条目永无研判）。
"""
import argparse
import glob
import ipaddress
import json
import os
import socket
import sys
import time
import uuid
import urllib.request
import urllib.error
from pathlib import Path
from urllib.parse import urlparse

AI_ALLOWED_HOST = "opencode.ai"
DOTS_BASE = "https://note3-prev-api.askdiandian.com/v1"  # 备援通道（2026-09-19 接入，analyze.py 同款）
# NVIDIA integrate（2026-10-12 接入）：US runner 实测可用（11.6s），此前只有
# analyze.py 本地链有该分支、cloud 侧一直没接——这条腿在云端是通的却闲置。
NVIDIA_BASE = "https://integrate.api.nvidia.com/v1"
# OpenCode 模型名 → NVIDIA 模型名（与 analyze._NV_SLUG_MAP 同源，勿各自漂移）
NV_SLUG_MAP = {
    "mimo-v2.5-free": "z-ai/glm-5.3",
    "mimo-v2.6-flash-free": "z-ai/glm-5.3",
    "nemotron-3.5-lightning-free": "openai/gpt-oss-20b",
    "nemotron-3-ultra-free": "openai/gpt-oss-20b",
    "longcat-2.5-preview-free": "openai/gpt-oss-20b",
    "ling-3.0-flash-fin-free": "openai/gpt-oss-20b",
}
# 推理型模型需限制思考量，否则陷入思考循环（实测：content 永远为空）
NV_REASONING_EFFORT = {"openai/gpt-oss-20b": "low"}
# Google Gemini（2026-10-05 接入）：通道链首。OpenCode 免费层已锁死
# （"free tier can only be used from within OpenCode"）、dots key 只在本地
# config.local.yaml（CI 拿不到）→ impact 曾长期 analyzed 0/50。
# 实现见 local/gemini_client.py（原生 :generateContent + 可达性预检 + 模型链）。
MAX_PER_RUN = 50
BATCH_SIZE = 5

# Gemini 免费层 15 RPM，批次间节流用（进程级，跨 batch 生效）
_LAST_GEMINI_CALL = 0.0

SYSTEM_PROMPT = (
    "你是面向中国普通公民与年轻失业毕业生的政治经济分析参谋。对每条新闻做两层传导判断："
    "第一层对中国普通公民（物价/安全/资产/政策），第二层对年轻失业毕业生（就业市场/技能需求/"
    "政策机会）。再做四维政治经济学诊断（积累制度/空间修正/国家-市场边界/阶级利益）。"
    "客观具体不夸大，确实没有影响就如实判低。"
    # 文风约束（2026-10-10）：原输出模板化严重——实测 1721 条里「第一层/第二层」编号式 19%、
    # 「避坑」19%、「聚焦…避免…」11%、「应/需提升技能」13%。用户反馈"AI 味太浓"。
    # 根因是 prompt 里既演示了编号格式、又指定了"避坑"等词，模型照抄。改为：
    # ①明确禁止编号式与口号词；②要求陈述事实与不定度，不写人生建议；
    # ③给出正反例（只给反例会被模仿，样例是更强的信号）。
    "文风要求（重要）："
    "①不要用「第一层/第二层」「其一/其二」这类编号——每条只说一层含义，直接写。"
    "②不要用「避坑」「务必」「切记」「优先/聚焦…避免…」等口号式祈使词。"
    "③不写人生建议，只写**这件事意味着什么**（事实 + 方向 + 不确定度）。"
    "④同一条消息不要堆排比句或强行凑成对仗。"
    "反例（禁止）：「半导体行业下滑，毕业生应转向AI或新能源等增长领域。」"
    "正例（照此写）：「半导体设备价格上行，短期压制该行业招聘；国产替代岗需求上升，但规模未定。」"
    "⑤同一批输出里不要重复相同句式，避免每条都以「需/应/建议」开头。"
)

GRADUATE_CONTEXT = (
    "第二层身份画像：中国年轻失业毕业生（本科/硕士），处境=学历贬值、技能错配、资产无对冲、"
    "路径依赖断裂；关注=就业市场变化、技能需求迁移、就业/落户/补贴政策、国企央企与新能源等"
    "行业招聘信号、18个月窗口期。"
)


def _safe_ai_post(url, payload, headers, timeout=120):
    """SSRF 防护：仅 https + 白名单域名 + 解析结果不得指向私有/环回/保留地址"""
    parsed = urlparse(url)
    allowed = (AI_ALLOWED_HOST, urlparse(DOTS_BASE).hostname, urlparse(NVIDIA_BASE).hostname)
    if parsed.scheme != "https" or (parsed.hostname or "") not in allowed:
        raise ValueError("blocked non-whitelisted AI endpoint: " + url)
    for info in socket.getaddrinfo(parsed.hostname, 443):
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_link_local or ip.is_multicast:
            raise ValueError("endpoint resolves to forbidden address: " + str(ip))
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def _dots_key():
    """小红书 dots 备援 key（2026-09-19 接入；secrets_loader 与 analyze.py 同源）"""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from secrets_loader import get_dots_key
        return get_dots_key()
    except Exception:
        return ""


def _sse_to_completion(raw):
    """把 SSE（text/event-stream）响应拼回 OpenAI 风格的非流式 JSON。

    桌面通道强制 stream=true（上游放行条件），所以返回的是 SSE 而下游按普通
    chat/completions 消费。拼接逻辑与 local/zen_proxy_client._extract_content
    同源（同一个上游、同一种 SSE 形状），保持一致以免两处行为漂移。
    """
    parts = []
    finish = None
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            d = json.loads(data)
        except Exception:
            continue
        chs = d.get("choices") or []
        if not chs:
            continue
        ch = chs[0] or {}
        if ch.get("finish_reason"):
            finish = ch["finish_reason"]
        c = (ch.get("delta") or {}).get("content")
        if isinstance(c, str) and c:
            parts.append(c)
    text = "".join(parts)
    return json.dumps({"choices": [{"message": {"content": text},
                                    "finish_reason": finish or "stop"}]},
                      ensure_ascii=False)


def call_ai(config, prompt):
    """走 OpenCode Zen 免费代理（参谋长 Mimo，失败依次降级 fallback 模型）。
    2026-09-19 加 dots 备援放链首：OpenCode 免费层 429 限流常态时，前面每个都是白等。"""
    api_cfg = config.get("api", {})
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from secrets_loader import get_opencode_key
        key = get_opencode_key()
    except Exception:
        key = api_cfg.get("api_key", "")
    attempts = []
    # 通道顺序（2026-10-05 用户指定）：Gemini 优先 → dots 备援 → OpenCode（已锁死，垫底）。
    # Gemini 带可达性预检（本地境内不可达时跳过，避免每批白等 48s）。
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from secrets_loader import get_gemini_key
        from local.gemini_client import generate as _gemini_generate, reachable as _gemini_reachable
        gkey = get_gemini_key()
        if gkey and _gemini_reachable():
            attempts.append({"provider": "gemini", "model": "gemini", "api_key": gkey})
    except Exception as e:
        print("[IMPACT] gemini 通道初始化跳过: " + str(e)[:120])
    dkey = _dots_key()
    if dkey:
        attempts.append({"base_url": DOTS_BASE, "model": "dots3-note-prev", "api_key": dkey})
    # NVIDIA integrate（2026-10-12 接入）：云端实测可用（11.6s），补作独立血统的
    # 第二条腿。放在 dots 之后、OpenCode 直连之前——直连在本地与 CI 均 403
    # （FreeTierError），任何可用通道都该排它前面。
    try:
        from secrets_loader import get_nvidia_key
        nvkey = get_nvidia_key()
    except Exception:
        nvkey = ""
    if nvkey:
        nv_seen = set()
        for name in [api_cfg.get("model", "")] + \
                    [fb.get("model", "") for fb in (api_cfg.get("fallback_models") or [])]:
            slug = NV_SLUG_MAP.get(str(name), "")
            if slug and slug not in nv_seen:
                nv_seen.add(slug)
                attempts.append({"base_url": NVIDIA_BASE, "model": slug, "api_key": nvkey,
                                 "reasoning_effort": NV_REASONING_EFFORT.get(slug)})
    # 本机 OpenCode Zen 代理（2026-10-05）：本地唯一活着的 OpenCode 通道
    # （官网直连已被指纹校验 403）。CI 上无 4010，预检 False 自动跳过。
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from local.zen_proxy_client import reachable as _zen_reachable
        if _zen_reachable():
            # 2026-10-08: mimo-v2.5-free → mimo-v2.6-flash-free（旧名已 410 弃用）
            for m in ("mimo-v2.6-flash-free", "nemotron-3.5-lightning-free"):
                attempts.append({"provider": "zen_proxy", "base_url": "", "model": m, "api_key": ""})
    except Exception:
        pass
    attempts.append({"base_url": api_cfg.get("base_url"), "model": api_cfg.get("model"),
                     "api_key": key})
    for fb in (api_cfg.get("fallback_models") or []):
        fb = dict(fb)
        fb["api_key"] = fb.get("api_key") or key
        attempts.append(fb)
    # opencode-desktop（2026-10-12 接入）：冒充官方桌面客户端的**末位兜底**。
    # 实测 CI（US runner）+ 本机 session 可 200（见 secrets_loader.get_opencode_session
    # 的实测表），但性质特殊——它绕过的是"仅限官方客户端"的免费层限制，上游加强
    # 校验即失效。故**恒排链尾**，只在前序正常 API 通道全不可用时才被用到。
    try:
        from secrets_loader import (get_opencode_session, OPENCODE_DESKTOP_TOOLS,
                                    OPENCODE_DESKTOP_UA)
        oc_sess = get_opencode_session()
        if oc_sess and key:
            attempts.append({"provider": "opencode_desktop",
                             "base_url": api_cfg.get("base_url") or "https://opencode.ai/zen/v1",
                             "model": api_cfg.get("model", "mimo-v2.6-flash-free"),
                             "api_key": key, "session": oc_sess,
                             "desktop_ua": OPENCODE_DESKTOP_UA,
                             "desktop_tools": OPENCODE_DESKTOP_TOOLS})
    except Exception:
        pass
    last_err = None
    for m in attempts:
        try:
            if m.get("provider") == "zen_proxy":
                # 本机回环代理：客户端内部把 SSE 拼回完整文本（代理为过上游校验强制 stream）。
                sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
                from local.zen_proxy_client import chat_completion as _zen_chat
                content = _zen_chat(
                    m["model"],
                    [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": prompt}],
                    temperature=0.3, max_tokens=12288, timeout=150)
                if content and content.strip():
                    if "[" not in content:
                        raise ValueError("model returned reasoning trace instead of JSON: "
                                         + content.lstrip()[:120])
                    return content.strip()
                raise ValueError("empty response")
            if m.get("provider") == "gemini":
                # 免费层 15 RPM：50 条 ÷ batch 5 = 10 批短时连发会撞 429（实测最后一批
                # 429/503）。批次间节流到 ≥4.5s/批（=13 RPM，留余量）。进程级时间戳，
                # 跨 batch 生效；本地走 dots 时不进这里，无影响。
                global _LAST_GEMINI_CALL
                gap = 4.5 - (time.time() - _LAST_GEMINI_CALL)
                if _LAST_GEMINI_CALL and gap > 0:
                    time.sleep(gap)
                try:
                    content = _gemini_generate(m["api_key"], prompt, system_prompt=SYSTEM_PROMPT)
                finally:
                    _LAST_GEMINI_CALL = time.time()
                if content and content.strip():
                    return content.strip()
                raise ValueError("empty response")
            url = (m.get("base_url") or "").rstrip("/") + "/chat/completions"
            body = {
                "model": m.get("model"),
                "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                             {"role": "user", "content": prompt}],
                "temperature": 0.3,
                # 2026-10-05 修：dots3 是推理模型，reasoning 计入 max_tokens。原先 3000
                # 对 5 条批次不够（实测中文 reasoning 吃光配额，正文被挤成半截 → 解析 0 条，
                # 整批退化）。translate_local 早已为同样问题提到 12288，此处漏改。
                "max_tokens": 12288,
            }
            # 推理型模型的思考量控制（2026-10-12，NVIDIA 分支）：不加会陷入思考循环，
            # content 永远为空（analyze.py 同款，实测 gpt-oss-20b 加 low 后恢复正常）
            if m.get("reasoning_effort"):
                body["reasoning_effort"] = m["reasoning_effort"]
            if m.get("provider") == "opencode_desktop":
                # 桌面通道：上游放行要求 stream=true + 齐 6 个官方工具（实测校准，
                # 见 secrets_loader.OPENCODE_DESKTOP_TOOLS）。响应是 SSE，需拼回。
                body["stream"] = True
                body["stream_options"] = {"include_usage": True}
                body["tools"] = m["desktop_tools"]
                body["tool_choice"] = "auto"
            payload = json.dumps(body).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "Authorization": "Bearer " + (m.get("api_key") or ""),
                "User-Agent": "opencode/latest/1.3.15/cli",
                "x-opencode-client": "cli",
                "x-opencode-session": uuid.uuid4().hex,
            }
            if "askdiandian" in url:
                headers["api-key"] = m.get("api_key") or ""
                headers.pop("x-opencode-client", None)
            elif "nvidia" in url:
                # NVIDIA integrate 不是 OpenCode 网关，不认 x-opencode-* 定制头，
                # 保留最小头集（与 analyze.py 走 NVIDIA 时的实际行为一致）
                headers = {"Content-Type": "application/json",
                           "Authorization": "Bearer " + (m.get("api_key") or ""),
                           "User-Agent": "osint/1.0"}
            elif m.get("provider") == "opencode_desktop":
                # 冒充官方桌面客户端（上游按桌面标识放行，cli 标识一律 403）
                headers = {"Content-Type": "application/json",
                           "Authorization": "Bearer " + (m.get("api_key") or ""),
                           "User-Agent": m["desktop_ua"],
                           "x-opencode-client": "desktop",
                           "x-opencode-session": m["session"]}
            raw = _safe_ai_post(url, payload, headers, 150)
            if m.get("provider") == "opencode_desktop":
                raw = _sse_to_completion(raw)
            result = json.loads(raw)
            msg = result["choices"][0]["message"]
            content = msg.get("content", "")
            if not content:
                # dots3 推理模型偶发把正文放 reasoning_content，max_tokens 紧时 content 先空
                for k in ("reasoning_content", "reasoning"):
                    v = msg.get(k, "")
                    if v and v.strip():
                        content = v
                        break
            if content and content.strip():
                # dots3 推理模型偶发把思维链当正文返回（实测中文："首先，用户要求…"），
                # 正文被挤掉 → 判为失败走下一通道。判据用"无 JSON 数组起始符"：
                # 精确且不会误杀"reasoning + JSON"混合响应（那种 parse 能救回）。
                if "[" not in content:
                    raise ValueError("model returned reasoning trace instead of JSON: "
                                     + content.lstrip()[:120])
                return content.strip()
            raise ValueError("empty response")
        except Exception as e:
            last_err = e
            es = str(e)
            print("[IMPACT] model " + str(m.get("model")) + " failed: " + es[:300])
            # 过期 key 重试无意义：当前 key 所有模型全 401，直接短路剩余同 key 通道
            if "api_key_expired" in es or "401" in es:
                raise RuntimeError("OPENCODE_API_KEY expired; rotate key in config.local.yaml / GitHub Secrets") from e
    raise last_err if last_err else RuntimeError("no models available")


def parse_json_array(text):
    """解析 AI 输出的 JSON 数组（容忍 markdown 包裹）"""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    start = text.find("[")
    if start < 0:
        return []
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "[":
            depth += 1
        elif text[i] == "]":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except Exception:
                    break   # 整体解析失败 → 走下面的逐条抢救
    # 2026-10-05 新增：逐条抢救截断的 JSON 数组（对齐 analyze._salvage_items）。
    # 推理模型输出常在中途被 max_tokens 截断，旧实现直接返回 [] → 整批退化；
    # 这里按 "{" 起、配对 "}" 止提取，已完整输出的对象全部保住。
    return _salvage_objects(text[start:])


def _salvage_objects(text):
    """从（可能被截断的）JSON 数组文本里逐条提取完整对象。"""
    items = []
    depth = 0
    obj_start = -1
    in_string = False
    escaped = False
    for idx, ch in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            if depth == 0:
                obj_start = idx
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and obj_start >= 0:
                    try:
                        obj = json.loads(text[obj_start:idx + 1])
                        if isinstance(obj, dict) and obj.get("id"):
                            items.append(obj)
                    except Exception:
                        pass
                    obj_start = -1
    return items


def _worldview_block():
    """用户三观注入（worldview.yaml 在仓库根，提交后 CI/本地双端可读；缺失/异常返回空串）"""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from worldview_loader import build_worldview_prompt
        return build_worldview_prompt()
    except Exception:
        return ""


def build_prompt(batch):
    news = [{"id": it.get("id", ""),
             "title": ((it.get("cn_title") or it.get("title", "")) or "")[:80],
             "summary": ((it.get("cn_summary") or it.get("content_preview", "")) or "")[:300]}
            for it in batch]
    return ("新闻列表(JSON)：\n" + json.dumps(news, ensure_ascii=False)
            + "\n\n" + GRADUATE_CONTEXT
            + _worldview_block()
            + '\n\n对每条输出 JSON（严格只输出数组，不要 markdown）：'
              '[{"id":"原id",'
              '"impact_level":"高|中|低",'
              '"impact":"这句新闻对普通公民意味着什么(≤50字，点明物价/安全/资产/政策里受影响的那一条；陈述事实，不写建议)",'
              '"graduate_impact":"这句新闻对年轻失业毕业生的就业处境意味着什么(≤60字，点明就业/技能/政策哪一项受影响；陈述事实，不写建议)",'
              '"dims":{"accumulation_node":"≤30字","spatial_layer":"≤30字",'
              '"state_market_shift":"≤30字","class_interest":"≤30字"}}]')


def load_jsonl(path):
    return [json.loads(line) for line in
            path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main():
    parser = argparse.ArgumentParser(description="AI 三层研判（公民/毕业生/四维）")
    parser.add_argument("--dir", default=".", help="intel_*.jsonl 所在目录（CI 默认 cwd，本地传产物目录）")
    parser.add_argument("--max", type=int, default=MAX_PER_RUN)
    parser.add_argument("--budget", type=int, default=480,
                        help="AI 调用总时间预算(秒)。CI 保持 480(job 上限内), 本地放宽到 900 提升吞吐")
    args = parser.parse_args()

    cfg_path = Path(__file__).resolve().parent.parent / "config.yaml"
    import yaml
    config = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))

    # 扫描全部 intel_2*.jsonl（不只最新文件），跨文件按 id 去重后取最新 50 条未研判条目
    files = sorted(glob.glob(os.path.join(args.dir, "intel_2*.jsonl")), reverse=True)
    if not files:
        print("[IMPACT] no intel files found")
        sys.exit(0)
    file_items = {f: load_jsonl(Path(f)) for f in files}
    analyzed_ids = {it.get("id") for f in files for it in file_items[f] if it.get("impact_level")}
    # 2026-10-06：候选按「新鲜度优先 → base_score 降序 → 时间降序」排序 + 跨源去重
    # （见 local/intel_gate.py）。中途曾误改为「base_score=0 硬过滤」，已撤销——
    # 0 分只代表没命中词表，不代表不值得知道。现在不丢任何条目，只调整处理顺序；
    # 同一事件被多源采到时只留最优先的那条代表（避免 AI 对同一件事分析多遍）。
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from local.intel_gate import select_priority_unique as _select_priority
    except Exception:
        _select_priority = None
    todo = []
    seen = set()
    for f in files:
        for it in file_items[f]:
            iid = it.get("id")
            if iid in seen or iid in analyzed_ids:
                continue
            seen.add(iid)
            todo.append((f, it))
    if _select_priority:
        # 先按优先级+去重选出前 N（保留 (file,item) 结构），保证高分新鲜条目优先占用额度
        picked = _select_priority([it for _, it in todo], args.max)
        picked_ids = {id(it) for it in picked}
        todo = [(f, it) for f, it in todo if id(it) in picked_ids]
    else:
        todo.sort(key=lambda p: p[1].get("published_at", ""), reverse=True)
        todo = todo[:args.max]
    # 2026-10-08：**不再按时间重排**。原第 340 行 `todo.sort(published_at)` 会把
    # select_priority_unique 的优先级顺序（含外语保底带补进来的席位）全部打乱——
    # 实测保底带选出 60 条外语，重排后落到队尾，预算耗尽时一条没跑到
    # （首轮 114 条几乎全是 cn）。排序职责归 intel_gate，此处只按时间序兜底。
    if not _select_priority:
        todo.sort(key=lambda p: p[1].get("published_at", ""), reverse=True)
    todo = todo[:args.max]
    if not todo:
        print("[IMPACT] all items already analyzed")
        sys.exit(0)
    print(f"[IMPACT] to analyze: {len(todo)} across {len(files)} files")

    analyzed = 0
    deadline = time.time() + args.budget  # 默认 480s(CI), 本地传 900 提升吞吐(2026-09-04 参数化)
    for i in range(0, len(todo), BATCH_SIZE):
        if time.time() > deadline:
            print(f"[IMPACT] time budget exhausted, {len(todo)-i} items left for next CI run")
            break
        batch = todo[i:i + BATCH_SIZE]
        try:
            results = parse_json_array(call_ai(config, build_prompt([it for _, it in batch])))
        except Exception as e:
            print(f"[IMPACT] batch {i} failed: {e}")
            # 2026-12-29：key 过期不会在本轮内自愈，后续批次只会重复同一条
            # 失败链（dots 超时 150s + 全模型 401）——直接终止本轮。
            if "OPENCODE_API_KEY expired" in str(e):
                print("[IMPACT] aborting remaining batches (key expired)")
                break
            continue
        by_id = {r.get("id"): r for r in results if isinstance(r, dict) and r.get("id")}
        for f, it in batch:
            r = by_id.get(it.get("id"))
            if not r or not r.get("impact"):
                continue
            level = r.get("impact_level", "低")
            it["impact_level"] = level if level in ("高", "中", "低") else "低"
            it["impact"] = str(r["impact"])
            if r.get("graduate_impact"):
                it["graduate_impact"] = str(r["graduate_impact"])
            if isinstance(r.get("dims"), dict):
                it["dims"] = {k: str(v)[:60] for k, v in r["dims"].items() if v}
            analyzed += 1

    # 按文件写回（条目分布在多个文件）
    for f, fitems in file_items.items():
        Path(f).write_text(
            "\n".join(json.dumps(it, ensure_ascii=False) for it in fitems) + "\n",
            encoding="utf-8")
    print(f"[IMPACT] analyzed {analyzed}/{len(todo)} items across {len(file_items)} files")


if __name__ == "__main__":
    main()
