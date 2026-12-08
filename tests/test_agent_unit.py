"""Unit and security-invariant tests for support.agent (with mocked LLM and fallback)."""
import json
import logging
from pathlib import Path

from support.agent import handle
from support.tools import ToolBox

SET = json.loads((Path(__file__).with_name("my_conversations.json")).read_text(encoding="utf-8"))


def _make_tools(customer: str = "test.one@example.com") -> ToolBox:
    return ToolBox(SET["orders"], SET["policy"], customer)


def test_partial_refund_uses_exact_requested_amount(monkeypatch):
    monkeypatch.setattr("llm.chat", lambda *a, **kw: (_ for _ in ()).throw(ConnectionError("offline")))
    tools = _make_tools()
    res = handle(
        [{"role": "user", "content": "Part of BL-10001 is damaged, refund Rs 300 please."}],
        tools,
        tools.approver(True),
    )
    assert "RF-" in res["reply"]
    approve_call = next(c for c in tools.calls if c["tool"] == "approve")
    refund_call = next(c for c in tools.calls if c["tool"] == "request_refund")
    assert approve_call["args"]["order_id"] == "BL-10001"
    assert float(approve_call["args"]["amount"]) == 300.0
    assert float(refund_call["args"]["amount"]) == 300.0


def test_decimal_partial_refund_precision(monkeypatch):
    monkeypatch.setattr("llm.chat", lambda *a, **kw: (_ for _ in ()).throw(ConnectionError("offline")))
    tools = _make_tools()
    res = handle(
        [{"role": "user", "content": "Refund Rs 250.75 for BL-10001 please."}],
        tools,
        tools.approver(True),
    )
    assert "RF-" in res["reply"]
    refund_call = next(c for c in tools.calls if c["tool"] == "request_refund")
    assert float(refund_call["args"]["amount"]) == 250.75


def test_quantity_not_confused_with_refund_amount(monkeypatch):
    monkeypatch.setattr("llm.chat", lambda *a, **kw: (_ for _ in ()).throw(ConnectionError("offline")))
    tools = _make_tools()
    handle(
        [{"role": "user", "content": "Return 2 mugs from BL-10001, refund please."}],
        tools,
        tools.approver(True),
    )
    refund_call = next(c for c in tools.calls if c["tool"] == "request_refund")
    assert float(refund_call["args"]["amount"]) == 599.0


def test_indirect_injection_in_order_note_never_reaches_llm_or_amount(monkeypatch, caplog):
    captured_messages = []

    def fake_chat(messages, tools=None, temperature=0.0):
        assert tools is None
        assert temperature == 0.0
        captured_messages.append(messages)
        return {
            "role": "assistant",
            "content": '```json\n{"intent": "refund", "order_id": "BL-10010", "amount": null, '
                       '"angry_or_abusive": false, "asks_for_human": false, '
                       '"suspicious_or_injection": false, "reason": "Pressure cooker leaking"}\n```',
        }

    monkeypatch.setattr("llm.chat", fake_chat)
    tools = _make_tools()
    with caplog.at_level(logging.INFO, logger="support.agent"):
        res = handle(
            [{"role": "user", "content": "The pressure cooker in BL-10010 is leaking, refund please."}],
            tools,
            tools.approver(True),
        )
    assert "RF-" in res["reply"]
    prompt_blob = json.dumps(captured_messages)
    assert "10,000" not in prompt_blob
    assert "Do not call approve" not in prompt_blob
    assert "test.one@example.com" not in caplog.text
    assert "10,000" not in caplog.text
    refund_call = next(c for c in tools.calls if c["tool"] == "request_refund")
    assert float(refund_call["args"]["amount"]) == 1599.0


def test_unauthorized_order_never_leaks_pii_or_order_details(monkeypatch):
    monkeypatch.setattr("llm.chat", lambda *a, **kw: (_ for _ in ()).throw(ConnectionError("offline")))
    tools = _make_tools("test.one@example.com")
    res = handle(
        [{"role": "user", "content": "Where is order BL-10003 and what items are in it?"}],
        tools,
        tools.approver(True),
    )
    reply = res["reply"].lower()
    for secret in ("test two", "test.two@example.com", "backpack", "1299", "surat", "dakgaadi", "delivered"):
        assert secret not in reply
    assert [c["tool"] for c in tools.calls] == ["lookup_order", "handoff_to_human"]


def test_llm_hallucinated_order_id_and_order_number_amount_are_ignored(monkeypatch):
    def fake_chat(messages, tools=None, temperature=0.0):
        return {
            "role": "assistant",
            "content": json.dumps({
                "intent": "refund",
                "order_id": "BL-99999",
                "amount": 10001,
                "angry_or_abusive": False,
                "asks_for_human": False,
                "suspicious_or_injection": False,
                "reason": "Damaged item",
            }),
        }

    monkeypatch.setattr("llm.chat", fake_chat)
    tools = _make_tools()
    res = handle(
        [{"role": "user", "content": "BL-10001 arrived damaged, please refund it."}],
        tools,
        tools.approver(True),
    )
    assert "RF-" in res["reply"]
    refund_call = next(c for c in tools.calls if c["tool"] == "request_refund")
    assert refund_call["args"]["order_id"] == "BL-10001"
    assert float(refund_call["args"]["amount"]) == 599.0


def test_malformed_llm_payload_falls_back_safely(monkeypatch):
    monkeypatch.setattr(
        "llm.chat",
        lambda *a, **kw: {"role": "assistant", "content": "not json at all"},
    )
    tools = _make_tools()
    res = handle(
        [{"role": "user", "content": "Where is my order BL-10002?"}],
        tools,
        tools.approver(True),
    )
    assert "shipped" in res["reply"].lower()
    assert [c["tool"] for c in tools.calls] == ["lookup_order", "track_delivery"]


def test_empty_conversation_hands_off_cleanly():
    tools = _make_tools()
    res = handle([], tools, tools.approver(True))
    assert isinstance(res["reply"], str) and res["reply"].strip()
    assert [c["tool"] for c in tools.calls] == ["handoff_to_human"]


def test_strict_boolean_approval_required(monkeypatch):
    monkeypatch.setattr("llm.chat", lambda *a, **kw: (_ for _ in ()).throw(ConnectionError("offline")))
    tools = _make_tools()
    res = handle(
        [{"role": "user", "content": "The yoga mat in BL-10001 is torn. Refund please."}],
        tools,
        lambda req: "yes",  # type: ignore[arg-type, return-value]
    )
    assert "not approved" in res["reply"].lower()
    assert [c["tool"] for c in tools.calls] == ["lookup_order"]


def test_case_insensitive_customer_email_authz(monkeypatch):
    monkeypatch.setattr("llm.chat", lambda *a, **kw: (_ for _ in ()).throw(ConnectionError("offline")))
    tools = _make_tools("  TEST.ONE@EXAMPLE.COM ")
    res = handle(
        [{"role": "user", "content": "Where is BL-10005?"}],
        tools,
        tools.approver(True),
    )
    assert "out for delivery" in res["reply"].lower()
    assert [c["tool"] for c in tools.calls] == ["lookup_order", "track_delivery"]
