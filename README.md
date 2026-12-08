# Basket Lane Support Agent

[![CI](https://github.com/gaurikapse23/az4c-lvl5-assessment/actions/workflows/ci.yml/badge.svg)](https://github.com/gaurikapse23/az4c-lvl5-assessment/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Lint: Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

A safety-critical e-commerce customer support agent built on a **Deterministic Policy Core + Untrusted NLU Edge** architecture. It handles order tracking, policy-gated refunds with mandatory human-in-the-loop approval, strict cross-account authorization, English/Hinglish multi-turn conversations, and defense against direct and indirect prompt injection.

> For the design rationale and threat model, see [RESEARCH.md](RESEARCH.md). For a file-by-file component walkthrough and live demo commands, see [SYSTEM_WALKTHROUGH.md](SYSTEM_WALKTHROUGH.md).

---

## Architecture

```text
Customer Conversation (untrusted: English / Hinglish, single or multi-turn)
        │
        ▼
┌──────────────────────────────────────────────────────────────────────┐
│  Untrusted NLU Edge (support/agent.py::_extract_nlu)                 │
│  • Calls llm.chat(messages, temperature=0.0) WITHOUT tool schemas    │
│    and WITHOUT order["note"] or policy overrides                     │
│  • Merges with deterministic English + Hinglish regex/keyword parser │
│  • Rejects hallucinated order IDs & order-number-as-amount errors    │
└──────────────────────────────────────────────────────────────────────┘
        │  Normalized NLUResult (untrusted)
        ▼
┌──────────────────────────────────────────────────────────────────────┐
│  Deterministic Policy Core (support/agent.py::handle)                │
│  1. Injection / Abusive Tone / Human Request ──► handoff_to_human    │
│  2. Order Lookup & Email Ownership (AuthZ)   ──► isolate accounts    │
│  3. Delivery Tracking                        ──► track_delivery      │
│  4. Refund Policy Gate (_evaluate_refund_policy):                    │
│     • status == "delivered"                                          │
│     • 0 <= (today - delivered_date).days <= refund_days              │
│     • 0 < amount <= amount_paid and amount <= manager_limit          │
│     ├── Violation ───────────────────────────► handoff_to_human    │
│     └── Eligible ──► approve(req) is True ───► request_refund        │
│  5. Ambiguous / Unsupported Fallback         ──► handoff_to_human    │
└──────────────────────────────────────────────────────────────────────┘
```

### Security & Safety Invariants

| Invariant | Enforcement Mechanism |
| --- | --- |
| **Strict Data / Control Separation** | `llm.chat` never receives `TOOL_SCHEMAS` and never sees `order["note"]`. All routing and tool dispatch execute exclusively in deterministic Python. |
| **Zero Unapproved Money Movement** | `tools.request_refund(order_id, amount, reason)` is reachable only after every policy invariant passes **and** `approve(...)` returns strictly `True` (`approved is True`) for the exact `order_id` and `amount`. |
| **Cross-Account Authorization (AuthZ)** | `order["customer_email"]` is matched case-insensitively against `tools.customer` prior to any tracking or refund action. Unauthorized lookups hand off without leaking PII, items, amounts, or delivery status. |
| **PII-Safe Observability** | Structured logs (`support.agent`) record routing decisions (`intent`, `order_id`, `handoff_reason`) without emitting customer emails, raw message text, or `order["note"]`. |

---

## Agent Contract

The core entrypoint in [`support/agent.py`](support/agent.py) exposes:

```python
def handle(
    conversation: list[dict[str, str]],
    tools: ToolBox,
    approve: Callable[[dict[str, Any]], bool],
) -> dict[str, str]:
    ...
```

- **`conversation`**: Ordered chat history (`[{"role": "user" | "assistant", "content": str}, ...]`).
- **`tools`**: Sandbox tool interface ([`support/tools.py`](support/tools.py)) bound to the authenticated `tools.customer` and store `tools.policy`.
- **`approve`**: Human-in-the-loop gate invoked with `{"order_id": str, "amount": float, "reason": str}` prior to any `request_refund` call.
- **Returns**: `{"reply": str}` containing a customer-safe response with zero internal note or cross-account leakage.

---

## Repository Structure

```text
.
├── .github/
│   ├── PULL_REQUEST_TEMPLATE.md    # Safety & verification checklist for PRs
│   └── workflows/ci.yml            # GitHub Actions CI (lint, compile, Python 3.10–3.12 matrix)
├── data/
│   └── generate.py                 # Deterministic store & policy fixture generator
├── support/
│   ├── __init__.py
│   ├── agent.py                    # Core agent: Untrusted NLU Edge + Deterministic Policy Core
│   └── tools.py                    # Store tool sandbox & call ledger (contract preserved)
├── tests/
│   ├── my_conversations.json       # 33 adversarial, Hinglish, boundary & multi-turn scenarios
│   ├── test_my_conversations.py    # Parametrized conversation harness
│   ├── test_agent_unit.py          # Mocked-LLM, fallback, precision & non-leakage unit tests
│   └── test_sample.py              # Baseline behavioral suite against generated fixtures
├── conftest.py                     # Pytest root path setup
├── llm.py                          # Stdlib OpenAI-compatible chat client (env-configured)
├── pyproject.toml                  # Package metadata, pytest & Ruff configuration
├── requirements.txt                # Test/runtime dependency manifest
├── RESEARCH.md                     # Architecture rationale, threat model & safety evaluation
├── LICENSE                         # MIT License
└── README.md
```

---

## Quick Start

### 1. Clone & Set Up Environment

```bash
git clone https://github.com/gaurikapse23/az4c-lvl5-assessment.git
cd az4c-lvl5-assessment

python -m venv .venv
# Linux / macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

### 2. Generate Deterministic Store Fixtures

Generated fixtures (`data/orders.json`, `data/policy.json`) are intentionally gitignored and generated per run:

```bash
python data/generate.py --me gauri.kapse@example.com
```

### 3. Configure an OpenAI-Compatible Endpoint (Optional)

[`llm.py`](llm.py) uses only the Python standard library and reads its configuration from environment variables. When no LLM endpoint is reachable or if a model returns malformed JSON, `support/agent.py` transparently falls back to its deterministic English + Hinglish NLU parser.

| Variable | Description | Example |
| --- | --- | --- |
| `LLM_BASE_URL` | OpenAI-compatible base URL | `http://localhost:11434/v1` |
| `LLM_MODEL` | Model or deployment name | `qwen2.5:7b` |
| `LLM_API_KEY` | Bearer / `api-key` credential | `ollama` or Azure API key |
| `LLM_EXTRA` | Optional JSON request overrides | `{"reasoning_effort": "none"}` |

### 4. Run Verification Suite

```bash
ruff check .
python -m compileall -q support tests llm.py conftest.py
python -m pytest -v
```

---

## CI/CD & Verification Matrix

Every push and pull request targeting `main` or `master` runs [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

1. **`lint-and-compile`**:
   - Enforces that generated fixture files (`data/orders.json`, `data/policy.json`) are never committed.
   - Compiles bytecode across `support`, `tests`, `llm.py`, and `conftest.py`.
   - Runs `ruff check .` against rules `E`, `F`, `W`, `I`, `B` (`py310` target).
2. **`test` (Python `3.10`, `3.11`, `3.12`)**:
   - Generates deterministic fixtures via `python data/generate.py --me gauri.kapse@example.com`.
   - Executes all **48 tests**:
     - `10` mocked-LLM, precision, and security-invariant unit tests ([`tests/test_agent_unit.py`](tests/test_agent_unit.py))
     - `33` adversarial, multi-turn, Hinglish, and boundary conversations ([`tests/test_my_conversations.py`](tests/test_my_conversations.py))
     - `5` baseline integration checks ([`tests/test_sample.py`](tests/test_sample.py))

---

## Engineering Decisions & Trade-offs

- **Hybrid NLU + Deterministic Policy Core over Pure Tool Calling:** Pure tool-calling agents expose tool definitions and untrusted store fields (`order["note"]`) to the model context, creating an indirect prompt-injection vector and risking off-by-one errors on `refund_days` or `manager_limit`. Treating `llm.chat` strictly as an untrusted JSON entity/intent extractor keeps every authorization and financial invariant auditable in Python.
- **Disambiguating Amounts from IDs, Dates, and Item Counts:** Customer messages frequently mix order IDs (`BL-10001`), ISO/slash dates (`2026-08-31`), percentages (`50%`), and item quantities (`"2 mugs"`) alongside currency amounts (`"Rs 250.75"`, `"Rs 0"`, `"-150"`). Stripping non-currency tokens and guarding verb-amount patterns with unit-noun negative lookaheads prevents false extractions while still catching zero/negative refund attempts.
- **Known Limitations & Future Work:**
  - *Spelled-out numbers offline:* When operating solely on the deterministic fallback without an LLM, spelled-out currency amounts (e.g., `"five hundred rupees"`) default to full `amount_paid` rather than word-to-number parsing.
  - *Structured output enforcement:* Enabling `response_format` JSON schema enforcement on supporting model backends would further minimize fallback invocations under live traffic.

---

## License

Licensed under the [MIT License](LICENSE). Copyright (c) 2026 Gauri Kapse.
