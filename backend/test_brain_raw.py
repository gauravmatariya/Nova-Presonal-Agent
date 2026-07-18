from modules.brain import get_brain
from modules.user_memory import get_user_memory
from main import _ACTION_PROMPT_SUPPLEMENT, BRAIN_CONFIG

brain = get_brain()
system_prompt = BRAIN_CONFIG.get("system_prompt", "You are NOVA.")
mem_block = get_user_memory().build_context_block()
full_prompt = system_prompt + "\n\n" + mem_block + _ACTION_PROMPT_SUPPLEMENT

history = [{"role": "user", "content": "Please delete my birth date using the action tag."}]
raw_reply = brain.chat(history, system_prompt=full_prompt)
print("RAW REPLY:", repr(raw_reply))
