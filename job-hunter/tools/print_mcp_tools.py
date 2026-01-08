# tools/mcp_probe.py
from __future__ import annotations
import asyncio
from langchain_mcp_tools import convert_mcp_to_langchain_tools

KEYWORDS = {
    "NAVIGATE": ["navigate", "goto", "open", "new_page", "page"],
    "CLICK": ["click", "tap"],
    "TYPE/FILL": ["type", "fill", "input", "set_value"],
    "WAIT": ["wait", "sleep", "load", "networkidle"],
    "EVAL/JS": ["eval", "evaluate", "javascript", "script"],
    "TEXT/CONTENT": ["text", "content", "innertext", "extract", "read"],
    "SCREENSHOT": ["screenshot", "snap", "capture"],
}

async def main():
    mcp_servers = {
        "chrome-devtools": {
            "command": "npx",
            "args": [
                "chrome-devtools-mcp@latest",
                "--browser-url=http://127.0.0.1:9222",
            ],
        }
    }

    tools, cleanup = await convert_mcp_to_langchain_tools(mcp_servers)
    try:
        names = [t.name for t in tools]
        low = [n.lower() for n in names]

        print(f"Total tools: {len(names)}\n")

        for cat, kws in KEYWORDS.items():
            hits = []
            for n in low:
                if any(k in n for k in kws):
                    hits.append(n)
            hits = sorted(set(hits))[:8]  # 最多显示8个，避免太长
            print(f"{cat}: {'YES' if hits else 'NO'}")
            if hits:
                print("  e.g.", ", ".join(hits))
        print("\n(If NAVIGATE/CLICK/TYPE are YES, you can fully automate job sites.)")

    finally:
        try:
            await cleanup()
        except Exception:
            pass

if __name__ == "__main__":
    asyncio.run(main())
