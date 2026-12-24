#!/usr/bin/env python3
"""Offline unit tests for SolScope scoring, validation, and brief formatting."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import analyzer  # noqa: E402
import mcp_server  # noqa: E402
import rpc_benchmark  # noqa: E402


class TestSolScopeCore(unittest.TestCase):
    def test_base58_mint_validation(self) -> None:
        self.assertIsNotNone(analyzer.BASE58_RE.match("JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"))
        self.assertIsNotNone(analyzer.BASE58_RE.match("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"))
        self.assertIsNone(analyzer.BASE58_RE.match("JUP"))
        self.assertIsNone(analyzer.BASE58_RE.match("invalid_0OIl_characters_here_1234567890"))

    def test_preset_mints_valid(self) -> None:
        for sym, mint in analyzer.PRESET_MINTS.items():
            self.assertIsNotNone(analyzer.BASE58_RE.match(mint), f"Preset {sym} mint invalid")

    def test_perfect_score_revoked_and_deep_liquidity(self) -> None:
        onchain = {
            "rpc_account_ok": True,
            "mint_authority": None,
            "freeze_authority": None,
            "top10_pct": 18.5,
        }
        market = {"total_liquidity_usd": 2_500_000.0, "volume_24h_usd": 1_200_000.0}
        pools = [{"dex": "Meteora"}, {"dex": "Orca"}]
        score, verdict, flags = analyzer._compute_health_score(onchain, market, pools)
        self.assertEqual(score, 100)
        self.assertEqual(verdict, "STRONG")
        self.assertTrue(any(f["label"] == "Mint Authority Revoked" for f in flags))
        self.assertTrue(any(f["label"] == "Freeze Authority Revoked" for f in flags))

    def test_high_risk_active_authorities_and_thin_pool(self) -> None:
        onchain = {
            "rpc_account_ok": True,
            "mint_authority": "Auth111111111111111111111111111111111111111",
            "freeze_authority": "Frz1111111111111111111111111111111111111111",
            "top10_pct": 85.0,
        }
        market = {"total_liquidity_usd": 12_000.0, "volume_24h_usd": 2_000.0}
        pools = [{"dex": "Raydium"}]
        score, verdict, flags = analyzer._compute_health_score(onchain, market, pools)
        self.assertLess(score, 40)
        self.assertEqual(verdict, "HIGH RISK")
        self.assertTrue(any(f["level"] == "red" and "Mint Authority Active" in f["label"] for f in flags))
        self.assertTrue(any(f["level"] == "red" and "Freeze Authority Active" in f["label"] for f in flags))

    def test_rate_limited_rpc_honest_fallback(self) -> None:
        onchain = {
            "rpc_account_ok": True,
            "mint_authority": None,
            "freeze_authority": None,
            "top10_pct": None,
        }
        market = {"total_liquidity_usd": 1_500_000.0, "volume_24h_usd": 800_000.0}
        pools = [{"dex": "Meteora"}, {"dex": "Orca"}]
        score, verdict, flags = analyzer._compute_health_score(onchain, market, pools)
        self.assertEqual(score, 94)
        self.assertEqual(verdict, "STRONG")
        self.assertTrue(any("Rate-Limited" in f["label"] for f in flags))

    def test_brief_formatting_contains_key_metrics(self) -> None:
        token = {"name": "Jupiter", "symbol": "JUP"}
        onchain = {
            "rpc_account_ok": True,
            "mint_authority": None,
            "freeze_authority": None,
            "top10_pct": None,
        }
        market = {
            "price_usd": 0.1924,
            "price_change_24h": 0.85,
            "total_liquidity_usd": 2_330_000.0,
            "volume_24h_usd": 1_460_000.0,
            "txns_24h_buys": 11500,
            "txns_24h_sells": 11000,
            "dex_list": ["Meteora", "Orca"],
        }
        brief = analyzer._build_brief(token, onchain, market, 94, "STRONG", [])
        self.assertIn("94/100 (STRONG)", brief)
        self.assertIn("revoked (safe)", brief)
        self.assertIn("429/403", brief)

    def test_birdeye_hybrid_cu_metadata(self) -> None:
        meta_limited = analyzer.fetch_birdeye_security(session=None, mint="DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263", rpc_largest_ok=False)
        self.assertEqual(meta_limited["mcp_endpoint"], "mcp.birdeye.so")
        self.assertEqual(meta_limited["recommended_mcp_tool"], "get-defi-token_security")
        self.assertEqual(meta_limited["estimated_cu"], 30)
        self.assertTrue(meta_limited["escalation_needed"])

        meta_ok = analyzer.fetch_birdeye_security(session=None, mint="DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263", rpc_largest_ok=True)
        self.assertFalse(meta_ok["escalation_needed"])
        self.assertEqual(meta_ok["cu_saved"], 30)

    def test_rpc_validate_url_ssrf_guard(self) -> None:
        self.assertTrue(rpc_benchmark.validate_rpc_url("https://api.mainnet-beta.solana.com"))
        self.assertTrue(rpc_benchmark.validate_rpc_url("http://127.0.0.1:8899"))
        self.assertTrue(rpc_benchmark.validate_rpc_url("http://localhost:8899"))
        self.assertFalse(rpc_benchmark.validate_rpc_url("http://169.254.169.254/latest/meta-data/"))
        self.assertFalse(rpc_benchmark.validate_rpc_url("http://192.168.1.1:8899"))
        self.assertFalse(rpc_benchmark.validate_rpc_url("http://evil.example.com:8899"))
        self.assertFalse(rpc_benchmark.validate_rpc_url("file:///etc/passwd"))

    def test_rpc_percentile_and_slot_lags(self) -> None:
        self.assertIsNone(rpc_benchmark.percentile([], 50))
        self.assertEqual(rpc_benchmark.percentile([120], 95), 120)
        self.assertEqual(rpc_benchmark.percentile([500, 100, 200, 300, 400], 50), 300)
        self.assertEqual(rpc_benchmark.percentile([100, 200, 300, 400, 900], 95), 900)
        lags = rpc_benchmark.compute_slot_lags({
            "https://a.example": 300_000_010,
            "https://b.example": 300_000_004,
            "https://c.example": None,
        })
        self.assertEqual(lags["https://a.example"], 0)
        self.assertEqual(lags["https://b.example"], 6)
        self.assertIsNone(lags["https://c.example"])

    def test_rpc_summarize_endpoint_and_speedup(self) -> None:
        base_raw = [
            {"method": "getSlot", "status": 200, "latency_ms": 1000, "ok": True, "slot": 100},
            {"method": "getAccountInfo", "status": 200, "latency_ms": 1200, "ok": True},
            {"method": "getTokenSupply", "status": 200, "latency_ms": 1100, "ok": True},
            {"method": "getTokenLargestAccounts", "status": 429, "latency_ms": 900, "ok": False},
        ]
        fast_raw = [
            {"method": "getSlot", "status": 200, "latency_ms": 200, "ok": True, "slot": 102},
            {"method": "getAccountInfo", "status": 200, "latency_ms": 220, "ok": True},
            {"method": "getTokenSupply", "status": 200, "latency_ms": 240, "ok": True},
            {"method": "getTokenLargestAccounts", "status": 200, "latency_ms": 260, "ok": True},
        ]
        s_base = rpc_benchmark.summarize_endpoint(rpc_benchmark.MAINNET_BASELINE, base_raw, slot_lag=2)
        s_fast = rpc_benchmark.summarize_endpoint("http://127.0.0.1:8899", fast_raw, slot_lag=0)
        rpc_benchmark.apply_speedups([s_base, s_fast])
        self.assertEqual(s_base["rate_limit_count"], 1)
        self.assertEqual(s_base["success_rate_pct"], 75.0)
        self.assertEqual(s_base["speedup_vs_mainnet"], 1.0)
        self.assertEqual(s_fast["rate_limit_count"], 0)
        self.assertEqual(s_fast["success_rate_pct"], 100.0)
        # base ok latencies [1000, 1100, 1200] -> nearest-rank p50 = 1100
        # fast ok latencies [200, 220, 240, 260] -> nearest-rank p50 = 240 -> 1100/240 = 4.58
        self.assertEqual(s_fast["speedup_vs_mainnet"], 4.58)

    def test_rpc_markdown_report(self) -> None:
        raw = [
            {"method": "getSlot", "status": 200, "latency_ms": 250, "ok": True, "slot": 50},
            {"method": "getTokenLargestAccounts", "status": 403, "latency_ms": 300, "ok": False},
        ]
        res = {
            "symbol": "JUP",
            "rounds": 1,
            "benchmarked_at": "2026-12-24 05:00:00 UTC",
            "endpoints": [rpc_benchmark.summarize_endpoint("https://solana-rpc.publicnode.com", raw, slot_lag=0)],
        }
        md = rpc_benchmark.format_markdown_report(res)
        self.assertIn("SolScope V0.3 RPC Benchmark", md)
        self.assertIn("solana-rpc.publicnode.com", md)
        self.assertIn("403", md)

    def test_mcp_server_v03_handshake(self) -> None:
        init_resp = mcp_server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertIsNotNone(init_resp)
        self.assertEqual(init_resp["result"]["serverInfo"]["version"], "0.3.0")
        tools_resp = mcp_server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        names = [t["name"] for t in tools_resp["result"]["tools"]]
        self.assertIn("analyze_solana_token", names)
        self.assertIn("benchmark_solana_rpc", names)


if __name__ == "__main__":
    unittest.main()
