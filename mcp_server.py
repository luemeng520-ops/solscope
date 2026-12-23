#!/usr/bin/env python3
"""Zero-dependency Model Context Protocol (MCP) stdio server for SolScope.

Exposes two tools over JSON-RPC 2.0 stdio so Claude Desktop, Cursor, Antigravity,
or any MCP-compatible AI agent can run deterministic Solana safety checks directly:
  - analyze_solana_token(query): Live Mainnet RPC + DexScreener analysis + 0-100 score.
  - benchmark_solana_rpc(mint?): Measure latency & HTTP status (200/429/403) across RPCs.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from analyzer import PRESET_MINTS, analyze_token, get_rpc_list, get_session  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "solscope", "version": "0.2.0"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "analyze_solana_token",
        "description": (
            "Run deterministic Solana token due diligence using the 0-CU free pre-filter "
            "(live Mainnet RPC + DexScreener pools) with optional escalation to Birdeye MCP "
            "(`mcp.birdeye.so` -> `get-defi-token_security`, 30 CU) only when public RPC "
            "hits HTTP 429/403. Returns a 0-100 Safety & Liquidity Health Score and plain-English brief."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Token symbol (e.g., JUP, BONK, WIF, PYTH) or Solana SPL mint address.",
                }
            },
            "required": ["query"],
        },
    },
    {
        "name": "benchmark_solana_rpc",
        "description": (
            "Benchmark configured Solana RPC endpoints (default public mainnet + publicnode, "
            "or custom SOLANA_RPC_URL such as a local Lantern RPC) for latency and HTTP 429/403 limits."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mint": {
                    "type": "string",
                    "description": "Optional SPL mint address to benchmark (defaults to JUP).",
                }
            },
        },
    },
]


def benchmark_rpc(mint: str = "") -> dict[str, Any]:
    target = mint.strip() or PRESET_MINTS["JUP"]
    session = get_session()
    methods = [
        ("getAccountInfo", [target, {"encoding": "jsonParsed"}]),
        ("getTokenSupply", [target]),
        ("getTokenLargestAccounts", [target]),
    ]
    results: list[dict[str, Any]] = []
    for endpoint in get_rpc_list():
        ep_rows: list[dict[str, Any]] = []
        for method, params in methods:
            t0 = time.perf_counter()
            try:
                r = session.post(
                    endpoint,
                    json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                    headers={"Content-Type": "application/json"},
                    timeout=12,
                )
                ms = int((time.perf_counter() - t0) * 1000)
                has_error = False
                if r.status_code == 200:
                    has_error = "error" in r.json()
                ep_rows.append(
                    {
                        "method": method,
                        "status": r.status_code,
                        "latency_ms": ms,
                        "ok": r.status_code == 200 and not has_error,
                    }
                )
            except Exception as e:
                ms = int((time.perf_counter() - t0) * 1000)
                ep_rows.append(
                    {
                        "method": method,
                        "status": None,
                        "latency_ms": ms,
                        "ok": False,
                        "error": str(e)[:100],
                    }
                )
        results.append({"endpoint": endpoint, "checks": ep_rows})
    return {"mint": target, "endpoints": results}


def _write_msg(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    method = req.get("method", "")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "notifications/initialized" or req_id is None:
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        try:
            if name == "analyze_solana_token":
                q = str(args.get("query", "")).strip()
                if not q:
                    raise ValueError("Missing required argument 'query'")
                data = analyze_token(q)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
                        "isError": False,
                    },
                }
            if name == "benchmark_solana_rpc":
                data = benchmark_rpc(str(args.get("mint", "")))
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
                        "isError": False,
                    },
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown tool: {name}"},
            }
        except Exception as e:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {e}"}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> int:
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except json.JSONDecodeError as e:
            _write_msg({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(e)}})
            continue
        resp = handle_request(req)
        if resp is not None:
            _write_msg(resp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
