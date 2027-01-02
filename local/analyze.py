#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Local Staff Officer - AI Deep Analysis Engine"""

import json, os, re, sys, yaml
from pathlib import Path
from typing import List, Dict, Any
from dataclasses import dataclass, asdict
import urllib.request, urllib.error

AI_ALLOWED_HOST = "opencode.ai"
# AI 通道白名单（2026-09-17 多通道备援）：
#   1. OpenCode（默认）——免费层已加客户端指纹校验，非官方客户端 403，靠熔断器跳过
#   2. NVIDIA integrate——本地 key，gpt-oss-20b（+reasoning_effort=low）/ glm-5.3
#   3. 小红书 dots——note3-prev-api.askdiandian.com（双通道备援，实测 1s 响应）
# OpenRouter 已移除（免费层日限 10 次请求）
AI_ALLOWED_HOSTS = {"opencode.ai", "integrate.api.nvidia.com", "note3-prev-api.askdiandian.com",
                    "developer.amd.com.cn"}   # AMD Radeon API（2026-12-30 用户接入）
NVIDIA_BASE = "https://integrate.api.nvidia.com/v1"
DOTS_BASE = "https://note3-prev-api.askdiandian.com/v1"
AMD_BASE = "https://developer.amd.com.cn/radeon/api/v1"   # AMD Radeon API（2026-12-30 接入）
# 本机 OpenCode Zen 代理（127.0.0.1:4010，E:\OpenCode\zen-proxy.py）。
# 2026-10-05：OpenCode 免费层对非官方客户端全线 403 后，本机代理用官方桌面
# 凭据转发，是"OpenCode 通道"在本地唯一活着的形态。**不走 _safe_ai_post**
# （那个守卫只允许 https + 外域白名单，与回环目标方向相反）；客户端自带
# 收窄守卫（见 local/zen_proxy_client.py）。CI 上无 4010，预检自动跳过。
ZEN_PROXY_BASE = "http://127.0.0.1:4010/v1"

# config 模型名 → NVIDIA integrate 模型名（2026-12-30 按实测模型池重写）。
# 2026-12-30 实测：旧池全灭——gpt-oss-20b EOL(410, 2026-11-18)、z-ai/glm-5.3 主力版
# 与 llama-3.2-11b 均已下架；新池可用聊天模型仅 qwen4-35b(1.1s) /
# nemotron-3.5-lightning-30b(8s) / glm-5.3-flash(2.4s，2026-10-18 bench 的 115s 已不成立)。
# 角色：qwen4=参谋长主笔（最快，中文质量好）；lightning-30b=裁判（nemotron 血统传承，
# 接受 reasoning_effort=low 且 JSON 判定干净）；glm-flash=第三备援。
_NV_SLUG_MAP = {
    "mimo-v2.5-free": "qwen/qwen4-35b-a3b",             # 旧名保留（历史条目/旧配置仍可能引用）
    "mimo-v2.6-flash-free": "qwen/qwen4-35b-a3b",       # 参谋长主笔
    "nemotron-3.5-lightning-free": "nvidia/nemotron-3.5-lightning-30b-a3b",
    "nemotron-3-ultra-free": "nvidia/nemotron-3.5-lightning-30b-a3b",   # 裁判
    "longcat-2.5-preview-free": "z-ai/glm-5.3-flash",   # 第三备援
    "ling-3.0-flash-fin-free": "z-ai/glm-5.3-flash",
}

# 推理型模型的思考量控制（不加会陷入思考循环，content 永远为空）。
# 2026-12-30 实测 qwen4/lightning 均接受 low 且 JSON 判定正常。
_NV_REASONING_EFFORT = {
    "qwen/qwen4-35b-a3b": "low",
    "nvidia/nemotron-3.5-lightning-30b-a3b": "low",
}


def _nv_slug(model_name):
    """OpenCode 模型名映射到 NVIDIA integrate 模型名；未收录返回空串（跳过该备援项）。"""
    return _NV_SLUG_MAP.get(model_name, "")


def _dots_slug(model_name):
    """OpenCode 模型名 → 小红书 dots 模型名（第三通道，2026-09-17 接入）。"""
    return "dots3-note-prev"


# ── 端点熔断器（2026-09-17 卡顿修复）────────────────────────────────
# 背景：OpenCode 免费层 403 + OpenRouter 免费层 429 成为常态，每次调用都要
# 白撞 8 个死端点（每个几秒），整轮裁判因此动辄 10 分钟。熔断后直接跳过。
import time as _time

_DEAD = {}          # (base_url, model) -> 解封时间戳
_LAST_GOOD = [None]  # 最近成功的端点（优先复用）


def _is_dead(key_id):
    until = _DEAD.get(key_id)
    if not until:
        return False
    if _time.time() >= until:
        del _DEAD[key_id]
        return False
    return True


def _mark_dead(key_id, err):
    """按错误类型设熔断时长。

    2026-09-17 调优：超时**不熔断**——NVIDIA glm 端点本身会 43-150s 波动，
    一次超时不代表端点死了（曾因首节超时熔断 10 分钟，导致后续 5 节全部
    circuit-open 跳过，整轮报废）。只有明确的鉴权/不存在错误（403/404）
    才长熔断，限流（429）短熔断。

    2026-09-21 补充：**内容安全拦截的 403 不熔断**——那是 prompt 内容触发的
    （实测 dots 对含敏感内容的批次返 governance.content_safety_input_rejected），
    端点本身健康、换个 prompt 立刻可用。误熔断会把可用通道拉黑 30 分钟，
    放大成整轮失败（本次踩坑：Step2 全程 403 而独立进程同 key 测试全 200）。
    """
    s = str(err)
    if "content_safety" in s or "safety system" in s or "content safety" in s.lower():
        return   # 内容触发，端点健康，不熔断
    if "api_key_expired" in s or "401" in s:
        # 2026-12-29：OpenCode key 过期后每个模型都会连撞 401 并重试两遍，
        # 单轮 100 条白烧数百次请求。过期 key 只能由用户轮换，长熔断。
        _DEAD[key_id] = _time.time() + 21600
    elif "403" in s or "404" in s:
        _DEAD[key_id] = _time.time() + 1800
    elif "429" in s:
        _DEAD[key_id] = _time.time() + 180
    # 超时/空响应/思维链：不熔断，下次调用可重试

def _safe_ai_post(url, payload, headers, timeout=180):
    """SSRF 防护：仅 https + 白名单域名 + 解析结果不得指向私有/环回/保留地址。
    2026-09-12 加固慢速响应硬超时：socket timeout 防不了服务器收下请求后滴字节保活
    （http.client._read_status 每次 read 都有数据到达，180s 永不触发，实测挂死 22 分钟，
    faulthandler 栈定位于 ssl.read）。Windows 无 SIGALRM，改为白名单校验后
    线程 + join 执行请求——超时放弃本次尝试（daemon 孤儿线程自行终结），
    由 _call_api 走模型降级链。"""
    import socket, ipaddress, threading
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "") not in AI_ALLOWED_HOSTS:
        raise ValueError("blocked non-whitelisted AI endpoint: " + url)
    for info in socket.getaddrinfo(parsed.hostname, 443):
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_link_local or ip.is_multicast:
            raise ValueError("endpoint resolves to forbidden address: " + str(ip))
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    box = {}

    def _do():
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                box["raw"] = resp.read().decode("utf-8")
        except Exception as e:
            box["err"] = e

    t = threading.Thread(target=_do, daemon=True)
    t.start()
    t.join(timeout + 15)
    if t.is_alive():
        raise TimeoutError("AI endpoint unresponsive (slow-drip bypassed socket timeout)")
    if "err" in box:
        raise _enrich_http_error(box["err"])
    return box["raw"]


def _enrich_http_error(e):
    """给 HTTPError 补读响应体（2026-10-04）。

    背景：urllib 的 HTTPError.__str__() 只有 "HTTP Error 403: Forbidden"，而真正
    的原因只在响应体里——同样是 403，可能是「鉴权失败」（端点已死，该熔断）、
    「配额耗尽」（该退避）、或「内容安全审查」（端点健康，换 prompt 立刻可用）。
    三者处理方式完全相反，只看状态码必然误判（AGENTS.md 记录过 dots 内容拦截被
    当成端点死亡拉黑 30 分钟的踩坑）。

    analyze.py 的 _call_api 早已在捕获处补读 body，但 translate_local.py 与
    citizen_impact.py 直接调 _safe_ai_post 且**没有**这一步——日志里只留
    "HTTP Error 403: Forbidden" 看不到真实原因。把补读下沉到共用的 _safe_ai_post，
    三个模块一次受益。"""
    if isinstance(e, urllib.error.HTTPError):
        try:
            detail = e.read().decode("utf-8", "replace")[:400]
        except Exception:
            detail = ""
        if detail:
            return RuntimeError("HTTP " + str(e.code) + " " + str(e.reason) + " | " + detail)
    return e

@dataclass
class AnalysisResult:
    intel_id: str
    macro_diagnosis: Dict[str, str]
    structural_implication: str
    personal_action_space: Dict[str, Any]
    knowledge_links: List[str]
    confidence: int
    contradictions: str
    raw_reasoning: str

class MacroAnalyzer:
    def __init__(self, config, persona, knowledge_base):
        self.config = config
        self.persona = persona
        self.kb = knowledge_base
        api_cfg = config.get("api", {})
        # 2026-12-30 OpenCode 退役：各通道 key 由 secrets_loader 按各自函数取
        # （dots/NVIDIA/AMD），self.api_key 不再承载任何请求，保留空串兼容旧调用方
        self.api_key = ""
        self.base_url = api_cfg.get("base_url", "https://api.deepseek.com/v1")
        self.model = api_cfg.get("model", "deepseek-chat")
        self.fallback_models = api_cfg.get("fallback_models", [])
        ai_cfg = config.get("ai_analysis", {})
        self.batch_size = ai_cfg.get("batch_size", 10)
        self.temperature = ai_cfg.get("temperature", 0.3)
        self.max_tokens = ai_cfg.get("max_tokens_per_item", 800)
        # 输出预算（含推理模型的 reasoning）：默认 32768，实测 dots 接受 65536。
        # 此前硬编码 8192，对"10 条 × 8 字段"的批次必然截断（见 _parse_response 注释）。
        self.max_tokens_budget = int(ai_cfg.get("max_tokens_budget", 32768))

    @staticmethod
    def _nvidia_key():
        """NVIDIA integrate 备援 key（OpenCode 免费层指纹校验后的可用通道）。"""
        try:
            from secrets_loader import get_nvidia_key
            return get_nvidia_key()
        except Exception:
            return ""

    @staticmethod
    def _dots_key():
        """小红书 dots 备援 key（第三通道，2026-09-17 接入）。"""
        try:
            from secrets_loader import get_dots_key
            return get_dots_key()
        except Exception:
            return ""

    @staticmethod
    def _amd_key():
        """AMD Radeon API 备援 key（2026-12-30 接入，独立血统）。"""
        try:
            from secrets_loader import get_amd_key
            return get_amd_key()
        except Exception:
            return ""

    def analyze_batch(self, items, macro_context):
        """逐批分析；连续多批无有效产出时提前放弃。

        2026-09-21：AI 通道全线不可用时（dots 长 prompt 超时 + 其余 403），
        原实现会对每批都白撞完整的降级链（实测单批约 8 分钟），60 条约 6 批
        要空转近 50 分钟才结束。改为连续 CONSECUTIVE_FAIL_LIMIT 批无**有效**产出
        即中止，让 Step2 快速失败，把时间留给下次调度。

        注意判据是"有效产出"而非"非空列表"：解析失败时 _parse_response 会
        返回一批 fallback 占位结果（structural_implication="AI 分析失败，需人工复核"），
        列表非空但毫无信息量——用非空判断会让熔断永不触发（首版踩过）。
        """
        results = []
        CONSECUTIVE_FAIL_LIMIT = 3
        consecutive_empty = 0
        for i in range(0, len(items), self.batch_size):
            batch = items[i:i + self.batch_size]
            got = self._analyze_single_batch(batch, macro_context)
            usable = [r for r in got if not self._is_fallback(r)]
            if usable:
                consecutive_empty = 0
                results.extend(got)
            else:
                consecutive_empty += 1
                print(f"[AI] batch {i // self.batch_size + 1} 无有效产出"
                      f"（连续 {consecutive_empty}/{CONSECUTIVE_FAIL_LIMIT}）")
                if consecutive_empty >= CONSECUTIVE_FAIL_LIMIT:
                    print("[AI] 连续多批无有效产出，判定 AI 通道不可用，提前中止分析")
                    break
                results.extend(got)   # 保留占位结果，便于人工复核是哪几条
        return results

    @staticmethod
    def _is_fallback(result):
        """判断是否为解析失败产生的占位结果。"""
        return (result.structural_implication or "").startswith("AI 分析失败")

    @staticmethod
    def _is_content_block(err):
        """识别内容安全拦截（dots 的 governance.content_safety_input_rejected）。

        2026-09-21 定位：dots 网关对 prompt 做内容安全审查，命中即返回 403
        `{"error_type":"governance.content_safety_input_rejected"}`。
        实测 10 条批次里只要有 1 条涉政敏感（如"习特会"），**整批 10 条全被拒**，
        而逐条单发时其余 9 条全部正常。这类 403 与鉴权失败同码不同因，
        必须区分处理：不能熔断端点（端点健康），也不能整批放弃（丢 9 条）。
        """
        s = str(err)
        return "content_safety" in s or "safety system" in s or "content safety" in s.lower()

    def _analyze_single_batch(self, items, macro_context):
        # 2026-09-16 修复: cache 回退路径的条目缺 content 字段曾炸 KeyError('content')
        # （9-14 周一 14:23 补跑时当日文件未产出 → main_local 回退旧 cache → Step2 崩溃），
        # title/source_name 同样做防御（GDELT 等源字段不齐）
        system_prompt = self._build_system_prompt(macro_context)
        try:
            return self._analyze_one_call(items, macro_context, system_prompt)
        except Exception as e:
            if self._is_content_block(e) and len(items) > 1:
                # 内容审查拦截：某条敏感内容拖垮整批 → 拆半递归，隔离问题条目
                print(f"[AI] 批次被内容安全拦截（{len(items)} 条），拆半重试以隔离敏感条目")
                mid = len(items) // 2
                return (self._analyze_single_batch(items[:mid], macro_context)
                        + self._analyze_single_batch(items[mid:], macro_context))
            if self._is_content_block(e):
                # 单条仍被拦：该条确实敏感，记占位结果跳过（不拖累其他批次）
                print("[AI] 单条被内容安全拦截，记占位结果跳过")
                return [self._fallback_result(items[0], "内容安全拦截：" + str(e)[:120])]
            # 主分析链路的降级语义：全部模型不可用时返回空结果集（不中断批次）
            print("[AI] batch analyze degraded (all models unavailable): " + str(e)[:120])
            return []

    def _analyze_one_call(self, items, macro_context, system_prompt):
        items_json = json.dumps([{
            "id": item.get("id", ""), "title": item.get("title", ""),
            "source": item.get("source_name", ""),
            "content": (item.get("content") or item.get("content_preview")
                        or item.get("summary") or "")[:3000],
            "keywords_hit": item.get("keywords_hit", []),
            "entities": item.get("entities", []),
            "base_score": item.get("final_score", 0),
            "published_at": item.get("published_at", "")
        } for item in items], ensure_ascii=False, indent=2)

        user_prompt = f"""\u4eca\u65e5\u60c5\u62a5 {len(items)} \u6761\uff08JSON\uff09\uff1a\n{items_json}\n\n\u8bf7\u5bf9\u6bcf\u6761\u60c5\u62a5\u8fdb\u884c\u56db\u7ef4\u7ed3\u6784\u7814\u5224\uff0c\u8f93\u51fa JSON \u6570\u7ec4\uff0c\u6bcf\u4e2a\u5143\u7d20\u5305\u542b\uff1a\n1. intel_id: \u60c5\u62a5ID\n2. macro_diagnosis: \u56db\u7ef4\u8bca\u65ad accumulation_node/spatial_layer/state_market_shift/class_interest\n3. structural_implication: \u7ed3\u6784\u6027\u542b\u4e49\n4. personal_action_space: window_months/concrete_moves/avoid_traps/signals_to_watch\n5. knowledge_links: \u53cc\u5411\u94fe\u63a5\u6570\u7ec4\n6. confidence: 1-10\u7f6e\u4fe1\u5ea6\n7. contradictions: \u77db\u76fe\u5f85\u9a8c\u8bc1\u70b9\n8. raw_reasoning: \u5b8c\u6574\u63a8\u7406\u94fe\n\u53ea\u8f93\u51fa\u7eafJSON\u6570\u7ec4\uff0c\u4e0d\u8981\u5176\u4ed6\u5185\u5bb9\u3002"""

        # 2026-09-21：timeout 由默认 180s 提到 240s（即 _safe_ai_post 的 cap 上限）。
        # 实测唯一可用通道 dots 在 10 条/批（约 14K 字符 prompt）下需 137s，
        # 逼近 180s 会频繁误杀正常请求；240s 留出余量。
        response = self._call_api(system_prompt, user_prompt, timeout=240)
        return self._parse_response(response, items)

    def _build_system_prompt(self, macro_context):
        # 五维宏观框架注入 (read-macro 下沉, 数据缺失时静默降级)
        try:
            from macro_framework import MACRO_FIVE_DIM, build_macro_state_prompt
            five_dim = "\n\u3010\u4e94\u7ef4\u5b8f\u89c2\u6846\u67b6\u3011\n" + MACRO_FIVE_DIM + "\n\n"
            macro_state = build_macro_state_prompt()
            if macro_state:
                five_dim += "\u3010\u5b8f\u89c2\u5feb\u7167\u3011" + macro_state + "\n\n"
        except Exception:
            five_dim = ""
        # 用户三观注入 (worldview.yaml, 文件缺失时静默降级; 裁判链路不注入保持校准客观)
        try:
            from worldview_loader import build_worldview_prompt
            worldview = build_worldview_prompt()
            if worldview:
                five_dim += worldview + "\n\n"
        except Exception:
            pass
        return (
            "\u4f60\u662f\u4e3a\u300c\u5904\u4e8e\u7ed3\u6784\u6027\u8f6c\u6298\u671f\u7684\u5e74\u8f7b\u52b3\u52a8\u8005\u300d\u670d\u52a1\u7684\u53c2\u8c0b\u957f\u3002"
            + "\n\u7528\u6237\u753b\u50cf\uff1a" + self.persona + "\n\n"
            + "\u77e5\u8bc6\u5e93\u6838\u5fc3\u5b8f\u89c2\u6982\u5ff5\uff1a" + macro_context + "\n\n"
            + five_dim
            + "\u3010\u56db\u7ef4\u5206\u6790\u6846\u67b6\u3011\u5fc5\u987b\u4e25\u683c\u9075\u5b88\n"
            + "1. \u79ef\u7d2f\u5236\u5ea6\u89c6\u89d2: accumulation_node = \u751f\u4ea7/\u5b9e\u73b0/\u5206\u914d/\u518d\u751f\u4ea7\n"
            + "2. \u7a7a\u95f4\u4fee\u6b63\u89c6\u89d2: spatial_layer = \u4e2d\u5fc3/\u5916\u56f4/\u7279\u533a/\u90fd\u5e02\u5708\n"
            + "3. \u56fd\u5bb6-\u5e02\u573a\u8fb9\u754c\u89c6\u89d2: state_market_shift = \u56fd\u5bb6\u8fdb\u573a/\u5e02\u573a\u9000\u573a/\u8fb9\u754c\u6a21\u7cca/\u8bd5\u70b9\u5148\u884c\n"
            + "4. \u9636\u7ea7/\u5229\u76ca\u96c6\u56e2\u89c6\u89d2: class_interest\n\n"
            + "\u8f93\u51fa\u8981\u6c42: \u6bcf\u6761\u60c5\u62a5\u5fc5\u987b\u8f93\u51fa\u5b8c\u65748\u5b57\u6bb5JSON\n"
            + "\u53ea\u8f93\u51fa\u7eafJSON\u6570\u7ec4\uff0c\u4e0d\u8981\u5176\u4ed6\u5185\u5bb9\u3002"
        )

    def _call_api(self, system_prompt, user_prompt, timeout=180):
        """timeout 可按调用调整：推理型模型（输出 thinking 过程）在长 prompt 下
        180s 不够（实测 nemotron 40K 字符 prompt 连续超时），调用方传更大值。

        降级链（2026-10-05 更新）：
          1. 小红书 dots（note3-prev-api.askdiandian.com；实测 1s 响应）
          2. 本机 OpenCode Zen 代理（127.0.0.1:4010；官方桌面凭据转发，秒级）
          3. OpenCode 官网直连（免费层已指纹校验，403；靠熔断器快速跳过）
          4. NVIDIA integrate（本地 key；gpt-oss-20b / glm-5.3）
        OpenRouter 已移除：免费层日限 10 次请求，无实用价值（用户 2026-09-17 确认）。

        卡顿修复：
        1) 熔断器 _DEAD：403/404 标记 30 分钟、429 标记 3 分钟，后续跳过；
        2) 单次尝试限时 min(timeout, 240)s；
        3) 优先复用上次成功的通道。"""
        models = []
        # 2026-12-30 用户决策：**本地不再用 OpenCode key**（已过期且不续），
        # 本地链 = dots → NVIDIA integrate（→ Gemini 可达时）。OpenCode 直连、
        # 4010 zen 代理两条腿整体拆除（zen_proxy 依赖同一套过期凭据，连带失效）。
        # 小红书 dots 通道（2026-09-17 接入）：实测 1s 响应。
        # 放在链首——近几日本地实测 dots 也超时，但一旦恢复它仍是最快通道；
        # NVIDIA 端点 2026-12-29 复测本地 0.3s 可达，作为主力承接。
        dots_key = self._dots_key()
        if dots_key:
            models.append({"model": _dots_slug(self.model), "base_url": DOTS_BASE, "api_key": dots_key})
        nv_key = self._nvidia_key()
        if nv_key:
            # NVIDIA integrate 主力通道（2026-12-30 起）：模型名沿用 config 的
            # OpenCode 名（仅作 slug 映射键），实际由 glm-5.3 / gpt-oss-20b 承接。
            nv_seen = set()
            for name in [self.model] + [m.get("model", "") for m in self.fallback_models]:
                slug = _nv_slug(str(name))
                if slug and slug not in nv_seen:
                    nv_seen.add(slug)
                    models.append({"model": slug, "base_url": NVIDIA_BASE, "api_key": nv_key})
        # AMD Radeon API 独立血统备援（2026-12-30 用户接入）：实测 Qwen3.8-27B 5.1s
        # 最快（MiMo-V2.6 36.8s/GLM-flash 21.3s 偏慢；DeepSeek-V4.1/Hy4.1 常撞 429 容量）。
        # 排 NVIDIA 链之后——时延不占优，价值在**完全独立的供应商**（NVIDIA 池再换代时兜底）。
        amd_key = self._amd_key()
        if amd_key:
            models.append({"model": "Qwen3.8-27B", "base_url": AMD_BASE, "api_key": amd_key})
        # 优先复用上次成功的通道（同进程内连续调用场景）
        if _LAST_GOOD[0]:
            models.sort(key=lambda m: 0 if (m.get("base_url"), m.get("model")) == _LAST_GOOD[0] else 1)
        last_err = None
        for i, m in enumerate(models):
            key_id = (m.get("base_url", ""), m.get("model", ""))
            if _is_dead(key_id):
                last_err = last_err or RuntimeError(f"endpoint circuit-open: {key_id[1]}")
                continue
            try:
                api_base = m.get("base_url", self.base_url).rstrip("/")
                key = m.get("api_key") or self.api_key
                url = api_base + "/chat/completions"
                if True:
                    body = {
                        "model": m["model"],
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        "temperature": self.temperature,
                        # 2026-09-21：8192 太小——dots3 是推理模型，reasoning 计入配额
                        # （实测 10 条批次的 reasoning 7159 + 正文 6331 字符 ≈ 13K），
                        # 8192 会在数组中途截断，10 条只写出 7 条。
                        # 实测 dots 接受 65536，取 32768 留足余量（正文 + reasoning 双份）。
                        "max_tokens": self.max_tokens_budget,
                    }
                    # 推理型模型需限制思考量，否则陷入思考循环（content 永远为空）
                    eff = _NV_REASONING_EFFORT.get(m["model"])
                    if eff:
                        body["reasoning_effort"] = eff
                    payload = json.dumps(body).encode("utf-8")
                    # 2026-12-30：OpenCode 通道拆除后，请求头不再伪装官方客户端；
                    # NVIDIA integrate / dots 都认标准 Bearer + 普通 UA。
                    headers = {
                        "Content-Type": "application/json",
                        "Authorization": "Bearer " + key,
                        "User-Agent": "osint-analyze/1.0",
                    }
                    if "askdiandian" in api_base:
                        # 小红书 dots 网关要求 api-key 头（Authorization 之外）
                        headers["api-key"] = key
                    # 单次尝试限时：防止某个卡住的端点把整轮预算烧光
                    # （2026-09-17：cap 从 150s 提到 240s——NVIDIA glm 在 1800 字
                    #  输入下实测需 43-200s，150s 会误杀正常请求）
                    raw = _safe_ai_post(url, payload, headers, min(timeout, 240))
                    result = json.loads(raw)
                    if "choices" not in result:
                        # 有些网关在过载/拒答时返回非标准结构（error/message 字段），
                        # 原先直接 result["choices"] 抛 KeyError: 'choices' 丢失上下文
                        raise ValueError("unexpected response shape: " + raw[:300])
                    msg = result["choices"][0]["message"]
                    content = msg.get("content", "")
                    if not content:
                        for k in ("reasoning_content", "reasoning", "output"):
                            val = msg.get(k, "")
                            if val:
                                content = val
                                break
                if content and content.strip():
                    # 推理型模型偶发把思维链当正文返回（nemotron 长生成实测：
                    # content 直接是 "Here's a thinking process:..."，正文被挤掉）
                    # 检测到即视为失败，走降级链换模型重试
                    head = content.lstrip()[:120].lower()
                    if head.startswith(("here's a thinking process", "here is a thinking process",
                                        "let me think", "thinking process:")):
                        raise ValueError("model returned reasoning trace instead of answer: "
                                         + content.lstrip()[:120])
                    _LAST_GOOD[0] = key_id
                    return content.strip()
                raise ValueError("empty response")
            except Exception as e:
                # 2026-09-21：HTTPError 的 str() 只有 "HTTP Error 403: Forbidden"，
                # 不含响应体——而 dots 的内容安全拦截信息（error_type=governance.
                # content_safety_input_rejected）只在响应体里。这里补读一次 body
                # 并合并进异常消息，使 _is_content_block 能区分"内容触发"与
                # "鉴权失败"（同为 403，处理方式完全相反：前者不熔断、拆半重试）。
                if isinstance(e, urllib.error.HTTPError):
                    try:
                        detail = e.read().decode("utf-8", "replace")[:400]
                    except Exception:
                        detail = ""
                    if detail:
                        e = RuntimeError(f"HTTP {e.code} {e.reason} | {detail}")
                _mark_dead(key_id, e)
                # 内容安全拦截要**立即抛出**，不能继续降级链：
                # 这是 prompt 内容触发的，与通道健康无关——继续试只会白等
                # 其余通道的完整超时链（实测多花 8 分钟），而且 last_err 会被
                # 后面的超时覆盖，导致调用方拿到的错误信息丢失 content_safety
                # 标记，拆半重试逻辑因此失效（本次踩坑）。
                if self._is_content_block(e):
                    raise
                last_err = e
                print("[AI] model " + m["model"] + " failed: " + str(e)[:300])
                if i == len(models) - 1:
                    raise
        # 全部模型要么熔断跳过要么失败：必须抛错，不能静默返回 "[]"
        # （2026-09-17 修：熔断 continue 会让循环到不了 last index，异常被吞，
        #  裁判因此拿到空数组当"未发现问题"，属静默失败）
        raise last_err or RuntimeError("all models unavailable (circuit-open or failed)")

    @staticmethod
    def _repair_unescaped_quotes(s):
        """转义字符串值里未转义的引号，修复模型输出的非法 JSON（2026-10-05）。

        背景：dots/mimo 输出中文时惯用 ASCII 直引号包裹词句，例如
        `财富分配从"劳动性收入"向"财产性收入"分化`——JSON 因此非法，
        整体 json.loads 失败 → 整批退化成占位结果（实测 Step2 退化率 22~29%，
        9-28 起长期存在，此前被当成"推理模型截断"误判）。

        判据（标准 json_repair 做法）：在**字符串内部**遇到引号时，向前看下一个
        非空白字符——若是 `,` `}` `]` `:` 或已到末尾，说明它是结构引号（正常闭合）；
        否则它必然是内容引号，需转义。只加反斜杠、不改任何字符，内容完全保真。
        对本来就合法的 JSON 是恒等变换（结构引号后面总是紧跟 , } ] : 或空白）。
        """
        n = len(s)
        out = []
        in_string = False
        escaped = False
        for i, ch in enumerate(s):
            if in_string:
                if escaped:
                    escaped = False
                    out.append(ch)
                elif ch == "\\":
                    escaped = True
                    out.append(ch)
                elif ch == '"':
                    # 向前看第一个非空白字符，判断是闭合还是内容引号
                    j = i + 1
                    while j < n and s[j] in " \t\r\n":
                        j += 1
                    nxt = s[j] if j < n else ""
                    if nxt in (",", "}", "]", ":", ""):
                        in_string = False
                        out.append(ch)
                    else:
                        out.append('\\"')   # 内容引号 → 转义
                else:
                    out.append(ch)
            else:
                if ch == '"':
                    in_string = True
                out.append(ch)
        return "".join(out)


    def _parse_response(self, response, original_items):
        response = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", response)
        response = re.sub(r"```json\s*", "", response)
        response = re.sub(r"```\s*$", "", response)
        data = None
        start = response.find("[")
        json_str = response
        if start >= 0:
            depth = 0; end = start
            for i in range(start, len(response)):
                if response[i] == "[": depth += 1
                elif response[i] == "]":
                    depth -= 1
                    if depth == 0: end = i; break
            json_str = response[start:end+1]
            try:
                data = json.loads(json_str)
            except json.JSONDecodeError:
                last_brace = json_str.rfind("}")
                if last_brace > 0:
                    truncated = json_str[:last_brace+1]
                    if not truncated.endswith("]"): truncated += "]"
                    try: data = json.loads(truncated)
                    except: pass
        if not data:
            try: data = json.loads(response)
            except: pass
        # 2026-10-05 新增：未转义引号修复。模型输出中文时常用 ASCII 直引号包裹
        # 词句（`从"劳动性收入"向`），使 JSON 非法、整批退化。这里转义内容引号
        # 后再解析；与截断抢救可叠加（一批里可能同时有引号问题和截断）。
        repaired = self._repair_unescaped_quotes(json_str)
        if not data and repaired != json_str:
            try: data = json.loads(repaired)
            except json.JSONDecodeError: pass
        # 2026-09-21 新增：逐条抢救截断的 JSON 数组。
        # 背景：dots3 是推理模型，reasoning 计入 max_tokens（实测 10 条批次的
        # reasoning 达 7159 字符），真实输出常在数组中途被截断——实测 10 条只
        # 写出 7 条就断在半个字符串里，整体 json.loads 必失败，全部退化成占位结果。
        # 这里按 "{" 起、配对 "}" 止逐条提取，能救回已完整输出的那几条。
        if not data:
            salvaged = self._salvage_items(repaired)
            if salvaged:
                print(f"[AI] JSON 整体解析失败，逐条抢救出 {len(salvaged)} 条")
                data = salvaged
        if not data:
            print("[AI] JSON parse failed, using fallback")
            return [self._fallback_result(item, response) for item in original_items]
        results = []
        for d in data:
            try:
                r = AnalysisResult(
                    intel_id=d.get("intel_id", ""),
                    macro_diagnosis=self._norm_dict(d.get("macro_diagnosis")),
                    structural_implication=self._norm_text(d.get("structural_implication")),
                    personal_action_space=self._norm_dict(d.get("personal_action_space")),
                    knowledge_links=d.get("knowledge_links", []) if isinstance(d.get("knowledge_links", []), list) else [],
                    confidence=self._norm_conf(d.get("confidence", 5)),
                    contradictions=self._norm_text(d.get("contradictions")),
                    raw_reasoning=self._norm_text(d.get("raw_reasoning"))
                )
                results.append(r)
            except Exception as e:
                print("[AI] parse item failed: " + str(e))
        while len(results) < len(original_items):
            results.append(self._fallback_result(original_items[len(results)], response))
        return results

    @staticmethod
    def _norm_text(val):
        """把模型可能返回的 dict/list 压平成文本。

        2026-09-21：实测模型会把 structural_implication 按子字段输出成
        {"accumulation_node": "...", "spatial_layer": "..."}，而 schema 要求字符串。
        下游 render_*/policy_tracker 直接对其做字符串切片，遇 dict 会 KeyError。
        这里统一压平，保住内容不丢。
        """
        if val is None:
            return ""
        if isinstance(val, str):
            return val
        return MacroAnalyzer._flat(val)

    @staticmethod
    def _flat(v):
        if isinstance(v, str):
            return v
        if isinstance(v, dict):
            return "；".join(f"{k}: {MacroAnalyzer._flat(x)}" for k, x in v.items())
        if isinstance(v, list):
            return "、".join(MacroAnalyzer._flat(x) for x in v)
        return str(v)

    @staticmethod
    def _norm_dict(val):
        """确保是 dict（下游按 key 取值，模型偶尔返回字符串或列表）。

        2026-09-21：模型常把 macro_diagnosis 直接写成一句自然语言（而非四个子键），
        下游按 accumulation_node 等 key 取值会拿不到内容。这里保留原值的同时，
        按已知子键名做一次文本回填，避免信息丢失。
        """
        if isinstance(val, dict):
            return val
        text = MacroAnalyzer._flat(val) if val is not None else ""
        if not text:
            return {}
        out = {"summary": text}
        for key in ("accumulation_node", "spatial_layer", "state_market_shift", "class_interest"):
            if key in text:
                # 从 "key: 内容" 形式里切出该键的值（到下一个键名或串尾）
                m = re.search(re.escape(key) + r"[:：]\s*(.+?)(?=(?:accumulation_node|spatial_layer|state_market_shift|class_interest)[:：]|$)", text)
                if m:
                    out[key] = m.group(1).strip(" ；;")
        return out

    @staticmethod
    def _norm_conf(val):
        """置信度归一到 1-10 整数（模型可能给字符串或越界值）。

        2026-09-21：实测模型常漏给 confidence（或给 0/空），原先默认 5 但
        抢救路径里拿到的是 None → int(None) 失败 → 落到 5；此处显式兜底。
        """
        try:
            n = float(val)
        except (TypeError, ValueError):
            return 5
        if n <= 0:
            return 5
        if n <= 1:          # 模型给了 0~1 的比例值 → 映射到 1-10
            n *= 10
        return max(1, min(10, int(round(n))))

    @staticmethod
    def _salvage_items(response):
        """从截断的 JSON 数组里逐条提取完整对象。

        按括号配对扫描，遇到配平的 {...} 就尝试解析；截断在半个对象里时，
        该对象自然被丢弃，前面的完整对象全部保住。
        字符串内的花括号需跳过（用 in_string 状态机跟踪转义）。
        """
        items = []
        depth = 0
        obj_start = -1
        in_string = False
        escaped = False
        for idx, ch in enumerate(response):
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
                        chunk = response[obj_start:idx + 1]
                        try:
                            obj = json.loads(chunk)
                            if isinstance(obj, dict) and obj.get("intel_id"):
                                items.append(obj)
                        except json.JSONDecodeError:
                            pass
                        obj_start = -1
        return items

    def _fallback_result(self, item, raw):
        return AnalysisResult(
            intel_id=item.get("id", ""),
            macro_diagnosis={"accumulation_node":"\u672a\u8bc6\u522b","spatial_layer":"\u672a\u8bc6\u522b","state_market_shift":"\u672a\u8bc6\u522b","class_interest":"\u672a\u8bc6\u522b"},
            structural_implication="AI \u5206\u6790\u5931\u8d25\uff0c\u9700\u4eba\u5de5\u590d\u6838",
            personal_action_space={"window_months":12,"concrete_moves":[{"action":"\u4eba\u5de5\u590d\u6838\u6b64\u60c5\u62a5","rationale":"AI\u5f02\u5e38","risk":"\u53ef\u80fd\u9057\u6f0f\u5173\u952e\u4fe1\u53f7"}],"avoid_traps":["\u76f2\u76ee\u8ddf\u98ce"],"signals_to_watch":["\u540e\u7eed\u5b98\u65b9\u6587\u4ef6","\u884c\u4e1a\u6570\u636e\u53d8\u5316"]},
            knowledge_links=[], confidence=1,
            contradictions="AI\u5206\u6790\u5f02\u5e38",
            raw_reasoning=raw[:1000]
        )


def analyze_intel(config, persona, knowledge_base, items):
    macro_context = knowledge_base.get_macro_framework_context()
    analyzer = MacroAnalyzer(config, persona, knowledge_base)
    return analyzer.analyze_batch(items, macro_context)


if __name__ == "__main__":
    import sys, argparse
    from pathlib import Path
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--intel", required=True)
    parser.add_argument("--persona", default="persona.md")
    parser.add_argument("--vault", default=r"D:\\Codex\u8f93\u51fa\\\u89c6\u9891\u77e5\u8bc6\u5e93")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    with open(args.config, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    with open(args.persona, "r", encoding="utf-8") as f:
        persona = f.read()
    sys.path.insert(0, str(Path(__file__).parent))
    from load_knowledge import load_knowledge
    kb = load_knowledge(args.vault)
    items = []
    with open(args.intel, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line: items.append(json.loads(line))
    print("Analyzing " + str(len(items)) + " items...")
    results = analyze_intel(config, persona, kb, items)
    Path(args.output).write_text(
        "\n".join(json.dumps(asdict(r), ensure_ascii=False) for r in results) + "\n",
        encoding="utf-8")
    print("Done: " + args.output)
