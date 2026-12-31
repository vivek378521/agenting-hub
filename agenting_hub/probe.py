import asyncio, json, sys, os
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client


async def probe(s):
    async with asyncio.timeout(15):
        if "command" in s:
            transport = stdio_client(StdioServerParameters(**s))
        else:
            transport = streamablehttp_client(s["url"], headers=s.get("headers"))
        async with transport as streams, ClientSession(*streams[:2]) as client:
            info = await client.initialize()
            tools = await client.list_tools() if info.capabilities.tools else None
            return (
                [t.model_dump(mode="json", exclude_none=True) for t in tools.tools]
                if tools
                else []
            )


if __name__ == "__main__":
    print(json.dumps(asyncio.run(probe(json.load(sys.stdin)))))
