"""The help desk's link to the Book Server (our MCP server).

THE RULE THIS FILE FOLLOWS: the app starts the MCP server itself.
    When the help desk starts, it switches the Book Server on as its own helper program
    ("stdio": the two talk through a private pipe inside the same box) and keeps it running.
    No address, no second window, nothing to start by hand. That is why it works on Streamlit too:
    wherever the app goes, the server goes with it. If the helper ever stops, the next question
    starts it again.

WHICH TOOLS THE HELP DESK BORROWS
    Only the ones in USE below. The help desk keeps its own tools for orders, exchanges and refunds
    (they check the customer's name and send refunds to staff). The Book Server adds what the help
    desk can't do by itself: prices of our women's items, and requesting a NEW order.
    The tool descriptions and inputs come from the server itself (that is the point of MCP).
"""

import asyncio
import concurrent.futures
import os
import sys
import threading
from pathlib import Path

from mcp import Client, StdioServerParameters

HERE = Path(__file__).resolve().parent
USE = ("book_browse_catalog", "book_request_order")
START_TIMEOUT = 90   # seconds; the first start on a fresh computer can be slow
CALL_TIMEOUT = 45

# How the app starts the server: the same Python that runs the app, running book_server.py.
# No --http and no --role: stdio with customer tools only (the stock-editing tool is never offered).
SERVER = StdioServerParameters(command=sys.executable, args=[str(HERE / "book_server.py")],
                               env={**os.environ}, cwd=str(HERE))


def _first_real_error(e: BaseException) -> BaseException:
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        e = e.exceptions[0]
    return e


class _BookServer:
    """Runs the Book Server in the background for as long as the app runs."""

    def __init__(self):
        self.lock = threading.Lock()
        self.loop = None
        self.queue = None
        self.tools = ()
        self.alive = False
        self.error = ""

    def _ensure_started(self):
        with self.lock:
            if self.alive:
                return
            self.loop = asyncio.new_event_loop()
            threading.Thread(target=self.loop.run_forever, daemon=True, name="book-server-link").start()
            ready = concurrent.futures.Future()
            asyncio.run_coroutine_threadsafe(self._serve(ready), self.loop)
            try:
                self.tools = ready.result(timeout=START_TIMEOUT)
                self.alive, self.error = True, ""
                print(f"mcp_link: Book Server started by the app ({len(self.tools)} tools)", file=sys.stderr)
            except Exception as e:
                self.error = str(_first_real_error(e)) or type(e).__name__
                print(f"mcp_link: Book Server did not start: {self.error}", file=sys.stderr)

    async def _serve(self, ready):
        """One long-running job: start the server, list its tools, then answer calls until stopped."""
        self.queue = asyncio.Queue()
        try:
            async with Client(SERVER, read_timeout_seconds=START_TIMEOUT) as client:
                listed = (await client.list_tools()).tools
                ready.set_result(tuple(
                    {"name": t.name, "description": "[Book Server, via MCP] " + (t.description or ""),
                     "input_schema": t.input_schema}
                    for t in listed if t.name in USE))
                while True:
                    name, arguments, reply = await self.queue.get()
                    try:
                        result = await client.call_tool(name, arguments)
                        if result.is_error:
                            reply.set_result({"error": " ".join(getattr(p, "text", "") for p in result.content)
                                              .strip()})
                        else:
                            reply.set_result(result.structured_content or {})
                    except Exception as e:
                        reply.set_result({"error": f"The Book Server could not answer: {_first_real_error(e)}"})
        except BaseException as e:
            if not ready.done():
                ready.set_exception(e if isinstance(e, Exception) else RuntimeError(str(e)))
        finally:
            self.alive = False

    def claude_tools(self) -> tuple:
        self._ensure_started()
        return self.tools if self.alive else ()

    def call(self, name: str, arguments: dict) -> dict:
        self._ensure_started()
        if not self.alive:
            return {"error": f"The Book Server is not running: {self.error}"}
        reply = concurrent.futures.Future()
        asyncio.run_coroutine_threadsafe(self.queue.put((name, arguments, reply)), self.loop)
        try:
            return reply.result(timeout=CALL_TIMEOUT)
        except concurrent.futures.TimeoutError:
            return {"error": "The Book Server took too long to answer."}


_server = _BookServer()


def claude_tools() -> tuple:
    """The Book Server tools we use, as Claude tool definitions. () if the server can't start."""
    return _server.claude_tools()


def call_tool(name: str, arguments: dict) -> dict:
    return _server.call(name, arguments)


def status() -> str:
    tools = claude_tools()
    return f"running · started by this app · {len(tools)} tools" if tools else "could not start"


if __name__ == "__main__":
    # Quick check from a terminal:  uv run python mcp_link.py
    import time
    t = time.time()
    print("Book Server:", status(), f"({time.time() - t:.1f}s to start)")
    for tool in claude_tools():
        print(" -", tool["name"])
    t = time.time()
    print(call_tool("book_browse_catalog", {"search": "khussa"}), f"({time.time() - t:.1f}s)")
    t = time.time()
    print(call_tool("book_browse_catalog", {"search": "kurta"}), f"({time.time() - t:.1f}s)")
