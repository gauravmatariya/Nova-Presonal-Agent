"""
Automated Test Suite: Nova Voice Identity - Female Voice Hard-Lock Audit
Validates that Nova's voice pipeline is strictly and unconditionally FEMALE.
Verifies rejection of male voices, canonical fallback cascade, and zero male routes.
"""

import sys
import os
import unittest
from pathlib import Path

# Add backend directory to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modules.nova_voice_manager import NovaVoiceManager, VoiceGenderViolationError

class TestNovaFemaleVoiceIdentity(unittest.TestCase):
    def setUp(self):
        self.mgr = NovaVoiceManager()

    def test_policy_loaded_and_gender_is_strictly_female(self):
        """Test that NovaVoiceManager policy loads and enforces gender == 'female'."""
        self.assertEqual(self.mgr.policy.get("gender"), "female")
        self.assertEqual(self.mgr.policy.get("assistant"), "Nova")

    def test_male_voices_rejected_by_is_female_voice(self):
        """Test that known male and system default voices are rejected."""
        forbidden_male_voices = [
            "Microsoft David Desktop",
            "David",
            "George",
            "Mark",
            "echo",
            "fable",
            "onyx",
            "ash",
            "p236",
            "hi-IN-MadhurNeural",
            "en-US-GuyNeural",
            "system-default",
            "default",
            "male",
        ]
        for v in forbidden_male_voices:
            with self.subTest(voice=v):
                self.assertFalse(
                    self.mgr.is_female_voice(v),
                    f"Forbidden male/default voice '{v}' was incorrectly accepted as female!"
                )

    def test_assert_female_raises_violation_on_male_voice(self):
        """Test that assert_female raises VoiceGenderViolationError on male voice."""
        with self.assertRaises(VoiceGenderViolationError):
            self.mgr.assert_female("Microsoft David Desktop")

        with self.assertRaises(VoiceGenderViolationError):
            self.mgr.assert_female("echo")

        with self.assertRaises(VoiceGenderViolationError):
            self.mgr.assert_female("hi-IN-MadhurNeural")

    def test_approved_female_voices_accepted(self):
        """Test that approved primary and fallback female voices pass validation."""
        approved_female_voices = [
            "1OdiWcH5rqjTEaU7fGu0",  # ElevenLabs Nova primary
            "y42FdFIOJIsfHvVnCQQY",  # ElevenLabs Nova fallback
            "hi-IN-SwaraNeural",     # Edge-TTS Hindi Female
            "hi-IN-AnanyaNeural",    # Edge-TTS Hindi Female
            "en-IN-NeerjaNeural",    # Edge-TTS English Female
            "en-US-JennyNeural",     # Edge-TTS English Female
            "Microsoft Zira Desktop",# Windows SAPI Female
            "Zira",                  # Windows SAPI Female
            "nova",                  # OpenAI Female
            "shimmer",               # OpenAI Female
            "alloy",                 # OpenAI Neutral/Female
            "p225",                  # Coqui VCTK Female
        ]
        for v in approved_female_voices:
            with self.subTest(voice=v):
                self.assertTrue(
                    self.mgr.is_female_voice(v),
                    f"Approved female voice '{v}' was rejected!"
                )
                # assert_female should not raise an exception
                try:
                    self.mgr.assert_female(v)
                except VoiceGenderViolationError:
                    self.fail(f"assert_female raised VoiceGenderViolationError for valid female voice '{v}'")

    def test_voice_resolution_never_returns_male(self):
        """Test that resolving with any requested voice never produces a male voice."""
        test_inputs = [
            "David",
            "Microsoft David Desktop",
            "echo",
            "fable",
            "p236",
            "male",
            None,
            "",
            "unknown-voice-1234"
        ]
        for req_voice in test_inputs:
            resolved = self.mgr.resolve_voice(req_voice, provider="edge-tts")
            self.assertTrue(
                self.mgr.is_female_voice(resolved),
                f"Requested '{req_voice}' resolved to non-female voice '{resolved}'"
            )
            self.assertNotIn("david", resolved.lower())
            self.assertNotIn("echo", resolved.lower())
            self.assertNotIn("fable", resolved.lower())

    def test_coqui_tts_default_speaker_is_female(self):
        """Verify that Coqui TTS in voice_engine.py is configured with female speaker p225 not male p236."""
        import inspect
        from modules import voice_engine
        source = inspect.getsource(voice_engine)
        self.assertNotIn('speaker="p236"', source, "Male speaker p236 found in voice_engine.py!")
        self.assertIn('p225', source, "Female speaker p225 should be configured for Coqui in voice_engine.py")

    def test_edge_tts_default_voice_is_female(self):
        """Verify that edge-tts defaults in voice_engine.py use SwaraNeural (female)."""
        import inspect
        from modules import voice_engine
        source = inspect.getsource(voice_engine)
        self.assertIn("hi-IN-SwaraNeural", source, "hi-IN-SwaraNeural female voice should be present in voice_engine.py")

    def test_female_fallback_chain_integrity(self):
        """Verify fallback candidate chain contains exclusively female voices."""
        candidates = self.mgr.get_fallback_candidates(provider="edge-tts")
        self.assertGreater(len(candidates), 0, "No fallback candidates found for edge-tts")
        for voice_id in candidates:
            self.assertTrue(
                self.mgr.is_female_voice(voice_id),
                f"Candidate '{voice_id}' in fallback chain is NOT verified female!"
            )

    def test_api_tts_voices_all_female(self):
        """Verify that the FastAPI endpoint /api/tts/voices returns 100% female voices."""
        try:
            import main
            voices_response = main.tts_voices()
            self.assertIn("voices", voices_response)
            self.assertIn("current", voices_response)
            self.assertEqual(voices_response["current"].get("gender"), "FEMALE")

            for v_key, v_data in voices_response["voices"].items():
                self.assertEqual(
                    v_data.get("gender"),
                    "female",
                    f"Voice '{v_key}' in /api/tts/voices has non-female gender: {v_data.get('gender')}"
                )
                self.assertNotIn(v_key, ["echo", "fable", "onyx", "ash", "david", "male"])
        except Exception as e:
            self.fail(f"Failed to verify /api/tts/voices: {e}")

if __name__ == "__main__":
    unittest.main()
