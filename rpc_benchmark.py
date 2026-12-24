#!/usr/bin/env python3
"""SolScope V0.3 — Solana RPC Benchmark Arena.

Measures real latency (p50 / p95 / min / max), HTTP status codes (200 / 429 / 403),
slot lag, and speedup vs public `api.mainnet-beta.solana.com` across four real
Solana token due-diligence RPC methods:
  - getSlot
  - getAccountInfo (jsonParsed)
  - getTokenSupply
  - getTokenLargestAccounts

Zero extra dependencies beyond `requests` (and stdlib). No hardcoded local proxy:
uses `analyzer.get_session()` which honors optional SOLSCOPE_PROXY / HTTPS_PROXY.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from analyzer import BASE58_RE, PRESET_MINTS, get_session  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")

MAINNET_BASELINE = "https://api.mainnet-beta.solana.com"
DEFAULT_BENCH_RPCS: list[str] = [
    MAINNET_BASELINE,
    "https://solana-rpc.publicnode.com",
    "https://solana.drpc.org",
]

BENCH_METHODS: list[str] = [
    "getSlot",
    "getAccountInfo",
    "getTokenSupply",
    "getTokenLargestAccounts",
]


def validate_rpc_url(url: str) -> bool:
    """Allow only https:// endpoints or loopback http:// (127.0.0.1 / localhost / ::1).

    Prevents SSRF against private LAN or cloud metadata endpoints from /api/benchmark.
    """
    raw = (url or "").strip()
    if not raw:
        return False
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if parsed.scheme == "http":
        if host == "localhost":
            return True
        try:
            ip = ipaddress.ip_address(host)
            return ip.is_loopback
        except ValueError:
            return False
    # For https, still reject obvious cloud metadata / loopback link-local IPs unless valid public host
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            return False
    except ValueError:
        pass
    return True


def resolve_bench_endpoints(custom_endpoints: list[str] | None = None) -> list[str]:
    """Build deduplicated endpoint list from args + env + defaults."""
    eps: list[str] = []
    if custom_endpoints:
        for e in custom_endpoints:
            s = e.strip()
            if s and s not in eps:
                eps.append(s)
    env_single = os.getenv("SOLANA_RPC_URL", "").strip()
    if env_single and env_single not in eps:
        eps.append(env_single)
    env_multi = os.getenv("SOLANA_RPC_URLS", "").strip()
    if env_multi:
        for part in env_multi.split(","):
            s = part.strip()
            if s and s not in eps:
                eps.append(s)
    for d in DEFAULT_BENCH_RPCS:
        if d not in eps:
            eps.append(d)
    return eps


def percentile(values: list[int], pct: float) -> int | None:
    """Nearest-rank percentile over integer latency samples."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    p = max(0.0, min(100.0, pct)) / 100.0
    idx = int(round(p * (len(ordered) - 1)))
    return ordered[idx]


def compute_slot_lags(endpoint_slots: dict[str, int | None]) -> dict[str, int | None]:
    """Return (max_observed_slot - endpoint_slot) per endpoint, or None if unavailable."""
    valid = [s for s in endpoint_slots.values() if isinstance(s, int)]
    if not valid:
        return {ep: None for ep in endpoint_slots}
    tip = max(valid)
    return {
        ep: (tip - s if isinstance(s, int) else None)
        for ep, s in endpoint_slots.items()
    }


def summarize_endpoint(
    endpoint: str,
    raw_checks: list[dict[str, Any]],
    slot_lag: int | None = None,
) -> dict[str, Any]:
    """Aggregate raw RPC probe results into latency, rate-limit, and per-method metrics."""
    total = len(raw_checks)
    ok_checks = [c for c in raw_checks if c.get("ok")]
    ok_count = len(ok_checks)
    rate_limit_count = sum(1 for c in raw_checks if c.get("status") in (429, 403))
    ok_latencies = [int(c["latency_ms"]) for c in ok_checks if c.get("latency_ms") is not None]
    all_latencies = [int(c["latency_ms"]) for c in raw_checks if c.get("latency_ms") is not None]
    basis = ok_latencies or all_latencies

    by_method: dict[str, dict[str, Any]] = {}
    for method in BENCH_METHODS:
        mc = [c for c in raw_checks if c.get("method") == method]
        if not mc:
            continue
        m_ok = [c for c in mc if c.get("ok")]
        m_lats = [int(c["latency_ms"]) for c in (m_ok or mc) if c.get("latency_ms") is not None]
        statuses = [c.get("status") for c in mc]
        by_method[method] = {
            "ok_count": len(m_ok),
            "total_count": len(mc),
            "p50_ms": percentile(m_lats, 50),
            "p95_ms": percentile(m_lats, 95),
            "statuses": statuses,
            "last_status": statuses[-1] if statuses else None,
            "rate_limited": any(s in (429, 403) for s in statuses),
            "last_error": next((c.get("error") for c in reversed(mc) if c.get("error")), None),
        }

    slots = [int(c["slot"]) for c in raw_checks if c.get("method") == "getSlot" and isinstance(c.get("slot"), int)]
    max_slot = max(slots) if slots else None

    return {
        "endpoint": endpoint,
        "p50_ms": percentile(basis, 50),
        "p95_ms": percentile(basis, 95),
        "min_ms": min(basis) if basis else None,
        "max_ms": max(basis) if basis else None,
        "ok_count": ok_count,
        "total_count": total,
        "success_rate_pct": round((ok_count / total) * 100.0, 1) if total > 0 else 0.0,
        "rate_limit_count": rate_limit_count,
        "max_slot": max_slot,
        "slot_lag": slot_lag,
        "speedup_vs_mainnet": None,
        "by_method": by_method,
        "raw_checks": raw_checks,
    }


def apply_speedups(summaries: list[dict[str, Any]], baseline_url: str = MAINNET_BASELINE) -> None:
    base_p50 = None
    for s in summaries:
        if s["endpoint"] == baseline_url and isinstance(s.get("p50_ms"), int) and s["p50_ms"] > 0:
            base_p50 = s["p50_ms"]
            break
    if base_p50 is None:
        return
    for s in summaries:
        p50 = s.get("p50_ms")
        if isinstance(p50, int) and p50 > 0:
            s["speedup_vs_mainnet"] = round(base_p50 / p50, 2)


def _method_params(method: str, mint: str) -> list[Any]:
    if method == "getSlot":
        return []
    if method == "getAccountInfo":
        return [mint, {"encoding": "jsonParsed"}]
    return [mint]


def _resolve_mint(query: str) -> tuple[str, str]:
    q = (query or "").strip()
    if not q:
        return "JUP", PRESET_MINTS["JUP"]
    upper = q.upper()
    if upper in PRESET_MINTS:
        return upper, PRESET_MINTS[upper]
    if BASE58_RE.match(q):
        return f"{q[:4]}...{q[-4:]}", q
    raise ValueError(f"Unsupported benchmark mint '{q}'. Use a preset (JUP, BONK, WIF, PYTH, SOL, USDC) or SPL mint address.")


def run_benchmark(
    mint: str = "",
    rounds: int = 2,
    endpoints: list[str] | None = None,
    timeout: int = 12,
) -> dict[str, Any]:
    """Run live multi-round Solana RPC benchmark and return structured stats + Markdown report."""
    symbol_label, target_mint = _resolve_mint(mint)
    clamped_rounds = max(1, min(5, int(rounds)))
    ep_list = resolve_bench_endpoints(endpoints)
    session = get_session()

    raw_by_ep: dict[str, list[dict[str, Any]]] = {ep: [] for ep in ep_list}
    slot_by_ep: dict[str, int | None] = {ep: None for ep in ep_list}

    for r_idx in range(1, clamped_rounds + 1):
        for ep in ep_list:
            for method in BENCH_METHODS:
                params = _method_params(method, target_mint)
                t0 = time.perf_counter()
                row: dict[str, Any] = {
                    "round": r_idx,
                    "method": method,
                    "status": None,
                    "latency_ms": None,
                    "ok": False,
                    "slot": None,
                    "error": None,
                }
                try:
                    resp = session.post(
                        ep,
                        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                        headers={"Content-Type": "application/json"},
                        timeout=timeout,
                    )
                    ms = int((time.perf_counter() - t0) * 1000)
                    row["status"] = resp.status_code
                    row["latency_ms"] = ms
                    if resp.status_code == 200:
                        body = resp.json()
                        if "error" in body:
                            row["error"] = str(body["error"].get("message", body["error"]))[:80]
                        else:
                            row["ok"] = True
                            if method == "getSlot" and isinstance(body.get("result"), int):
                                row["slot"] = body["result"]
                                prev = slot_by_ep[ep]
                                if prev is None or body["result"] > prev:
                                    slot_by_ep[ep] = body["result"]
                    else:
                        row["error"] = f"HTTP {resp.status_code}"
                except Exception as e:
                    row["latency_ms"] = int((time.perf_counter() - t0) * 1000)
                    row["error"] = str(e)[:90]
                raw_by_ep[ep].append(row)

    lags = compute_slot_lags(slot_by_ep)
    summaries = [
        summarize_endpoint(ep, raw_by_ep[ep], slot_lag=lags.get(ep))
        for ep in ep_list
    ]
    apply_speedups(summaries)

    # Sort fastest healthy endpoint first while keeping all visible
    result: dict[str, Any] = {
        "version": "0.3.0",
        "benchmarked_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "symbol": symbol_label,
        "mint": target_mint,
        "rounds": clamped_rounds,
        "methods": list(BENCH_METHODS),
        "endpoints": summaries,
    }
    result["markdown_report"] = format_markdown_report(result)
    return result


def _fmt_ms(v: int | None) -> str:
    return f"{v}ms" if isinstance(v, int) else "N/A"


def _fmt_method_cell(info: dict[str, Any] | None) -> str:
    if not info:
        return "—"
    st = info.get("last_status")
    ok_cnt = info.get("ok_count", 0)
    tot = info.get("total_count", 0)
    p50 = _fmt_ms(info.get("p50_ms"))
    if ok_cnt == tot and tot > 0:
        return f"`200` ({p50})"
    if info.get("rate_limited"):
        return f"**`{st}`** ({ok_cnt}/{tot})"
    return f"`{st or 'ERR'}` ({ok_cnt}/{tot})"


def format_markdown_report(result: dict[str, Any]) -> str:
    """Format benchmark result as a GitHub/X-ready Markdown comparison table."""
    lines = [
        f"### SolScope V0.3 RPC Benchmark (`{result.get('symbol', 'JUP')}` · {result.get('rounds', 1)} rounds · {result.get('benchmarked_at', '')})",
        "",
        "| Endpoint | p50 | p95 | Success | 429/403 | Slot Lag | Speedup | `getSlot` | `getAccountInfo` | `getTokenSupply` | `getTokenLargestAccounts` |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for s in result.get("endpoints", []):
        ep_short = s["endpoint"].replace("https://", "").replace("http://", "")
        bm = s.get("by_method", {})
        lag = f"`{s['slot_lag']}`" if isinstance(s.get("slot_lag"), int) else "N/A"
        spd = f"`{s['speedup_vs_mainnet']}x`" if s.get("speedup_vs_mainnet") is not None else "—"
        lines.append(
            f"| `{ep_short}` | {_fmt_ms(s.get('p50_ms'))} | {_fmt_ms(s.get('p95_ms'))} | "
            f"{s.get('success_rate_pct', 0):.0f}% | {s.get('rate_limit_count', 0)} | "
            f"{lag} | {spd} | "
            f"{_fmt_method_cell(bm.get('getSlot'))} | "
            f"{_fmt_method_cell(bm.get('getAccountInfo'))} | "
            f"{_fmt_method_cell(bm.get('getTokenSupply'))} | "
            f"{_fmt_method_cell(bm.get('getTokenLargestAccounts'))} |"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="SolScope V0.3 — Solana RPC Benchmark Arena")
    parser.add_argument("--mint", default="JUP", help="Token symbol preset or SPL mint address")
    parser.add_argument("--rounds", type=int, default=2, help="Number of rounds per endpoint (1-5)")
    parser.add_argument("--rpc", action="append", default=[], help="Additional RPC URL to benchmark (repeatable)")
    parser.add_argument("--json", action="store_true", help="Output raw JSON")
    parser.add_argument("--md", action="store_true", help="Output Markdown table")
    args = parser.parse_args()

    for url in args.rpc:
        if not validate_rpc_url(url):
            print(f"Invalid RPC URL (must be https:// or loopback http://): {url}", file=sys.stderr)
            return 2

    res = run_benchmark(mint=args.mint, rounds=args.rounds, endpoints=args.rpc or None)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.md:
        print(res["markdown_report"])
    else:
        print(res["markdown_report"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
