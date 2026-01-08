# tools/wait_tool.py
from __future__ import annotations

import time
from typing import Optional
from pydantic import BaseModel, Field
from langchain_core.tools import StructuredTool


class WaitArgs(BaseModel):
    """Arguments for wait_for tool."""
    seconds: int = Field(
        5,
        description="How many seconds to wait. Typically 2–10 seconds."
    )


def _wait_for_impl(seconds: int = 5) -> str:
    """Block execution for a given number of seconds."""
    if seconds < 1:
        seconds = 1
    if seconds > 60:
        seconds = 60
    time.sleep(seconds)
    return f"Waited for {seconds} seconds to allow the page to load."


wait_tool = StructuredTool.from_function(
    func=_wait_for_impl,
    name="wait_for_page",
    description=(
        "Wait / sleep for a given number of seconds before continuing. "
        "Use this after navigation, clicking links, or any action that may "
        "trigger a page load or heavy DOM update."
    ),
    args_schema=WaitArgs,
)
