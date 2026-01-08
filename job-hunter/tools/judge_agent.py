# tools/judge_agent.py
from __future__ import annotations

import atexit
import asyncio
import contextlib
import json
import re
from datetime import date
from typing import Any, Dict, Optional
from urllib.parse import urlparse, parse_qsl

from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage
from langchain_mcp_tools import convert_mcp_to_langchain_tools

from config import MODEL_NAME, OPENAI_BASE_URL, OPENAI_API_KEY, TEMPERATURE
from tools.async_runner import AsyncLoopRunner
from tools.wait_tool import wait_tool
from tools.job_sites import SITE_MATCH_INSTRUCTIONS, COMMON_WAIT_PROMPT, get_job_site_config

# cutoff：只允许 Python 在这里做 STOP 裁决
CUTOFF_DATE = date(2025, 11, 1)

COMMON_APPLIED_INSTRUCTIONS = (
    "- 若页面明确出现 'You have applied' / 'application submitted' 等明确已投递提示，视为已投递。\n"
    "- 若明确出现 'View application' 且语义为查看已提交申请，视为已投递。\n"
    "- 若只是出现 'Apply' / 'Apply now' 等按钮，不视为已投递。\n"
)

_LOOP = AsyncLoopRunner()
_SITE_LOCKS: Dict[str, asyncio.Lock] = {}
_BUNDLE_CACHE: Dict[str, Any] = {}

_BAD_PREFIX = ("about:blank", "chrome://newtab", "chrome-extension://")
_BAD_PAGE_RE = re.compile(r"(新标签页|不是岗位详情页|空白|blank|new tab|newtab)", re.I)
_DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _get_site_lock(site_key: str) -> asyncio.Lock:
    if site_key not in _SITE_LOCKS:
        _SITE_LOCKS[site_key] = asyncio.Lock()
    return _SITE_LOCKS[site_key]


def _extract_json(text: str) -> Dict[str, Any]:
    s = (text or "").strip()
    if not s:
        raise ValueError("empty model output")

    start = s.find("{")
    if start == -1:
        raise ValueError(f"no json object found in: {s[:200]!r}")

    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(s)):
        ch = s[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(s[start : i + 1])

    raise ValueError("unterminated json")


def _find_tool(tools: list[Any], key: str):
    """
    兼容 chrome-devtools/list_pages 这类名字。
    """
    want = key.lower().replace("_", "")
    for t in tools:
        name = (getattr(t, "name", "") or "").lower()
        n = name.replace("_", "").replace("-", "").replace(".", "").replace("/", "")
        if want in n:
            return t
    return None


def _parse_iso_date(s: Optional[str]) -> Optional[date]:
    if not s or not isinstance(s, str):
        return None
    s = s.strip()
    if not _DATE_ISO_RE.match(s):
        return None
    try:
        y, m, d = s.split("-")
        return date(int(y), int(m), int(d))
    except Exception:
        return None


def _derive_url_hints(apply_url: str) -> dict:
    u = urlparse(apply_url)
    domain = (u.netloc or "").lower()

    parts = [p for p in (u.path or "").split("/") if p]
    path_tokens = []
    if parts:
        path_tokens.append("/" + parts[0].lower())
    if len(parts) >= 2:
        path_tokens.append("/" + parts[1].lower())

    q_tokens = []
    for k, v in parse_qsl(u.query or "", keep_blank_values=True):
        k = (k or "").strip().lower()
        v = (v or "").strip().lower()
        if k:
            q_tokens.append(k)
        if v:
            q_tokens.append(v[:32])

    return {"domain": domain, "path_tokens": path_tokens, "q_tokens": q_tokens}


def _score_page(url: str, title: str, site_name: str, hints: dict) -> int:
    u = (url or "").lower()
    t = (title or "").lower()

    if not u or u.startswith(_BAD_PREFIX):
        return -99999

    score = 0
    domain = (hints.get("domain") or "").lower()
    if domain and domain in u:
        score += 1000

    for tok in hints.get("path_tokens") or []:
        if tok and tok in u:
            score += 80

    for tok in hints.get("q_tokens") or []:
        if tok and tok in u:
            score += 20

    name = (site_name or "").strip().lower()
    if name and name in t:
        score += 30

    return score


async def _get_bundle(site_key: str):
    if site_key in _BUNDLE_CACHE:
        return _BUNDLE_CACHE[site_key]

    mcp_servers = {
        "chrome-devtools": {
            "command": "npx",
            "args": ["-y", "chrome-devtools-mcp@latest", "--browser-url=http://127.0.0.1:9222"],
        }
    }
    tools, cleanup = await convert_mcp_to_langchain_tools(mcp_servers)
    tools.append(wait_tool)

    llm = ChatOpenAI(
        model=MODEL_NAME,
        api_key=OPENAI_API_KEY,
        base_url=OPENAI_BASE_URL,
        temperature=TEMPERATURE,
    )
    agent = create_agent(model=llm, tools=tools)

    b = {"agent": agent, "tools": tools, "cleanup": cleanup}
    _BUNDLE_CACHE[site_key] = b
    return b


async def _force_select_site_tab(site_key: str, b: Dict[str, Any]) -> Optional[int]:
    """
    通用 tab 定位：基于 job_sites.apply_url + name 自动推导 URL 特征，
    在 judge 自己的 MCP 会话 list_pages -> 打分 -> select_page。
    """
    tools = b.get("tools") or []
    list_pages = _find_tool(tools, "list_pages")
    select_page = _find_tool(tools, "select_page")
    if not list_pages or not select_page:
        return None

    pages = await list_pages.ainvoke({})

    page_list = None
    if isinstance(pages, dict):
        page_list = pages.get("pages") or pages.get("result") or pages.get("data")
    elif isinstance(pages, list):
        page_list = pages

    if not isinstance(page_list, list) or not page_list:
        return None

    cfg = get_job_site_config(site_key)
    hints = _derive_url_hints(cfg.apply_url)

    best = None  # (score, idx)
    non_blank_fallback = None

    for p in page_list:
        if not isinstance(p, dict):
            continue
        url = p.get("url") or p.get("pageURL") or p.get("pageUrl") or ""
        title = p.get("title") or ""
        idx = p.get("pageIdx", None)

        try:
            idx_i = int(idx)
        except Exception:
            continue

        u = (url or "").lower()
        if u and not u.startswith(_BAD_PREFIX) and non_blank_fallback is None:
            non_blank_fallback = idx_i

        score = _score_page(url, title, cfg.name, hints)
        if best is None or score > best[0]:
            best = (score, idx_i)

    if best is None:
        return None

    chosen_idx = best[1]
    if best[0] < 50 and non_blank_fallback is not None:
        chosen_idx = non_blank_fallback

    await select_page.ainvoke({"pageIdx": int(chosen_idx), "bringToFront": True})
    return int(chosen_idx)


def _build_date_extract_prompt(site_key: str) -> str:
    cutoff = CUTOFF_DATE.isoformat()
    return f"""
你可以使用 Chrome DevTools MCP 浏览器工具。

{COMMON_WAIT_PROMPT}
【任务：只抽取发布日期】
- 禁止 chrome-devtools/new_page，禁止打开任何新页面。
- 必须先 wait_for_page 2 秒，再 take_snapshot。
- 你只需要从页面内容里抽取“发布日期”，输出 ISO 格式 YYYY-MM-DD。
- 如果找不到发布日期，pub_date 输出 null。
- 不要做任何比较，不要输出 STOP/GO/APPLY。
- 只输出严格 JSON（且只输出 JSON）。

【提示词】
- 页面可能写作 Posted / Date posted / Posted on / 发布日期 等

【输出 JSON（只输出 JSON）】
{{
  "pub_date": "YYYY-MM-DD" | null,
  "reason": "一句话：你从哪看到的/为什么没找到"
}}

cutoff 仅供你理解：{cutoff}
""".strip()


def _build_match_prompt(site_key: str) -> str:
    match_rules = (SITE_MATCH_INSTRUCTIONS.get(site_key) or "").strip()
    return f"""
你可以使用 Chrome DevTools MCP 浏览器工具。

{COMMON_WAIT_PROMPT}
【任务：只做匹配判断（禁止 STOP）】
- 禁止 chrome-devtools/new_page，禁止打开任何新页面。
- 必须先 wait_for_page 2 秒，再 take_snapshot。
- 只允许 action=GO 或 APPLY（禁止 STOP）。
- 只输出严格 JSON（且只输出 JSON）。

【已投递判断】
{COMMON_APPLIED_INSTRUCTIONS}

【匹配判断（站点规则）】
{match_rules}

【输出 JSON（只输出 JSON）】
{{
  "action": "GO|APPLY",
  "reason": "一句话原因"
}}
""".strip()


async def judge_agent(site_key: str, main_page_idx: Optional[int] = None) -> Dict[str, Any]:
    async with _get_site_lock(site_key):
        b = await _get_bundle(site_key)

        # 尽力选对 tab（选不到也不要 STOP）
        try:
            await _force_select_site_tab(site_key, b)
        except Exception:
            pass

        # =========================
        # Stage A：抽发布日期（LLM 只抽取，不决策）
        # =========================
        try:
            out_a = await b["agent"].ainvoke(
                {"messages": [HumanMessage(content=_build_date_extract_prompt(site_key))]},
                config={"timeout": 180_000},
            )
            a = _extract_json(out_a["messages"][-1].content)
        except Exception as e:
            a = {"pub_date": None, "reason": f"date_extract_exception:{str(e)[:80]}"}

        pub_date = _parse_iso_date(a.get("pub_date"))
        a_reason = (a.get("reason") or "").strip()[:120]

        # Python cutoff 裁决：唯一 STOP 出口
        if pub_date is not None and pub_date < CUTOFF_DATE:
            return {
                "action": "STOP",
                "reason": f"[PY_STOP] pub_date={pub_date.isoformat()} < cutoff={CUTOFF_DATE.isoformat()}. {a_reason}"[:200],
            }

        # =========================
        # Stage B：匹配判断（LLM 只能 GO/APPLY）
        # =========================
        try:
            out_b = await b["agent"].ainvoke(
                {"messages": [HumanMessage(content=_build_match_prompt(site_key))]},
                config={"timeout": 180_000},
            )
            bresp = _extract_json(out_b["messages"][-1].content)
        except Exception as e:
            return {"action": "GO", "reason": f"[PY_MATCH] exception:{str(e)[:160]}"[:200]}

        action = (bresp.get("action") or "GO").upper()
        if action not in ("GO", "APPLY"):
            action = "GO"
        reason = (bresp.get("reason") or "").strip()[:180]

        # 页面不对时不允许 STOP，这里也保底成 GO
        if _BAD_PAGE_RE.search(reason or ""):
            action = "GO"

        # 附带 pub 方便你 debug（不影响逻辑）
        pub_tag = pub_date.isoformat() if pub_date is not None else "null"
        reason = f"[pub={pub_tag}] {reason}"[:200]

        return {"action": action, "reason": reason}


def judge_agent_sync(site_key: str, *, main_page_idx: Optional[int] = None) -> Dict[str, Any]:
    return _LOOP.run(judge_agent(site_key, main_page_idx), timeout=300)


@atexit.register
def _on_exit():
    try:
        for _, b in list(_BUNDLE_CACHE.items()):
            with contextlib.suppress(Exception):
                _LOOP.run(b["cleanup"](), timeout=30)
        _BUNDLE_CACHE.clear()
    except Exception:
        pass
