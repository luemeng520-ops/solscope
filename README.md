# SolScope

**A deterministic, live-data Solana Token Research Agent — CLI, Web Dashboard, and zero-dependency MCP Server.**

Built in the open for **Superteam Vietnam Build Station: Winter Challenge** (Dec 2026 – Jan 2027).

Instead of letting an LLM guess whether a Solana token is safe, SolScope pairs live **Solana Mainnet RPC** on-chain checks with **DexScreener** pool analytics to generate a transparent `0–100` Safety & Liquidity Health Score and a plain-English research brief — with **zero paid API keys required**.

---

## Features

- **Deterministic On-Chain Checks**: Verifies `mintAuthority`, `freezeAuthority`, total supply, and (when RPC permits) Top-10 holder concentration directly from Solana Mainnet RPC.
- **Live DEX Intelligence**: Aggregates top Solana pools (Meteora, Orca, Raydium, etc.) for liquidity depth, 24h volume, order-flow buy/sell ratio, and latency telemetry.
- **RPC Benchmark Arena (V0.3)**: Measures real `p50`/`p95` latency, HTTP `200`/`429`/`403` limits, slot lag, and speedup vs `api.mainnet-beta.solana.com` across `getSlot`, `getAccountInfo`, `getTokenSupply`, and `getTokenLargestAccounts` — ready for local **Lantern** RPC (`http://127.0.0.1:8899`) comparison.
- **3 Ready-to-Use Interfaces**:
  1. **CLI** (`analyzer.py` & `rpc_benchmark.py`) — terminal brief, Markdown benchmark table, or raw `--json`.
  2. **Web Dashboard** (`server.py` + `index.html`) — zero-dependency Solana-native UI with Token Research + **RPC Benchmark Arena (V0.3)** tabs & Markdown export.
  3. **MCP Server** (`mcp_server.py` `v0.3.0`) — plug directly into Claude Desktop, Cursor, or any MCP-compatible AI agent.
- **Honest Failure Reporting**: Never fabricates missing numbers when public RPCs return HTTP `429`/`403`/`400`.

---

## Quick Start

```bash
pip install -r requirements.txt

# 1. CLI mode
python analyzer.py JUP
python analyzer.py BONK --json

# 2. RPC Benchmark Arena CLI (V0.3)
python rpc_benchmark.py --mint JUP --rounds 2 --md
python rpc_benchmark.py --mint JUP --rounds 2 --rpc http://127.0.0.1:8899 --md

# 3. Web Dashboard (http://127.0.0.1:8787) — includes /api/analyze & /api/benchmark
python server.py

# 4. Unit tests (offline, zero network flakiness — 12/12 passing)
python -m unittest discover -p "test_*.py" -v
```

### Optional Environment Variables

- `SOLANA_RPC_URL` — point to your own RPC (e.g., a local **Lantern** RPC node, Helius, etc.) to bypass public rate limits.
- `HTTPS_PROXY` / `SOLSCOPE_PROXY` — optional outbound HTTP proxy if needed in your region.
- `BIRDEYE_API_KEY` — adapter hook reserved for the upcoming **V0.2 Birdeye MCP** integration.

---

## Use as an MCP Server

Add SolScope to your MCP client config (Claude Desktop / Cursor / etc.):

```json
{
  "mcpServers": {
    "solscope": {
      "command": "python",
      "args": ["/path/to/solscope/mcp_server.py"]
    }
  }
}
```

Exposed tools:
- `analyze_solana_token(query)` — live token safety score, pool breakdown, and plain-English brief.
- `benchmark_solana_rpc(mint?)` — measure real latency (ms) and HTTP status codes (`200`/`429`/`403`) across configured RPC endpoints.

---

## Dec 24, 2026 Public Solana RPC Reality Check (V0.3 Baseline)

Live 2-round benchmark run with `python rpc_benchmark.py --mint JUP --rounds 2 --md`:

| Endpoint | p50 | p95 | Success | 429/403 | Slot Lag | Speedup | `getSlot` | `getAccountInfo` | `getTokenSupply` | `getTokenLargestAccounts` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `api.mainnet-beta.solana.com` | 336ms | 1538ms | 75% | 2 | `6` | `1.0x` | `200` (1512ms) | `200` (334ms) | `200` (336ms) | **`429`** (0/2) |
| `solana-rpc.publicnode.com` | 353ms | 1551ms | 50% | 4 | `0` | `0.95x` | `200` (350ms) | `200` (350ms) | **`403`** (0/2) | **`403`** (0/2) |
| `solana.drpc.org` | 348ms | 1554ms | 0% | 0 | N/A | `0.97x` | `400` (0/2) | `400` (0/2) | `400` (0/2) | `400` (0/2) |

*Additional public RPC spot-checks (Dec 24, 2026):* `solana.drpc.org` returned `400 ("chain is not available on free plan")`, `rpc.ankr.com/solana` returned `403`, `solana.api.onfinality.io/public` and `alchemy.com/v2/demo` returned `429`, and `endpoints.omniatech.io` returned `521`. That directly motivates our **Dec 28 Lantern local RPC benchmark**!

---

## V0.2 Update (Post-Dec 23 Birdeye MCP Liveshop)

After attending **Superteam Vietnam × Birdeye Data's Liveshop** (*Build an AI-Powered Token Research Agent with the Birdeye MCP Server*), we upgraded SolScope from V0.1 to a **CU-aware hybrid architecture**:

- **Slide 7 insight (`mcp.birdeye.so`)**: Birdeye MCP wraps nearly 100 indexed on-chain endpoints with maintained tool names, descriptions, and input schemas so AI agents skip custom wrappers.
- **Slide 8 insight (`get-defi-token_security`, `30 CU`)**: Every MCP tool call carries a real Compute Unit (CU) cost (e.g., `get-defi-token_security` on Solana costs **30 CU** per call).
- **SolScope V0.2 pattern**: Run **0-CU** free Mainnet RPC + DexScreener as a first-pass pre-filter; only escalate to Birdeye `get-defi-token_security` (`30 CU`) when public RPC returns HTTP `429`/`403` (or `BIRDEYE_ALWAYS=1`).

---

## Roadmap

- **V0.1 (Dec 23, 2026)** — Public Solana RPC + DexScreener + deterministic scoring + Web UI + stdio MCP server + unit tests.
- **V0.2 (Dec 23, 2026)** — Hybrid **Birdeye MCP (`mcp.birdeye.so`)** CU-aware escalation adapter (`get-defi-token_security`, 30 CU).
- **V0.3 (Dec 24, 2026)** — **RPC Benchmark Arena** (`rpc_benchmark.py`, `/api/benchmark` with SSRF guard, Web UI tab, MCP `0.3.0`, `12/12` offline tests) — Lantern local RPC ready for Dec 28 live build!
- **V0.4 (Jan 5–10, 2027)** — Expand security checks based on real case studies from the Jan 5 security workshop.

---

## Files

| File | Purpose |
| :--- | :--- |
| `analyzer.py` | Core Solana RPC + DexScreener engine, scorer & CLI (`v0.3.0`) |
| `rpc_benchmark.py` | Multi-endpoint RPC Benchmark Arena CLI, stats engine & SSRF guard (`v0.3.0`) |
| `server.py` | Zero-dependency HTTP demo server (`127.0.0.1:8787`, `/api/analyze` & `/api/benchmark`) |
| `index.html` | Dark Solana-native dashboard UI (Token Research + RPC Benchmark Arena tabs) |
| `mcp_server.py` | Zero-dependency stdio MCP server (JSON-RPC 2.0, `v0.3.0`) |
| `test_analyzer.py` | Offline `unittest` suite (`12/12` passing) |
| `requirements.txt` | Python dependency (`requests`) |
| `LICENSE` | MIT License |
