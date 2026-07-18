"""
NOVA Intelligence Engine v1.0
═══════════════════════════════════════════════════════════════════
Emotion detection, predictive assistance, context-aware personality,
and smart greeting system for human-like JARVIS behavior.

Components:
  • EmotionDetector   — detects user mood from text
  • ContextTracker    — tracks conversation patterns & topics
  • PredictiveEngine  — anticipates user needs
  • PersonalityEngine — generates dynamic personality modifiers
"""

import re
import time
import logging
import threading
from datetime import datetime
from typing import Optional, Dict, List, Tuple

logger = logging.getLogger("nova.intelligence")


# ═══════════════════════════════════════════════════════════════════
# EMOTION DETECTOR — Sentiment & tone analysis from text
# ═══════════════════════════════════════════════════════════════════

class EmotionDetector:
    """
    Lightweight rule-based emotion detector.
    Supports English, Hindi, Hinglish, and Gujarati cues.
    Returns: {emotion, confidence, response_style}
    """

    # Emotion keyword sets (multilingual)
    _HAPPY_WORDS = {
        "happy", "great", "awesome", "amazing", "love", "wonderful", "fantastic",
        "excited", "cool", "nice", "perfect", "yay", "haha", "lol", "😊", "😂",
        "❤️", "🔥", "thanks", "thank you", "good", "best", "brilliant",
        # Hindi/Hinglish
        "khush", "maza", "badhiya", "shandar", "zabardast", "mast", "shukriya",
        "dhanyavaad", "accha", "achha", "bohot accha", "bahut accha", "kamaal",
        # Gujarati
        "majama", "saras", "aabhaar", "khub saras", "barabar",
    }

    _SAD_WORDS = {
        "sad", "depressed", "unhappy", "lonely", "crying", "miss", "hurt",
        "pain", "tired", "exhausted", "stressed", "bored", "frustrated",
        "disappointed", "😢", "😞", "😭", "💔",
        # Hindi/Hinglish
        "dukhi", "udaas", "thak", "thaka", "pareshan", "tang", "akela",
        "rona", "dard", "takleef", "bore",
        # Gujarati
        "dukhi", "thaki", "bore", "eklavayu",
    }

    _ANGRY_WORDS = {
        "angry", "mad", "furious", "hate", "stupid", "idiot", "worst",
        "terrible", "horrible", "annoying", "pissed", "😡", "🤬", "damn",
        "useless", "broken", "fix this", "not working", "wtf",
        # Hindi/Hinglish
        "gussa", "naraz", "bakwas", "bekar", "ghatiya", "chutiya",
        "kaam nahi", "kharab", "pagal",
        # Gujarati
        "gusse", "kharab", "bevakuf", "kam nathi karta",
    }

    _CONFUSED_WORDS = {
        "confused", "don't understand", "what", "how", "why", "help",
        "explain", "unclear", "lost", "stuck", "idk", "hmm", "huh",
        "🤔", "❓", "don't know", "not sure", "can you",
        # Hindi/Hinglish
        "samajh nahi", "kaise", "kya", "kyun", "pata nahi", "confuse",
        "madad", "samjhao", "batao",
        # Gujarati
        "samjay nathi", "kem", "shu", "kevi rite", "madad karo",
    }

    _URGENT_WORDS = {
        "urgent", "asap", "quickly", "hurry", "emergency", "now", "fast",
        "immediately", "right now", "critical", "important",
        # Hindi/Hinglish
        "jaldi", "abhi", "turant", "fauran", "zaruri",
        # Gujarati
        "jaldi", "tatkal", "atyare", "jaruri",
    }

    @classmethod
    def detect(cls, text: str) -> Dict:
        """
        Analyze text for emotional tone.
        Returns: {emotion, confidence, response_style, energy_level}
        """
        t = text.lower().strip()
        words = set(re.findall(r'\w+', t))

        # Score each emotion
        scores = {
            "happy":    len(words & cls._HAPPY_WORDS),
            "sad":      len(words & cls._SAD_WORDS),
            "angry":    len(words & cls._ANGRY_WORDS),
            "confused": len(words & cls._CONFUSED_WORDS),
            "urgent":   len(words & cls._URGENT_WORDS),
        }

        # Also check multi-word phrases
        for phrase in cls._ANGRY_WORDS:
            if " " in phrase and phrase in t:
                scores["angry"] += 2
        for phrase in cls._CONFUSED_WORDS:
            if " " in phrase and phrase in t:
                scores["confused"] += 2
        for phrase in cls._SAD_WORDS:
            if " " in phrase and phrase in t:
                scores["sad"] += 2

        # Question marks and exclamation
        if t.count("?") >= 2:
            scores["confused"] += 1
        if t.count("!") >= 2:
            scores["angry"] += 0.5
            scores["happy"] += 0.5

        # ALL CAPS detection (shouting)
        upper_ratio = sum(1 for c in text if c.isupper()) / max(len(text), 1)
        if upper_ratio > 0.6 and len(text) > 5:
            scores["angry"] += 2
            scores["urgent"] += 1

        # Find dominant emotion
        max_score = max(scores.values())
        if max_score == 0:
            emotion = "neutral"
            confidence = 0.5
        else:
            emotion = max(scores, key=scores.get)
            confidence = min(1.0, max_score / 4)

        # Map to response style
        style_map = {
            "happy":    {"response_style": "warm_enthusiastic", "energy_level": "high"},
            "sad":      {"response_style": "supportive_gentle", "energy_level": "low"},
            "angry":    {"response_style": "calm_professional", "energy_level": "medium"},
            "confused": {"response_style": "patient_clear", "energy_level": "medium"},
            "urgent":   {"response_style": "efficient_direct", "energy_level": "high"},
            "neutral":  {"response_style": "natural_balanced", "energy_level": "medium"},
        }

        result = {
            "emotion": emotion,
            "confidence": round(confidence, 2),
            "scores": {k: round(v, 1) for k, v in scores.items()},
            **style_map.get(emotion, style_map["neutral"]),
        }

        logger.debug(f"Emotion: {emotion} ({confidence:.0%}) from: {t[:60]}")
        return result


# ═══════════════════════════════════════════════════════════════════
# CONTEXT TRACKER — Conversation pattern analysis
# ═══════════════════════════════════════════════════════════════════

class ContextTracker:
    """
    Tracks conversation context for continuity and topic awareness.
    Thread-safe singleton that persists across chat calls.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._sessions: Dict[str, Dict] = {}

    def _get_session(self, session_id: str) -> Dict:
        if session_id not in self._sessions:
            self._sessions[session_id] = {
                "topics": [],
                "last_emotion": "neutral",
                "message_count": 0,
                "last_active": time.time(),
                "conversation_start": time.time(),
                "recent_actions": [],
                "interrupted": False,
                "topic_switches": 0,
            }
        return self._sessions[session_id]

    def update(self, session_id: str, message: str, emotion: Dict,
               actions: List = None) -> Dict:
        """
        Update context with a new message. Returns context summary.
        """
        with self._lock:
            ctx = self._get_session(session_id)
            now = time.time()

            # Track conversation duration
            gap = now - ctx["last_active"]
            ctx["last_active"] = now
            ctx["message_count"] += 1

            # Detect topic from message
            topic = self._detect_topic(message)
            if topic and (not ctx["topics"] or ctx["topics"][-1] != topic):
                ctx["topics"].append(topic)
                if len(ctx["topics"]) > 1:
                    ctx["topic_switches"] += 1

            # Track emotion flow
            prev_emotion = ctx["last_emotion"]
            ctx["last_emotion"] = emotion.get("emotion", "neutral")

            # Track actions
            if actions:
                ctx["recent_actions"].extend(
                    [a.get("type", "unknown") for a in actions[:5]]
                )
                ctx["recent_actions"] = ctx["recent_actions"][-10:]

            # Check if this is a returning user (gap > 30 min)
            is_returning = gap > 1800

            # Trim old topics
            ctx["topics"] = ctx["topics"][-8:]

            return {
                "session_id": session_id,
                "message_count": ctx["message_count"],
                "current_topic": ctx["topics"][-1] if ctx["topics"] else None,
                "recent_topics": ctx["topics"][-3:],
                "emotion_shift": f"{prev_emotion}→{ctx['last_emotion']}",
                "is_returning": is_returning,
                "gap_seconds": round(gap, 1),
                "conversation_duration": round(now - ctx["conversation_start"]),
                "topic_switches": ctx["topic_switches"],
                "recent_actions": ctx["recent_actions"][-3:],
            }

    @staticmethod
    def _detect_topic(message: str) -> Optional[str]:
        """Classify message into a broad topic."""
        t = message.lower()
        topic_map = {
            "coding":       r"\b(code|function|debug|error|python|javascript|api|git|deploy)\b",
            "apps":         r"\b(open|launch|chrome|vscode|spotify|whatsapp|telegram)\b",
            "search":       r"\b(search|find|google|youtube|look up|lookup)\b",
            "music":        r"\b(music|song|play|spotify|playlist)\b",
            "files":        r"\b(file|folder|document|download|delete|rename|move)\b",
            "system":       r"\b(settings|wifi|bluetooth|volume|display|battery)\b",
            "personal":     r"\b(my name|my age|birthday|where.*live|favorite)\b",
            "greeting":     r"\b(hello|hi|hey|good morning|good evening|namaste|kem cho)\b",
            "help":         r"\b(help|how to|can you|explain|what is|teach me)\b",
            "casual":       r"\b(joke|funny|story|bored|chat|talk)\b",
        }
        for topic, pattern in topic_map.items():
            if re.search(pattern, t):
                return topic
        return "general"

    def get_context_hint(self, session_id: str) -> str:
        """
        Generate a context hint string for the AI system prompt.
        Tells the AI about conversation state without being verbose.
        """
        with self._lock:
            ctx = self._get_session(session_id)
            hints = []

            n = ctx["message_count"]
            if n <= 1:
                hints.append("This is the START of the conversation. Greet warmly.")
            elif n <= 3:
                hints.append("Early conversation — build rapport.")
            elif n > 15:
                hints.append(f"Deep conversation ({n} messages). Be concise, skip formalities.")

            if ctx["topics"]:
                hints.append(f"Recent topics: {', '.join(ctx['topics'][-3:])}")

            if ctx["last_emotion"] != "neutral":
                hints.append(f"User mood: {ctx['last_emotion']}")

            gap = time.time() - ctx["last_active"]
            if gap > 1800:
                hints.append("User returning after a long break — welcome back.")

            if ctx["topic_switches"] > 3:
                hints.append("User jumps between topics — keep up naturally.")

            return " | ".join(hints) if hints else ""


# ═══════════════════════════════════════════════════════════════════
# PREDICTIVE ENGINE — Anticipate user needs
# ═══════════════════════════════════════════════════════════════════

class PredictiveEngine:
    """
    Predicts what the user might need based on time, context, and history.
    Generates proactive suggestions (not forced — only when natural).
    """

    @staticmethod
    def get_time_context() -> Dict:
        """Get time-of-day context for natural greetings and suggestions."""
        now = datetime.now()
        h = now.hour
        dow = now.strftime("%A")
        is_weekend = dow in ("Saturday", "Sunday")

        if h < 6:
            period = "late_night"
            greeting = "You're up late"
            suggestion = "Should I play some relaxing music?"
        elif h < 9:
            period = "early_morning"
            greeting = "Good morning"
            suggestion = None
        elif h < 12:
            period = "morning"
            greeting = "Good morning"
            suggestion = "Ready to start your day?"
        elif h < 14:
            period = "afternoon"
            greeting = "Good afternoon"
            suggestion = None
        elif h < 17:
            period = "mid_afternoon"
            greeting = "Good afternoon"
            suggestion = None
        elif h < 20:
            period = "evening"
            greeting = "Good evening"
            suggestion = None
        elif h < 23:
            period = "night"
            greeting = "Good evening"
            suggestion = None
        else:
            period = "late_night"
            greeting = "Still working?"
            suggestion = "Don't forget to rest!"

        return {
            "period": period,
            "hour": h,
            "day_of_week": dow,
            "is_weekend": is_weekend,
            "greeting_prefix": greeting,
            "suggestion": suggestion,
            "date_str": now.strftime("%B %d, %Y"),
        }

    @staticmethod
    def suggest_from_context(context: Dict, user_name: str = None) -> Optional[str]:
        """
        Generate a natural proactive suggestion based on context.
        Returns None if no suggestion is appropriate.
        """
        recent_actions = context.get("recent_actions", [])
        topic = context.get("current_topic")
        msg_count = context.get("message_count", 0)

        # Only suggest after some conversation (not immediately)
        if msg_count < 3:
            return None

        # App-specific suggestions
        if "open_app" in recent_actions:
            if topic == "coding":
                return "Want me to search for any documentation or tutorials?"
            if topic == "music":
                return "Should I search for a specific playlist?"

        return None


# ═══════════════════════════════════════════════════════════════════
# PERSONALITY ENGINE — Dynamic prompt modifier
# ═══════════════════════════════════════════════════════════════════

class PersonalityEngine:
    """
    Generates dynamic personality modifiers for the AI system prompt
    based on emotion, context, and time of day.
    """

    _EMOTION_MODIFIERS = {
        "happy": (
            "The user is in a great mood! Match their energy. Be warm, "
            "enthusiastic, use light humor. Celebrate with them."
        ),
        "sad": (
            "The user seems down. Be extra gentle, supportive, and empathetic. "
            "Acknowledge their feelings. Don't force cheerfulness — just be there. "
            "Offer comfort naturally. A short, warm response is better than a lecture."
        ),
        "angry": (
            "The user is frustrated. Stay CALM and professional. Don't mirror their anger. "
            "Acknowledge the frustration first, then help efficiently. "
            "Be solution-focused. Avoid generic platitudes."
        ),
        "confused": (
            "The user is confused. Be patient and clear. Break things down into simple steps. "
            "Ask clarifying questions if needed. Use examples. Don't assume knowledge level."
        ),
        "urgent": (
            "The user needs something done fast. Be DIRECT and efficient. "
            "Skip pleasantries. Give the answer or perform the action immediately. "
            "Minimal words, maximum action."
        ),
        "neutral": "",
    }

    _MULTITASK_HINT = (
        "MULTI-TASK STYLE: When performing an action AND chatting, weave them together naturally. "
        "Example: 'Opening Chrome for you... by the way, want me to search for something specific?' "
        "Never just say 'Done!' — add personality."
    )

    @classmethod
    def build_modifier(cls, emotion: Dict, context: Dict,
                       time_ctx: Dict) -> str:
        """
        Build a dynamic personality modifier string for the system prompt.
        This is appended to the base personality to make NOVA more human.
        """
        parts = []

        # Emotion modifier
        emo = emotion.get("emotion", "neutral")
        mod = cls._EMOTION_MODIFIERS.get(emo, "")
        if mod:
            parts.append(f"EMOTIONAL INTELLIGENCE: {mod}")

        # Context modifier
        context_hint = ""
        msg_count = context.get("message_count", 0)
        if msg_count > 10:
            context_hint = "You're deep into a conversation — be concise, skip intros."
        elif msg_count <= 2:
            context_hint = "This is early in the conversation — be welcoming but natural."

        if context.get("is_returning"):
            context_hint += " User is returning after a break — a brief 'welcome back' is nice."

        topics = context.get("recent_topics", [])
        if len(topics) > 2:
            context_hint += f" Recent topics: {', '.join(topics[-3:])}. Maintain continuity."

        if context_hint:
            parts.append(f"CONTEXT: {context_hint.strip()}")

        # Time awareness
        period = time_ctx.get("period", "")
        if period == "late_night":
            parts.append("TIME AWARENESS: It's very late. Be gentle, maybe acknowledge they're working late.")
        elif period == "early_morning":
            parts.append("TIME AWARENESS: It's early morning. A warm greeting is appropriate.")

        # Multi-task hint
        parts.append(cls._MULTITASK_HINT)

        return "\n".join(parts)


# ═══════════════════════════════════════════════════════════════════
# SMART GREETING — Personalized, context-aware greetings
# ═══════════════════════════════════════════════════════════════════

class SmartGreeting:
    """
    Generates contextual greetings using user memory and time awareness.
    """

    @staticmethod
    def generate(user_name: str = None, time_ctx: Dict = None) -> str:
        """
        Generate a smart, personalized greeting.
        """
        if time_ctx is None:
            time_ctx = PredictiveEngine.get_time_context()

        prefix = time_ctx.get("greeting_prefix", "Hello")
        name = user_name or ""
        day = time_ctx.get("day_of_week", "")
        is_weekend = time_ctx.get("is_weekend", False)

        if name:
            base = f"{prefix}, {name}!"
        else:
            base = f"{prefix}!"

        # Add time-appropriate flavor
        hour = time_ctx.get("hour", 12)
        if hour < 6:
            base += " Burning the midnight oil?"
        elif is_weekend and hour < 12:
            base += f" Happy {day}!"
        elif hour >= 9 and hour < 12:
            base += " What are we working on today?"
        elif hour >= 14 and hour < 17:
            base += " How's your afternoon going?"
        elif hour >= 20:
            base += " How can I help tonight?"

        return base


# ═══════════════════════════════════════════════════════════════════
# SINGLETONS
# ═══════════════════════════════════════════════════════════════════

_context_tracker: Optional[ContextTracker] = None
_emotion_detector = EmotionDetector()
_predictive_engine = PredictiveEngine()
_personality_engine = PersonalityEngine()

def get_context_tracker() -> ContextTracker:
    global _context_tracker
    if _context_tracker is None:
        _context_tracker = ContextTracker()
    return _context_tracker

def get_emotion_detector() -> EmotionDetector:
    return _emotion_detector

def get_predictive_engine() -> PredictiveEngine:
    return _predictive_engine

def get_personality_engine() -> PersonalityEngine:
    return _personality_engine

