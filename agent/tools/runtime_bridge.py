"""Private newline JSON pipe for one owned runtime. No MCP transport or listener."""
import asyncio
import json
import sys

import mcp_server as runtime


async def main():
    pending = set()
    output = asyncio.Lock()

    async def dispatch(request):
        reply = {"id": request["id"]}
        try:
            if request["op"] == "catalog":
                tools = await runtime.mcp.list_tools()
                reply["result"] = [tool.model_dump(mode="json", by_alias=True, exclude_none=True) for tool in tools]
            elif request["op"] == "call":
                runtime.bridge_request.set(str(request["id"]))
                result = await runtime.mcp.call_tool(request["name"], request["arguments"])
                payload = {}
                if isinstance(result, tuple):
                    result, payload["structuredContent"] = result
                payload["content"] = [item.model_dump(mode="json", by_alias=True, exclude_none=True) for item in result]
                reply["result"] = payload
            else:
                raise ValueError("Unknown runtime operation")
            data = json.dumps(reply, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n"
        except Exception as error:
            # Serialization failures must complete the pending request as well.
            data = json.dumps({"id": request["id"], "error": str(error)}).encode("ascii") + b"\n"
        async with output:
            await asyncio.to_thread(sys.stdout.buffer.write, data)
            await asyncio.to_thread(sys.stdout.buffer.flush)

    async with runtime.lifespan(None):
        try:
            while line := await asyncio.to_thread(sys.stdin.buffer.readline):
                if len(pending) >= 64:
                    await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                task = asyncio.create_task(dispatch(json.loads(line)))
                pending.add(task)
                task.add_done_callback(pending.discard)
        finally:
            await asyncio.gather(*pending, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(main())
