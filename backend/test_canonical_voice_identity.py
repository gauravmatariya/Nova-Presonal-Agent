from unittest.mock import Mock
from modules.nova_voice_manager import NovaVoiceManager


def test_request_cannot_select_a_second_female_identity():
    voice = NovaVoiceManager()
    assert voice.resolve_voice('Rachel', 'elevenlabs') == voice.CANONICAL_VOICE_ID
    assert voice.resolve_voice('en-US-JennyNeural', 'edge-tts') == voice.PRIMARY_EDGE_TTS_VOICE
    assert voice.resolve_edge_tts_voice('en') == voice.PRIMARY_EDGE_TTS_VOICE
    assert voice.get_fallback_candidates('elevenlabs') == []


def test_provider_failure_does_not_call_an_alternate_voice():
    voice = NovaVoiceManager()
    engine = Mock()
    engine.speak.side_effect = RuntimeError('provider unavailable')
    voice._voice_engine = engine
    assert voice.speak('test') is False
    engine.speak_with_voice_id.assert_not_called()
    engine._speak_edge_tts.assert_not_called()
