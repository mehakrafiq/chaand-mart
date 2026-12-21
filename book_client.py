"""Book Server client for the Streamlit app (or any plain Python script).

WHAT THIS FILE DOES
    Lets ordinary (non-async) Python code call the Book Server's tools over HTTP,
    with one line:

        import book_client
        book_client.call_tool("book_order_status", order_id="1203", customer="Ayesha")

HOW IT CONNECTS
    The server must already be running in HTTP mode:   uv run python book_server.py --http
    This client reads two settings from .env:
        BOOK_SERVER_URL    where the server is (default http://127.0.0.1:8765/mcp)
        BOOK_SERVER_TOKEN  the shared secret; sent as "Authorization: Bearer <token>"

    Over HTTP the server only offers customer tools. The inventory tool is not there,
    so the Streamlit app cannot change stock through this client.
"""

import asyncio
import os

import httpx2  # the HTTP library the MCP SDK uses
from dotenv import load_dotenv
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

load_dotenv()


def _settings() -> tuple[str, dict]:
    """Read the server URL and build the auth header from .env."""
    url = os.environ.get("BOOK_SERVER_URL", "http://127.0.0.1:8765/mcp")
    token = os.environ.get("BOOK_SERVER_TOKEN", "")
    return url, {"Authorization": f"Bearer {token}"}


async def _with_client(work):
    """Open one connection to the server, run `work(client)`, then close the connection."""
    url, headers = _settings()
    async with httpx2.AsyncClient(headers=headers, timeout=30) as http:
        async with Client(streamable_http_client(url, http_client=http)) as client:
            return await work(client)


def list_tools() -> list[str]:
    """Names of the tools this connection is allowed to use."""
    async def work(client):
        return [tool.name for tool in (await client.list_tools()).tools]
    return asyncio.run(_with_client(work))


def call_tool(name: str, **arguments) -> dict:
    """Call one Book Server tool and return its result as a dict.

    Problems come back as {"error": "..."} so a Streamlit page can show them instead of crashing.
    """
    async def work(client):
        result = await client.call_tool(name, arguments)
        if result.is_error:  # e.g. unknown tool or bad arguments
            return {"error": " ".join(getattr(part, "text", "") for part in result.content).strip()}
        return result.structured_content or {}
    try:
        return asyncio.run(_with_client(work))
    except Exception as e:  # server not running, wrong token, network problem...
        # The SDK wraps the real problem inside ExceptionGroups; dig down to the first real one.
        while isinstance(e, BaseExceptionGroup) and e.exceptions:
            e = e.exceptions[0]
        return {"error": f"Could not reach the Book Server: {type(e).__name__}: {e}"}


if __name__ == "__main__":
    # Quick check from a terminal:  uv run python book_client.py
    print(list_tools())
    print(call_tool("book_browse_catalog", search="khussa"))
