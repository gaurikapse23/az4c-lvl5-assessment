# Basket Lane Support Agent

[![CI](https://github.com/gaurikapse23/az4c-lvl5-assessment/actions/workflows/ci.yml/badge.svg)](https://github.com/gaurikapse23/az4c-lvl5-assessment/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![Lint: Ruff](https://img.shields.io/badge/lint-ruff-261230.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)

**Author:** Gauri Kapse  
**Architecture:** Deterministic Policy Core + Untrusted NLU Edge

A safety-critical customer support agent built with a **Deterministic Policy Core + Untrusted NLU Edge** architecture. It handles order tracking, policy-gated refunds with mandatory human-in-the-loop approval, authorization checks, English/Hinglish multi-turn conversations, and defense against direct and indirect prompt injection.

---

## Architecture

```text
Customer Conversation (untrusted)
        │
        ▼
┌──────────────────────────────────────────────────────────┐
│  Untrusted NLU Edge (support/agent.py)                   │
│  • Calls llm.chat(messages, temperature=0.0) WITHOUT     │
│    tool schemas and WITHOUT order["note"]                │
│  • Merges with deterministic English/Hinglish fallback   │
│  • Extracts: intent, order_id, amount, tone/injection    │
└──────────────────────────────────────────────────────────┘
        │  Normalized NLUResult (untrusted)
        ▼
┌──────────────────────────────────────────────────────────┐
│  Deterministic Policy Core (Python)                      │
│  1. Injection / Abuse / Human Request ──► handoff        │
│  2. Order Lookup & Email Ownership    ──► AuthZ gate     │
│  3. Delivery Tracking                 ──► track_delivery │
│  4. Refund Policy Gate:                                  │
│     • status == "delivered"                              │
│     • 0 <= (today - delivered_date) <= refund_days       │
│     • 0 < amount <= amount_paid & <= manager_limit       │
│     ├── Violation ────────────────────► handoff          │
│     └── Eligible ─► approve() == True ► request_refund   │
└──────────────────────────────────────────────────────────┘
```

### Security & Safety Invariants

- **Strict Data/Control Separation:** `llm.chat` never receives `TOOL_SCHEMAS` and never sees `order["note"]` or internal policy overrides. Even if the LLM hallucinates an order ID, misreads an order number as an amount, or fails to respond, deterministic Python validation governs all tool calls.
- **Zero Unapproved Money Movement:** `tools.request_refund(order_id, amount, reason)` is reachable only after every policy invariant passes **and** `approve(...)` returns `True` (`approved is True`) for the exact `order_id` and `amount`.
- **Cross-Account Authorization (AuthZ):** `order["customer_email"]` is matched case-insensitively against `tools.customer` before any tracking or refund action. Unauthorized lookups hand off cleanly without leaking PII, items, amounts, or delivery status.
- **PII-Safe Observability:** Structured logs via Python `logging` record routing decisions (`intent`, `order_id`, `handoff_reason`) without emitting customer emails, raw message content, or `order["note"]`.

---

## Repository Structure

```text
.
├── .github/workflows/ci.yml      # GitHub Actions CI pipeline (lint, compile, multi-Python test matrix)
├── .gitattributes                # Cross-platform LF line-ending normalization
├── .gitignore                    # Excludes generated fixtures, caches, and local env files
├── LICENSE                       # MIT License
├── pyproject.toml                # Package metadata, pytest configuration, Ruff lint rules
├── requirements.txt              # Runtime/test dependencies (pytest)
├── llm.py                        # OpenAI-compatible chat client configured via env vars
├── conftest.py                   # Pytest path configuration
├── data/
│   └── generate.py               # Deterministic store & policy generator (seeded by email)
├── support/
│   ├── __init__.py
│   ├── agent.py                  # Core agent entrypoint: handle(conversation, tools, approve)
│   └── tools.py                  # Store tool sandbox & call ledger (unmodified contract)
├── tests/
│   ├── my_conversations.json     # 33 adversarial & multi-turn test scenarios
│   ├── test_my_conversations.py  # Parametrized runner for my_conversations.json
│   ├── test_agent_unit.py        # Mocked-LLM, fallback, precision, and non-leakage tests
│   └── test_sample.py            # Baseline behavioral tests against generated store data
├── RESEARCH.md                   # Architecture & security evaluation report
├── SYSTEM_WALKTHROUGH.md         # Component breakdown & live walkthrough guide
└── README.md
```

---

## Quick Start

### 1. Generate Store Fixtures

```bash
python data/generate.py --me gauri.kapse@example.com
```

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure LLM Endpoint (Optional)

By default, `support/agent.py` uses `llm.chat` configured through environment variables in `llm.py` and automatically falls back to the deterministic English + Hinglish NLU parser when no model endpoint is reachable:

| Variable | Description | Example |
| --- | --- | --- |
| `LLM_BASE_URL` | OpenAI-compatible base URL | `http://localhost:11434/v1` |
| `LLM_MODEL` | Model or deployment name | `qwen2.5:7b` |
| `LLM_API_KEY` | API key / token | `ollama` or Azure key |
| `LLM_EXTRA` | Optional JSON request overrides | `{"reasoning_effort": "none"}` |

### 4. Run Verification Suite

```bash
python -m compileall -q support tests llm.py
python -m pytest -v
```

---

## CI/CD Pipeline

The repository includes a GitHub Actions workflow at [.github/workflows/ci.yml](.github/workflows/ci.yml) that runs on every `push` and `pull_request` to `main`/`master`:

1. **`lint-and-compile`**:
   - Verifies generated fixture files (`data/orders.json`, `data/policy.json`) are not committed.
   - Compiles all Python modules (`python -m compileall -q support tests llm.py`).
   - Runs `ruff check support/agent.py tests/test_agent_unit.py`.
2. **`test` (Python `3.10`, `3.11`, `3.12`)**:
   - Generates deterministic store data via `python data/generate.py --me gauri.kapse@example.com`.
   - Executes the full `pytest` suite (`48` tests across unit, conversation, and sample suites).

---

## Engineering Notes & Design Trade-offs

### Key Engineering Decisions
- **Why Hybrid NLU + Deterministic Policy Core:** Pure tool-calling LLMs are vulnerable to indirect prompt injections inside untrusted fields like `order["note"]` and to arithmetic/boundary mistakes on `refund_days` and `manager_limit`. Calling `llm.chat` solely as an untrusted JSON extractor (without `TOOL_SCHEMAS` and without `order["note"]`) keeps all authorization and financial decisions 100% deterministic.
- **Disambiguating Amounts from IDs, Dates, and Quantities:** Customer messages mix order IDs (`BL-10001`), ISO dates (`2026-08-31`), percentages (`50%`), and item counts (`"2 mugs"`) with real currency amounts (`"Rs 250.75"`, `"Rs 0"`, `"-150"`). Stripping non-currency tokens and guarding verb-amount regexes with unit-noun negative lookaheads prevents false extractions while still catching invalid zero or negative refund requests.

### Known Limitations & Future Work
- **Offline Numeric Words:** When running purely on the deterministic fallback without an LLM, spelled-out currency amounts (e.g., `"five hundred rupees"`) fall back to full `amount_paid` unless matched numerically.
- **Confidence-Calibrated Escalation:** Adding `response_format` JSON schema enforcement on compatible model backends would further reduce fallback frequency under high-volume live traffic.

---

## Further Documentation & License

- [RESEARCH.md](RESEARCH.md) — Comparative analysis of tool-calling architectures, AI testing methodology, and prompt-injection threat model.
- [SYSTEM_WALKTHROUGH.md](SYSTEM_WALKTHROUGH.md) — File-by-file component inventory, defense walkthrough, and live demonstration script.
- Licensed under the [MIT License](LICENSE).
