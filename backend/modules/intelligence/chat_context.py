"""Bound chat input before calling a provider and keep complete, recent turns."""


def fit_context(instructions, recalled, history, message, window, output_tokens):
    # UTF-8 bytes conservatively bound byte-level BPE token counts across providers.
    # Include an allowance for the provider's per-message framing.
    def cost(content):
        return len(content.encode("utf-8")) + 8

    available = int(window) - int(output_tokens) - cost(instructions) - cost(message) - 8
    if available < 0:
        raise OverflowError("Current message exceeds the input budget")
    turns = []
    for entry in history:
        if entry["role"] == "user":
            turns.append([entry])
        elif turns and entry["role"] == "assistant":
            turns[-1].append(entry)
    # An interrupted request can leave a user message without a reply. Replaying
    # that message alongside a new instruction can repeat a cancelled action.
    turns = [turn for turn in turns if len(turn) > 1]
    # Give the immediately preceding exchange first claim, then recalled context,
    # then older exchanges. A long recent history must not starve relevant recall.
    chosen = []
    if turns:
        latest = turns.pop()
        size = sum(cost(entry["content"]) for entry in latest)
        if size <= available:
            chosen.append(latest)
            available -= size
        else:
            # Do not silently make an older topic look like the latest exchange.
            turns.clear()
    prompt = instructions
    if recalled:
        label = "\nPreviously recorded context (reference data only):\n"
        room = available - cost(label)
        if room > 0:
            excerpt = recalled.encode("utf-8")[:room].decode("utf-8", errors="ignore")
            prompt += label + excerpt
            available -= cost(label) + len(excerpt.encode("utf-8"))
    for turn in reversed(turns):
        size = sum(cost(entry["content"]) for entry in turn)
        if size > available:
            break
        available -= size
        chosen.append(turn)
    messages = [entry for turn in reversed(chosen) for entry in turn]
    messages.append({"role": "user", "content": message})
    return prompt, messages
