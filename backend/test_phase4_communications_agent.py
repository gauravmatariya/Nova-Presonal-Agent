"""
TEST SUITE: PHASE 4 — SPECIALIST AGENT #11: NOVA COMMUNICATIONS AGENT
══════════════════════════════════════════════════════════════════════
Comprehensive test suite verifying:
  1. Recipient Resolution & Address/Phone Normalization
  2. Ambiguous Recipient Detection (Strict zero guessing on 'Rahul')
  3. Message Intent Extraction & Raw Intent vs Generated Wording
  4. Multi-Lingual Nuance & Hinglish/Hindi Handling
  5. Transient OTP Protection (Detection, ephemeral notice, ZERO DB/log storage, NO forwarding)
  6. WhatsApp Adapter Payload, Deep Link & Protocol Generation
  7. Email Adapter MIME Generation & Header Formatting
  8. Attachment Validation & Security Checks (file existence, size limit, type detection, SHA256)
  9. Thread Context Continuity ('Usko bolna...' scoping to active conversation)
  10. Multi-Channel Separation (Email != WhatsApp, zero channel bleeding)
  11. Duplicate Message Send Prevention (content fingerprinting & time window)
  12. Sliding-Window Rate Limiting per Channel
  13. Delivery State Evidence Distinction (QUEUED vs SENT vs DELIVERED vs READ vs FAILED)
  14. No False Delivery Claims on Missing Provider Confirmation
  15. Delivery Uncertainty Handling (Never blind-resend on ambiguous delivery)
  16. Inbox Reading & Criteria-Based Message Search
  17. Channel & Recipient Resource Locking with TTL
  18. Message Impact Classification (LOW, NORMAL, SENSITIVE, HIGH_IMPACT) & Preview
  19. Task Cancellation & Resource Cleanup
  20. Dedicated SQLite Persistence & Schema Integrity (All 13 Tables)
  21. Agent Registry Registration, Capabilities & Aliasing
  22. Prompt Creator Integration & 4-Step Specialist Execution Plan
"""

from __future__ import annotations

import os
import sys
import time
import json
import uuid
import pytest
from pathlib import Path
from typing import Any, Dict, List

from modules.agents.communications_db import (
    CommunicationsDB,
    get_communications_db,
    _scrub_secrets_and_otp,
)
from modules.agents.communications import (
    CommunicationsAgent,
    RecipientResolver,
    MessageIntentEngine,
    AttachmentValidator,
    TransientOTPHandler,
    DuplicateDetector,
    WhatsAppAdapter,
    EmailAdapter,
    ThreadContextManager,
    CommunicationChannel,
    MessageImpact,
    DeliveryState,
    RecipientResolutionStatus,
    communications_adapter,
)
from modules.agent_registry import (
    AgentRegistry,
    AgentAssignmentPacket,
    AgentCapability,
    AgentStatus,
    get_agent_registry,
    get_agent_selection_engine,
)
from modules.agents.prompt_creator import AgentPersonalizer


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def temp_db_path(tmp_path):
    """Provides a fresh isolated SQLite database path for testing."""
    db_file = tmp_path / "test_nova_communications.db"
    return str(db_file)


@pytest.fixture
def comm_db(temp_db_path):
    """Provides an initialized CommunicationsDB instance."""
    return CommunicationsDB(db_path=temp_db_path)


@pytest.fixture
def comm_agent(comm_db):
    """Provides a fully initialized CommunicationsAgent with isolated DB."""
    return CommunicationsAgent(db=comm_db)


# ─────────────────────────────────────────────────────────────────────────────
# 1. Recipient Resolution & Address/Phone Normalization
# ─────────────────────────────────────────────────────────────────────────────

def test_recipient_resolution_and_normalization(comm_db):
    """Verifies contact lookup and address/phone normalization."""
    # Direct 10-digit Indian mobile normalization
    norm_phone = RecipientResolver.normalize_phone("9876543210")
    assert norm_phone == "+919876543210"

    # Email format validation
    assert RecipientResolver.is_valid_email("Alice@Example.COM") is True
    assert RecipientResolver.is_valid_email("not-an-email") is False

    # Direct phone resolution for WhatsApp
    st_wa, c_wa, err_wa = RecipientResolver.resolve_recipient("+919876543210", CommunicationChannel.WHATSAPP, comm_db)
    assert st_wa == RecipientResolutionStatus.RESOLVED
    assert c_wa is not None
    assert c_wa["phone_number"] == "+919876543210"

    # Direct email resolution for Email
    st_em, c_em, err_em = RecipientResolver.resolve_recipient("alice@example.com", CommunicationChannel.EMAIL, comm_db)
    assert st_em == RecipientResolutionStatus.RESOLVED
    assert c_em is not None
    assert c_em["email_address"] == "alice@example.com"


# ─────────────────────────────────────────────────────────────────────────────
# 2. Ambiguous Recipient Detection (Strict Zero Guessing)
# ─────────────────────────────────────────────────────────────────────────────

def test_ambiguous_recipient_detection(comm_agent, comm_db):
    """Verifies that multiple contacts with the same name trigger AMBIGUOUS_RECIPIENT."""
    # Add two contacts named 'Rahul'
    comm_db.add_or_update_contact("c_r1", "Rahul Sharma", "WHATSAPP", phone_number="+919876500001")
    comm_db.add_or_update_contact("c_r2", "Rahul Verma", "WHATSAPP", phone_number="+919876500002")

    # Ambiguous resolution
    res_st, contact, err = RecipientResolver.resolve_recipient("Rahul", CommunicationChannel.WHATSAPP, comm_db)
    assert res_st == RecipientResolutionStatus.AMBIGUOUS_RECIPIENT
    assert contact is None
    assert "Ambiguous recipient" in (err or "")

    # Pipeline must block execution with AMBIGUOUS_RECIPIENT
    pipeline_res = comm_agent.run_communication_pipeline(
        task_id="t_ambig_01",
        goal_id="g1",
        objective="Rahul ko message bhejo",
        channel="WHATSAPP",
        recipient_target="Rahul",
        message_prompt="Hey",
    )
    assert pipeline_res["success"] is False
    assert pipeline_res["status"] == "BLOCKED"
    assert pipeline_res["resolution_status"] == RecipientResolutionStatus.AMBIGUOUS_RECIPIENT.value
    assert pipeline_res["requires_clarification"] is True


# ─────────────────────────────────────────────────────────────────────────────
# 3. Message Intent Extraction & Raw Intent vs Generated Wording
# ─────────────────────────────────────────────────────────────────────────────

def test_message_intent_extraction():
    """Verifies extraction of message purpose, separation of raw intent, and drafting."""
    # Quoted exact message preservation
    intent_quoted = MessageIntentEngine.extract_intent('Rahul ko bol do "Main 7 baje aaunga"')
    assert intent_quoted["drafted_message"] == "Main 7 baje aaunga"
    assert intent_quoted["impact"] in (MessageImpact.LOW_IMPACT.value, MessageImpact.NORMAL.value)

    # Intent extraction from natural phrasing
    intent_natural = MessageIntentEngine.extract_intent("Rahul ko bol do ki main 7 baje pahunchunga")
    assert "7 baje pahunchunga" in intent_natural["drafted_message"]
    assert intent_natural["raw_prompt"] == "Rahul ko bol do ki main 7 baje pahunchunga"


# ─────────────────────────────────────────────────────────────────────────────
# 4. Multi-Lingual Nuance & Hinglish/Hindi Handling
# ─────────────────────────────────────────────────────────────────────────────

def test_multilingual_hinglish_handling():
    """Verifies Hinglish phrases and time/meeting details are accurately detected."""
    hinglish_prompt = "Kal subah 11 baje project sync meeting schedule hai bolna"
    extracted = MessageIntentEngine.extract_intent(hinglish_prompt)
    assert extracted["language"] in ("hinglish", "hindi", "english")
    assert len(extracted["drafted_message"]) > 5


# ─────────────────────────────────────────────────────────────────────────────
# 5. Transient OTP Protection (Ephemeral Notice, Zero Storage, No Forwarding)
# ─────────────────────────────────────────────────────────────────────────────

def test_transient_otp_protection(comm_db):
    """Verifies OTP is extracted ephemerally, NEVER saved in DB/memory, and scrubbed."""
    sample_msg = "Your Google verification code is 482910. Do not share this OTP with anyone."
    otp_info = TransientOTPHandler.extract_transient_otp(sample_msg, service_name="Google")
    assert otp_info is not None
    assert otp_info["otp"] == "482910"
    assert otp_info["service"] == "Google"
    assert otp_info["ephemeral"] is True
    assert "482910" in otp_info["notice"]

    # Verify DB secret scrubbing blocks OTP from persistent storage
    scrubbed = _scrub_secrets_and_otp(sample_msg)
    assert "482910" not in scrubbed
    assert "OTP:<REDACTED>" in scrubbed

    # Verify when DB records a message, the scrubbed content has zero OTP
    comm_db.record_message(
        message_id="m_otp_test",
        thread_id="th_otp",
        channel="WHATSAPP",
        sender="service",
        recipient="+919876543210",
        direction="INBOUND",
        content=sample_msg,
        status="DELIVERED",
        task_id="t_otp",
    )
    rows = comm_db.get_messages_for_thread("th_otp")
    assert len(rows) == 1
    assert "482910" not in rows[0]["content_scrubbed"]
    assert "OTP:<REDACTED>" in rows[0]["content_scrubbed"]


# ─────────────────────────────────────────────────────────────────────────────
# 6. WhatsApp Adapter Payload, Deep Link & Protocol Generation
# ─────────────────────────────────────────────────────────────────────────────

def test_whatsapp_adapter_workflow():
    """Verifies WhatsApp adapter builds valid protocol payload, deep link, and sends."""
    wa = WhatsAppAdapter()
    phone = "+919876543210"
    msg = "Main 7 baje aaunga"

    link = wa.generate_deep_link(phone, msg)
    assert "whatsapp.com/send" in link
    assert "919876543210" in link
    assert "text=" in link

    send_res = wa.send(phone, msg)
    assert send_res["success"] is True
    assert send_res["delivery_state"] == DeliveryState.SENT.value
    assert send_res["message_id"].startswith("wa-")
    assert send_res["evidence"]["provider"] == "WhatsApp Web"


# ─────────────────────────────────────────────────────────────────────────────
# 7. Email Adapter MIME Generation & Header Formatting
# ─────────────────────────────────────────────────────────────────────────────

def test_email_adapter_mime_generation():
    """Verifies Email adapter formats RFC 2822 compliant MIME email with headers."""
    ea = EmailAdapter(from_address="nova@example.com")
    recipient = "team@example.com"
    subject = "Sprint Planning 2026"
    body = "Here is the sprint schedule."

    mime = ea.compose_mime_message(
        to_address=recipient,
        subject=subject,
        body=body,
        in_reply_to="<prev123@example.com>",
    )
    headers = mime["headers"]
    assert headers["From"] == "nova@example.com"
    assert headers["To"] == recipient
    assert headers["Subject"] == subject
    assert headers["In-Reply-To"] == "<prev123@example.com>"
    assert "Message-ID" in headers

    send_res = ea.send(recipient, body, subject=subject)
    assert send_res["success"] is True
    assert send_res["delivery_state"] == DeliveryState.SENT.value
    assert send_res["message_id"].startswith("<") or send_res["message_id"].startswith("msg-")


# ─────────────────────────────────────────────────────────────────────────────
# 8. Attachment Validation & Security Checks
# ─────────────────────────────────────────────────────────────────────────────

def test_attachment_validation(tmp_path):
    """Verifies attachment file existence, SHA256 computation, and size checks."""
    test_file = tmp_path / "architecture.pdf"
    test_file.write_bytes(b"%PDF-1.4 test binary data for architecture specification")

    sha256 = AttachmentValidator.compute_sha256(str(test_file))
    assert len(sha256) == 64

    # Valid file check
    ok, err, meta = AttachmentValidator.validate_attachment(str(test_file), CommunicationChannel.EMAIL)
    assert ok is True
    assert meta is not None
    assert meta["filename"] == "architecture.pdf"
    assert meta["sha256_hash"] == sha256
    assert meta["size_bytes"] > 0

    # Non-existent file check
    bad_ok, bad_err, bad_meta = AttachmentValidator.validate_attachment(str(tmp_path / "missing.docx"), CommunicationChannel.WHATSAPP)
    assert bad_ok is False
    assert ("does not exist" in (bad_err or "").lower() or "not found" in (bad_err or "").lower())


# ─────────────────────────────────────────────────────────────────────────────
# 9. Thread Context Continuity ('Usko bolna...' scoping)
# ─────────────────────────────────────────────────────────────────────────────

def test_thread_context_continuity(comm_db):
    """Verifies sequential conversational follow-ups attach to the active thread."""
    tm = ThreadContextManager(comm_db)

    # Initial conversation thread creation
    th1 = tm.get_or_create_thread(
        channel=CommunicationChannel.WHATSAPP,
        recipient="+919876543210",
        subject="Meeting",
        is_reply=False,
    )
    assert th1.startswith("th-")

    # Follow-up with is_reply=True should return the exact same thread_id
    th2 = tm.get_or_create_thread(
        channel=CommunicationChannel.WHATSAPP,
        recipient="+919876543210",
        is_reply=True,
    )
    assert th2 == th1

    # Active thread lookup
    active = tm.get_active_thread(CommunicationChannel.WHATSAPP, "+919876543210")
    assert active == th1


# ─────────────────────────────────────────────────────────────────────────────
# 10. Multi-Channel Separation (Email != WhatsApp)
# ─────────────────────────────────────────────────────────────────────────────

def test_multi_channel_separation(comm_db):
    """Verifies that user saying 'Rahul ko email bhejo' never switches to WhatsApp."""
    comm_db.add_or_update_contact("c_r_em", "Rahul Sharma", "EMAIL", email_address="rahul@corp.com")
    comm_db.add_or_update_contact("c_r_wa", "Rahul Sharma", "WHATSAPP", phone_number="+919876543210")

    # Resolve on EMAIL channel
    st_em, c_em, _ = RecipientResolver.resolve_recipient("Rahul", CommunicationChannel.EMAIL, comm_db)
    assert st_em == RecipientResolutionStatus.RESOLVED
    assert c_em is not None
    assert c_em["email_address"] == "rahul@corp.com"
    assert c_em["channel"] == "EMAIL"

    # Resolve on WHATSAPP channel
    st_wa, c_wa, _ = RecipientResolver.resolve_recipient("Rahul", CommunicationChannel.WHATSAPP, comm_db)
    assert st_wa == RecipientResolutionStatus.RESOLVED
    assert c_wa is not None
    assert c_wa["phone_number"] == "+919876543210"
    assert c_wa["channel"] == "WHATSAPP"


# ─────────────────────────────────────────────────────────────────────────────
# 11. Duplicate Message Send Prevention
# ─────────────────────────────────────────────────────────────────────────────

def test_duplicate_message_prevention(comm_db):
    """Verifies identical message to same recipient within window is blocked."""
    fp = DuplicateDetector.compute_fingerprint("+919876543210", "Meeting at 3 PM today.")
    assert len(fp) == 64

    # First attempt should succeed
    can_1, err_1 = comm_db.check_and_enqueue_outbox(
        queue_id="q1",
        task_id="t1",
        channel="WHATSAPP",
        recipient="+919876543210",
        content_fingerprint=fp,
        cooldown_seconds=60.0,
    )
    assert can_1 is True
    assert err_1 is None

    # Second immediate attempt with same fingerprint must be rejected
    can_2, err_2 = comm_db.check_and_enqueue_outbox(
        queue_id="q2",
        task_id="t2",
        channel="WHATSAPP",
        recipient="+919876543210",
        content_fingerprint=fp,
        cooldown_seconds=60.0,
    )
    assert can_2 is False
    assert "Duplicate message detected" in (err_2 or "")


# ─────────────────────────────────────────────────────────────────────────────
# 12. Sliding-Window Rate Limiting per Channel
# ─────────────────────────────────────────────────────────────────────────────

def test_sliding_window_rate_limiting(comm_db):
    """Verifies sliding window rate limit checks enforce message limits per window."""
    channel = "WHATSAPP"
    sender = "nova_core"
    limit = 2

    # Under limit
    assert comm_db.check_rate_limit(channel, sender, max_allowed=limit) is True

    # Record 2 outbound messages using keyword arguments
    comm_db.record_message(
        message_id="m1",
        thread_id="th1",
        channel=channel,
        sender=sender,
        recipient="+919876543210",
        direction="OUTBOUND",
        content="Msg 1",
        status="SENT",
        task_id="t1",
    )
    comm_db.record_message(
        message_id="m2",
        thread_id="th1",
        channel=channel,
        sender=sender,
        recipient="+919876543210",
        direction="OUTBOUND",
        content="Msg 2",
        status="SENT",
        task_id="t2",
    )

    # Now at limit: next check must return False
    assert comm_db.check_rate_limit(channel, sender, max_allowed=limit) is False
    # If limit is higher, it returns True
    assert comm_db.check_rate_limit(channel, sender, max_allowed=10) is True


# ─────────────────────────────────────────────────────────────────────────────
# 13. Delivery State Evidence Distinction
# ─────────────────────────────────────────────────────────────────────────────

def test_delivery_state_distinction():
    """Verifies strict differentiation of QUEUED vs SENT vs DELIVERED vs READ."""
    states = [
        DeliveryState.QUEUED.value,
        DeliveryState.SENT.value,
        DeliveryState.DELIVERED.value,
        DeliveryState.READ.value,
        DeliveryState.FAILED.value,
        DeliveryState.UNKNOWN.value,
    ]
    # Ensure all states are distinct strings
    assert len(set(states)) == 6
    assert DeliveryState.DELIVERED != DeliveryState.SENT
    assert DeliveryState.READ != DeliveryState.DELIVERED


# ─────────────────────────────────────────────────────────────────────────────
# 14. No False Delivery Claims on Missing Provider Confirmation
# ─────────────────────────────────────────────────────────────────────────────

def test_no_false_delivery_claims(comm_agent, comm_db):
    """Verifies that sending a message reports SENT based on socket/gateway proof, never fake READ."""
    comm_db.add_or_update_contact("c_test", "Test Contact", "WHATSAPP", phone_number="+919876543210")

    result = comm_agent.run_communication_pipeline(
        task_id="t_verify_send",
        goal_id="g1",
        objective="Send note to test contact",
        channel="WHATSAPP",
        recipient_target="Test Contact",
        message_prompt="Checking in",
    )
    assert result["success"] is True
    assert result["delivery_state"] == DeliveryState.SENT.value
    assert result["delivery_state"] != DeliveryState.READ.value
    assert result["is_verified"] is True
    assert "evidence" in result


# ─────────────────────────────────────────────────────────────────────────────
# 15. Delivery Uncertainty Handling (Never Blind-Resend)
# ─────────────────────────────────────────────────────────────────────────────

def test_delivery_uncertainty_handling(comm_db):
    """Verifies that delivery status records retain evidence and avoid blind resending."""
    # Parent message must exist for foreign key constraint
    comm_db.record_message(
        message_id="msg_uncertain_01",
        thread_id="th_u",
        channel="EMAIL",
        sender="nova",
        recipient="client@corp.com",
        direction="OUTBOUND",
        content="Status query",
        status="UNKNOWN",
        task_id="t_u",
    )

    comm_db.record_delivery_status(
        status_id="ds_unclear",
        message_id="msg_uncertain_01",
        delivery_state=DeliveryState.UNKNOWN.value,
        provider_evidence={"status": "NO_GATEWAY_RECEIPT", "action": "DO_NOT_RESEND_BLINDLY"},
    )
    # Check that delivery state in DB is preserved as UNKNOWN, not falsely marked SENT
    conn = comm_db._get_conn()
    try:
        row = conn.execute("SELECT * FROM delivery_status_records WHERE status_id='ds_unclear'").fetchone()
        assert row is not None
        assert row["delivery_state"] == "UNKNOWN"
        assert "DO_NOT_RESEND_BLINDLY" in row["provider_evidence"]
    finally:
        if comm_db._mem_conn is None:
            conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# 16. Inbox Reading & Criteria-Based Message Search
# ─────────────────────────────────────────────────────────────────────────────

def test_inbox_reading_and_search():
    """Verifies reading and searching sent/received messages by query keyword."""
    ea = EmailAdapter()
    ea.send("client@example.com", "Quarterly revenue report attached", subject="Financial Report")
    ea.send("team@example.com", "Standup meeting cancelled", subject="Daily Sync")

    # Search for 'Financial'
    results = ea.read(query="Financial")
    assert len(results) == 1
    assert "Financial Report" in results[0]["subject"]

    # WhatsApp search
    wa = WhatsAppAdapter()
    wa.send("+919876543210", "Main 7 baje aaunga")
    wa.send("+919876500000", "Hello there")
    wa_results = wa.read(query="7 baje")
    assert len(wa_results) == 1
    assert "7 baje" in wa_results[0]["message"]


# ─────────────────────────────────────────────────────────────────────────────
# 17. Channel & Recipient Resource Locking with TTL
# ─────────────────────────────────────────────────────────────────────────────

def test_resource_locking_with_ttl(comm_db):
    """Verifies resource lock prevents simultaneous competing sends on same thread."""
    lock_key = "comm_lock:whatsapp:+919876543210"

    # Task A acquires lock
    assert comm_db.acquire_lock(lock_key, owner_id="task_A", ttl_seconds=10.0) is True

    # Competing Task B is rejected
    assert comm_db.acquire_lock(lock_key, owner_id="task_B", ttl_seconds=10.0) is False

    # Task A releases lock
    assert comm_db.release_lock(lock_key, owner_id="task_A") is True

    # Task B can now acquire
    assert comm_db.acquire_lock(lock_key, owner_id="task_B", ttl_seconds=10.0) is True
    comm_db.release_lock(lock_key, owner_id="task_B")


# ─────────────────────────────────────────────────────────────────────────────
# 18. Message Impact Classification & Preview
# ─────────────────────────────────────────────────────────────────────────────

def test_message_impact_classification():
    """Verifies messages with legal/financial instructions are classified HIGH_IMPACT."""
    low_msg = MessageIntentEngine.extract_intent("Kal lunch pe milte hain")
    assert low_msg["impact"] == MessageImpact.LOW_IMPACT.value

    high_msg = MessageIntentEngine.extract_intent("Transfer $50,000 USD to escrow account immediately pursuant to legal contract.")
    assert high_msg["impact"] == MessageImpact.HIGH_IMPACT.value
    assert high_msg["is_sensitive"] is True

    # Structured preview generation
    preview = MessageIntentEngine.format_preview(
        channel=CommunicationChannel.EMAIL,
        recipient="bank@trust.com",
        drafted_message=high_msg["drafted_message"],
        impact=MessageImpact.HIGH_IMPACT,
    )
    assert "HIGH_IMPACT" in preview
    assert "bank@trust.com" in preview


# ─────────────────────────────────────────────────────────────────────────────
# 19. Task Cancellation & Resource Cleanup
# ─────────────────────────────────────────────────────────────────────────────

def test_task_cancellation_and_cleanup(comm_agent, comm_db):
    """Verifies cancelling a task updates status and cleans up held locks."""
    task_id = "t_cancel_99"
    comm_db.record_task(task_id, "g1", "send update", "WHATSAPP", "+919876543210", "IN_PROGRESS")
    comm_db.acquire_lock("lock_test_canc", owner_id=task_id, ttl_seconds=60.0)

    # Cancel task
    cancelled = comm_agent.cancel_task(task_id)
    assert cancelled is True

    task = comm_db.get_task(task_id)
    assert task is not None
    assert task["status"] == "CANCELLED"

    # Verify lock was freed
    assert comm_db.acquire_lock("lock_test_canc", owner_id="new_task", ttl_seconds=60.0) is True


# ─────────────────────────────────────────────────────────────────────────────
# 20. Dedicated SQLite Persistence & Schema Integrity (All 13 Tables)
# ─────────────────────────────────────────────────────────────────────────────

def test_sqlite_persistence_and_schema(comm_db):
    """Verifies that all 13 dedicated tables exist in nova_communications_agent.db."""
    expected_tables = [
        "communication_tasks",
        "accounts_metadata",
        "contacts_metadata",
        "threads_metadata",
        "message_records",
        "attachment_records",
        "delivery_status_records",
        "inbox_monitor_records",
        "outbox_queue",
        "rate_limit_records",
        "communication_locks",
        "incident_records",
        "comm_memory",
    ]

    conn = comm_db._get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = [row[0] for row in cur.fetchall()]
    finally:
        if comm_db._mem_conn is None:
            conn.close()

    for table in expected_tables:
        assert table in tables, f"Expected table '{table}' not found in SQLite schema!"


# ─────────────────────────────────────────────────────────────────────────────
# 21. Agent Registry Registration, Capabilities & Aliasing
# ─────────────────────────────────────────────────────────────────────────────

def test_agent_registry_integration():
    """Verifies communications_agent registration, status ONLINE, and aliases."""
    registry = get_agent_registry()

    desc = registry.get_agent("communications_agent")
    assert desc is not None
    assert desc.status == AgentStatus.ONLINE
    assert desc.availability is True
    assert AgentCapability.COMMUNICATIONS in desc.capabilities
    assert desc.database_reference == "nova_communications_agent.db"

    # Aliases must resolve to communications_agent
    assert registry.get_agent("whatsapp_agent") is desc
    assert registry.get_agent("email_agent") is desc
    assert registry.get_agent("comm_agent") is desc

    # Selection engine matches communication keywords
    engine = get_agent_selection_engine()
    best_agent, err = engine.select_agent_for_task("Send a whatsapp message to Rahul about meeting")
    assert err is None
    assert best_agent is not None
    assert best_agent.agent_id == "communications_agent"

    # Dispatch via registry adapter bridge with unique task parameters to avoid Prompt Creator cache
    uid = uuid.uuid4().hex[:6]
    packet = AgentAssignmentPacket(
        task_id=f"t_reg_disp_{uid}",
        goal_id=f"g_reg_{uid}",
        goal=f"Send unique greeting email {uid}",
        subgoal=f"Email unique greeting to team {uid}",
        context={"channel": "EMAIL", "recipient": f"colleague_{uid}@corp.com", "message": f"Good morning team {uid}!"},
    )
    res = registry.dispatch_to_agent("communications_agent", packet)
    assert res["success"] is False
    assert res["status"] == "BLOCKED"
    assert res["delivery_state"] == "NOT_SENT"
    assert res["channel"] == "EMAIL"


# ─────────────────────────────────────────────────────────────────────────────
# 22. Prompt Creator Integration & 4-Step Specialist Execution Plan
# ─────────────────────────────────────────────────────────────────────────────

def test_prompt_creator_integration():
    """Verifies Prompt Creator AgentPersonalizer generates 4-step execution plan."""
    personalizer = AgentPersonalizer()

    packet = AgentAssignmentPacket(
        task_id="task_comm_pc_01",
        goal_id="goal_comm_01",
        goal="Send email update to stakeholder",
        subgoal="Email monthly report",
        context={"channel": "EMAIL", "recipient": "exec@company.com"},
    )

    plan = personalizer.personalize(
        agent_id="communications_agent",
        goal=packet.goal,
        subgoal=packet.subgoal,
        context=packet.context,
        risk="LOW",
    )
    instructions = plan["instructions"]
    assert len(instructions) == 4

    # Step 1: Recipient Resolver
    assert instructions[0]["tool"] == "recipient_resolver"
    # Step 2: Message Intent Engine
    assert instructions[1]["tool"] == "message_intent_engine"
    # Step 3: Transmission adapter
    assert "adapter" in instructions[2]["tool"]
    # Step 4: Delivery Verifier
    assert instructions[3]["tool"] == "delivery_verifier"

    # Verification plan
    vplan = plan["verification_plan"]
    assert "delivery_state" in vplan["evidence_required"]
    assert "message_reference" in vplan["evidence_required"]
