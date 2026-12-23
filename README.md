# SolScope

**A deterministic, live-data Solana Token Research Agent — CLI, Web Dashboard, and zero-dependency MCP Server.**

Built in the open for **Superteam Vietnam Build Station: Winter Challenge** (Dec 2026 – Jan 2027).

Instead of letting an LLM guess whether a Solana token is safe, SolScope pairs live **Solana Mainnet RPC** on-chain checks with **DexScreener** pool analytics to generate a transparent `0–100` Safety & Liquidity Health Score and a plain-English research brief — with **zero paid API keys required**.

---

## Features

- **Deterministic On-Chain Checks**: Verifies `mintAuthority`, `freezeAuthority`, total supply, and (when RPC permits) Top-10 holder concentration directly from Solana Mainnet RPC.
- **Live DEX Intelligence**: Aggregates top Solana pools (Meteora, Orca, Raydium, etc.) for liquidity depth, 24h volume, order-flow buy/sell ratio, and latency telemetry.
- **3 Ready-to-Use Interfaces**:
  1. **CLI** (`analyzer.py`) — terminal brief or raw `--json`.
  2. **Web Dashboard** (`server.py` + `index.html`) — zero-dependency Solana-native UI with score gauge & Markdown export.
  3. **MCP Server** (`mcp_server.py`) — plug directly into Claude Desktop, Cursor, or any MCP-compatible AI agent.
- **Honest Failure Reporting**: Never fabricates missing numbers when public RPCs return HTTP `429`/`403`.

---

## Quick Start

```bash
pip install -r requirements.txt

# 1. CLI mode
python analyzer.py JUP
python analyzer.py BONK --json

# 2. Web Dashboard (http://127.0.0.1:8787)
python server.py

# 3. Unit tests (offline, zero network flakiness)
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

## Day-1 Reality Check: Public Solana RPC Limits (Dec 23, 2026)

| Endpoint | `getAccountInfo` | `getTokenSupply` | `getTokenLargestAccounts` |
| :--- | :---: | :---: | :---: |
| `api.mainnet-beta.solana.com` | `200` (1.6–2.7s) | `200` (1.5s) | **`429` Rate Limited** |
| `solana-rpc.publicnode.com` | `200` (1.5s) | **`403` Forbidden** | **`403` Forbidden** |

Logging these real limits honestly is part of our Winter Challenge build log — and directly motivates our **V0.3 Lantern local RPC benchmark**!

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
- **V0.3 (Dec 28–30, 2026)** — Benchmark public RPC vs **Lantern local RPC** using `benchmark_solana_rpc`.
- **V0.4 (Jan 5–10, 2027)** — Expand security checks based on real case studies from the Jan 5 security workshop.

---

## Files

| File | Purpose |
| :--- | :--- |
| `analyzer.py` | Core Solana RPC + DexScreener engine, scorer & CLI |
| `server.py` | Zero-dependency HTTP demo server (`127.0.0.1:8787`) |
| `index.html` | Dark Solana-native dashboard UI |
| `mcp_server.py` | Zero-dependency stdio MCP server (JSON-RPC 2.0) |
| `test_analyzer.py` | Offline `unittest` suite |
| `requirements.txt` | Python dependency (`requests`) |
| `LICENSE` | MIT License |
