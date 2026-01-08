# tools/apply_agent.py
from __future__ import annotations

import atexit
import asyncio
import json
from typing import Any, Dict, Optional

from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage
from langchain_mcp_tools import convert_mcp_to_langchain_tools

from config import MODEL_NAME, OPENAI_BASE_URL, OPENAI_API_KEY
from tools.async_runner import AsyncLoopRunner
from tools.wait_tool import wait_tool
from tools.job_sites import COMMON_WAIT_PROMPT, get_applied_instructions

NEW_PAGE_TIMEOUT_MS = 60000

_LOOP = AsyncLoopRunner()
_LOCK = asyncio.Lock()
_BUNDLE: Optional[Dict[str, Any]] = None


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
    key = key.lower()
    for t in tools:
        name = (getattr(t, "name", "") or "").lower()
        if key in name:
            return t
    return None


async def _get_bundle():
    global _BUNDLE
    if _BUNDLE is not None:
        return _BUNDLE

    mcp_servers = {
        "chrome-devtools": {
            "command": "npx",
            "args": ["-y", "chrome-devtools-mcp@latest", "--browser-url=http://127.0.0.1:9222"],
        }
    }
    tools, cleanup = await convert_mcp_to_langchain_tools(mcp_servers)
    tools.append(wait_tool)

    # apply_agent 负责真实投递；温度=0 更稳定
    llm = ChatOpenAI(
        model=MODEL_NAME,
        api_key=OPENAI_API_KEY,
        base_url=OPENAI_BASE_URL,
        temperature=0,
    )
    agent = create_agent(model=llm, tools=tools)

    # ★保留 tools，后面要用 close_page
    _BUNDLE = {"agent": agent, "tools": tools, "cleanup": cleanup}
    return _BUNDLE


def _build_prompt(site_key: str, main_page_idx: Optional[int], profile_markdown: str) -> str:
    applied_rules = get_applied_instructions(site_key) or "（该站点暂未配置 APPLIED_INSTRUCTIONS；按页面引导保守填写）"
    profile_text = (profile_markdown or "").strip()
    if not profile_text:
        profile_text = "（空：未提供用户画像；遇到经历类问题请尽量不编造，能跳过则跳过）"

    return f"""
你可以使用 Chrome DevTools MCP 浏览器工具。

{COMMON_WAIT_PROMPT}

【你现在所处位置】
- 主 tab 是岗位详情页（pageIdx={main_page_idx}）。
- 你必须先从主 tab 的 snapshot 找到申请入口 URL，
  再用 new_page 打开申请 tab，在申请 tab 内完成“真实填写/点击/尽量提交”。

========================
【阶段 A：从主 tab 提取申请入口并打开申请 tab】
A1) chrome-devtools/select_page(pageIdx={main_page_idx}, bringToFront=true)
A2) wait_for_page 2 秒
A3) chrome-devtools/take_snapshot
A4) 在 snapshot 中定位 Apply / Apply now / Apply for this job 等申请入口，提取其 href/url
A5) chrome-devtools/new_page(url=<申请入口URL>, timeoutMs={NEW_PAGE_TIMEOUT_MS})
    - 记录返回 apply_pageIdx
A6) wait_for_page 5 秒
A7) chrome-devtools/select_page(pageIdx=apply_pageIdx, bringToFront=true)

【硬性约束】
- 申请入口必须用 href/url 提取 + new_page 打开；不要在主 tab 上直接 click Apply。
- 必须用 take_snapshot 来判断下一步点哪个/填什么；不允许凭空猜测字段。
- 若找不到申请入口 URL：输出 NO_APPLY_URL（不要乱编）。

【用户画像（full profile，用于回答经历/工作详情问题）】
{profile_text}

【站点投递指令（APPLIED_INSTRUCTIONS：{site_key}）】
{applied_rules}
========================
【阶段 B：在申请 tab 内完成投递 demo（真实点击/填写/尽量提交）】
你要“逐屏推进”循环，最多推进 12 次（防止无限循环）：
- 每轮：wait_for_page 1-2 秒 -> take_snapshot -> 找到需要填写/选择的字段 -> 填写/点击 -> 点 Next/Continue/Save and Continue/Review/Submit 推进
- 若出现 Confirmation / application submitted / You have applied：停止（成功）
- 若出现 Submit / Submit application / Review and submit：点击提交（然后等待确认）
提交成功之后，你必须使用工具 wait_for_page 5 秒，

【输出 JSON（只输出 JSON）】
{{
  "status": "DONE|NO_APPLY_URL|NEW_PAGE_FAILED|FAILED",
  "apply_url": "<string>|null",
  "apply_pageIdx": <int>|null,
  "reason": "一句话原因"
}}
""".strip()


async def apply_agent(*, site_key: str, main_page_idx: Optional[int], profile_markdown: str) -> Dict[str, Any]:
    async with _LOCK:
        b = await _get_bundle()

        out = await b["agent"].ainvoke(
            {"messages": [HumanMessage(content=_build_prompt(site_key, main_page_idx, profile_markdown))]},
            config={"timeout": 180_000},
        )

        resp = _extract_json(out["messages"][-1].content)

        status = (resp.get("status") or "DONE").upper()
        if status not in ("DONE", "NO_APPLY_URL", "NEW_PAGE_FAILED", "FAILED"):
            status = "DONE"

        apply_url = resp.get("apply_url", None)
        if isinstance(apply_url, str):
            apply_url = apply_url.strip() or None
        else:
            apply_url = None

        apply_pageIdx = resp.get("apply_pageIdx", None)
        try:
            apply_pageIdx = int(apply_pageIdx) if apply_pageIdx is not None else None
        except Exception:
            apply_pageIdx = None

        reason = (resp.get("reason") or "").strip()[:200]

        # =========================
        # ★关键：成功后关闭申请 tab
        # =========================
        if status == "DONE" and apply_pageIdx is not None:
            try:
                tools = b.get("tools") or []
                close_page = _find_tool(tools, "close_page")
                if close_page:
                    await close_page.ainvoke({"pageIdx": apply_pageIdx})
                    if not reason:
                        reason = "application submitted, tab closed"
            except Exception as e:
                reason = (reason + f" (close tab failed: {e})")[:200]

        return {"status": status, "apply_url": apply_url, "apply_pageIdx": apply_pageIdx, "reason": reason}


def apply_agent_sync(*, site_key: str, main_page_idx: Optional[int], profile_markdown: str) -> Dict[str, Any]:
    return _LOOP.run(
        apply_agent(site_key=site_key, main_page_idx=main_page_idx, profile_markdown=profile_markdown),
        timeout=300,
    )


@atexit.register
def _on_exit():
    global _BUNDLE
    try:
        if _BUNDLE is not None:
            _LOOP.run(_BUNDLE["cleanup"](), timeout=30)
            _BUNDLE = None
    except Exception:
        pass
