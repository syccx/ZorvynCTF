"""KB 桥：把 Des-CTF-Knowledge 的章节级检索搬进 server 进程。

设计对应方案 P2：按「题面信号」动态注入。M8 的技法卡注入是按分类轮转
（不看题目内容），本模块补上内容维度：拿 challenge 的 title/description/category
在 KB 里检索，Top 命中拼成 {kb_section} 插槽内容。

三个纪律（与 M8 / SKILL.md 一致）：
1. 硬上限 —— 注入块 ≤ KB_HINT_BUDGET 字符，绝不让 32MB 知识库撑爆 prompt；
2. 带出处 —— 每条命中带 `文件:行号`，worker 可按需精读（P3 的 /kb/search）；
3. 失败宽松 —— KB 缺失/读挂/路径错都是锦上添花，返回空块，绝不影响主流程。

评分逻辑移植自 KB 的 mcp/server.py（中文 2-gram + 英文词、标题加权、
歧义词降权、领域锚词打压），移除 LLM/WP-index 依赖后约 200 行。
线程安全：索引懒加载 + threading.Lock 双检（FastAPI 线程池并发首调）。
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

LOG = logging.getLogger("zorvyn.server.kb_bridge")

# KB 根目录解析顺序：ZORVYN_KB_ROOT > 本机约定路径 Desktop/项目/CTF知识库（与
# kb_import_cli.DEFAULT_KB_ROOT 一致）> 用户数据目录 ~/.local/share/zorvyn/kb。
# 全部缺失时安全降级为空。
_KB_ROOT_CANDIDATES = (
    Path.home() / "Desktop" / "项目" / "CTF知识库",
    Path.home() / ".local" / "share" / "zorvyn" / "kb",
)


def _resolve_kb_root() -> Path:
    env_root = os.environ.get("ZORVYN_KB_ROOT", "").strip()
    if env_root:
        return Path(env_root)
    for candidate in _KB_ROOT_CANDIDATES:
        if candidate.is_dir():
            return candidate
    return _KB_ROOT_CANDIDATES[-1]


KB_ROOT = _resolve_kb_root()
_INDEX_ERROR_TTL_SECONDS = 60.0

# 单条命中截断与整块预算：boot/explore prompt 很长，KB 建议必须紧凑。
SNIPPET_WIDTH = 160
PER_HIT_BUDGET = 260
KB_HINT_BUDGET = 1200

# 注入条数：Top-3 与 M8 技法卡注入量一致。
MAX_HITS = 3

# 参与检索的文件：12 篇专题 + payload 速查 + 脚本索引 + 陷阱索引。
# （KB 的 mcp 还切 WP汇总/，那些是靶场练习，与比赛注入关系弱，先不收。）
SECTION_FILES = [
    "SQL.md", "命令执行.md", "文件上传漏洞.md", "文件包含.md", "SSRF漏洞.md",
    "PHP反序列化漏洞总结.md", "php代码审计.md", "JWT.md", "SSTI.md",
    "图片隐写.md", "音频隐写.md", "压缩包总结.md", "PAYLOAD-CHEATSHEET.md",
    "CTF常用脚本及工具/SCRIPTS-INDEX.md", "traps/TRAPS-INDEX.md",
]

STOPWORDS = set("""
的 了 这 那 是 在 和 与 或 也 都 就 而 及 等 一个 我们 你 我 题目 给了 拿 到
需要 如何 怎么 什么 程序 服务 系统 实现 使用 内容 部分 情况 问题 方法 过程
给出 分析 处理 相关 一般 可以 时候 如果 但是 因为 所以 这个 那个
二进制 只有 判断 出现 大量 看到 发现 拿到 中看到 里面 样子 形式 类型
下面 上面 这里 那里 已经 还是 就是 不是
""".split())

NOISE_BIGRAMS = set("""
二进 进制 制约 断有 判断 只有 出现 大量 看到 发现 拿到 给了 里面 下面 上面
这里 那里 已经 还是 就是 不是 可以 一个 我们 这个 那个 什么 怎么 如何 有的
""".split())

AMBIGUOUS = {"溢出", "注入", "绕过", "攻击", "利用", "读取", "上传", "包含", "泄露", "截断"}

DOMAIN_ANCHORS = {
    "web": ["sql", "xss", "ssrf", "ssti", "lfi", "rce", "upload", "反序列化", "命令执行",
            "文件包含", "文件上传", "waf", "webshell", "csrf", "xxe", "jwt", "原型链", "注入点"],
    "pwn": ["pwn", "rop", "tcache", "fastbin", "unsorted", "heap", "堆", "栈", "libc",
            "canary", "格式化字符串", "house of", "gadget", "shellcode", "内核提权"],
    "reverse": ["逆向", "反编译", "jadx", "ida", "混淆", "vm", "opcode", "apk", "so 文件"],
    "crypto": ["rsa", "aes", "des", "cbc", "ecc", "格", "lattice", "ecc", "哈希", "md5"],
    "misc": ["隐写", "png", "jpg", "pcap", "流量", "压缩包", "zip", "取证", "usb", "音频"],
}

# 文件名 → Zorvyn 分类：分类一致时给小幅加成（题面 category 是强信号）。
FILE_CATEGORY_HINT = {
    "SQL.md": "web", "命令执行.md": "web", "文件上传漏洞.md": "web",
    "文件包含.md": "web", "SSRF漏洞.md": "web", "PHP反序列化漏洞总结.md": "web",
    "php代码审计.md": "web", "JWT.md": "web", "SSTI.md": "web",
    "图片隐写.md": "misc", "音频隐写.md": "misc", "压缩包总结.md": "misc",
}

_lock = threading.Lock()
_index: list[dict[str, Any]] | None = None
_index_error: str | None = None
_index_error_at: float = 0.0


def _tokens(text: str) -> set[str]:
    """中英文混合分词：中文取 2-gram，英文按词。移植自 KB mcp/server.py。"""
    text = str(text or "").lower()
    toks: set[str] = set()
    for w in re.findall(r"[a-z0-9_.+-]{2,}", text):
        toks.add(w)
    for seg in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(seg) == 1:
            toks.add(seg)
            continue
        for i in range(len(seg) - 1):
            g = seg[i : i + 2]
            if g not in STOPWORDS and g not in NOISE_BIGRAMS:
                toks.add(g)
        if 2 <= len(seg) <= 6 and seg not in STOPWORDS:
            toks.add(seg)
    return toks


def detect_domain(text: str) -> tuple[str | None, int]:
    low = str(text or "").lower()
    best: str | None = None
    bestn = 0
    for dom, keys in DOMAIN_ANCHORS.items():
        n = sum(1 for k in keys if k in low)
        if n > bestn:
            best, bestn = dom, n
    return best, bestn


def _snippet(text: str, query: str, width: int = SNIPPET_WIDTH) -> str:
    low = text.lower()
    i = low.find(query.lower())
    if i < 0:
        return text.strip()[:width]
    a = max(0, i - width // 3)
    return text[a : a + width].replace("\n", " ").strip()


def _build_index() -> list[dict[str, Any]]:
    """扫描 KB：有 .idx.md 的文件按 idx 行号切块，无 idx 的按 markdown 标题切。"""
    blocks: list[dict[str, Any]] = []
    root = str(KB_ROOT)
    for rel in SECTION_FILES:
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                lines = fh.read().split("\n")
        except OSError as exc:
            LOG.warning("kb_bridge: cannot read %s: %s", path, exc)
            continue
        idx_path = path[:-3] + ".idx.md"
        file_blocks: list[dict[str, Any]] = []
        if os.path.isfile(idx_path):
            with open(idx_path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    m = re.search(r"\[(.*?)\]\([^)]*\)\s*→\s*L(\d+)-L(\d+)", line.strip())
                    if not m:
                        continue
                    title, a, b = m.group(1), int(m.group(2)), int(m.group(3))
                    body = "\n".join(lines[a - 1 : b])
                    dom, _ = detect_domain(title + " " + body[:600])
                    file_blocks.append(
                        {"file": rel, "title": title, "L": f"{a}-{b}", "body": body,
                         "_title_toks": frozenset(_tokens(title)),
                         "_toks": frozenset(_tokens(title + " " + body[:2000])),
                         "_domain": dom}
                    )
        else:
            cur: dict[str, Any] | None = None
            for i, line in enumerate(lines, 1):
                if line.startswith("#"):
                    if cur is not None:
                        file_blocks.append(cur)
                    cur = {"file": rel, "title": line.lstrip("# ").strip(),
                           "L": f"{i}-{len(lines)}", "body": "", "_toks": set()}
                elif cur is not None:
                    cur["body"] += line + "\n"
            if cur is not None:
                file_blocks.append(cur)
            for blk in file_blocks:
                blk["_title_toks"] = frozenset(_tokens(blk["title"]))
                if not blk["_toks"]:
                    blk["_toks"] = frozenset(_tokens(blk["title"] + " " + blk["body"][:2000]))
                blk["_domain"] = detect_domain(blk["title"] + " " + blk["body"][:600])[0]
        blocks.extend(file_blocks)
    return blocks


def _ensure_index() -> tuple[list[dict[str, Any]] | None, str | None]:
    """懒加载索引，双检锁。返回 (blocks, error)——error 非 None 时 blocks 为空。"""
    global _index, _index_error, _index_error_at
    if _index is not None:
        return _index, None
    with _lock:
        if _index is not None:
            return _index, None
        if _index_error is not None and (time.monotonic() - _index_error_at) < _INDEX_ERROR_TTL_SECONDS:
            return None, _index_error
        _index_error = None
        if not KB_ROOT.is_dir():
            _index_error = f"KB root not found: {KB_ROOT}"
            _index_error_at = time.monotonic()
            LOG.warning("kb_bridge: %s", _index_error)
            return None, _index_error
        try:
            blocks = _build_index()
        except Exception as exc:  # noqa: BLE001 — KB 失败绝不影响主流程
            _index_error = f"KB index build failed: {exc}"
            _index_error_at = time.monotonic()
            LOG.warning("kb_bridge: %s", _index_error)
            return None, _index_error
        if not blocks:
            _index_error = f"no section blocks built from {KB_ROOT}"
            _index_error_at = time.monotonic()
            LOG.warning("kb_bridge: %s", _index_error)
            return None, _index_error
        LOG.info("kb_bridge: index ready, %s blocks from %s", len(blocks), KB_ROOT)
        _index = blocks
        return _index, None


def search_sections(query: str, category: str | None = None, limit: int = MAX_HITS) -> dict[str, Any]:
    """题面信号 → 章节级命中（带 文件:行号 出处）。KB 不可用时返回空结果。"""
    empty: dict[str, Any] = {"query": query, "results": [], "error": None}
    blocks, error = _ensure_index()
    if error is not None or not blocks:
        empty["error"] = error
        return empty
    q_toks = _tokens(query)
    if not q_toks:
        return empty

    domain, strength = detect_domain(query)
    # 歧义词降权：纯歧义词不参与计分（KB 实测：单查"溢出"会把 BigInt溢出 排在堆溢出前）
    eff_toks = q_toks - AMBIGUOUS if len(q_toks - AMBIGUOUS) > 0 else q_toks

    scored: list[dict[str, Any]] = []
    for blk in blocks:
        title_toks = blk.get("_title_toks")
        if title_toks is None:
            title_toks = _tokens(blk["title"])
        t_hit = len(eff_toks & title_toks)
        b_hit = len(eff_toks & blk["_toks"])
        if not t_hit and not b_hit:
            continue
        score = t_hit * 3.0 + b_hit * 0.6
        if domain and strength >= 2:
            file_dom = blk.get("_domain")
            if file_dom and file_dom != domain:
                score *= 0.35
        if category and FILE_CATEGORY_HINT.get(blk["file"]) == category:
            score *= 1.3
        scored.append(
            {"kind": "section", "file": blk["file"], "source": f"{blk['file']}:{blk['L'].split('-')[0]}",
             "section": blk["title"], "L": blk["L"], "score": round(score, 2),
             "snippet": _snippet(blk["body"], query)}
        )
    scored.sort(key=lambda h: -h["score"])
    return {"query": query, "results": scored[:limit], "error": None}


def _render_hit(hit: dict[str, Any]) -> str:
    head = f"- {hit['section']}（{hit['source']}）"
    snippet = hit.get("snippet", "").strip()
    if len(snippet) > PER_HIT_BUDGET:
        snippet = snippet[:PER_HIT_BUDGET].rstrip() + "…"
    return f"{head}\n  {snippet}" if snippet else head


def render_kb_hint(results: list[dict[str, Any]]) -> str:
    """将已命中的章节结果渲染为 {kb_section} 块，避免重复触发检索。"""
    if not results:
        return ""
    lines = [
        "",
        "### 参考打法（按本题观察信号在知识库命中的章节，出处可在需要时精读）",
    ]
    used = len(lines[0]) + len(lines[1]) + 1
    rendered: list[str] = []
    for hit in results:
        text = _render_hit(hit)
        cost = len(text) + 1
        if used + cost > KB_HINT_BUDGET:
            break
        rendered.append(text)
        used += cost
    if not rendered:
        return ""
    lines.extend(rendered)
    lines.append(
        "需要更多打法/payload/历史WP时，可向操作员提供的知识库检索入口查询："
        "curl \"http://host.docker.internal:8000/kb/search?q=<观察到的信号>\" "
        "或 /kb/payload?vuln=<漏洞类型> 或 /kb/wp?q=<关键词>"
    )
    return "\n".join(lines) + "\n"


def build_kb_hint(query: str, category: str | None = None) -> str:
    """检索结果 → {kb_section} 块。空结果/KB 不可用 → 空串（插槽整段消失）。"""
    outcome = search_sections(query, category)
    return render_kb_hint(outcome.get("results") or [])


# ===================================================================== P4：预热
#
# WP 索引（1049 篇 yaml frontmatter）首次构建 ~13s。不预热的话这笔开销落在
# 比赛开场第一个 /kb/* 请求上。app.py lifespan 起 daemon 线程调 warmup()，
# server 起几秒后全部索引就绪；ZORVYN_KB_WARMUP=0 可关（测试用）。


def warmup() -> None:
    """预热全部 KB 索引（章节/WP/traps/payload）。任何失败只打日志。"""
    try:
        blocks, error = _ensure_index()
        if error:
            LOG.info("kb warmup skipped: %s", error)
            return
        wp = _ensure_wp_index()
        traps = _ensure_traps()
        payload = _ensure_payload_sections()
        LOG.info(
            "kb warmup done: %s section blocks, %s wp, %s trap signals, %s payload sections",
            len(blocks or []), len(wp), len(traps), len(payload),
        )
    except Exception:  # noqa: BLE001 — 预热失败不影响服务，首个请求会重试懒加载
        LOG.warning("kb warmup failed", exc_info=True)


def reset_cache() -> None:
    """测试钩子：清全部索引缓存与错误态（章节/WP/traps/payload）。
    注意不清 _dedup 无状态项（无缓存）。"""
    global _index, _index_error, _index_error_at, _wp_index, _traps, _payload_sections
    with _lock:
        _index = None
        _index_error = None
        _index_error_at = 0.0
        _wp_index = None
        _traps = None
        _payload_sections = None


# ===================================================================== P3：WP / traps / payload
#
# worker 自助检索的三个数据层。全部懒加载 + 双检锁（与章节索引同模式），
# 失败返回空结果不抛——自助检索是 worker 的可选项，不是必经路径。

PAYLOAD_FILE = "PAYLOAD-CHEATSHEET.md"
WP_DIR_REL = "CTF大赛WP集合/articles"
TRAPS_JSON_REL = "traps/traps.json"

# PAYLOAD-CHEATSHEET 十大节 → 常用别名。没命中别名时退回标题子串匹配。
PAYLOAD_ALIASES: dict[str, str] = {
    "sql": "SQL注入", "sqli": "SQL注入",
    "rce": "命令执行", "cmd": "命令执行", "命令执行": "命令执行",
    "lfi": "文件包含", "文件包含": "文件包含",
    "ssti": "SSTI", "模板注入": "SSTI",
    "jwt": "JWT",
    "ssrf": "SSRF",
    "upload": "文件上传", "文件上传": "文件上传",
    "deser": "反序列化", "unserialize": "反序列化", "反序列化": "反序列化",
    "encode": "编码解码", "编码": "编码解码",
    "archive": "压缩包", "misc": "压缩包", "压缩包": "压缩包",
}

PAYLOAD_SECTION_MAX_CHARS = 3000
SEARCH_LIMIT_CAP = 20

_wp_index: list[dict[str, Any]] | None = None
_traps: list[dict[str, Any]] | None = None
_payload_sections: list[dict[str, str]] | None = None


def get_stats() -> dict[str, Any]:
    """轻量读取 KB 统计信息（不触发全量 YAML 索引解析）。"""
    if not KB_ROOT.is_dir():
        return {
            "available": False,
            "section_files": 0,
            "wp_count": 0,
            "trap_count": 0,
        }
    section_files = sum(1 for rel in SECTION_FILES if (KB_ROOT / rel).is_file())
    if _wp_index is not None:
        wp_count = len(_wp_index)
    else:
        wp_dir = KB_ROOT / WP_DIR_REL
        wp_count = (
            sum(1 for fn in os.listdir(wp_dir) if fn.endswith(".md"))
            if wp_dir.is_dir()
            else 0
        )
    if _traps is not None:
        trap_count = len(_traps)
    else:
        traps_path = KB_ROOT / TRAPS_JSON_REL
        trap_count = 0
        if traps_path.is_file():
            try:
                data = json.loads(traps_path.read_text(encoding="utf-8", errors="replace"))
                if isinstance(data, list):
                    trap_count = len(data)
                elif isinstance(data, dict) and isinstance(data.get("signals"), list):
                    trap_count = len(data["signals"])
            except Exception:  # noqa: BLE001
                trap_count = 0
    return {
        "available": (section_files + wp_count + trap_count) > 0,
        "section_files": section_files,
        "wp_count": wp_count,
        "trap_count": trap_count,
    }


def _ensure_wp_index() -> list[dict[str, Any]]:
    """1049 篇 WP 的 frontmatter 索引，懒加载一次（移植自 KB mcp 的 _load_wp_index）。

    只留检索要用的字段，攻击链等长字段留在原文里——结果给文件名让 worker 自己精读。
    """
    global _wp_index
    if _wp_index is not None:
        return _wp_index
    with _lock:
        if _wp_index is not None:
            return _wp_index
        index: list[dict[str, Any]] = []
        wp_dir = KB_ROOT / WP_DIR_REL
        if wp_dir.is_dir():
            for fn in sorted(os.listdir(wp_dir)):
                if not fn.endswith(".md"):
                    continue
                try:
                    with open(wp_dir / fn, "rb") as fh:
                        raw = fh.read()
                    if not raw.startswith(b"---\n"):
                        continue
                    end = raw.find(b"\n---\n", 4)
                    if end < 0:
                        continue
                    import yaml

                    fm = yaml.safe_load(raw[4 : end + 1].decode("utf-8", "replace")) or {}
                except Exception:  # noqa: BLE001 — 单篇坏了跳过，不挡索引
                    continue
                if not isinstance(fm, dict):
                    continue
                blob = " ".join(
                    str(x)
                    for x in (
                        fm.get("title"), fm.get("tags"), fm.get("attack_chain"),
                        fm.get("key_observations"), fm.get("one_liner"),
                        fm.get("subcategory_guess") or fm.get("subcategory"),
                        fm.get("summary"),
                    )
                    if x
                )
                index.append(
                    {
                        "file": fn,
                        "title": str(fm.get("title") or ""),
                        "contest": str(fm.get("contest_normalized") or fm.get("contest") or ""),
                        "year": fm.get("contest_year") or fm.get("year") or "",
                        "category": str(fm.get("category") or ""),
                        "subcategory": str(fm.get("subcategory_guess") or fm.get("subcategory") or ""),
                        "one_liner": str(fm.get("one_liner") or ""),
                        "tags": fm.get("tags") or [],
                        "_toks": frozenset(_tokens(blob)),
                    }
                )
        _wp_index = index
        return _wp_index


def _ensure_traps() -> list[dict[str, Any]]:
    """traps.json（2863 条失败尝试，按信号分组）懒加载。"""
    global _traps
    if _traps is not None:
        return _traps
    with _lock:
        if _traps is not None:
            return _traps
        traps: list[dict[str, Any]] = []
        path = KB_ROOT / TRAPS_JSON_REL
        if path.is_file():
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                for sig in data.get("signals", []):
                    cases: list[dict[str, Any]] = []
                    for case in sig.get("cases") or []:
                        enriched = dict(case)
                        enriched["_toks"] = frozenset(
                            _tokens(f"{case.get('attempt')} {case.get('reason')}")
                        )
                        cases.append(enriched)
                    traps.append(
                        {
                            "signal": str(sig.get("signal") or ""),
                            "when_to_doubt": str(sig.get("when_to_doubt") or ""),
                            "cases": cases,
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                LOG.warning("kb_bridge: cannot load traps.json: %s", exc)
        _traps = traps
        return _traps


def _ensure_payload_sections() -> list[dict[str, str]]:
    """PAYLOAD-CHEATSHEET.md 顶层 ## 节提取，懒加载一次。"""
    global _payload_sections
    if _payload_sections is not None:
        return _payload_sections
    with _lock:
        if _payload_sections is not None:
            return _payload_sections
        sections: list[dict[str, str]] = []
        path = KB_ROOT / PAYLOAD_FILE
        if path.is_file():
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    lines = fh.read().split("\n")
                cur: dict[str, str] | None = None
                for i, line in enumerate(lines, 1):
                    if line.startswith("## "):
                        if cur is not None:
                            sections.append(cur)
                        cur = {"title": line[3:].strip(), "L": str(i), "content": ""}
                    elif cur is not None:
                        cur["content"] += line + "\n"
                if cur is not None:
                    sections.append(cur)
            except Exception as exc:  # noqa: BLE001
                LOG.warning("kb_bridge: cannot parse PAYLOAD-CHEATSHEET: %s", exc)
        _payload_sections = sections
        return _payload_sections


def search_wp(query: str, limit: int = 8) -> list[dict[str, Any]]:
    """按 query 打分搜历史 WP（使用预计算 token 集合）。"""
    q_toks = _tokens(query)
    if not q_toks:
        return []
    denom = len(q_toks) ** 0.5
    hits: list[dict[str, Any]] = []
    for fm in _ensure_wp_index():
        dt = fm.get("_toks")
        if dt is None:
            dt = _tokens(fm.get("_blob", ""))
        if not dt:
            continue
        inter = len(q_toks & dt)
        if inter > 0:
            hits.append(
                {"kind": "wp", "file": fm["file"], "title": fm["title"], "contest": fm["contest"],
                 "year": fm["year"], "category": fm["category"], "subcategory": fm["subcategory"],
                 "one_liner": fm["one_liner"], "score": round(inter / denom, 2)}
            )
    hits.sort(key=lambda h: -h["score"])
    return hits[: max(1, min(limit, SEARCH_LIMIT_CAP))]


def search_traps(query: str, limit: int = 8) -> list[dict[str, Any]]:
    """按 query 搜失败尝试（使用预计算 token 集合）。"""
    q_toks = _tokens(query)
    if not q_toks:
        return []
    denom = len(q_toks) ** 0.5
    hits: list[dict[str, Any]] = []
    for sig in _ensure_traps():
        for case in sig["cases"]:
            dt = case.get("_toks")
            if dt is None:
                dt = _tokens(f"{case.get('attempt')} {case.get('reason')}")
            if not dt:
                continue
            inter = len(q_toks & dt)
            if inter > 0:
                hits.append(
                    {"kind": "trap", "signal": sig["signal"], "when_to_doubt": sig["when_to_doubt"],
                     "attempt": str(case.get("attempt") or ""), "reason": str(case.get("reason") or ""),
                     "source": str(case.get("source") or ""), "score": round(inter / denom, 2)}
                )
    hits.sort(key=lambda h: -h["score"])
    return hits[: max(1, min(limit, SEARCH_LIMIT_CAP))]


def _score_overlap(q_toks: set[str], doc_text: str) -> float:
    """与 KB mcp 的 _score 同款：overlap / sqrt(|query|)。"""
    dt = _tokens(doc_text)
    if not dt or not q_toks:
        return 0.0
    return len(q_toks & dt) / (len(q_toks) ** 0.5)


def search_all(query: str, category: str | None = None, limit: int = 8) -> dict[str, Any]:
    """混合检索：docs 章节 + wp + traps，带领域加权（PWN/Reverse 的知识在 WP 里）。

    domain_guess 与 docs 的领域打压逻辑沿用 search_sections。
    """
    outcome = search_sections(query, category, limit=limit)
    results: list[dict[str, Any]] = list(outcome["results"])
    domain, strength = detect_domain(query)
    wp_hits = search_wp(query, limit=limit)
    trap_hits = search_traps(query, limit=limit)
    if domain in ("pwn", "reverse") and strength >= 2:
        for h in wp_hits:
            h["score"] = round(h["score"] * 2.2, 2)
        for h in results:
            h["score"] = round(h["score"] * 0.7, 2)
    results.extend(wp_hits)
    results.extend(trap_hits)
    results.sort(key=lambda h: -h.get("score", 0))
    return {"query": query, "scope": "all", "domain_guess": domain,
            "results": results[: max(1, min(limit, SEARCH_LIMIT_CAP))], "error": outcome.get("error")}


def payload_section(vuln: str, max_chars: int = PAYLOAD_SECTION_MAX_CHARS) -> dict[str, Any]:
    """按漏洞类型取 PAYLOAD-CHEATSHEET 的节正文。未命中返回 available 列表。"""
    sections = _ensure_payload_sections()
    if not sections:
        return {"vuln": vuln, "found": False, "error": "PAYLOAD-CHEATSHEET.md unavailable"}
    key = vuln.strip()
    mapped = PAYLOAD_ALIASES.get(key.lower()) or PAYLOAD_ALIASES.get(key)
    target = None
    for sec in sections:
        if mapped and mapped in sec["title"]:
            target = sec
            break
    if target is None:
        for sec in sections:
            if key.lower() in sec["title"].lower():
                target = sec
                break
    if target is None:
        return {"vuln": vuln, "found": False,
                "available": [sec["title"] for sec in sections if sec["title"] != "快速导航"]}
    content = target["content"].strip()
    if len(content) > max_chars:
        content = content[:max_chars].rstrip() + "\n…（截断，完整内容见 " f"{PAYLOAD_FILE}:{target['L']}）"
    return {"vuln": vuln, "found": True, "title": target["title"],
            "source": f"{PAYLOAD_FILE}:{target['L']}", "content": content}


# ===================================================================== P4：蒸馏去重
#
# M8 蒸馏（origin='llm'）与 P1 KB 导入（origin='kb_import'）会产生同主题卡：
# 解一道 PHP 反序列化题蒸馏出「POP 链要点」，库里已有 KB 的「PHP 反序列化 POP
# 链构造」——两张同池轮转，浪费注入槽位、times_used 互相稀释。
# find_similar_card 在蒸馏落库前查重：token 重合率够高就视作重复。

# 重合率阈值：实测 LLM 蒸馏卡与 KB 同主题卡的 title+points 重合通常 >0.55；
# 不同主题卡 <0.3。取 0.45 折中——宁可放行（轮转池多一张近重卡）也不误杀
# 换个说法的实战新知。调整前先跑 test_kb_dedup 的边界用例。
DEDUP_THRESHOLD = 0.45

# 实战佐证合并后 points 的总量上限。M8 卡本体 ≤800，佐证把上限放宽到 2000：
# 超过后拒绝合并（佐证丢弃但 WP 与 distill_merged 事件仍在）。
POINTS_MERGE_CAP = 2000


def find_similar_card(
    title: str,
    points: str,
    conn: Any = None,
    exclude_ids: set[str] | None = None,
) -> dict[str, Any] | None:
    """在 technique_cards 里找与 (title, points) 最相似的既有卡。

    评分（v3，FLUXVAULT 误判后重做）——IDF 加权余弦相似度：
    - 卡正文剔除「实战佐证」行再分词：佐证是合并行为自己写进去的，参与
      打分会自我强化（实测 0.697 → 1.982 滚雪球）；
    - 纯数字 token 忽略（模数 251、端口 8080 不构成主题）；
    - IDF 权重代替覆盖率阈值：64 张卡的小语料撑不起「泛词」频率统计
      （「密钥」df=5 才 8%，但照样无区分度），改用 ln(N/(1+df)) 让
      到处出现的词自然轻、领域词（jwks/heap/tcache）自然重；
    - 余弦分母同时归一 query 与卡两侧：长卡不再靠 token 多吸分
      （旧公式只归一 query，AES 大卡把 0.517 顶成 0.617）。

    exclude_ids：同题多卡合并时传入已合并目标，防止两张蒸馏卡挤进同一张
    既有卡（FLUXVAULT 实测 kb_t007 被连灌两行佐证）。

    设计上只做「拦截建议」：调用方（knowledge.distill）决定拦下后怎么办
    （跳过蒸馏 / 在既有卡上追加实战佐证），本函数不写库。
    """
    import math

    q_title = {t for t in _tokens(title) if not t.isdigit()}
    q_body = {t for t in _tokens(points) if not t.isdigit()}
    if not q_title and not q_body:
        return None

    if conn is None:
        from zorvyn.server.db import get_conn

        with get_conn() as local_conn:
            rows = [
                (row["id"], row["title"], row["points"], row["origin"])
                for row in local_conn.execute(
                    "SELECT id, title, points, origin FROM technique_cards"
                )
            ]
    else:
        rows = [
            (row["id"], row["title"], row["points"], row["origin"])
            for row in conn.execute(
                "SELECT id, title, points, origin FROM technique_cards"
            )
        ]

    card_token_sets: list[tuple[str, set[str], set[str], str]] = []
    df: dict[str, int] = {}
    for cid, ctitle, cpoints, corigin in rows:
        body = "\n".join(
            line for line in cpoints.split("\n") if "实战佐证" not in line
        )
        t_toks = {t for t in _tokens(ctitle) if not t.isdigit()}
        b_toks = {t for t in _tokens(body) if not t.isdigit()}
        card_token_sets.append((cid, t_toks, b_toks, corigin))
        for tok in t_toks | b_toks:
            df[tok] = df.get(tok, 0) + 1

    total_cards = max(1, len(rows))

    def _idf(tok: str) -> float:
        # +1 平滑；钳到非负垫底 0.1（df=N 时 ln 项为负，负权重会污染并集分母）
        return max(math.log(total_cards / (1 + df.get(tok, 0))), 0.0) + 0.1

    # 语料外词（df=0）直接弃权——标准检索做法：query 里任何卡都没有的 token
    # 不构成相似证据，留在分母里只会虚增范数（小语料下权重 0.79 vs 命中词
    # 0.1 倒挂，真相似也被压成 miss）。Jaccard 分母 = 并集，天然双向归一，
    # 长卡不再靠 token 多吸分。
    q_title = {t for t in q_title if df.get(t, 0) > 0}
    q_body = {t for t in q_body if df.get(t, 0) > 0}
    if not q_title and not q_body:
        return None

    def _wjaccard(q_toks: set[str], c_toks: set[str]) -> float:
        if not q_toks or not c_toks:
            return 0.0
        inter = q_toks & c_toks
        if not inter:
            return 0.0
        num = sum(_idf(t) for t in inter)
        den = sum(_idf(t) for t in q_toks | c_toks)
        return num / den if den else 0.0

    best: dict[str, Any] | None = None
    best_score = 0.0
    title_by_id = {cid: ctitle for cid, ctitle, _, _ in rows}
    for cid, t_toks, b_toks, corigin in card_token_sets:
        if exclude_ids and cid in exclude_ids:
            continue
        score = _wjaccard(q_title, t_toks) * 2.0 + _wjaccard(q_body, b_toks)
        if score > best_score:
            best_score = score
            best = {"id": cid, "title": title_by_id[cid], "origin": corigin, "score": round(score, 3)}
    if best is not None and best_score >= DEDUP_THRESHOLD:
        return best
    return None
