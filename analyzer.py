#!/usr/bin/env python3
"""SolScope V0.3 — Real-data Solana Token Research Agent core engine.

Pulls 100% live public data (zero API keys required for V0.1/V0.2/V0.3 base mode):
  - DexScreener API: Solana DEX pairs (Meteora/Raydium/Orca/etc.), price, 24h change,
    24h volume, liquidity, FDV, buys/sells pressure, pair age.
  - Solana Mainnet RPC (with multi-endpoint fallback): mintAuthority, freezeAuthority,
    decimals, total supply, and (when not rate-limited by public RPC) Top-10 holder
    concentration %.
  - Hybrid Birdeye MCP adapter (learned from Dec 23 Superteam Vietnam x Birdeye Data
    Liveshop): runs 0-CU free RPC + DexScreener as a pre-filter, and only escalates
    to Birdeye `get-defi-token_security` (30 CU on mcp.birdeye.so) when public RPC
    hits HTTP 429/403 or BIRDEYE_ALWAYS=1.

Designed for Superteam Vietnam Build Station: Winter Challenge (Dec 2026 - Jan 2027).
  - V0.1 (Dec 23): Public RPC + DexScreener + deterministic 0-100 Safety Score.
  - V0.2 (Dec 23): Hybrid Birdeye MCP (`get-defi-token_security`, 30 CU) escalation hook.
  - V0.3 (Dec 24): Multi-endpoint Solana RPC Benchmark Arena (`rpc_benchmark.py`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from typing import Any

import requests

sys.stdout.reconfigure(encoding="utf-8")

PRESET_MINTS: dict[str, str] = {
    "SOL": "So11111111111111111111111111111111111111112",
    "JUP": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
    "BONK": "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
    "WIF": "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm",
    "PYTH": "HZ1JovNiVvGrGNiiYvEozEVgZ58xaU3RKwX8eACQBCt3",
    "USDC": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
}

DEFAULT_RPCS: list[str] = [
    "https://api.mainnet-beta.solana.com",
    "https://solana-rpc.publicnode.com",
]

BASE58_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def get_session() -> requests.Session:
    s = requests.Session()
    proxy = (
        os.getenv("SOLSCOPE_PROXY")
        or os.getenv("HTTPS_PROXY")
        or os.getenv("HTTP_PROXY")
        or ""
    ).strip()
    if proxy and proxy.lower() != "none":
        s.proxies.update({"http": proxy, "https": proxy})
    s.headers.update({"User-Agent": "SolScope/0.3 (Winter Challenge)"})
    return s


def get_rpc_list() -> list[str]:
    rpcs: list[str] = []
    custom = os.getenv("SOLANA_RPC_URL", "").strip()
    if custom:
        rpcs.append(custom)
    multi = os.getenv("SOLANA_RPC_URLS", "").strip()
    if multi:
        for part in multi.split(","):
            ep = part.strip()
            if ep and ep not in rpcs:
                rpcs.append(ep)
    for d in DEFAULT_RPCS:
        if d not in rpcs:
            rpcs.append(d)
    return rpcs


def _rpc_call(session: requests.Session, method: str, params: list[Any]) -> dict[str, Any]:
    """Call Solana JSON-RPC with fallback and honest latency/status tracking."""
    attempts: list[dict[str, Any]] = []
    for endpoint in get_rpc_list():
        t0 = time.perf_counter()
        try:
            r = session.post(
                endpoint,
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                headers={"Content-Type": "application/json"},
                timeout=12,
            )
            latency_ms = int((time.perf_counter() - t0) * 1000)
            if r.status_code != 200:
                attempts.append({"endpoint": endpoint, "status": r.status_code, "latency_ms": latency_ms})
                continue
            body = r.json()
            if "error" in body:
                attempts.append(
                    {
                        "endpoint": endpoint,
                        "status": r.status_code,
                        "latency_ms": latency_ms,
                        "error": str(body["error"].get("message", body["error"]))[:80],
                    }
                )
                continue
            attempts.append({"endpoint": endpoint, "status": 200, "latency_ms": latency_ms})
            return {
                "ok": True,
                "endpoint": endpoint,
                "latency_ms": latency_ms,
                "result": body.get("result"),
                "attempts": attempts,
            }
        except Exception as e:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            attempts.append({"endpoint": endpoint, "status": None, "latency_ms": latency_ms, "error": str(e)[:80]})
    return {"ok": False, "endpoint": None, "latency_ms": None, "result": None, "attempts": attempts}


def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v) if v not in (None, "") else default
    except (ValueError, TypeError):
        return default


def resolve_query(session: requests.Session, query: str) -> tuple[str, list[dict[str, Any]], int]:
    """Resolve symbol or mint address into (mint, solana_pairs, dex_latency_ms)."""
    q = query.strip()
    if not q:
        raise ValueError("Empty token query")

    upper = q.upper()
    mint = q if BASE58_RE.match(q) else PRESET_MINTS.get(upper, "")

    t0 = time.perf_counter()
    if mint:
        r = session.get(f"https://api.dexscreener.com/latest/dex/tokens/{mint}", timeout=15)
    else:
        r = session.get(f"https://api.dexscreener.com/latest/dex/search?q={requests.utils.quote(q)}", timeout=15)
    dex_ms = int((time.perf_counter() - t0) * 1000)
    r.raise_for_status()
    raw_pairs = r.json().get("pairs") or []
    sol_pairs = [p for p in raw_pairs if p.get("chainId") == "solana"]

    if not mint:
        if not sol_pairs:
            raise ValueError(f"No Solana DEX pairs found for '{q}'")
        # Pick highest-liquidity Solana pair matching symbol if possible
        sym_matches = [
            p for p in sol_pairs if (p.get("baseToken") or {}).get("symbol", "").upper() == upper
        ]
        pool_pool = sym_matches or sol_pairs
        pool_pool.sort(key=lambda p: _safe_float((p.get("liquidity") or {}).get("usd")), reverse=True)
        mint = (pool_pool[0].get("baseToken") or {}).get("address", "")
        sol_pairs = [
            p for p in sol_pairs if (p.get("baseToken") or {}).get("address") == mint
        ] or pool_pool

    sol_pairs.sort(key=lambda p: _safe_float((p.get("liquidity") or {}).get("usd")), reverse=True)
    return mint, sol_pairs, dex_ms


def fetch_birdeye_security(
    session: requests.Session | None,
    mint: str,
    rpc_largest_ok: bool,
) -> dict[str, Any]:
    """Hybrid 0-CU pre-filter -> 30-CU Birdeye `get-defi-token_security` escalation.

    Mirrors Birdeye MCP Server (`mcp.birdeye.so`) tool schema shown in the
    Dec 23, 2026 Superteam Vietnam x Birdeye Data Liveshop:
      - tool: get-defi-token_security
      - base cost: 30 CU (x-chain: solana)
    """
    key = os.getenv("BIRDEYE_API_KEY", "").strip()
    force = os.getenv("BIRDEYE_ALWAYS", "").strip() == "1"
    escalation_needed = not rpc_largest_ok

    base: dict[str, Any] = {
        "enabled": bool(key),
        "mcp_endpoint": "mcp.birdeye.so",
        "recommended_mcp_tool": "get-defi-token_security",
        "estimated_cu": 30,
        "x_chain": "solana",
        "escalation_needed": escalation_needed,
        "called": False,
        "cu_saved": 0 if (key and (escalation_needed or force)) else 30,
        "top10_holder_pct": None,
        "mode": "HOOK_READY_CU_AWARE",
        "note": (
            "0-CU free RPC pre-filter passed; Birdeye 30 CU call skipped."
            if not escalation_needed
            else "Public RPC rate-limited (429/403). Escalate to mcp.birdeye.so get-defi-token_security (30 CU) or set BIRDEYE_API_KEY."
        ),
    }

    if not key or not session or not (escalation_needed or force):
        return base

    try:
        r = session.get(
            f"https://public-api.birdeye.so/defi/token_security?address={mint}",
            headers={"X-API-KEY": key, "x-chain": "solana"},
            timeout=12,
        )
        base["called"] = True
        base["http_status"] = r.status_code
        if r.status_code == 200:
            data = (r.json() or {}).get("data") or {}
            t10 = data.get("top10HolderPercent")
            if t10 is not None:
                val = _safe_float(t10, -1.0)
                if val >= 0:
                    # Birdeye returns ratio 0..1 on some endpoints; normalize to percent
                    base["top10_holder_pct"] = val * 100.0 if val <= 1.0 else val
            base["creator_address"] = data.get("creatorAddress")
            base["mode"] = "BIRDEYE_LIVE_ENRICHED"
            base["cu_saved"] = 0
            base["note"] = "Enriched via Birdeye token_security (30 CU) after public RPC limit."
        else:
            base["mode"] = f"BIRDEYE_HTTP_{r.status_code}"
    except Exception as e:
        base["mode"] = "BIRDEYE_ERROR"
        base["error"] = str(e)[:100]
    return base


def birdeye_adapter_status() -> dict[str, Any]:
    """Backwards-compatible summary helper for V0.2 Birdeye MCP hybrid mode."""
    return fetch_birdeye_security(session=None, mint="", rpc_largest_ok=False)


def _compute_health_score(
    onchain: dict[str, Any],
    market: dict[str, Any],
    pools: list[dict[str, Any]],
) -> tuple[int, str, list[dict[str, str]]]:
    """Transparent rule-based 0-100 Safety & Liquidity Health Score."""
    score = 0
    flags: list[dict[str, str]] = []

    # 1. Mint authority (25 pts)
    if onchain["rpc_account_ok"]:
        if onchain["mint_authority"] is None:
            score += 25
            flags.append({"level": "green", "label": "Mint Authority Revoked", "detail": "No new supply can be minted arbitrarily."})
        else:
            flags.append({"level": "red", "label": "Mint Authority Active", "detail": f"Controlled by {onchain['mint_authority'][:8]}... (inflation risk)."})
    else:
        score += 10
        flags.append({"level": "yellow", "label": "Mint Check Unavailable", "detail": "Public RPC failed/rate-limited; verify via local RPC or explorer."})

    # 2. Freeze authority (20 pts)
    if onchain["rpc_account_ok"]:
        if onchain["freeze_authority"] is None:
            score += 20
            flags.append({"level": "green", "label": "Freeze Authority Revoked", "detail": "Holders cannot be frozen by the mint deployer."})
        else:
            flags.append({"level": "red", "label": "Freeze Authority Active", "detail": f"Controlled by {onchain['freeze_authority'][:8]}... (honeypot/freeze risk)."})
    else:
        score += 8
        flags.append({"level": "yellow", "label": "Freeze Check Unavailable", "detail": "Public RPC failed/rate-limited."})

    # 3. Total DEX liquidity (25 pts)
    liq = market["total_liquidity_usd"]
    if liq >= 1_000_000:
        score += 25
        flags.append({"level": "green", "label": "Deep Liquidity", "detail": f"${liq:,.0f} across top Solana pools."})
    elif liq >= 250_000:
        score += 18
        flags.append({"level": "green", "label": "Healthy Liquidity", "detail": f"${liq:,.0f} across top Solana pools."})
    elif liq >= 50_000:
        score += 10
        flags.append({"level": "yellow", "label": "Moderate Liquidity", "detail": f"${liq:,.0f} — expect slippage on larger orders."})
    else:
        score += 2
        flags.append({"level": "red", "label": "Thin Liquidity", "detail": f"${liq:,.0f} — high slippage & exit risk."})

    # 4. 24h Volume & Activity (15 pts)
    vol = market["volume_24h_usd"]
    if vol >= 500_000:
        score += 15
    elif vol >= 100_000:
        score += 10
    elif vol >= 10_000:
        score += 5
    else:
        flags.append({"level": "yellow", "label": "Low 24h Volume", "detail": f"Only ${vol:,.0f} traded in the last 24h."})

    # 5. Top-10 Holder Concentration OR Pool Diversity (15 pts)
    top10 = onchain.get("top10_pct")
    if top10 is not None:
        if top10 <= 30:
            score += 15
            flags.append({"level": "green", "label": "Healthy Distribution", "detail": f"Top 10 token accounts hold {top10:.1f}% of supply."})
        elif top10 <= 55:
            score += 9
            flags.append({"level": "yellow", "label": "Moderate Concentration", "detail": f"Top 10 accounts hold {top10:.1f}% (note: includes DEX vaults)."})
        else:
            score += 2
            flags.append({"level": "red", "label": "High Concentration", "detail": f"Top 10 accounts hold {top10:.1f}% of total supply."})
    else:
        # Honest fallback when public RPC returns 429/403 on getTokenLargestAccounts
        dex_set = {p["dex"] for p in pools}
        if len(dex_set) >= 2:
            score += 9
            flags.append({"level": "yellow", "label": "Top-10 Holders Rate-Limited", "detail": "Public RPC returned 429/403 (upgrade to Lantern local RPC in V0.3). Scored on multi-DEX pool diversity."})
        else:
            score += 4
            flags.append({"level": "yellow", "label": "Top-10 Holders Rate-Limited", "detail": "Public RPC returned 429/403; single-DEX liquidity detected."})

    score = max(0, min(100, score))
    if score >= 80:
        verdict = "STRONG"
    elif score >= 60:
        verdict = "MODERATE"
    elif score >= 40:
        verdict = "CAUTION"
    else:
        verdict = "HIGH RISK"
    return score, verdict, flags


def _fmt_money(v: float) -> str:
    if v >= 1_000_000_000:
        return f"${v / 1_000_000_000:.2f}B"
    if v >= 1_000_000:
        return f"${v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"${v / 1_000:.1f}K"
    return f"${v:.2f}"


def _build_brief(token: dict[str, Any], onchain: dict[str, Any], market: dict[str, Any], score: int, verdict: str, flags: list[dict[str, str]]) -> str:
    mint_str = (
        "revoked (safe)"
        if onchain["rpc_account_ok"] and onchain["mint_authority"] is None
        else ("active (caution)" if onchain["rpc_account_ok"] else "unavailable (RPC limited)")
    )
    freeze_str = (
        "revoked (safe)"
        if onchain["rpc_account_ok"] and onchain["freeze_authority"] is None
        else ("active (caution)" if onchain["rpc_account_ok"] else "unavailable (RPC limited)")
    )
    top10_str = (
        f"{onchain['top10_pct']:.1f}%"
        if onchain.get("top10_pct") is not None
        else "rate-limited by public RPC (429/403)"
    )
    buys = market["txns_24h_buys"]
    sells = market["txns_24h_sells"]
    total_tx = buys + sells
    buy_ratio = (buys / total_tx * 100) if total_tx > 0 else 50.0
    dex_names = ", ".join(market["dex_list"][:4]) or "Solana DEXs"

    return (
        f"{token['name']} ({token['symbol']}) scores {score}/100 ({verdict}) on SolScope's live Solana check. "
        f"It currently trades around ${market['price_usd']:.6g} ({market['price_change_24h']:+.2f}% 24h) "
        f"with {_fmt_money(market['total_liquidity_usd'])} in top-pool liquidity and "
        f"{_fmt_money(market['volume_24h_usd'])} in 24h volume across {dex_names}. "
        f"Order flow shows {buy_ratio:.1f}% buys ({buys:,} buys vs {sells:,} sells). "
        f"On-chain: mint authority is {mint_str}, freeze authority is {freeze_str}, "
        f"and top-10 holder concentration is {top10_str}."
    )


def analyze_token(query: str) -> dict[str, Any]:
    t_total = time.perf_counter()
    session = get_session()
    mint, sol_pairs, dex_ms = resolve_query(session, query)

    # Extract token metadata from top pair
    top = sol_pairs[0] if sol_pairs else {}
    bt = top.get("baseToken") or {}
    token = {
        "symbol": bt.get("symbol", query.upper()),
        "name": bt.get("name", query.upper()),
        "mint": mint,
        "solscan_url": f"https://solscan.io/token/{mint}",
        "dexscreener_url": top.get("url") or f"https://dexscreener.com/solana/{mint}",
    }

    # On-chain RPC checks
    acc_res = _rpc_call(session, "getAccountInfo", [mint, {"encoding": "jsonParsed"}])
    sup_res = _rpc_call(session, "getTokenSupply", [mint])
    lar_res = _rpc_call(session, "getTokenLargestAccounts", [mint])

    mint_auth = None
    freeze_auth = None
    decimals = None
    if acc_res["ok"] and acc_res["result"] and acc_res["result"].get("value"):
        parsed_info = (((acc_res["result"]["value"].get("data") or {}).get("parsed")) or {}).get("info") or {}
        mint_auth = parsed_info.get("mintAuthority")
        freeze_auth = parsed_info.get("freezeAuthority")
        decimals = parsed_info.get("decimals")

    supply_ui = None
    if sup_res["ok"] and sup_res["result"] and sup_res["result"].get("value"):
        supply_ui = _safe_float(sup_res["result"]["value"].get("uiAmountString"), 0.0) or None

    top10_pct = None
    if lar_res["ok"] and lar_res["result"] and lar_res["result"].get("value") and supply_ui and supply_ui > 0:
        accts = lar_res["result"]["value"][:10]
        top_sum = sum(_safe_float(a.get("uiAmountString") or a.get("uiAmount")) for a in accts)
        top10_pct = (top_sum / supply_ui) * 100.0

    birdeye_res = fetch_birdeye_security(session, mint, lar_res["ok"])
    if top10_pct is None and birdeye_res.get("top10_holder_pct") is not None:
        top10_pct = float(birdeye_res["top10_holder_pct"])

    onchain = {
        "rpc_account_ok": acc_res["ok"],
        "rpc_account_endpoint": acc_res["endpoint"],
        "rpc_account_latency_ms": acc_res["latency_ms"],
        "rpc_supply_ok": sup_res["ok"],
        "rpc_supply_latency_ms": sup_res["latency_ms"],
        "rpc_largest_ok": lar_res["ok"],
        "rpc_largest_attempts": lar_res["attempts"],
        "mint_authority": mint_auth,
        "freeze_authority": freeze_auth,
        "decimals": decimals,
        "total_supply": supply_ui,
        "top10_pct": top10_pct,
    }

    # Pool aggregation (top 10 unique pairs)
    pools: list[dict[str, Any]] = []
    dex_seen: list[str] = []
    total_liq = 0.0
    total_vol_24h = 0.0
    buys_24h = 0
    sells_24h = 0
    for p in sol_pairs[:10]:
        liq = _safe_float((p.get("liquidity") or {}).get("usd"))
        vol = _safe_float((p.get("volume") or {}).get("h24"))
        tx24 = (p.get("txns") or {}).get("h24") or {}
        b = int(tx24.get("buys") or 0)
        s = int(tx24.get("sells") or 0)
        dex = str(p.get("dexId") or "unknown").capitalize()
        if dex not in dex_seen:
            dex_seen.append(dex)
        total_liq += liq
        total_vol_24h += vol
        buys_24h += b
        sells_24h += s
        pools.append(
            {
                "dex": dex,
                "pair": f"{(p.get('baseToken') or {}).get('symbol', '?')}/{(p.get('quoteToken') or {}).get('symbol', '?')}",
                "price_usd": _safe_float(p.get("priceUsd")),
                "liquidity_usd": liq,
                "volume_24h_usd": vol,
                "buys_24h": b,
                "sells_24h": s,
                "url": p.get("url", ""),
            }
        )

    market = {
        "price_usd": _safe_float(top.get("priceUsd")),
        "price_change_24h": _safe_float((top.get("priceChange") or {}).get("h24")),
        "fdv_usd": _safe_float(top.get("fdv")),
        "market_cap_usd": _safe_float(top.get("marketCap")),
        "total_liquidity_usd": total_liq,
        "volume_24h_usd": total_vol_24h,
        "txns_24h_buys": buys_24h,
        "txns_24h_sells": sells_24h,
        "pair_count": len(sol_pairs),
        "dex_list": dex_seen,
        "dex_latency_ms": dex_ms,
    }

    score, verdict, flags = _compute_health_score(onchain, market, pools)
    brief = _build_brief(token, onchain, market, score, verdict, flags)
    total_ms = int((time.perf_counter() - t_total) * 1000)

    return {
        "version": "0.3.0",
        "analyzed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "total_latency_ms": total_ms,
        "token": token,
        "health_score": score,
        "verdict": verdict,
        "brief": brief,
        "flags": flags,
        "onchain": onchain,
        "market": market,
        "pools": pools[:8],
        "birdeye_adapter": birdeye_res,
    }


def print_cli_report(data: dict[str, Any]) -> None:
    tok = data["token"]
    oc = data["onchain"]
    mk = data["market"]
    print(f"\n=== SolScope V0.3 | {tok['name']} ({tok['symbol']}) ===")
    print(f"Mint:    {tok['mint']}")
    print(f"Score:   {data['health_score']}/100 ({data['verdict']}) | Total latency: {data['total_latency_ms']}ms")
    print(f"\nBrief:\n  {data['brief']}")
    print("\nOn-Chain Checks:")
    print(f"  Mint Authority:   {'REVOKED' if oc['rpc_account_ok'] and oc['mint_authority'] is None else oc['mint_authority']}")
    print(f"  Freeze Authority: {'REVOKED' if oc['rpc_account_ok'] and oc['freeze_authority'] is None else oc['freeze_authority']}")
    print(f"  Total Supply:     {oc['total_supply']:,.2f}" if oc["total_supply"] else "  Total Supply:     N/A")
    print(f"  Top-10 Holders:   {oc['top10_pct']:.2f}%" if oc["top10_pct"] is not None else "  Top-10 Holders:   Rate-limited (429/403 on public RPC)")
    print(f"  RPC Latency:      account={oc['rpc_account_latency_ms']}ms ({oc['rpc_account_endpoint']}) | dex={mk['dex_latency_ms']}ms")
    print("\nTop Solana Pools:")
    for p in data["pools"][:5]:
        print(f"  - {p['dex']:<10} {p['pair']:<12} liq={_fmt_money(p['liquidity_usd']):<9} vol24h={_fmt_money(p['volume_24h_usd'])}")
    print(f"\nFlags:")
    for f in data["flags"]:
        print(f"  [{f['level'].upper():<6}] {f['label']}: {f['detail']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="SolScope V0.3 — Solana Token Research Agent")
    parser.add_argument("query", help="Token symbol (e.g. JUP, BONK, WIF) or Solana SPL mint address")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()
    data = analyze_token(args.query)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print_cli_report(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
