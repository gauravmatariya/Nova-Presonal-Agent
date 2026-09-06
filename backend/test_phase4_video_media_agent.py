"""
Test Suite for Nova Video & Media Specialist Agent — Phase 4 Specialist #13
═══════════════════════════════════════════════════════════════════════════════
Comprehensive tests verifying:
  1. Media intent understanding (natural language, English/Hindi/Hinglish)
  2. Output specification generation (platform, aspect ratio, duration, fps)
  3. Script generation and pacing calibration (~2.5 words/sec)
  4. Storyboard and shot planning (4 scenes, camera angles, motion)
  5. Scene continuity tracking (character, lighting, style)
  6. Provider capability discovery (Gemini Veo, OpenAI Sora, local synthetic)
  7. Text model rejection (Groq, DeepSeek rejected with VIDEO_UNSUPPORTED)
  8. Model routing and fallback logic
  9. End-to-end video generation and physical artifact creation
 10. Platform aspect ratios (16:9 YouTube vs 9:16 Shorts/Reels)
 11. Audio engine and audio ducking (attenuation during speech)
 12. Timed subtitles generation (.srt sidecar format)
 13. Multilingual Hindi/Hinglish script processing
 14. Physical video validation (RIFF/AVI container header, duration, SHA256)
 15. Corrupted video rejection (zero-byte, truncated headers)
 16. Quality control evaluation (PASS, PASS_WITH_WARNINGS, FAIL)
 17. Batch variations generation
 18. Asset path resolution and Windows filename sanitization
 19. Duplicate output versioning (_v2, _v3)
 20. Task cancellation and resource lock release
 21. Dedicated SQLite persistence and schema (all 13 tables)
 22. Agent registry and Prompt Creator bridge integration
"""

import os
import sys
import shutil
import tempfile
from pathlib import Path
import pytest

# Add backend directory to sys.path
_backend_dir = os.path.dirname(os.path.abspath(__file__))
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

from modules.agents.video_media_db import VideoMediaDB, get_video_media_db
from modules.agents.video_media import (
    MediaIntentEngine,
    ScriptEngine,
    StoryboardEngine,
    ProviderCapabilityRegistry,
    ModelRouter,
    AudioEngine,
    SubtitleEngine,
    LocalSyntheticVideoRenderer,
    MediaValidator,
    QualityControlEngine,
    AssetManager,
    VideoMediaAgent,
    PlatformType,
    MediaType,
    ShotType,
    QCStatus,
    VideoErrorCode,
    OutputSpecification,
    Script,
    Scene,
    Storyboard,
    VideoArtifact,
    VideoTaskResult,
    video_media_adapter,
)
from modules.agent_registry import (
    AgentRegistry,
    AgentStatus,
    AgentCapability,
    AgentAssignmentPacket,
    get_agent_registry,
    get_agent_selection_engine,
)
from modules.agents.prompt_creator import AgentPersonalizer


@pytest.fixture
def temp_workspace():
    """Provides an isolated temporary workspace directory."""
    temp_dir = tempfile.mkdtemp(prefix="nova_video_test_")
    yield temp_dir
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def test_db():
    """Provides an isolated temporary SQLite database."""
    temp_dir = tempfile.mkdtemp(prefix="nova_video_db_test_")
    db_path = os.path.join(temp_dir, "test_nova_video.db")
    db = VideoMediaDB(db_path=db_path)
    yield db
    db.close()
    shutil.rmtree(temp_dir, ignore_errors=True)


# ─────────────────────────────────────────────────────────────────────────────
# 1. Media Intent Understanding
# ─────────────────────────────────────────────────────────────────────────────

def test_media_intent_understanding():
    intent_engine = MediaIntentEngine()
    prompt = "Ek cinematic AI reel banao jisme Nova future city mein walk kar rahi ho, cinematic lighting ho aur powerful voiceover ho."
    spec, intent_meta = intent_engine.parse_intent(prompt)

    assert spec.platform == PlatformType.INSTAGRAM_REELS
    assert spec.aspect_ratio == "9:16"
    assert "nova" in intent_meta["topic"].lower()
    assert intent_meta["language"] == "hi"
    assert intent_meta["voiceover_required"] is True
    assert intent_meta["subtitles_required"] is True
    assert "cinematic" in intent_meta["style"].lower()


# ─────────────────────────────────────────────────────────────────────────────
# 2. Output Specification Generation
# ─────────────────────────────────────────────────────────────────────────────

def test_output_specification_generation():
    intent_engine = MediaIntentEngine()
    spec, meta = intent_engine.parse_intent(
        "Create YouTube Short",
        {"platform": "YOUTUBE_SHORTS", "duration": 15, "aspect_ratio": "9:16"}
    )

    assert spec.platform == PlatformType.YOUTUBE_SHORTS
    assert spec.aspect_ratio == "9:16"
    assert spec.duration == 15.0
    assert spec.fps == 30
    assert "1080" in spec.resolution


# ─────────────────────────────────────────────────────────────────────────────
# 3. Script Generation and Pacing Calibration
# ─────────────────────────────────────────────────────────────────────────────

def test_script_generation_and_timing():
    script = ScriptEngine.generate_script(
        topic="Nova AI Assistant future capabilities",
        target_duration=15.0,
        language="en"
    )

    assert script.hook != ""
    assert script.introduction != ""
    assert script.body != ""
    assert script.ending != ""
    assert script.word_count > 20
    assert script.estimated_duration > 0
    # Calibrated to ~2.5 words/sec => ~38 words for 15s (allow range 25-80)
    assert 20 <= script.word_count <= 80


# ─────────────────────────────────────────────────────────────────────────────
# 4. Storyboard and Shot Planning
# ─────────────────────────────────────────────────────────────────────────────

def test_storyboard_and_shot_planning():
    script = ScriptEngine.generate_script(
        topic="Cyberpunk cityscape drone flyover",
        target_duration=20.0,
        language="en"
    )
    storyboard = StoryboardEngine.create_storyboard(
        script=script,
        target_duration=20.0,
        visual_style="cinematic cyberpunk"
    )

    assert storyboard.total_scenes == 4
    assert len(storyboard.scenes) == 4
    total_dur = sum(s.duration for s in storyboard.scenes)
    assert abs(total_dur - 20.0) <= 0.5

    for scn in storyboard.scenes:
        assert scn.shot_type in [ShotType.AERIAL, ShotType.MEDIUM, ShotType.TRACKING, ShotType.CLOSE_UP]
        assert scn.camera != ""
        assert scn.lighting != ""


# ─────────────────────────────────────────────────────────────────────────────
# 5. Scene Continuity Tracking
# ─────────────────────────────────────────────────────────────────────────────

def test_scene_continuity_tracking():
    script = ScriptEngine.generate_script("Nova neon city", target_duration=16.0)
    storyboard = StoryboardEngine.create_storyboard(
        script=script,
        target_duration=16.0,
        visual_style="cinematic neon cyberpunk"
    )

    assert storyboard.visual_style == "cinematic neon cyberpunk"
    assert len(storyboard.scenes) == 4
    for scn in storyboard.scenes:
        assert scn.lighting != ""
        assert scn.visual_description != ""


# ─────────────────────────────────────────────────────────────────────────────
# 6. Provider Capability Discovery
# ─────────────────────────────────────────────────────────────────────────────

def test_provider_capability_discovery():
    registry = ProviderCapabilityRegistry()
    assert registry.is_video_capable("gemini", "veo-2.0-generate-001") is True
    assert registry.is_video_capable("local", "synthetic-timeline-renderer") is True
    assert registry.is_video_capable("openai", "sora-1.0") is True


# ─────────────────────────────────────────────────────────────────────────────
# 7. Text Model Rejection (VIDEO_UNSUPPORTED)
# ─────────────────────────────────────────────────────────────────────────────

def test_text_model_rejection():
    registry = ProviderCapabilityRegistry()
    is_cap, err = registry.validate_capability("groq", "llama-3.3-70b-versatile")
    assert is_cap is False
    assert "does not support video" in err.lower()

    is_cap_ds, err_ds = registry.validate_capability("deepseek", "deepseek-chat")
    assert is_cap_ds is False
    assert "does not support video" in err_ds.lower()


# ─────────────────────────────────────────────────────────────────────────────
# 8. Model Routing and Fallback Logic
# ─────────────────────────────────────────────────────────────────────────────

def test_model_routing_and_fallback():
    # Fallback from failed provider
    fb_provider, fb_model = ModelRouter.get_fallback_route("openai")
    assert fb_provider == "local"
    assert fb_model == "synthetic-timeline-renderer"

    # Routing with unsupported provider returns error
    p, m, err = ModelRouter.select_route("groq", "llama-3.3-70b-versatile")
    assert err is not None
    assert "does not support video" in err.lower()


# ─────────────────────────────────────────────────────────────────────────────
# 9. End-to-End Video Generation and Physical Artifact Creation
# ─────────────────────────────────────────────────────────────────────────────

def test_end_to_end_video_generation(temp_workspace, test_db):
    agent = VideoMediaAgent(db=test_db)
    task_packet = {
        "task_id": "task_e2e_001",
        "objective": "Create a 4-second cinematic AI video of Nova future assistant",
        "duration": 4.0,
        "aspect_ratio": "16:9",
        "platform": "YOUTUBE",
        "destination": temp_workspace
    }

    result = agent.execute(task_packet)

    assert result.status == "SUCCESS"
    assert len(result.artifacts) > 0

    primary_artifact = result.artifacts[0]
    artifact_path = primary_artifact["file_path"]
    assert os.path.exists(artifact_path)
    assert os.path.getsize(artifact_path) > 500
    assert primary_artifact["sha256_hash"] != ""
    assert primary_artifact["is_verified"] is True
    assert result.evidence["verified"] is True


# ─────────────────────────────────────────────────────────────────────────────
# 10. Platform Aspect Ratios (16:9 vs 9:16)
# ─────────────────────────────────────────────────────────────────────────────

def test_platform_aspect_ratios(temp_workspace, test_db):
    agent = VideoMediaAgent(db=test_db)

    # 1. 16:9 YouTube Landscape
    res_16_9 = agent.execute({
        "task_id": "task_ratio_16_9",
        "objective": "Nova landscape video",
        "duration": 3.0,
        "aspect_ratio": "16:9",
        "destination": temp_workspace
    })
    assert res_16_9.status == "SUCCESS"
    art_16_9 = res_16_9.artifacts[0]
    assert art_16_9["width"] >= art_16_9["height"]

    # 2. 9:16 Shorts/Reels Portrait
    res_9_16 = agent.execute({
        "task_id": "task_ratio_9_16",
        "objective": "Nova portrait reel",
        "duration": 3.0,
        "aspect_ratio": "9:16",
        "destination": temp_workspace
    })
    assert res_9_16.status == "SUCCESS"
    art_9_16 = res_9_16.artifacts[0]
    assert art_9_16["height"] >= art_9_16["width"]


# ─────────────────────────────────────────────────────────────────────────────
# 11. Audio Engine and Audio Ducking
# ─────────────────────────────────────────────────────────────────────────────

def test_audio_engine_and_ducking(temp_workspace):
    audio_path = Path(temp_workspace) / "ducked_audio.wav"
    segments = [(0.5, 2.5, "Nova is speaking now")]
    ok, path_out, meta = AudioEngine.generate_soundtrack(
        duration=4.0,
        voiceover_segments=segments,
        output_path=audio_path,
    )

    assert ok is True
    assert os.path.exists(path_out)
    assert meta["ducking_applied"] is True
    assert meta["file_size"] > 500
    with open(audio_path, "rb") as f:
        header = f.read(12)
        assert header[:4] == b"RIFF"
        assert header[8:12] == b"WAVE"


# ─────────────────────────────────────────────────────────────────────────────
# 12. Timed Subtitles Generation (.srt sidecar)
# ─────────────────────────────────────────────────────────────────────────────

def test_timed_subtitles_generation(temp_workspace):
    script = ScriptEngine.generate_script("Nova fast preview", target_duration=6.0)
    storyboard = StoryboardEngine.create_storyboard(script, target_duration=6.0)
    srt_path = Path(temp_workspace) / "subtitles.srt"

    content = SubtitleEngine.generate_srt(storyboard.scenes, srt_path)

    assert os.path.exists(srt_path)
    assert "-->" in content
    assert "00:00:" in content
    assert len(content.strip().split("\n\n")) == 4


# ─────────────────────────────────────────────────────────────────────────────
# 13. Multilingual Hindi/Hinglish Script Processing
# ─────────────────────────────────────────────────────────────────────────────

def test_multilingual_hindi_script():
    script = ScriptEngine.generate_script(
        topic="Nova future city walk",
        target_duration=15.0,
        language="hi"
    )

    assert script.language == "hi"
    assert "Nova" in script.hook
    assert len(script.full_text) > 30


# ─────────────────────────────────────────────────────────────────────────────
# 14. Physical Video Validation (RIFF/AVI, Duration, SHA256)
# ─────────────────────────────────────────────────────────────────────────────

def test_physical_video_validation(temp_workspace):
    spec, meta = MediaIntentEngine.parse_intent("Test valid video", {"duration": 2.0, "aspect_ratio": "16:9"})
    script = ScriptEngine.generate_script(meta["topic"], target_duration=2.0)
    storyboard = StoryboardEngine.create_storyboard(script, target_duration=2.0)
    output_file = Path(temp_workspace) / "test_valid.avi"

    ok, err, r_meta = LocalSyntheticVideoRenderer.render(
        project_id="proj_val",
        task_id="task_val",
        spec=spec,
        storyboard=storyboard,
        script=script,
        output_file=output_file,
    )
    assert ok is True

    is_valid, v_err, v_meta = MediaValidator.validate_video_file(output_file, expected_aspect="16:9")
    assert is_valid is True
    assert v_meta["size_bytes"] > 500
    assert len(v_meta["sha256_hash"]) == 64
    assert v_meta["container"] == "AVI"


# ─────────────────────────────────────────────────────────────────────────────
# 15. Corrupted Video Rejection
# ─────────────────────────────────────────────────────────────────────────────

def test_corrupt_video_rejection(temp_workspace):
    # 1. Zero-byte file
    zero_file = Path(temp_workspace) / "corrupt_zero.avi"
    zero_file.touch()
    is_valid, err, _ = MediaValidator.validate_video_file(zero_file, expected_aspect="16:9")
    assert is_valid is False
    assert "corrupt" in err.lower() or "truncated" in err.lower()

    # 2. Garbage file
    garbage_file = Path(temp_workspace) / "corrupt_garbage.avi"
    garbage_file.write_bytes(b"NOT_A_VALID_HEADER" * 40)
    is_valid_g, err_g, _ = MediaValidator.validate_video_file(garbage_file, expected_aspect="16:9")
    assert is_valid_g is False


# ─────────────────────────────────────────────────────────────────────────────
# 16. Quality Control Evaluation (PASS, PASS_WITH_WARNINGS, FAIL)
# ─────────────────────────────────────────────────────────────────────────────

def test_quality_control_evaluation(temp_workspace):
    spec, meta = MediaIntentEngine.parse_intent("QC test video", {"duration": 3.0, "aspect_ratio": "16:9"})
    script = ScriptEngine.generate_script(meta["topic"], target_duration=3.0)
    storyboard = StoryboardEngine.create_storyboard(script, target_duration=3.0)
    output_file = Path(temp_workspace) / "qc_video.avi"

    ok, err, r_meta = LocalSyntheticVideoRenderer.render("p1", "t1", spec, storyboard, script, output_file)
    assert ok is True

    _, _, v_meta = MediaValidator.validate_video_file(output_file, expected_aspect="16:9")
    status, checks = QualityControlEngine.inspect_quality(spec, script, storyboard, v_meta)

    assert status in (QCStatus.PASS, QCStatus.PASS_WITH_WARNINGS)
    assert len(checks) >= 3


# ─────────────────────────────────────────────────────────────────────────────
# 17. Batch Variations Generation
# ─────────────────────────────────────────────────────────────────────────────

def test_batch_variations(temp_workspace, test_db):
    agent = VideoMediaAgent(db=test_db)
    result = agent.execute({
        "task_id": "task_batch_01",
        "objective": "Generate futuristic Nova banner",
        "duration": 2.0,
        "aspect_ratio": "1:1",
        "variations_count": 3,
        "destination": temp_workspace,
    })

    assert result.status == "SUCCESS"
    assert len(result.artifacts) == 3

    paths = [a["file_path"] for a in result.artifacts]
    assert len(set(paths)) == 3
    for p in paths:
        assert os.path.exists(p)
        assert os.path.getsize(p) > 500


# ─────────────────────────────────────────────────────────────────────────────
# 18. Asset Path Resolution and Windows Filename Sanitization
# ─────────────────────────────────────────────────────────────────────────────

def test_asset_path_resolution_and_sanitization():
    dirty_title = 'Nova: Futuristic "Reel" / AI? *Test* <1> | 2026'
    safe_name = AssetManager.sanitize_filename(dirty_title)

    for bad_char in [':', '"', '/', '\\', '?', '*', '<', '>', '|']:
        assert bad_char not in safe_name
    assert len(safe_name) > 0


# ─────────────────────────────────────────────────────────────────────────────
# 19. Duplicate Output Versioning (_v2, _v3)
# ─────────────────────────────────────────────────────────────────────────────

def test_duplicate_output_versioning(temp_workspace):
    # Create an initial file
    initial_path = Path(temp_workspace) / "video_clip.mp4"
    initial_path.write_bytes(b"data1" * 100)

    # Request safe non-overwriting destination
    v2_path = AssetManager.resolve_output_path(
        requested_dir=temp_workspace,
        base_name="video_clip",
        extension="mp4",
        overwrite=False
    )
    assert v2_path != initial_path
    assert "_v2" in v2_path.name

    # Create v2 file and request again
    v2_path.write_bytes(b"data2" * 100)
    v3_path = AssetManager.resolve_output_path(
        requested_dir=temp_workspace,
        base_name="video_clip",
        extension="mp4",
        overwrite=False
    )
    assert v3_path not in (initial_path, v2_path)
    assert "_v3" in v3_path.name


# ─────────────────────────────────────────────────────────────────────────────
# 20. Task Cancellation and Resource Lock Release
# ─────────────────────────────────────────────────────────────────────────────

def test_task_cancellation_and_cleanup(test_db):
    agent = VideoMediaAgent(db=test_db)
    task_id = "task_cancel_001"

    # Acquire a media lock
    locked = test_db.acquire_media_lock(task_id, resource="render_worker_1", ttl_seconds=60)
    assert locked is True

    # Cancel the task
    cancelled = agent.cancel_task(task_id)
    assert cancelled is True

    # Verify lock was released
    lock_info = test_db.get_media_lock("render_worker_1")
    assert lock_info is None or lock_info.get("task_id") != task_id


# ─────────────────────────────────────────────────────────────────────────────
# 21. Dedicated SQLite Persistence and Schema (All 13 Tables)
# ─────────────────────────────────────────────────────────────────────────────

def test_sqlite_persistence_and_schema(test_db):
    tables = test_db.get_all_table_names()
    expected_tables = [
        "video_projects",
        "media_tasks",
        "scripts",
        "storyboards",
        "scenes",
        "shots",
        "media_assets",
        "audio_tracks",
        "timelines",
        "render_outputs",
        "quality_checks",
        "media_locks",
        "video_memory"
    ]
    for table in expected_tables:
        assert table in tables, f"Missing table {table} in video_media_db"

    # Test Project CRUD
    proj_id = test_db.create_project(
        title="Test Nova Cinematic Project",
        objective="Showcase future agent",
        platform="youtube",
        aspect_ratio="16:9",
        duration=15.0
    )
    assert proj_id != ""

    proj = test_db.get_project(proj_id)
    assert proj is not None
    assert proj["title"] == "Test Nova Cinematic Project"

    # Test Memory without credential leak
    test_db.set_memory("style_pref", {"visual_style": "cyberpunk", "secret_key": "SK-SECRET-123"})
    mem = test_db.get_memory("style_pref")
    assert mem["visual_style"] == "cyberpunk"
    # Secret must be scrubbed
    assert mem.get("secret_key") != "SK-SECRET-123"


# ─────────────────────────────────────────────────────────────────────────────
# 22. Agent Registry and Prompt Creator Bridge Integration
# ─────────────────────────────────────────────────────────────────────────────

def test_agent_registry_and_prompt_creator_integration():
    registry = get_agent_registry()

    # 1. Verify Video Agent registration and aliases
    desc = registry.get_agent("video_media_agent")
    assert desc is not None
    assert desc.status == AgentStatus.ONLINE
    assert AgentCapability.VIDEO_MEDIA in desc.capabilities

    # Test aliases
    for alias in ["video_agent", "media_agent", "reels_agent", "shorts_agent"]:
        alias_desc = registry.get_agent(alias)
        assert alias_desc is not None
        assert alias_desc.agent_id == "video_media_agent"

    # 2. Test AgentSelectionEngine capability inference
    selection_engine = get_agent_selection_engine()
    selected_agent, reason = selection_engine.select_agent_for_task(
        goal="Nova, create a 15-second cinematic video reel for Instagram"
    )
    assert selected_agent is not None
    assert selected_agent.agent_id == "video_media_agent"

    # 3. Test Prompt Creator personalizer packet transformation
    personalizer = AgentPersonalizer()
    packet = AgentAssignmentPacket(
        task_id="task_pc_vid_01",
        goal_id="goal_pc_01",
        goal="Create a 15-second cinematic video reel with Hindi voiceover",
        subgoal="Render 9:16 reel with ducked audio and subtitles",
        context={"aspect_ratio": "9:16", "duration": 15, "platform": "instagram_reel"}
    )
    from modules.agents.prompt_creator import RiskLevel
    plan = personalizer.personalize(
        agent_id="video_media_agent",
        goal=packet.goal,
        subgoal=packet.subgoal,
        context=packet.context,
        risk=RiskLevel.LOW,
    )
    assert "instructions" in plan
    assert len(plan["instructions"]) == 4
    step_tools = [s["tool"] for s in plan["instructions"]]
    assert "script_engine" in step_tools
    assert "storyboard_engine" in step_tools
    assert "timeline_audio_engine" in step_tools
    assert "render_and_verification_engine" in step_tools


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
