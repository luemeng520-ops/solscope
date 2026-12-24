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

from analyzer import analyze_token  # noqa: E402
from rpc_benchmark import run_benchmark, validate_rpc_url  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "solscope", "version": "0.3.0"}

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
            "Benchmark Solana RPC endpoints (mainnet-beta, publicnode, dRPC, and optional "
            "custom/local Lantern RPCs) across getSlot, getAccountInfo, getTokenSupply, and "
            "getTokenLargestAccounts. Returns p50/p95 latency, HTTP 429/403 counts, slot lag, "
            "speedup vs mainnet-beta, and a Markdown comparison table."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mint": {
                    "type": "string",
                    "description": "Optional token symbol preset (JUP, BONK, WIF) or SPL mint address (defaults to JUP).",
                },
                "rounds": {
                    "type": "integer",
                    "description": "Number of rounds per endpoint (1-5, default 2).",
                },
                "endpoints": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional extra RPC URLs to prepend (https:// or loopback http://).",
                },
            },
        },
    },
]


def benchmark_rpc(
    mint: str = "",
    rounds: int = 2,
    endpoints: list[str] | None = None,
) -> dict[str, Any]:
    if endpoints:
        for url in endpoints:
            if not validate_rpc_url(str(url)):
                raise ValueError(f"Invalid RPC URL (must be https:// or loopback http://): {url}")
    return run_benchmark(mint=mint, rounds=rounds, endpoints=endpoints)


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
                raw_eps = args.get("endpoints")
                ep_list = [str(u).strip() for u in raw_eps if str(u).strip()] if isinstance(raw_eps, list) else None
                raw_rounds = args.get("rounds", 2)
                rounds = max(1, min(5, int(raw_rounds))) if raw_rounds is not None else 2
                data = benchmark_rpc(str(args.get("mint", "")), rounds=rounds, endpoints=ep_list)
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
