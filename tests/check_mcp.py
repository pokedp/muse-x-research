"""Optional real stdio handshake. Run with the official MCP SDK (tested 1.29.0)."""

import asyncio
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    server = (
        Path(__file__).resolve().parents[1]
        / "workspace/custom-connectors/custom.x_research/bin/mcp_server.py"
    )
    network = {
        k: v
        for k, v in os.environ.items()
        if k.lower() in ("http_proxy", "https_proxy", "no_proxy", "ssl_cert_file", "ssl_cert_dir")
    }
    params = StdioServerParameters(env=network, command=sys.executable, args=["-B", str(server)])
    async with stdio_client(params) as (rd, wr):
        async with ClientSession(rd, wr) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            expected = {
                "x_search",
                "x_collect",
                "x_profile",
                "x_post",
                "x_media",
                "x_thread",
                "x_refine",
                "x_stats",
                "x_diagnose",
                "x_links",
                "x_compare",
                "x_verify",
            }
            assert {t.name for t in tools} == expected
            check = await client.call_tool("x_diagnose", {})
            assert check.structuredContent["network"] == "not_tested"
            assert check.structuredContent["layout"] == {"connector": "present", "skill": "present"}
            rejected = await client.call_tool(
                "x_post", {"target": "https://example.org/not-a-post"}
            )
            assert (
                rejected.isError
                and rejected.structuredContent["errors"][0]["code"] == "invalid_request"
            )
            print("PASS: 12 tools discovered, validation error delivered over stdio.")
            if "--live" in sys.argv:
                r = await client.call_tool(
                    "x_search", {"source": "jp", "query": "宇宙", "save": True, "limit": 2}
                )
                d = r.structuredContent
                if r.isError:
                    print("MCP search failed", d or str(r.content)[:250])
                assert not r.isError and len(d["items"]) == 2 and d["matched"] >= 2
                s = await client.call_tool(
                    "x_stats", {"snapshot": d["snapshot"], "group": "author"}
                )
                assert s.structuredContent["matched"] == d["matched"]
                print(
                    "PASS: live MCP search + stats.",
                    d["matched"],
                    "matches,",
                    s.structuredContent["group_count"],
                    "authors",
                )


if __name__ == "__main__":
    asyncio.run(main())
