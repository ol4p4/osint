# -*- coding: utf-8 -*-
r"""serve.py - 仪表盘服务（静态页面 + 参谋长问答 API）
端口 19090（9090 会落进 Windows 动态保留段导致 WinError 10013，见 AGENTS.md）
由 Startup\osint_dashboard.bat 开机自启，也可手动运行。

POST /api/ask  {"q": "你的问题或假设"}
  → 调参谋长模型（persona.md 人设 + 四维框架）回答，存 dialogues/qa_*.jsonl
"""
import http.server
import json
import os
import socket
import socketserver
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

PORT = 19090
ROOT = os.path.dirname(os.path.abspath(__file__))
PROJECT = Path(r"D:\osint").resolve()
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(PROJECT / "local"))
AI_ALLOWED_HOSTS = {"opencode.ai", "integrate.api.nvidia.com", "note3-prev-api.askdiandian.com",
                    "developer.amd.com.cn"}


def _safe_ai_post(url, payload, headers, timeout=150):
    """SSRF 防护：仅 https + AI 域名白名单 + 解析结果不得指向私有/环回/保留地址"""
    parsed = urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "") not in AI_ALLOWED_HOSTS:
        raise ValueError("blocked non-whitelisted AI endpoint: " + url)
    import ipaddress
    for info in socket.getaddrinfo(parsed.hostname, 443):
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_link_local or ip.is_multicast:
            raise ValueError("endpoint resolves to forbidden address: " + str(ip))
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def _ask_staff(question: str) -> str:
    """把问题交给参谋长（persona 人设 + 四维框架），问答落盘 dialogues/qa_*.jsonl。
    2026-12-30：通道链切 dots → NVIDIA（本地停用 OpenCode），模型名沿用 config
    的 OpenCode 名（仅作 NVIDIA slug 映射键）。"""
    try:
        import yaml
        from secrets_loader import get_dots_key, get_nvidia_key
    except Exception as e:
        raise RuntimeError("无法加载参谋模块: " + str(e))

    config = yaml.safe_load((PROJECT / "config.yaml").read_text(encoding="utf-8"))
    api = config.get("api", {})
    persona = ""
    persona_file = PROJECT / "persona.md"
    if persona_file.exists():
        persona = persona_file.read_text(encoding="utf-8")[:2000]

    # 用户三观注入（worldview.yaml，缺失时静默降级）
    worldview = ""
    try:
        from worldview_loader import build_worldview_prompt
        worldview = build_worldview_prompt()
    except Exception:
        worldview = ""

    system = (
        "你是'参谋系统'的参谋长，服务对象是一名中国年轻失业毕业生。"
        "分析框架：积累制度/空间修正/国家-市场边界/阶级利益四维推演。"
        "决策偏好：不做福利清单做结构性机会映射；给18个月窗口期的行动向量；"
        "必须给风险提示与避坑指南；输出具体可执行内容而非模糊建议。\n\n"
        "用户画像：\n" + persona + "\n\n" + worldview
    )
    prompt = ("用户的问题或假设：\n" + question[:1000]
              + "\n\n请给出结构化研判（四维诊断+行动向量+避坑），中文回答。")

    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]

    # 通道链（2026-12-30）：dots → NVIDIA integrate。OpenCode 直连与 4010 zen
    # 代理拆除（依赖同一套过期凭据）。
    attempts = []
    dkey = get_dots_key()
    if dkey:
        attempts.append({"base_url": "https://note3-prev-api.askdiandian.com/v1",
                         "model": "dots3-note-prev", "api_key": dkey})
    nvkey = get_nvidia_key()
    if nvkey:
        sys.path.insert(0, str(PROJECT))
        from local.analyze import _nv_slug, _NV_REASONING_EFFORT
        slug = _nv_slug(str(api.get("model", ""))) or "qwen/qwen4-35b-a3b"
        attempts.append({"base_url": "https://integrate.api.nvidia.com/v1",
                         "model": slug, "api_key": nvkey,
                         "reasoning_effort": _NV_REASONING_EFFORT.get(slug, "")})
    # AMD Radeon API 独立血统备援（2026-12-30 接入）：Qwen3.8-27B 实测 5.1s
    try:
        from secrets_loader import get_amd_key
        amdkey = get_amd_key()
    except Exception:
        amdkey = ""
    if amdkey:
        attempts.append({"base_url": "https://developer.amd.com.cn/radeon/api/v1",
                         "model": "Qwen3.8-27B", "api_key": amdkey})
    if not attempts:
        raise RuntimeError("无可用 AI 通道（缺 dots / NVIDIA / AMD key），见 config.local.yaml")

    answer = ""
    last_err = None
    for m in attempts:
        try:
            payload = json.dumps({
                "model": m["model"],
                "messages": messages,
                "temperature": 0.4,
                "max_tokens": 2000,
                **({"reasoning_effort": m["reasoning_effort"]} if m.get("reasoning_effort") else {}),
            }).encode("utf-8")
            if "nvidia" in m["base_url"]:
                headers = {"Content-Type": "application/json",
                           "Authorization": "Bearer " + m["api_key"],
                           "User-Agent": "osint/1.0"}
            else:
                headers = {"Content-Type": "application/json",
                           "Authorization": "Bearer " + m["api_key"],
                           "User-Agent": "opencode/latest/1.3.15/cli",
                           "api-key": m["api_key"]}
            raw = _safe_ai_post(m["base_url"].rstrip("/") + "/chat/completions",
                                payload, headers, 150)
            msg = json.loads(raw)["choices"][0]["message"]
            answer = (msg.get("content") or msg.get("reasoning_content") or "").strip()
            if answer:
                break
            raise ValueError("empty response")
        except Exception as e:
            last_err = e
            print("[ask] 通道 " + m["model"] + " 失败: " + str(e)[:160])
    if not answer:
        raise RuntimeError("所有 AI 通道失败: " + str(last_err)[:200])

    qa_dir = Path(ROOT) / "dialogues"
    qa_dir.mkdir(parents=True, exist_ok=True)
    qa_file = qa_dir / ("qa_" + datetime.now(timezone.utc).strftime("%Y%m%d") + ".jsonl")
    entry = json.dumps({"time": datetime.now(timezone.utc).isoformat(),
                        "q": question, "a": answer}, ensure_ascii=False)
    with qa_file.open("a", encoding="utf-8") as f:
        f.write(entry + "\n")
    return answer


class Handler(http.server.SimpleHTTPRequestHandler):
    # 仪表盘 "抓取最新" 按钮调 POST /api/refresh, 后台跑 ~90s
    # 默认 BaseHTTPRequestHandler.timeout=30s 会 504, 调大到 300s
    timeout = 300
    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def end_headers(self):
        """禁止浏览器缓存仪表盘，否则 rebuild 后仍显示旧快照（2026-10-10）。
        SimpleHTTPRequestHandler 只发 Last-Modified，浏览器按启发式规则可缓存
        数分钟~数十分钟；面板 rebuild 后用户刷新仍看到旧数据，误以为"没更新"。
        """
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        super().end_headers()

    def do_GET(self):
        # 根路径或任何不存在的路径一律跳转仪表盘（容错手输错误 URL）
        if self.path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/interactive_dashboard.html")
            self.end_headers()
            return
        super().do_GET()

    def do_POST(self):
        if self.path == "/api/refresh":
            return self._handle_refresh()
        if self.path != "/api/ask":
            self._json_response(404, {"error": "unknown api"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            q = str(body.get("q", "")).strip()
            if not q:
                self._json_response(400, {"error": "empty question"})
                return
            answer = _ask_staff(q)
            self._json_response(200, {"answer": answer})
        except Exception as e:
            self._json_response(500, {"error": str(e)[:200]})

    def _handle_refresh(self):
        """手动 rebuild dashboard (~5-10s).
        仪表盘 "抓取最新" 按钮调 POST /api/refresh 落此.
        设计取舍: 不在按钮里调 fetch_now, 因为它跑 2-3 分钟太慢
        (用户应配置 OsintRefresh 15min 计划任务或单独后台跑).
        这里只 rebuild_data + gen_html, 让最新 jsonl 立即呈现.
        """
        import subprocess, sys, threading
        from pathlib import Path
        project = Path(r"D:\osint")
        status_file = project / "data" / ".refresh_status.json"

        def run_in_thread():
            try:
                status_file.write_text('{"status":"running","message":"rebuild_dashboard..."}', encoding="utf-8")
                # 1. rebuild_data
                import importlib.util
                refresh_module_path = project / "data" / "refresh.py"
                spec = importlib.util.spec_from_file_location("refresh_mod", str(refresh_module_path))
                refresh_mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(refresh_mod)
                n = refresh_mod.rebuild_data()
                # 2. gen_html (内部调 gen_dashboard.py + fix_dashboard.py, ~5s)
                refresh_mod.gen_html()
                status_file.write_text(
                    json.dumps({"status":"done","intel_count":n,
                                "message":f"已重建 ({n} 条), 页面请手动刷新"}),
                    encoding="utf-8"
                )
            except Exception as e:
                import traceback
                status_file.write_text(
                    json.dumps({"status":"error","error":str(e)[:200],
                                "trace":traceback.format_exc()[:300]}),
                    encoding="utf-8"
                )

        t = threading.Thread(target=run_in_thread, daemon=True)
        t.start()
        self.send_response(202)
        self.send_header("Content-Type", "application/json")
        body = json.dumps({"status":"accepted","message":"后台 rebuild 中, 轮询 /api/refresh/status"})
        self.send_header("Content-Length", str(len(body.encode("utf-8"))))
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

        # 启动后台线程 (daemon=True 让 serve.py 退出时自动结束)
        t = threading.Thread(target=run_in_thread, daemon=True)
        t.start()
        # 立即返回 202, 不阻塞 HTTP handler
        self.send_response(202)
        self.send_header("Content-Type", "application/json")
        body = json.dumps({"status":"accepted","message":"后台抓取中, 轮询 /api/refresh/status"})
        self.send_header("Content-Length", str(len(body.encode("utf-8"))))
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def do_GET(self):
        # refresh status endpoint
        if self.path == "/api/refresh/status":
            status_file = Path(r"D:\osint\data\.refresh_status.json")
            if status_file.exists():
                try:
                    self._json_response(200, json.loads(status_file.read_text(encoding="utf-8")))
                    return
                except Exception:
                    pass
            self._json_response(200, {"status": "idle", "message": "未启动抓取"})
            return
        # 版本探测端点（2026-10-10）：返回仪表盘文件的 mtime+size，
        # 供已打开的页面轮询判断"是否有更新"，避免 34MB 页面盲目自动重载。
        if self.path == "/api/version":
            f = Path(ROOT) / "interactive_dashboard.html"
            try:
                st = f.stat()
                self._json_response(200, {"mtime": int(st.st_mtime), "size": st.st_size})
            except OSError:
                self._json_response(200, {"mtime": 0, "size": 0})
            return
        # 根路径或任何不存在的路径一律跳转仪表盘（容错手输错误 URL）
        if self.path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/interactive_dashboard.html")
            self.end_headers()
            return
        super().do_GET()

    def _json_response(self, code, obj):
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        pass  # 静默访问日志


try:
    httpd = socketserver.ThreadingTCPServer(("", PORT), Handler)
except OSError as e:
    print(f"[ERROR] 端口 {PORT} 绑定失败: {e}")
    print("若为 WinError 10013，端口可能被系统保留，请换端口（netsh interface ipv4 show excludedportrange protocol=tcp）")
    sys.exit(1)

print(f"Dashboard serving on http://127.0.0.1:{PORT}/interactive_dashboard.html (ask API ready)")
httpd.serve_forever()
