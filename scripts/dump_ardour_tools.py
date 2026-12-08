"""Save Ardour's MCP tool list (names + input schemas) to docs/ardour-mcp-tools.json.

Usage: .venv/bin/python scripts/dump_ardour_tools.py [url]
"""

import asyncio
import json
import sys
from pathlib import Path

from mcp import Client

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:4820/mcp"
OUT = Path(__file__).resolve().parent.parent / "docs" / "ardour-mcp-tools.json"


async def main() -> None:
    async with Client(URL) as client:
        result = await client.list_tools()
        tools = [
            {
                "name": t.name,
                "description": t.description,
                "inputSchema": t.input_schema,
                "outputSchema": t.output_schema,
            }
            for t in result.tools
        ]
    OUT.write_text(json.dumps(tools, indent=2) + "\n")
    print(f"{len(tools)} tools -> {OUT}")
    for t in tools:
        print(" ", t["name"])


if __name__ == "__main__":
    asyncio.run(main())
