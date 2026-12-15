"""Transcript continuity tests; no microphone, network or command execution."""
import json
import unittest
from unittest.mock import patch

from modules import wake_engine as wake
from modules.voice.command_recognition import choose


class CommandStub:
    def __init__(self, model):
        self.words = []

    def feed(self, data):
        self.words.append(data.decode())
        return self.finish()

    def finish(self):
        return " ".join(self.words)


class Recognizer:
    def __init__(self, segments):
        self.segments = iter(segments)

    def AcceptWaveform(self, pcm):
        self.final, self.text = next(self.segments)
        return self.final

    def PartialResult(self):
        return json.dumps({"partial": self.text})

    def Result(self):
        return json.dumps({"text": self.text})


class Socket:
    client = "transcript-test"

    def __init__(self, messages):
        self.messages = iter(messages)
        self.events = []

    async def accept(self):
        pass

    async def receive(self):
        return next(self.messages, {"type": "websocket.disconnect"})

    async def send_text(self, text):
        self.events.append(json.loads(text))


def mode(**options):
    return {"text": json.dumps({"type": "SET_MODE", "mode": "COMMAND", **options})}


class TranscriptTests(unittest.IsolatedAsyncioTestCase):
    async def test_ambient_mentions_and_incomplete_wake_do_not_authorize(self):
        engine = wake._wake_engine
        for text in ["noahs", "we talked about noah", "wake up", "make up", "pick up nova",
                     "wack up", "supernova", "we talked about nova"]:
            with self.subTest(text=text), patch.object(engine, "is_ready", True), \
                 patch.object(engine, "last_wake_time_ms", 0):
                state = {"mode": "STANDBY"}
                events = engine.feed_audio_stream(b"audio", Recognizer([(True, text)]), state)
                self.assertEqual(events, [])
                self.assertEqual(state["mode"], "STANDBY")
                self.assertEqual(state["accumulated_text"], "")

    async def test_wake_prefix_preserves_same_breath_command(self):
        for prefix in ["Hey Nova", "Nova", "Okay Nova", "Wake up Nova", "हे नोवा",
                       "Noah", "Hey Noah", "Novah", "Hay Noah", "Wack up Noah", "हे नोआ"]:
            matched = wake.match_wake_prefix(prefix + ", YouTube kholo")
            self.assertIsNotNone(matched)
            self.assertEqual(matched[1], "YouTube kholo")
        self.assertIsNone(wake.match_wake_prefix("novation"))

    async def test_noah_partial_wakes_with_canonical_name_and_command(self):
        engine = wake._wake_engine
        with patch.object(engine, "is_ready", True), patch.object(engine, "last_wake_time_ms", 0):
            state = {"mode": "STANDBY"}
            events = engine.feed_audio_stream(b"audio", Recognizer([(False, "hey noah open calculator")]), state)
        self.assertEqual(events[0]["wakePhrase"], "Hey Nova")
        self.assertEqual(events[0]["command"], "open calculator")
        self.assertEqual(state["mode"], "COMMAND")

    async def test_ambient_history_does_not_hide_next_deliberate_wake(self):
        engine = wake._wake_engine
        state = {"mode": "STANDBY"}
        rec = Recognizer([(True, "background conversation"), (False, "hey nova open calculator")])
        with patch.object(engine, "is_ready", True), patch.object(engine, "last_wake_time_ms", 0):
            self.assertEqual(engine.feed_audio_stream(b"audio", rec, state), [])
            events = engine.feed_audio_stream(b"audio", rec, state)
        self.assertEqual(events[0]["event"], "WAKE_DETECTED")
        self.assertEqual(events[0]["command"], "open calculator")

    async def test_wake_handoff_keeps_recognized_prefix(self):
        engine = wake._wake_engine
        socket = Socket([{"bytes": b"nova YouTube"}, mode(preserveTranscript=True), {"bytes": b"kholo"}])
        with patch.object(engine, "create_standby_recognizer", return_value=Recognizer([(True, "nova [unk]")])), \
             patch.object(wake, "CommandRecognizer", CommandStub), \
             patch.object(engine, "last_wake_time_ms", 0), patch.object(engine, "is_ready", True):
            await wake.handle_wake_websocket(socket)
        speech = [event for event in socket.events if event["event"] in ("WAKE_DETECTED", "PARTIAL_TRANSCRIPT")]
        self.assertEqual([event["rawText"] for event in speech], ["Nova", "nova YouTube kholo"])
        self.assertEqual(speech[0]["command"], "")

    async def test_new_live_turn_clears_previous_prefix(self):
        engine = wake._wake_engine
        finalize = {"text": json.dumps({"type": "FINALIZE", "requestId": 34})}
        socket = Socket([mode(), {"bytes": b"previous command"}, mode(), {"bytes": b"new command"},
                         finalize, {"bytes": b"next turn"}, finalize])
        with patch.object(engine, "create_standby_recognizer", return_value=Recognizer([])), \
             patch.object(wake, "CommandRecognizer", CommandStub), patch.object(engine, "is_ready", True):
            await wake.handle_wake_websocket(socket)
        self.assertEqual([e["rawText"] for e in socket.events if e["event"] == "PARTIAL_TRANSCRIPT"],
                         ["previous command", "new command", "next turn"])
        self.assertEqual([(e["requestId"], e["rawText"]) for e in socket.events if e["event"] == "FINAL_TRANSCRIPT"],
                         [(34, "new command"), (34, "next turn")])

    def test_bilingual_selection_preserves_actions_and_negation(self):
        self.assertEqual(choose("noah made illegal website", "नोवा मेरे लिए एक वेबसाइट डिजाइन करो"),
                         "Nova mere liye ek website design karo")
        self.assertEqual(choose("bluetooth on keto", "ब्लूटूथ ऑन करो"), "Bluetooth on karo")
        self.assertEqual(choose("bluetooth on", "ब्लूटूथ ऑन मत करो"), "Bluetooth on mat karo")
        self.assertEqual(choose("open calculator", "ओपन काल के ले रहा है"), "open calculator")
        self.assertEqual(choose("scroll down", ""), "scroll down")
        self.assertEqual(choose("", ""), "")

    async def test_partial_corrections_and_short_pause_keep_committed_words_once(self):
        state = {"mode": "COMMAND", "accumulated_text": "", "last_emitted_text": ""}
        rec = Recognizer([(False, "You"), (False, "YouTube"), (True, "YouTube"),
                          (False, ""), (False, "खोलो"), (True, "खोलो")])
        events = []
        with patch.object(wake._wake_engine, "is_ready", True):
            for _ in range(6):
                events.extend(wake._wake_engine.feed_audio_stream(b"audio", rec, state))
        self.assertEqual([event["rawText"] for event in events], ["You", "YouTube", "YouTube खोलो"])
        self.assertTrue(all(event["event"] == "PARTIAL_TRANSCRIPT" for event in events))


if __name__ == "__main__":
    unittest.main()
