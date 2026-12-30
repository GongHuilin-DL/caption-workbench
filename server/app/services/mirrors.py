"""镜像 / 下载源注册表（WP21）。

事实依据见 docs/hf-mirrors.md（反推工作台-HF镜像与下载源清单.md 随包副本）。
verified: official=站点自身或官方工具链文档；community=第三方汇总；unverified=需真机验证。
"""
from __future__ import annotations

import ipaddress
import re
import time
from urllib.parse import urlparse

# kind: hf_endpoint（可逐次传给 endpoint=）、independent（独立协议）、ollama_registry（只读展示）
BUILTIN_MIRRORS: list[dict] = [
    {"id": "hf-official", "kind": "hf_endpoint", "name": "Hugging Face 官方",
     "url": "https://huggingface.co", "verified": "official",
     "note": "Gated repo 需 Token；国内直连不稳定", "sort_order": 0},
    {"id": "hf-mirror-com", "kind": "hf_endpoint", "name": "HF-Mirror 公益镜像（推荐）",
     "url": "https://hf-mirror.com", "verified": "official",
     "note": "padeoe 公益项目，镜像 huggingface.co；不支持登录，Gated 需官网申请",
     "sort_order": 1, "recommended": True},
    {"id": "hf-mirror-net", "kind": "hf_endpoint", "name": "HF-Mirror 加速站",
     "url": "https://hf-mirror.net", "verified": "official",
     "note": "另一运营方；CDN 直链与 HF_TOKEN 透传，与 hf-mirror.com 不是同一站点",
     "sort_order": 2},
    {"id": "hf-modelscope", "kind": "hf_endpoint", "name": "ModelScope HF 兼容端点",
     "url": "https://huggingface.modelscope.cn", "verified": "unverified",
     "note": "第三方汇总列为候选；是否能完整兼容 HF_ENDPOINT 需真机验证", "sort_order": 3},
    {"id": "hf-tuna", "kind": "hf_endpoint", "name": "清华 TUNA HF 镜像",
     "url": "https://mirrors.tuna.tsinghua.edu.cn/huggingface", "verified": "unverified",
     "note": "第三方汇总列为候选；HF Hub API 兼容路径未确认", "sort_order": 4},
    {"id": "modelscope", "kind": "independent", "name": "ModelScope 魔搭",
     "url": "https://modelscope.cn", "verified": "official",
     "note": "独立协议：modelscope download --model <id> --local_dir <dir>", "sort_order": 10},
    {"id": "gitcode-ai", "kind": "independent", "name": "GitCode AI",
     "url": "https://ai.gitcode.com/models", "verified": "community",
     "note": "开源协作平台，常见 GGUF 镜像仓库", "sort_order": 11},
    {"id": "wisemodel", "kind": "independent", "name": "始智AI wisemodel",
     "url": "https://wisemodel.cn", "verified": "community",
     "note": "部分模型提供 HF / ModelScope / wisemodel 三处下载链接", "sort_order": 12},
    {"id": "ollama-official", "kind": "ollama_registry", "name": "Ollama 官方库",
     "url": "registry.ollama.ai", "verified": "official",
     "note": "默认源，无需配置；国内常见 TLS 握手超时", "sort_order": 20},
    {"id": "ollama-aliyun", "kind": "ollama_registry", "name": "Ollama 阿里云镜像",
     "url": "https://registry.cn-hangzhou.aliyuncs.com/ollama", "verified": "unverified",
     "note": "Win 侧 OLLAMA_REGISTRY_MIRROR，需完全重启 Ollama", "sort_order": 21},
    {"id": "ollama-siliconflow", "kind": "ollama_registry", "name": "Ollama 硅基流动",
     "url": "https://ollama.siliconflow.cn", "verified": "unverified",
     "note": "第三方教程标推荐，需真机验证", "sort_order": 22},
    {"id": "ollama-tencent", "kind": "ollama_registry", "name": "Ollama 腾讯云镜像",
     "url": "https://mirror.ccs.tencentyun.com/ollama", "verified": "unverified",
     "note": "Win 侧配置并重启生效", "sort_order": 23},
    {"id": "ollama-csdn", "kind": "ollama_registry", "name": "Ollama CSDN 镜像",
     "url": "https://mirror.ai.csdn.net/ollama", "verified": "unverified",
     "note": "第三方维护，可用性会变", "sort_order": 24},
    {"id": "ollama-tuna", "kind": "ollama_registry", "name": "Ollama 清华 TUNA",
     "url": "https://mirrors.tuna.tsinghua.edu.cn/ollama", "verified": "unverified",
     "note": "第三方维护，可用性会变", "sort_order": 25},
    {"id": "ollama-modelscope-syntax", "kind": "ollama_registry",
     "name": "ModelScope 直拉语法", "url": "modelscope.cn/<模型ID>",
     "verified": "community",
     "note": "ollama pull modelscope.cn/<id>，绕过 registry，不改环境变量", "sort_order": 26},
]

_PRIVATE_HOST_RE = re.compile(r"^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|"
                              r"169\.254\.|0\.0\.0\.0|\[::)", re.I)


def validate_custom_mirror(url: str) -> tuple[bool, str]:
    """自定义镜像安全校验：仅 https、禁 IP/内网/回环/带凭据 URL，防 SSRF。"""
    try:
        p = urlparse(url.strip())
    except Exception as e:
        return False, f"URL 无法解析：{type(e).__name__}"
    if p.scheme != "https":
        return False, "仅允许 https:// 自定义镜像"
    host = p.hostname or ""
    if not host:
        return False, "缺少主机名"
    if p.username or p.password:
        return False, "URL 中不允许携带凭据"
    try:
        addr = ipaddress.ip_address(host)
        if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved:
            return False, "不允许 IP / 内网 / 回环地址"
        return False, "不允许直接使用 IP 地址作为镜像"
    except ValueError:
        pass
    if _PRIVATE_HOST_RE.match(host) or host.endswith(".local") or host.endswith(".internal"):
        return False, "不允许内网 / 回环主机名"
    return True, ""


def seed_mirrors(db) -> int:
    now = time.time()
    n = 0
    for m in BUILTIN_MIRRORS:
        cur = db.execute(
            "INSERT OR IGNORE INTO mirrors(id,kind,name,url,verified,note,enabled,sort_order) "
            "VALUES(?,?,?,?,?,?,1,?)",
            (m["id"], m["kind"], m["name"], m["url"], m["verified"],
             m.get("note", ""), m["sort_order"]))
        n += cur.rowcount
    _ = now
    return n


def list_mirrors(db, kind: str | None = None) -> list[dict]:
    if kind:
        rows = db.query("SELECT * FROM mirrors WHERE kind=? ORDER BY sort_order", (kind,))
    else:
        rows = db.query("SELECT * FROM mirrors ORDER BY sort_order")
    return [dict(r) for r in rows]


def probe_mirror(db, mirror_id: str, transport=None) -> dict:
    rows = db.query("SELECT * FROM mirrors WHERE id=?", (mirror_id,))
    if not rows:
        return {"ok": False, "reason": "镜像不存在"}
    m = dict(rows[0])
    if m["kind"] != "hf_endpoint":
        return {"ok": False, "reason": "该源不是 HF_ENDPOINT 兼容端点，请用对应 Adapter 探测",
                "kind": m["kind"]}
    url = m["url"].rstrip("/") + "/api/models?limit=1"
    if transport is None:
        try:
            import httpx
            r = httpx.get(url, timeout=5)
            ok = r.status_code < 400
        except Exception as e:
            return {"ok": False, "reason": type(e).__name__, "mirror_id": mirror_id}
    else:
        try:
            r = transport.get(url, {}, 5)
            ok = r["status_code"] < 400
        except Exception as e:
            return {"ok": False, "reason": type(e).__name__, "mirror_id": mirror_id}
    db.execute("UPDATE mirrors SET probe_ok=?, probe_at=? WHERE id=?",
               (1 if ok else 0, time.time(), mirror_id))
    return {"ok": ok, "mirror_id": mirror_id, "verified": m["verified"],
            "reason": "" if ok else "端点探测失败（标 degraded，可换源重试）"}
