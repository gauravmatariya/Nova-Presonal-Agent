"""
NOVA Memory Agent — Sub-Agent 7 (Step 5)
══════════════════════════════════════════════════════════════════
Gives Nova persistent long-term memory across sessions.

Core Tools:
  remember_fact(key, value)
    → Stores user facts in SQLite via UserMemory.save()
    → Returns speak confirmation: "Boss, yaad kar liya!"

  recall_fact(query)
    → Searches SQLite via UserMemory.search() + get()
    → Returns best matching fact + speak text

  build_context_for_prompt(user_message)
    → Proactively extracts relevant facts for current message
    → Returns compact string for system prompt injection

Router Entry Point:
  handle(user_command) — detects remember vs recall vs schedule intent

Design:
  ✅ Fully delegates to existing UserMemory (SQLite engine) from user_memory.py
     — zero code duplication, zero new DB files
  ✅ Uses UserMemory.extract_memory_intent() for multilingual trigger detection
     (supports EN, HI, Hinglish, Gujarati out of the box)
  ✅ Proactive context injection: recall_fact() runs at every LLM prompt build
  ✅ All exceptions caught — never breaks the main loop
  ✅ Does NOT touch voice_engine, ElevenLabs, STT, or any existing agent
"""

import re
import logging
from typing import Optional, Dict, Any, List, Tuple

logger = logging.getLogger("nova.memory_agent")

# ══════════════════════════════════════════════════════════════════
# REMEMBER TRIGGER PATTERNS (supplement to user_memory triggers)
# ══════════════════════════════════════════════════════════════════
# These catch explicit "save this" commands that may not have
# a structured key=value — we handle freeform schedule/note saving.

_REMEMBER_PATTERNS = re.compile(
    r"\b("
    # Hindi / Hinglish explicit save commands
    r"yaad\s+(?:rakhna|rakho|rakh|kar\s+lo|kar\s+lena|kar\s+dena)|"
    r"note\s+(?:karo?|kar\s+lo|kar\s+dena|down\s+karo?)|"
    r"save\s+(?:karo?|kar\s+lo|kar\s+dena|this|it)|"
    r"yaad\s+reh\s+(?:jaye|jao|ja)|"
    r"bhul\s+mat\s+(?:jana|jao|jaana)|"  # "bhul mat jana mera meeting"
    r"mera?\s+schedule\s+save\s+(?:karo?|karna)|"
    r"schedule\s+mein\s+(?:daalo?|add\s+karo?)|"
    r"(?:yeh|yeh\s+baat)\s+yaad\s+(?:rakhna|rakho)|"
    # English
    r"remember\s+(?:this|that|me|my)|"
    r"don\'?t\s+forget|"
    r"keep\s+(?:this\s+)?in\s+mind|"
    r"note\s+(?:this|that|down)|"
    r"save\s+(?:this|my|to\s+memory)|"
    r"store\s+(?:this|my|in\s+memory)"
    r")\b",
    re.IGNORECASE,
)

_RECALL_PATTERNS = re.compile(
    r"\b("
    # Hindi / Hinglish recall
    r"yaad\s+(?:hai\s+(?:kya|na)|karo?|karna)|"
    r"batao?\s+(?:mujhe\s+)?(?:mera?|mere?|meri?)?\s*(?:schedule|meeting|plan|naam|number)|"
    r"kya\s+yaad\s+(?:hai|raha)|"
    r"kya\s+(?:tune|tujhe|tumhe|aapko)\s+(?:yaad\s+hai|pata\s+hai)|"
    r"mujhe\s+(?:batao?|remind\s+karo?)\s+(?:mera?|mere?|meri?)|"
    # English
    r"what\s+(?:do\s+you\s+)?(?:know|remember)\s+about\s+me|"
    r"what\s+(?:did\s+you\s+)?remember|"
    r"recall\s+(?:my|the|what)|"
    r"do\s+you\s+(?:know|remember)\s+my|"
    r"what(?:'s|\\s+is)\s+my\s+(?:name|age|email|phone|city|schedule|meeting)"
    r")\b",
    re.IGNORECASE,
)

# ══════════════════════════════════════════════════════════════════
# FREE-FORM SCHEDULE / NOTE EXTRACTOR
# ══════════════════════════════════════════════════════════════════
# When user says "yaad rakhna mera interview kal 10 baje hai",
# we store it as key="schedule_interview", value="kal 10 baje"

_SCHEDULE_RE = re.compile(
    r"(?:mera?\s+|meri?\s+|my\s+)?"
    r"(?P<event>interview|meeting|standup|class|exam|appointment|deadline|call|session|"
    r"gym|workout|party|event|presentation|review|demo|launch|birthday|anniversary)\s+"
    r"(?P<details>.{3,80})",
    re.IGNORECASE,
)


def _extract_schedule(text: str) -> Optional[Tuple[str, str]]:
    """Extract (key, value) from a free-form schedule statement."""
    m = _SCHEDULE_RE.search(text)
    if m:
        event   = m.group("event").lower().strip()
        details = m.group("details").strip().rstrip(".!?")
        return f"schedule_{event}", details
    return None


# ══════════════════════════════════════════════════════════════════
# SUB-AGENT 7 — PERSISTENT MEMORY ENGINE
# ══════════════════════════════════════════════════════════════════

def personal_fact_key(message):
    """Resolve direct profile questions before research or memory-save parsing."""
    text = re.sub(r'^(?:(?:hey )?(?:nova|noah)[, ]+)?(?:please )?', '', message.strip().casefold()).strip(' ?.!,')
    match = re.fullmatch(
        r"(?:(?:what(?:'s| is)|tell me|do you remember) my (.+)|"
        r"mer[ai] (.+?) (?:kya hai|kya tha|batao|yaad hai|kaun sa hai))", text)
    if not match:
        return None
    field = match[1] or match[2]
    fields = {'name':'name','naam':'name','age':'age','umar':'age','city':'city',
              'sheher':'city','nickname':'nickname','email':'email','phone':'phone',
              'phone number':'phone','birthday':'birth_date','birth date':'birth_date'}
    if field in fields:
        return fields[field]
    preference = re.fullmatch(r'(?:fav(?:ou?rite)?|pasandida) (colou?r|rang|food|khana|dish|song|movie|game|sport|book|team|place|music|language)', field)
    if preference:
        item = preference[1]
        return 'favorite_' + {'colour':'color','rang':'color','khana':'food','dish':'food'}.get(item,item)
    return None


class MemoryAgent:
    """
    Sub-Agent 7: Persistent Memory Engine.

    Wraps the existing UserMemory (SQLite + JSON) from user_memory.py.
    Provides router-facing tools with Hinglish TTS responses.

    Core tools:
      remember_fact(key, value)   → UserMemory.save()
      recall_fact(query)          → UserMemory.search() + get()
      build_context(user_message) → proactive context for LLM prompt
      handle(user_command)        → router entry point
    """

    def __init__(self):
        self._mem = None
        self._init_memory()

    def _init_memory(self):
        try:
            from modules.user_memory import get_user_memory
            self._mem = get_user_memory()
            logger.info(
                f"[MEMORY] Ready — {self._mem.count()} facts in store (SQLite)"
            )
        except Exception as e:
            logger.error(f"[MEMORY] Failed to init UserMemory: {e}")

    @property
    def available(self) -> bool:
        return self._mem is not None

    # ── TOOL 1: REMEMBER FACT ─────────────────────────────────────

    def remember_fact(self, key: str, value: str) -> Dict[str, Any]:
        """
        Store a fact in persistent memory.

        Args:
            key:   Canonical key (e.g., "standup_time", "name", "gym_schedule")
            value: The value to store (e.g., "9:30 AM", "Gaurav", "6 AM daily")

        Returns:
            {success, action, key, value, speak}
        """
        logger.info(f"[MEMORY] remember_fact: key={key!r} value={value[:60]!r}")

        if not self.available:
            return {
                "success": False,
                "speak":   "Boss, memory engine abhi available nahi hai.",
                "error":   "UserMemory not initialized",
            }

        try:
            if not self._mem:
                self._init_memory()

            ok = self._mem.save(key, value, source="nova_agent")
            if ok:
                # Build friendly speak confirmation
                speak = self._build_remember_speak(key, value)
                logger.info(f"[MEMORY] Saved: {key} = {value[:40]}")
                return {
                    "success": True,
                    "action":  "remember",
                    "key":     key,
                    "value":   value,
                    "speak":   speak,
                }
            else:
                return {
                    "success": False,
                    "speak":   f"Boss, '{key}' yaad nahi kar paya. Phir try karein.",
                    "error":   "UserMemory.save() returned False",
                }
        except Exception as e:
            logger.error(f"[MEMORY] remember_fact error: {e}", exc_info=True)
            return {
                "success": False,
                "speak":   f"Boss, memory save mein problem: {str(e)[:80]}.",
                "error":   str(e),
            }

    def _build_remember_speak(self, key: str, value: str) -> str:
        """Build friendly Hinglish confirmation for storing a fact."""
        # Schedule-type keys get special confirmation
        if key.startswith("schedule_"):
            event = key.replace("schedule_", "").replace("_", " ").title()
            return f"Boss, yaad kar liya! Aapka {event}: {value[:60]}. \U0001f4dd"
        # Identity keys
        if key in ("name", "naam"):
            return f"Noted Boss! Main aapko '{value}' ke naam se jaanunga. \U0001f44d"
        # Generic
        return f"Boss, maine yaad kar liya hai — {key}: {value[:60]}. \U0001f9e0"

    # ── TOOL 2: RECALL FACT ───────────────────────────────────────

    def recall_fact(self, query: str) -> Dict[str, Any]:
        """
        Search persistent memory for facts matching query.

        Args:
            query: What to search for (e.g., "my meeting", "standup", "name")

        Returns:
            {success, facts, speak, count}
        """
        logger.info(f"[MEMORY] recall_fact: query={query!r}")

        if not self.available:
            return {
                "success": False,
                "facts":   [],
                "speak":   "Boss, memory engine available nahi hai abhi.",
                "count":   0,
            }

        try:
            if not self._mem:
                self._init_memory()

            # Try exact key lookup first
            exact = self._mem.get(query.lower().strip())
            if exact:
                speak = f"Boss, mujhe yaad hai — {query}: {exact}. \U0001f9e0"
                return {
                    "success": True,
                    "facts":   [{"key": query, "value": exact}],
                    "speak":   speak,
                    "count":   1,
                }

            # Fuzzy search
            results = self._mem.search(query)
            if results:
                count = len(results)
                # Build concise speak from top 2 results
                top = results[:2]
                items = "; ".join(
                    f"{r['key']}: {r['value'][:50]}" for r in top
                )
                if count == 1:
                    speak = f"Boss, yaad hai! {items}. \U0001f9e0"
                else:
                    speak = (
                        f"Boss, maine {count} cheezein dhundin. "
                        f"Yahaan hain: {items}. \U0001f9e0"
                    )
                return {
                    "success": True,
                    "facts":   results,
                    "speak":   speak,
                    "count":   count,
                }
            else:
                speak = (
                    f"Boss, '{query}' ke baare mein kuch yaad nahi. "
                    "Pehle 'yaad rakhna' bol ke save karo!"
                )
                return {
                    "success": True,
                    "facts":   [],
                    "speak":   speak,
                    "count":   0,
                }

        except Exception as e:
            logger.error(f"[MEMORY] recall_fact error: {e}", exc_info=True)
            return {
                "success": False,
                "facts":   [],
                "speak":   f"Boss, memory search mein problem: {str(e)[:80]}.",
                "count":   0,
                "error":   str(e),
            }

    # ── CONTEXT INJECTION for LLM Prompt ─────────────────────────

    def build_context_for_prompt(self, user_message: str = "") -> str:
        """
        Build proactive memory context for injection into the LLM system prompt.

        If user_message is given, also runs a fuzzy search to pull
        relevant facts (e.g., if they ask about "meeting", pull schedule facts).

        Returns a compact string ready for prompt prepending.
        """
        if not self.available:
            return ""

        try:
            if not self._mem:
                self._init_memory()

            # Full memory context block (from user_memory.py)
            base_block = self._mem.build_context_block()

            if not user_message:
                return base_block

            # Proactively search for facts relevant to current message
            # Extract keywords (nouns/entities) from user message
            keywords = self._extract_keywords(user_message)
            relevant_facts = []
            for kw in keywords[:3]:  # cap at 3 keywords to avoid slow queries
                hits = self._mem.search(kw)
                for h in hits:
                    if h not in relevant_facts:
                        relevant_facts.append(h)

            if relevant_facts:
                lines = ["\n[RELEVANT MEMORY for this message]"]
                for f in relevant_facts[:4]:  # top 4 relevant facts
                    lines.append(f"  • {f['key']}: {f['value']}")
                lines.append("[END RELEVANT MEMORY]")
                return base_block + "\n".join(lines)

            return base_block

        except Exception as e:
            logger.warning(f"[MEMORY] build_context_for_prompt error: {e}")
            return ""

    def _extract_keywords(self, text: str) -> List[str]:
        """Extract meaningful keywords from user message for memory search."""
        # Remove common stop words
        stop = {
            "karo", "karna", "hai", "hain", "mera", "meri", "mere",
            "mujhe", "aap", "tum", "main", "the", "is", "are", "was",
            "what", "how", "when", "where", "which", "who", "please",
            "can", "could", "would", "should", "will", "do", "did",
            "tell", "me", "my", "your", "its", "and", "or", "but",
            "kya", "kab", "kahan", "kaun", "kyun", "batao",
        }
        words = re.findall(r"\b\w{4,}\b", text.lower())
        return [w for w in words if w not in stop][:5]

    # ── ROUTER HANDLER ─────────────────────────────────────────────

    def handle(self, user_command: str) -> Dict[str, Any]:
        """
        Parse a natural-language memory command and execute.

        Detects:
          1. REMEMBER intent → remember_fact()
          2. RECALL intent   → recall_fact()
          3. AUTO intent     → uses UserMemory.extract_memory_intent() for
                               structured key=value detection
        """
        logger.info(f"[MEMORY] handle: '{user_command[:80]}'")

        # ── Check structured trigger patterns first (most reliable) ─
        if not self._mem:
            self._init_memory()

        field = personal_fact_key(user_command)
        if field:
            value = self._mem.get(field) if self._mem else None
            return {"action":"recall","key":field,"success":bool(value),"count":int(bool(value)),
                    "speak":f"Aapka {field.replace('_',' ')} {value} hai." if value else
                        "Ye detail is profile mein abhi saved nahi hai."}
        preference = re.fullmatch(
            r"(?:mer[ai]|my) ((?:fav(?:ou?rite)?|pasandida) \w+)(?: is)? (.{1,80}?)(?: hai)?(?:[, ]+(?:yaad rakhna|yaad rakho|remember this))?",
            user_command.casefold().strip(" .!"), re.I)
        if preference and _REMEMBER_PATTERNS.search(user_command):
            key = personal_fact_key("what is my " + preference[1])
            if key:
                return self.remember_fact(key, preference[2])
        try:
            from modules.user_memory import UserMemory
            intent = UserMemory.extract_memory_intent(user_command)
        except Exception:
            intent = None

        if intent:
            key, value = intent
            result = self.remember_fact(key, value)
            result["action"] = "remember"
            return result

        # ── Recall intent ──────────────────────────────────────────
        if _RECALL_PATTERNS.search(user_command):
            # Extract what they want to recall
            query = self._extract_recall_query(user_command)
            result = self.recall_fact(query)
            result["action"] = "recall"
            return result

        # ── Remember intent (freeform) ─────────────────────────────
        if _REMEMBER_PATTERNS.search(user_command):
            # Try schedule extraction first
            sched = _extract_schedule(user_command)
            if sched:
                key, value = sched
                result = self.remember_fact(key, value)
                result["action"] = "remember"
                return result

            # Generic freeform — store as a note
            clean = _REMEMBER_PATTERNS.sub("", user_command).strip().strip(".,!?")
            if clean:
                # Use first 5 words as key slug
                slug = "_".join(re.findall(r"\w+", clean.lower())[:4])
                result = self.remember_fact(f"note_{slug}", clean)
                result["action"] = "remember"
                return result

        # ── Fallback: recall everything ────────────────────────────
        all_facts = self._mem.get_all() if self._mem else []
        count = len(all_facts)
        if count > 0:
            top = all_facts[:3]
            items = "; ".join(f"{f['key']}: {f['value'][:40]}" for f in top)
            speak = f"Boss, mere paas {count} cheezein yaad hain. Jaise: {items}."
        else:
            speak = "Boss, abhi kuch yaad nahi. 'Yaad rakhna' bol ke save karo!"

        return {
            "success": True,
            "action":  "recall_all",
            "facts":   all_facts[:5],
            "speak":   speak,
            "count":   count,
        }

    def _extract_recall_query(self, text: str) -> str:
        """Extract what the user wants to recall from their command."""
        # Remove recall trigger words
        cleaned = _RECALL_PATTERNS.sub("", text).strip()
        # Also remove common prefixes
        cleaned = re.sub(
            r"^(?:mujhe\s+batao?|bata\s+do|tell\s+me|kya\s+hai)\s*",
            "", cleaned, flags=re.IGNORECASE
        ).strip()
        return cleaned if len(cleaned) > 2 else text


# ══════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════

_memory_agent: Optional[MemoryAgent] = None

def get_memory_agent() -> MemoryAgent:
    """Get (or create) the singleton MemoryAgent instance."""
    global _memory_agent
    if _memory_agent is None:
        _memory_agent = MemoryAgent()
    return _memory_agent
