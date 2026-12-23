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


if __name__ == "__main__":
    unittest.main()
