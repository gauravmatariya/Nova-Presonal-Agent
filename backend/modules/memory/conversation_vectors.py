"""Persistent local retrieval for previously saved conversation messages."""
import hashlib
import json
import re
from contextlib import closing

import numpy as np


# Separate ordinary chat sessions. Explicit recall may also use older voice
# sessions that belong to this local desktop user.
_VOICE = re.compile(r"^(?:WAKE_\d|NOVA-WAKE-\d|NOVA_SESSION_\d)")
_RECALL = re.compile(r"\b(?:remember|previous|earlier|yesterday|last time|yaad|pichhl\w*|pichl\w*|kal|pehle)\b", re.I)
_NOISE = set("the and for you was are what that this did about earlier remember previous yesterday mera meri mere yaad mujhe pehle batao kya hai kal ka ki ke tha thi".split())


def terms(text):
    return set(re.findall(r"[^\W_]+", text.casefold())) - _NOISE


def lexical_vector(words):
    vector = np.zeros(256, dtype=np.float32)
    for word in words:
        idx = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=2).digest(), 'little')
        vector[idx % len(vector)] += 1 if idx & 256 else -1
    return vector / max(np.linalg.norm(vector), 1e-8)


def recall(store, query, session, budget):
    from modules.memory.memory import redact_sensitive_data
    if budget < 80 or not terms(query):
        return ""
    cross_turn = _VOICE.match(session) and _RECALL.search(query)
    scope = "session = ?"
    if cross_turn:
        scope = "(session = ? OR session GLOB 'WAKE_[0-9]*' OR session GLOB 'NOVA-WAKE-[0-9]*' OR session GLOB 'NOVA_SESSION_[0-9]*')"
    with closing(store._get_conn()) as conn:
        rows = conn.execute(f"""
            SELECT m.id, m.role, substr(m.content,1,1500) content, v.model, v.vector
            FROM (SELECT id,role,content FROM messages WHERE {scope}
                  AND role IN ('user','assistant') ORDER BY id DESC LIMIT 512) AS m
            LEFT JOIN message_vectors v ON v.message_id=m.id
            ORDER BY m.id DESC""", (session,)).fetchall()
        if not rows:
            return ""
        # Do cheap lexical candidate selection before running the local transformer.
        qwords = terms(query)
        candidates = []
        for rank, row in enumerate(rows):
            clean = redact_sensitive_data(row["content"])
            words = terms(clean)
            overlap = len(qwords & words) / max(1, (len(qwords)*len(words))**0.5)
            candidates.append((overlap, -rank, row, clean, words))
        candidates.sort(key=lambda c: (c[0], c[1]), reverse=True)
        try:
            from modules.intelligence.local_text_encoder import embed_text
            qvec = np.asarray(embed_text(query), dtype=np.float32)
            model = "clip-vit-base-patch32-q8:v1"
            embed = embed_text
        except Exception:
            qvec = lexical_vector(qwords)
            model = "blake2b-words-256:v1"
            embed = lambda text: lexical_vector(terms(text))
        ranked = []
        updates = []
        for index, (lexical, rank, row, clean, words) in enumerate(candidates):
            if row["model"] == model and row["vector"] and len(row["vector"]) == qvec.nbytes:
                vec = np.frombuffer(row["vector"], dtype=np.float32)
            else:
                if index >= 10:
                    if lexical > 0:
                        ranked.append((lexical, rank, row["role"], clean))
                    continue
                try:
                    vec = np.asarray(embed(clean), dtype=np.float32)
                except Exception:
                    continue
                updates.append((row["id"], model, vec.tobytes(), row["id"]))
            similarity = float(qvec @ vec)
            if lexical or (model.startswith("clip") and similarity >= 0.78):
                ranked.append((lexical + similarity*0.4, rank, row["role"], clean))
        if updates:
            with conn:
                conn.executemany("INSERT OR REPLACE INTO message_vectors(message_id,model,vector) SELECT ?,?,? WHERE EXISTS (SELECT 1 FROM messages WHERE id=?)", updates)
    ranked.sort(reverse=True)
    output = ""
    seen = set()
    for score, rank, role, text in ranked:
        if text in seen or text.strip().casefold() == query.strip().casefold():
            continue
        seen.add(text)
        excerpt = json.dumps({"role": role, "excerpt": text[:400]}, ensure_ascii=False)
        prefix = "\n" if output else "[Recalled conversation excerpts for reference only]\n"
        if len(output + prefix + excerpt) <= budget:
            output += prefix + excerpt
        if len(seen) >= 4:
            break
    return output
