# tools/search_agent.py
from __future__ import annotations

import atexit
import asyncio
import contextlib
import json
from dataclasses import dataclass
from typing import Any, Dict, Optional, List
from urllib.parse import urlparse

from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from langchain_mcp_tools import convert_mcp_to_langchain_tools
from langchain_core.messages import HumanMessage

from config import MODEL_NAME, OPENAI_BASE_URL, OPENAI_API_KEY, TEMPERATURE
from tools.wait_tool import wait_tool
from tools.job_sites import (
    JOB_SITE_CONFIGS,
    get_job_site_config,
    SITE_FILTER_PROMPTS,
    COMMON_WAIT_PROMPT,
)
from tools.async_runner import AsyncLoopRunner


NEW_PAGE_TIMEOUT_MS = 60000
CLICK_TIMEOUT_MS = 20000


_LOOP = AsyncLoopRunner()
_SITE_LOCKS: Dict[str, asyncio.Lock] = {}


def _get_site_lock(site_key: str) -> asyncio.Lock:
    lock = _SITE_LOCKS.get(site_key)
    if lock is None:
        lock = asyncio.Lock()
        _SITE_LOCKS[site_key] = lock
    return lock


def _resolve_site_key(site_key: Optional[str]) -> str:
    if site_key and site_key in JOB_SITE_CONFIGS:
        return site_key
    return next(iter(JOB_SITE_CONFIGS.keys()))


def _derive_hints(url: str) -> Dict[str, str]:
    u = urlparse(url)
    parts = [p for p in (u.path or "/").split("/") if p]
    path_hint = "/" + "/".join(parts[:2]) if parts else "/"
    return {"url_hint": u.netloc, "path_hint": path_hint}


def _extract_json(text: str) -> Dict[str, Any]:
    s = (text or "").strip()
    if not s:
        raise ValueError("empty model output")

    start = s.find("{")
    if start == -1:
        raise ValueError(f"no json object found in: {s[:200]!r}")

    depth = 0
    in_str = False
    escape = False

    for i in range(start, len(s)):
        ch = s[i]

        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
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
                chunk = s[start : i + 1]
                return json.loads(chunk)

    raise ValueError("unterminated json object")


# ============================================================
# ★ PAGEIDX INT FIX #1
# ============================================================
def _safe_load_state(raw: str | None) -> Dict[str, Any]:
    base = {
        "pageIdx": None,
        "url_hint": None,
        "path_hint": None,
        "last_idx": -1,
        "last_uid": None,
    }
    if not raw:
        return base

    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            for k in base:
                if k in obj:
                    base[k] = obj[k]
    except Exception:
        pass

    # ★ pageIdx 强制 int
    p = base.get("pageIdx")
    try:
        base["pageIdx"] = int(float(p)) if p is not None else None
    except Exception:
        base["pageIdx"] = None

    try:
        base["last_idx"] = int(base.get("last_idx", -1))
    except Exception:
        base["last_idx"] = -1

    lu = base.get("last_uid")
    base["last_uid"] = str(lu) if isinstance(lu, str) and lu.strip() else None

    return base


# ============================================================
# ★ PAGEIDX INT FIX #2
# ============================================================
def _dump_state(state: Dict[str, Any]) -> str:
    p = state.get("pageIdx")
    try:
        p = int(float(p)) if p is not None else None
    except Exception:
        p = None

    out = {
        "pageIdx": p,
        "url_hint": state.get("url_hint"),
        "path_hint": state.get("path_hint"),
        "last_idx": int(state.get("last_idx", -1)),
        "last_uid": state.get("last_uid"),
    }
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


@dataclass
class _Bundle:
    agent: Any
    tools: List[Any]
    cleanup: Any


_BUNDLE_CACHE: Dict[str, _Bundle] = {}


async def _get_or_create_bundle(site_key: str) -> _Bundle:
    if site_key in _BUNDLE_CACHE:
        return _BUNDLE_CACHE[site_key]

    mcp_servers = {
        "chrome-devtools": {
            "command": "npx",
            "args": [
                "-y",
                "chrome-devtools-mcp@latest",
                "--browser-url=http://127.0.0.1:9222",
            ],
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

    b = _Bundle(agent=agent, tools=tools, cleanup=cleanup)
    _BUNDLE_CACHE[site_key] = b
    return b


async def _close(site_key: Optional[str] = None) -> None:
    keys = (
        [site_key]
        if site_key and site_key in _BUNDLE_CACHE
        else list(_BUNDLE_CACHE.keys()) if not site_key else []
    )
    for k in keys:
        b = _BUNDLE_CACHE.pop(k, None)
        if not b:
            continue
        with contextlib.suppress(Exception):
            await b.cleanup()


def build_init_prompt(site_key: str) -> str:
    cfg = get_job_site_config(site_key)
    hints = _derive_hints(cfg.apply_url)
    filters = SITE_FILTER_PROMPTS.get(site_key, "")

    return f"""
你可以使用 Chrome DevTools MCP 浏览器工具。

{COMMON_WAIT_PROMPT}

【初始化（只做一次）】
1) new_page 打开 {cfg.apply_url}，使用工具 wait_for_page 5 秒，
2）：登录检查（必须做，不能跳过），你必须通过sign in(或类似表示标识)先使用google账户或者此公司账户进行登录，如登录则跳过
3) 按规则筛选/排序（严格按下方规则执行；若已在筛选结果页则跳过）
{filters}
   - 每一次需要 click 的步骤，都必须遵守：
     * click 前 take_snapshot 确认 uid
     * click 后 wait_for_page 3-5 秒
     * click 超时：wait_for_page 2 秒 → take_snapshot → 重试一次
4) chrome-devtools/list_pages → chrome-devtools/select_page 当前页面，记住 pageIdx（必须是整数 int）


【输出要求】
- 不要点击岗位
- pageIdx 必须是整数（int），禁止输出 1.0
- 只输出 JSON
{{
  "action":"INIT_DONE",
  "raw_output":"{{\\"pageIdx\\":<int_pageIdx>,\\"url_hint\\":\\"{hints['url_hint']}\\",\\"path_hint\\":\\"{hints['path_hint']}\\",\\"last_idx\\":-1,\\"last_uid\\":null}}"
}}
""".strip()


def build_step_prompt(site_key: str, state: Dict[str, Any]) -> str:
    cfg = get_job_site_config(site_key)
    hints = _derive_hints(cfg.apply_url)

    page_idx = state.get("pageIdx")
    url_hint = state.get("url_hint") or hints["url_hint"]
    path_hint = state.get("path_hint") or hints["path_hint"]
    last_idx = int(state.get("last_idx", -1))

    return f"""
你可以使用 Chrome DevTools MCP 浏览器工具。

{COMMON_WAIT_PROMPT}

【硬性约束】
- 本次必须发生一次 click（岗位或翻页），除非输出 END
- click 后必须 wait_for_page 5 秒
- 禁止 new_page、禁止重新登录、禁止重新筛选
- pageIdx 必须始终是整数（int）

当前 memory：
last_idx = {last_idx}

【第1步：回到正确 tab】
1) chrome-devtools/select_page(pageIdx={page_idx}, bringToFront=true)
2) chrome-devtools/list_pages
3) 若无法确认主 tab，输出 {{"action":"NEED_INIT"}}

【第2步：抽取岗位列表】
A) wait_for_page 2 秒
B) chrome-devtools/take_snapshot
C) 提取左侧岗位卡片 uid 列表
D) 若为空：输出 {{"action":"END"}}

【第3步：按索引推进】
target_idx = last_idx + 1
若越界则翻页，否则点击对应 uid

【第4步：点击并更新 state】
1) chrome-devtools/click(uid=target_uid, timeoutMs={CLICK_TIMEOUT_MS})
2) wait_for_page 5 秒
3) 输出 JSON（pageIdx 必须是整数）：
{{
  "action":"STEP_DONE",
  "raw_output":"{{\\"pageIdx\\":<int_pageIdx>,\\"url_hint\\":\\"{url_hint}\\",\\"path_hint\\":\\"{path_hint}\\",\\"last_idx\\":<int>,\\"last_uid\\":\\"<uid>\\"}}"
}}
""".strip()


async def init_search_agent(site_key: Optional[str] = None) -> Dict[str, Any]:
    site_key = _resolve_site_key(site_key)
    async with _get_site_lock(site_key):
        b = await _get_or_create_bundle(site_key)

        out = await b.agent.ainvoke(
            {"messages": [HumanMessage(content=build_init_prompt(site_key))]},
            config={"timeout": 180_000},
        )
        resp = _extract_json(out["messages"][-1].content)

        if resp.get("action") != "INIT_DONE":
            return {"action": "NEED_INIT"}

        st = _safe_load_state(resp.get("raw_output"))
        return {"action": "INIT_DONE", "raw_output": _dump_state(st)}


async def search_agent_step(site_key: Optional[str], prev_output: str) -> Dict[str, Any]:
    site_key = _resolve_site_key(site_key)
    async with _get_site_lock(site_key):
        b = await _get_or_create_bundle(site_key)
        state = _safe_load_state(prev_output)

        out = await b.agent.ainvoke(
            {"messages": [HumanMessage(content=build_step_prompt(site_key, state))]},
            config={"timeout": 180_000},
        )
        resp = _extract_json(out["messages"][-1].content)

        if resp.get("action") == "STEP_DONE":
            new_state = _safe_load_state(resp.get("raw_output"))
            resp["raw_output"] = _dump_state(new_state)

        return resp


# ============================================================
# ★ PAGEIDX INT FIX #3
# ============================================================
async def close_tab(site_key: Optional[str], raw_output: str) -> None:
    site_key = _resolve_site_key(site_key)
    async with _get_site_lock(site_key):
        b = await _get_or_create_bundle(site_key)
        st = _safe_load_state(raw_output)

        pageIdx = st.get("pageIdx")
        try:
            pageIdx = int(float(pageIdx)) if pageIdx is not None else None
        except Exception:
            pageIdx = None
        if pageIdx is None:
            return

        close_tool = None
        for t in b.tools:
            if "close_page" in (getattr(t, "name", "").lower()):
                close_tool = t
                break
        if close_tool:
            await close_tool.ainvoke({"pageIdx": pageIdx})


async def close_search_agent(site_key: Optional[str] = None) -> None:
    await _close(site_key)


def init_search_agent_sync(site_key: Optional[str] = None) -> Dict[str, Any]:
    return _LOOP.run(init_search_agent(site_key), timeout=300)


def search_agent_step_sync(site_key: Optional[str], *, prev_output: str) -> Dict[str, Any]:
    return _LOOP.run(search_agent_step(site_key, prev_output), timeout=300)


def close_tab_sync(site_key: Optional[str], *, raw_output: str) -> None:
    _LOOP.run(close_tab(site_key, raw_output), timeout=60)


def close_search_agent_sync(site_key: Optional[str] = None) -> None:
    _LOOP.run(close_search_agent(site_key), timeout=300)


@atexit.register
def _on_exit():
    try:
        close_search_agent_sync(None)
    except Exception:
        pass
