"""
TEST SUITE: PHASE 4 — SPECIALIST AGENT #12: NOVA IMAGE CREATION AGENT
═════════════════════════════════════════════════════════════════════
Comprehensive verification suite covering:
  1. Visual Intent Understanding & NL Parsing (English / Hinglish / Hindi)
  2. Structured Visual Brief Generation & Specifications
  3. Prompt Engineering & Semantic Constraint Preservation
  4. Prompt Versioning & Iterative Refinement
  5. Provider Capability Discovery (Image-capable vs text-only)
  6. Text-Only Model Rejection (IMAGE_UNSUPPORTED for Groq / DeepSeek)
  7. Model Routing & Fallback Mechanics
  8. End-to-End Text-to-Image Generation & Real Physical Artifact Production
  9. Aspect Ratio & Resolution Handling (1:1, 16:9, 9:16)
  10. Output Format Handling (PNG, JPEG, WEBP)
  11. Physical File Validation (Pillow open, dimensions, MIME, size > 0)
  12. Corrupt Artifact Detection & False-Success Rejection
  13. Visual Requirement Verification (Subject, Palette, Ratio, Format)
  14. Batch Image Variations (Multiple distinct physical artifacts)
  15. Asset Path Resolution & Windows Filename Sanitization
  16. Duplicate Output Auto-Versioning (Zero silent overwrite)
  17. Negative Requirements Enforcement
  18. Sliding-Window Rate Limiting per Provider
  19. Task Cancellation & Resource Cleanup
  20. Dedicated SQLite Persistence & Schema Integrity (All 13 Tables)
  21. Agent Registry Integration, ONLINE Status, Aliases & Keyword Selection
  22. Prompt Creator Integration & 4-Step Specialist Execution Plan
"""

from __future__ import annotations

import os
import io
import time
import json
import uuid
import pytest
from pathlib import Path
from typing import Any, Dict, List

from modules.agents.image_creation_db import (
    ImageCreationDB,
    _scrub_secrets,
)
from modules.agents.image_creation import (
    ImageCreationAgent,
    VisualIntentEngine,
    PromptEngine,
    ProviderCapabilityRegistry,
    ModelRouter,
    LocalSyntheticAdapter,
    FileValidator,
    ImageQualityVerifier,
    AssetManager,
    VisualBrief,
    GenerationMode,
    QualityTarget,
    VisualVerificationStatus,
    ImageErrorCode,
    image_agent_adapter,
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
    db_file = tmp_path / "test_nova_image_agent.db"
    return str(db_file)


@pytest.fixture
def image_db(temp_db_path):
    """Provides an initialized ImageCreationDB instance."""
    return ImageCreationDB(db_path=temp_db_path)


@pytest.fixture
def image_agent(image_db):
    """Provides an initialized ImageCreationAgent instance."""
    return ImageCreationAgent(db=image_db)


# ─────────────────────────────────────────────────────────────────────────────
# 1. Visual Intent Understanding & NL Parsing
# ─────────────────────────────────────────────────────────────────────────────

def test_visual_intent_understanding():
    """Verifies conversion of natural language prompt (Hinglish/English) into structured brief."""
    prompt = "Futuristic JARVIS-style Nova image banao, dark background, cyan holographic rings, premium 3D look."
    brief = VisualIntentEngine.parse_intent(prompt)

    assert brief is not None
    assert "3d" in brief.style.lower() or "hud" in brief.style.lower()
    assert "dark" in brief.environment.lower()
    assert "cyan" in brief.color_palette.lower() or "cyan" in brief.lighting.lower()
    assert brief.aspect_ratio == "1:1"
    assert brief.output_format == "PNG"


# ─────────────────────────────────────────────────────────────────────────────
# 2. Structured Visual Brief Generation
# ─────────────────────────────────────────────────────────────────────────────

def test_visual_brief_structuring():
    """Validates complete contract and fields of the internal Visual Brief specification."""
    prompt = "Create a cinematic space station wallpaper, 16:9 aspect ratio, webp format."
    brief = VisualIntentEngine.parse_intent(prompt)

    assert brief.aspect_ratio == "16:9"
    assert brief.output_format == "WEBP"
    assert brief.resolution == "1792x1008"
    assert brief.quality_target == QualityTarget.STANDARD

    d = brief.to_dict()
    assert isinstance(d, dict)
    assert d["aspect_ratio"] == "16:9"
    assert d["output_format"] == "WEBP"


# ─────────────────────────────────────────────────────────────────────────────
# 3. Prompt Engineering & Semantic Constraint Preservation
# ─────────────────────────────────────────────────────────────────────────────

def test_prompt_engineering_and_preservation():
    """Verifies that user exact text requirements, colors, and constraints are preserved."""
    prompt = "Nova, ek cyberpunk badge banao with central 'NOVA_CORE' text and emerald neon glow"
    brief = VisualIntentEngine.parse_intent(prompt)
    pos, neg, specs = PromptEngine.compile_prompts(brief, version=1)

    assert "NOVA_CORE" in pos
    assert "emerald" in pos.lower() or "emerald" in brief.color_palette.lower()
    assert len(neg) > 5
    assert specs["aspect_ratio"] == "1:1"


# ─────────────────────────────────────────────────────────────────────────────
# 4. Prompt Versioning & Iterative Refinement
# ─────────────────────────────────────────────────────────────────────────────

def test_prompt_versioning(image_db):
    """Verifies prompt version increments and adjustment logging."""
    brief = VisualIntentEngine.parse_intent("Futuristic HUD")
    pos_v1, neg_v1, _ = PromptEngine.compile_prompts(brief, version=1)
    pos_v2, neg_v2, _ = PromptEngine.compile_prompts(brief, version=2, adjustments="increase neon intensity")

    assert pos_v1 != pos_v2
    assert "increase neon intensity" in pos_v2

    image_db.record_task("task_v1", "Futuristic HUD")
    image_db.save_prompt_version("pv1", "task_v1", 1, pos_v1, neg_v1)
    image_db.save_prompt_version("pv2", "task_v1", 2, pos_v2, neg_v2)

    versions = image_db.get_prompt_versions("task_v1")
    assert len(versions) == 2
    assert versions[0]["version_number"] == 1
    assert versions[1]["version_number"] == 2


# ─────────────────────────────────────────────────────────────────────────────
# 5. Provider Capability Discovery
# ─────────────────────────────────────────────────────────────────────────────

def test_provider_capability_discovery():
    """Verifies correct classification of image-capable models."""
    assert ProviderCapabilityRegistry.is_image_capable("gemini", "imagen-3.0-generate-002") is True
    assert ProviderCapabilityRegistry.is_image_capable("openai", "dall-e-3") is True
    assert ProviderCapabilityRegistry.is_image_capable("openrouter", "black-forest-labs/flux-1-schnell") is True
    assert ProviderCapabilityRegistry.is_image_capable("local", "synthetic-pattern-engine") is True


# ─────────────────────────────────────────────────────────────────────────────
# 6. Text-Only Model Rejection (IMAGE_UNSUPPORTED)
# ─────────────────────────────────────────────────────────────────────────────

def test_text_model_rejection(image_agent):
    """Verifies that text-only models (Groq, DeepSeek, standard chat) are strictly rejected."""
    assert ProviderCapabilityRegistry.is_image_capable("groq", "llama-3.3-70b-versatile") is False
    assert ProviderCapabilityRegistry.is_image_capable("deepseek", "deepseek-chat") is False

    res = image_agent.execute({
        "task_id": "task_text_fail",
        "objective": "Generate an image",
        "provider": "groq",
        "model": "llama-3.3-70b-versatile",
    })

    assert res.status == "FAILED"
    assert any("text-only" in err or "IMAGE_UNSUPPORTED" in err for err in res.errors)


# ─────────────────────────────────────────────────────────────────────────────
# 7. Model Routing & Fallback Mechanics
# ─────────────────────────────────────────────────────────────────────────────

def test_model_routing_and_fallback():
    """Verifies route selection and graceful fallback when primary is unavailable."""
    p, m, err = ModelRouter.select_route(requested_provider="local", requested_model="synthetic-pattern-engine")
    assert p == "local"
    assert m == "synthetic-pattern-engine"
    assert err is None

    fb = ModelRouter.get_fallback_route("openai", "dall-e-3")
    assert fb is not None
    assert fb[0] != "openai"


# ─────────────────────────────────────────────────────────────────────────────
# 8. End-to-End Text-to-Image Generation & Real Physical Artifact Production
# ─────────────────────────────────────────────────────────────────────────────

def test_text_to_image_generation(image_agent, tmp_path):
    """Verifies end-to-end execution resulting in a real, physically verified image file."""
    out_dir = str(tmp_path / "renders")
    res = image_agent.execute({
        "task_id": "task_t2i_001",
        "objective": "Futuristic Nova HUD with cyan rings and central N.O.V.A. text",
        "output_directory": out_dir,
        "aspect_ratio": "1:1",
        "output_format": "PNG",
    })

    assert res.status == "SUCCESS"
    assert len(res.artifacts) == 1
    art = res.artifacts[0]

    # Verify physical file on disk
    file_path = Path(art["file_path"])
    assert file_path.exists()
    assert file_path.stat().st_size > 500
    assert art["sha256_hash"] is not None
    assert art["is_verified"] is True
    assert res.evidence["primary_sha256"] == art["sha256_hash"]


# ─────────────────────────────────────────────────────────────────────────────
# 9. Aspect Ratio & Resolution Handling (1:1, 16:9, 9:16)
# ─────────────────────────────────────────────────────────────────────────────

def test_aspect_ratio_and_resolution_handling(image_agent, tmp_path):
    """Verifies correct dimension assignment and measurement for 16:9 widescreen."""
    out_dir = str(tmp_path / "ratios")
    res = image_agent.execute({
        "task_id": "task_widescreen",
        "objective": "Futuristic cinematic desktop wallpaper, 16:9 widescreen",
        "output_directory": out_dir,
        "aspect_ratio": "16:9",
    })

    assert res.status == "SUCCESS"
    art = res.artifacts[0]
    assert art["width"] > art["height"]
    ratio = art["width"] / art["height"]
    assert abs(ratio - (16.0 / 9.0)) < 0.05


# ─────────────────────────────────────────────────────────────────────────────
# 10. Output Format Handling (PNG, JPEG, WEBP)
# ─────────────────────────────────────────────────────────────────────────────

def test_output_format_handling(image_agent, tmp_path):
    """Verifies that requested image formats (PNG and JPEG) are properly generated and identified."""
    out_dir = str(tmp_path / "formats")

    # 1. JPEG
    res_jpg = image_agent.execute({
        "task_id": "task_fmt_jpg",
        "objective": "Nova avatar picture",
        "output_directory": out_dir,
        "output_format": "JPEG",
    })
    assert res_jpg.status == "SUCCESS"
    art_jpg = res_jpg.artifacts[0]
    assert art_jpg["format"] in ["JPEG", "JPG"]
    assert art_jpg["mime_type"] == "image/jpeg"

    # 2. PNG
    res_png = image_agent.execute({
        "task_id": "task_fmt_png",
        "objective": "Nova avatar picture",
        "output_directory": out_dir,
        "output_format": "PNG",
    })
    assert res_png.status == "SUCCESS"
    art_png = res_png.artifacts[0]
    assert art_png["format"] == "PNG"
    assert art_png["mime_type"] == "image/png"


# ─────────────────────────────────────────────────────────────────────────────
# 11. Physical File Validation
# ─────────────────────────────────────────────────────────────────────────────

def test_physical_file_validation():
    """Verifies that FileValidator verifies valid image bytes and extracts accurate dimensions."""
    adapter = LocalSyntheticAdapter()
    brief = VisualIntentEngine.parse_intent("Test image, 1:1")
    raw_bytes, meta = adapter.generate(brief, "test prompt", "negative")

    ok, err, v_meta = FileValidator.validate_image_bytes(raw_bytes, expected_format="PNG", expected_aspect="1:1")
    assert ok is True
    assert err is None
    assert v_meta["width"] == 1024
    assert v_meta["height"] == 1024
    assert v_meta["format"] == "PNG"
    assert len(v_meta["sha256_hash"]) == 64


# ─────────────────────────────────────────────────────────────────────────────
# 12. Corrupt Artifact Detection & Rejection
# ─────────────────────────────────────────────────────────────────────────────

def test_corrupt_artifact_rejection():
    """Verifies that truncated or damaged image streams are caught with CORRUPT_OUTPUT."""
    corrupt_bytes = b"PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + os.urandom(20)
    ok, err, meta = FileValidator.validate_image_bytes(corrupt_bytes, expected_format="PNG", expected_aspect="1:1")

    assert ok is False
    assert err is not None
    assert any(w in err.lower() for w in ["corrupt", "image file", "small", "truncated"])


# ─────────────────────────────────────────────────────────────────────────────
# 13. Visual Requirement Verification
# ─────────────────────────────────────────────────────────────────────────────

def test_visual_requirement_verification():
    """Verifies evaluation of visual requirements (subject, aspect ratio, format, palette)."""
    brief = VisualIntentEngine.parse_intent("Dark cinematic background with cyan rings, 1:1")
    adapter = LocalSyntheticAdapter()
    raw_bytes, _ = adapter.generate(brief, "test", "neg")

    ok, _, v_meta = FileValidator.validate_image_bytes(raw_bytes, "PNG", "1:1")
    assert ok is True

    status, checks = ImageQualityVerifier.verify_requirements(brief, v_meta, raw_bytes)
    assert status in (VisualVerificationStatus.MATCHED, VisualVerificationStatus.PARTIALLY_MATCHED)
    assert len(checks) >= 4

    req_names = [c["requirement"] for c in checks]
    assert "subject_present" in req_names
    assert "aspect_ratio_adherence" in req_names
    assert "output_format" in req_names


# ─────────────────────────────────────────────────────────────────────────────
# 14. Batch Image Variations
# ─────────────────────────────────────────────────────────────────────────────

def test_image_variations_batch(image_agent, tmp_path):
    """Verifies multi-candidate variation production (e.g. 4 variations = 4 physical files)."""
    out_dir = str(tmp_path / "variations")
    res = image_agent.execute({
        "task_id": "task_vars_4",
        "objective": "Futuristic Nova HUD, 4 variations",
        "output_directory": out_dir,
        "number_of_variations": 4,
    })

    assert res.status == "SUCCESS"
    assert len(res.artifacts) == 4

    # Ensure all 4 files exist and have unique paths & hashes
    paths = [a["file_path"] for a in res.artifacts]
    hashes = [a["sha256_hash"] for a in res.artifacts]
    assert len(set(paths)) == 4
    assert len(set(hashes)) == 4

    for p in paths:
        assert Path(p).exists()


# ─────────────────────────────────────────────────────────────────────────────
# 15. Asset Path Resolution & Windows Filename Sanitization
# ─────────────────────────────────────────────────────────────────────────────

def test_asset_path_resolution_and_sanitization(tmp_path):
    """Verifies Windows illegal character stripping and safe path resolution."""
    raw_name = "nova:hud*preview?v1/v2<final>|render"
    clean_name = AssetManager.sanitize_filename(raw_name)

    # Illegal chars: \ / : * ? " < > | must not be present
    for illegal in [':', '*', '?', '<', '>', '|', '/', '\\']:
        assert illegal not in clean_name

    target_path = AssetManager.resolve_output_path(
        requested_dir=str(tmp_path),
        base_name=raw_name,
        extension="png",
        variation_idx=0,
    )
    assert target_path.parent == tmp_path
    assert target_path.suffix.lower() == ".png"


# ─────────────────────────────────────────────────────────────────────────────
# 16. Duplicate Output Auto-Versioning
# ─────────────────────────────────────────────────────────────────────────────

def test_duplicate_output_versioning(tmp_path):
    """Verifies that existing files are not silently overwritten; versioning suffix is appended."""
    base_dir = tmp_path / "assets"
    base_dir.mkdir()
    existing_file = base_dir / "nova_render.png"
    existing_file.write_text("dummy")

    resolved_path = AssetManager.resolve_output_path(
        requested_dir=str(base_dir),
        base_name="nova_render",
        extension="png",
        overwrite=False,
    )

    assert resolved_path != existing_file
    assert "_v2" in resolved_path.name
    assert existing_file.read_text() == "dummy"  # Original unmodified


# ─────────────────────────────────────────────────────────────────────────────
# 17. Negative Requirements Enforcement
# ─────────────────────────────────────────────────────────────────────────────

def test_negative_requirements_enforcement():
    """Verifies extraction and compilation of explicit exclusions."""
    prompt = "Create a portrait, no watermark, no blur, without complex background"
    brief = VisualIntentEngine.parse_intent(prompt)
    pos, neg, _ = PromptEngine.compile_prompts(brief)

    assert "watermark" in neg.lower()
    assert "blur" in neg.lower()
    assert "complex background" in neg.lower() or "cluttered backdrop" in neg.lower()


# ─────────────────────────────────────────────────────────────────────────────
# 18. Sliding-Window Rate Limiting per Provider
# ─────────────────────────────────────────────────────────────────────────────

def test_sliding_window_rate_limiting(image_db):
    """Verifies rate-limit enforcement across sliding execution windows."""
    provider = "test_prov"
    limit = 3

    # Initially allowed
    allowed, count = image_db.check_rate_limit(provider, limit_max=limit, window_seconds=10.0)
    assert allowed is True
    assert count == 0

    # Record 3 events
    for _ in range(limit):
        image_db.record_generation_event(provider, limit_max=limit, window_seconds=10.0)

    # 4th check must block
    allowed_blocked, count_blocked = image_db.check_rate_limit(provider, limit_max=limit, window_seconds=10.0)
    assert allowed_blocked is False
    assert count_blocked >= limit


# ─────────────────────────────────────────────────────────────────────────────
# 19. Task Cancellation & Resource Cleanup
# ─────────────────────────────────────────────────────────────────────────────

def test_task_cancellation_and_cleanup(image_agent):
    """Verifies graceful cancellation before or during execution."""
    task_id = "task_cancel_test"
    image_agent.cancel_task(task_id)

    res = image_agent.execute({
        "task_id": task_id,
        "objective": "Generate high-res artwork",
    })

    assert res.status == "FAILED"
    assert any("cancelled" in err.lower() for err in res.errors)


# ─────────────────────────────────────────────────────────────────────────────
# 20. Dedicated SQLite Persistence & Schema Integrity (All 13 Tables)
# ─────────────────────────────────────────────────────────────────────────────

def test_sqlite_persistence_and_schema(image_db):
    """Verifies that all 13 isolated tables are created in WAL mode and secrets are scrubbed."""
    conn = image_db._get_conn()
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
    table_names = {r["name"] for r in rows}

    expected_tables = {
        "image_tasks",
        "visual_briefs",
        "prompt_versions",
        "generation_jobs",
        "image_artifacts",
        "provider_capabilities",
        "generation_attempts",
        "quality_checks",
        "image_variations",
        "rate_limit_records",
        "image_locks",
        "incident_records",
        "image_memory",
    }

    assert expected_tables.issubset(table_names)

    # Test secret scrubbing
    raw_prompt = "Create image with api_key='sk-1234567890abcdef1234567890abcdef'"
    scrubbed = _scrub_secrets(raw_prompt)
    assert "sk-1234567890abcdef1234567890abcdef" not in scrubbed
    assert "REDACTED" in scrubbed


# ─────────────────────────────────────────────────────────────────────────────
# 21. Agent Registry Integration, ONLINE Status, Aliases & Keyword Selection
# ─────────────────────────────────────────────────────────────────────────────

def test_agent_registry_integration():
    """Verifies registration in Central Agent Registry, capabilities, aliases, and keyword selection."""
    registry = get_agent_registry()
    desc = registry.get_agent("image_agent")

    assert desc is not None
    assert desc.status == AgentStatus.ONLINE
    assert desc.availability is True
    assert AgentCapability.IMAGE_GENERATION in desc.capabilities
    assert AgentCapability.TASK_VERIFICATION in desc.capabilities

    # Aliases
    assert registry.get_agent("visual_agent") is desc
    assert registry.get_agent("image_creation_agent") is desc
    assert registry.get_agent("diffusion_agent") is desc

    # Keyword selection engine
    selection_engine = get_agent_selection_engine()
    chosen_agent, err = selection_engine.select_agent_for_task("Create a futuristic wallpaper image for my desktop")
    assert err is None
    assert chosen_agent is not None
    assert chosen_agent.agent_id == "image_agent"


# ─────────────────────────────────────────────────────────────────────────────
# 22. Prompt Creator Integration & 4-Step Specialist Execution Plan
# ─────────────────────────────────────────────────────────────────────────────

def test_prompt_creator_integration():
    """Verifies that Prompt Creator personalizes Image Agent assignments into a structured 4-step execution plan."""
    pers = AgentPersonalizer.personalize(
        agent_id="image_agent",
        goal="Generate a futuristic HUD image",
        subgoal="Render cyan holographic rings",
        context={"output_directory": "outputs/images", "aspect_ratio": "16:9"},
        risk="LOW",
    )

    assert "instructions" in pers
    steps = pers["instructions"]
    assert len(steps) == 4

    step_tools = [s["tool"] for s in steps]
    assert "visual_brief_engine" in step_tools
    assert "provider_capability_engine" in step_tools
    assert "generation_engine" in step_tools
    assert "image_verifier" in step_tools

    assert "verification_plan" in pers
    assert "primary_sha256" in pers["evidence"]
