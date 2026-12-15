"""Speech-only normalization; displayed replies and executable commands stay unchanged."""
import re

from emoji import replace_emoji


def spoken_text(text):
    """Strip emojis, tool tags, markdown syntax, and raw URLs for TTS while keeping displayed text untouched."""
    if not text or not isinstance(text, str):
        return ''
    cleaned = replace_emoji(text, replace=' ')
    # Remove internal action/status brackets if leaked into speech payload
    cleaned = re.sub(r'\[(?:ACTION|TOOL|STATUS):[^\]]*\]', ' ', cleaned, flags=re.I)
    # Replace markdown links [label](url) -> label, then drop bare URLs so Kokoro never reads URLs aloud
    cleaned = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', cleaned)
    cleaned = re.sub(r'https?://\S+', ' ', cleaned)
    # Strip markdown formatting markers and code fences
    cleaned = re.sub(r'```[\s\S]*?```', ' code snippet ', cleaned)
    cleaned = re.sub(r'(?m)^\s{0,3}(?:#{1,6}|[-*•]+|\d+\.)\s+', '', cleaned)
    cleaned = re.sub(r'[*`~#>]', '', cleaned)
    # Replace snake_case underscores with natural spaces (leave URLs already removed)
    cleaned = re.sub(r'(?<=[A-Za-z0-9])_(?=[A-Za-z0-9])', ' ', cleaned)
    cleaned = re.sub(r' +([.,!?।])', r'\1', cleaned)
    cleaned = re.sub(r'\s{2,}', ' ', cleaned).strip()
    return cleaned if any(c.isalnum() for c in cleaned) else ''

# Common conversational spellings, deliberately not a general English transliterator.
_GROUPS = {
    'मैं': 'main mai mein', 'हूँ': 'hoon hu hun', 'है': 'hai he', 'हैं': 'hain',
    'हो': 'ho', 'था': 'tha', 'थी': 'thi', 'थे': 'the', 'और': 'aur',
    'आप': 'aap ap', 'आपका': 'aapka', 'आपकी': 'aapki', 'आपको': 'aapko',
    'तुम': 'tum', 'तुम्हारा': 'tumhara', 'तुम्हारी': 'tumhari', 'तुम्हारे': 'tumhare',
    'तुम्हें': 'tumhe tumhein', 'मुझे': 'mujhe muje', 'मेरे': 'mere', 'मेरी': 'meri',
    'मेरा': 'mera', 'हम': 'hum ham', 'हमारा': 'hamara humara', 'हमारी': 'hamari',
    'को': 'ko', 'की': 'ki', 'का': 'ka', 'के': 'ke', 'में': 'me', 'से': 'se',
    'पर': 'par', 'भी': 'bhi', 'ही': 'hi', 'तो': 'toh', 'लिए': 'liye lie',
    'ये': 'ye yeh', 'वो': 'wo woh', 'यहाँ': 'yahan', 'वहाँ': 'wahan',
    'इस': 'is', 'उस': 'us', 'इसे': 'ise', 'उसे': 'use', 'इसके': 'iske',
    'क्या': 'kya', 'क्यों': 'kyun kyu kyon', 'कैसे': 'kaise', 'कैसी': 'kaisi',
    'कैसा': 'kaisa', 'कौन': 'kaun kon', 'कब': 'kab', 'कहाँ': 'kahan kaha',
    'कितना': 'kitna', 'कितनी': 'kitni', 'कुछ': 'kuch kuchh', 'सब': 'sab',
    'अब': 'ab', 'अभी': 'abhi', 'पहले': 'pehle pahle', 'फिर': 'phir fir',
    'आज': 'aaj', 'कल': 'kal', 'बाद': 'baad', 'साथ': 'saath sath',
    'नहीं': 'nahi nahin nhi', 'हाँ': 'haan han', 'ठीक': 'theek thik',
    'अच्छा': 'accha achha acha', 'अच्छी': 'acchi achhi achi', 'बहुत': 'bahut bohot bahot',
    'कर': 'kar', 'करो': 'karo', 'करना': 'karna', 'करती': 'karti', 'करते': 'karte',
    'करके': 'karke', 'रही': 'rahi', 'रहा': 'raha', 'रहे': 'rahe',
    'सकती': 'sakti', 'सकता': 'sakta', 'सकते': 'sakte', 'चाहिए': 'chahiye',
    'दिया': 'diya', 'दी': 'di', 'दो': 'do', 'दे': 'de', 'देना': 'dena',
    'दूँगी': 'dungi doongi', 'लिया': 'liya', 'लो': 'lo', 'गया': 'gaya', 'गई': 'gayi gai',
    'होता': 'hota', 'होती': 'hoti', 'होगा': 'hoga', 'होगी': 'hogi',
    'काम': 'kaam kam', 'बात': 'baat bat', 'बातें': 'baatein batein baate bate',
    'बातचीत': 'baatcheet batchit', 'मदद': 'madad', 'सुनो': 'suno', 'सुन': 'sun',
    'बोलो': 'bolo', 'बोल': 'bol', 'बताओ': 'batao', 'बता': 'bata', 'बताऊँगी': 'bataungi',
    'देखो': 'dekho', 'देख': 'dekh', 'देखती': 'dekhti', 'समझ': 'samajh samaj',
    'समझी': 'samjhi samajhi', 'खोल': 'khol', 'खोलो': 'kholo', 'खुल': 'khul',
    'चला': 'chala', 'चलाओ': 'chalao', 'चल': 'chal', 'चलिए': 'chaliye',
    'ढूँढ': 'dhund dhoond', 'लिख': 'likh', 'लिखो': 'likho', 'बना': 'bana',
    'बनाओ': 'banao', 'बनाना': 'banana', 'रुको': 'ruko', 'रखो': 'rakho',
    'नीचे': 'neeche niche', 'ऊपर': 'upar', 'आवाज़': 'awaaz awaz',
    'नमस्ते': 'namaste', 'नोवा': 'nova', 'यार': 'yaar yar', 'ज़रूर': 'zaroor jarur',
}
WORDS = {spelling: hindi for hindi, spellings in _GROUPS.items() for spelling in spellings.split()}
# These are common English words too: only convert when surrounded by Hindi evidence.
AMBIGUOUS = set('main mai mein he the me hi is us use do de lo sun kam bat banana'.split())
SIGNALS = set(WORDS) - AMBIGUOUS - {'nova'}
TOKEN = re.compile(r'[A-Za-z]+|[\u0900-\u097f]+|[^A-Za-z\u0900-\u097f]+')


def speech_runs(text):
    """Return language runs for one shared voice, keeping English terms in English."""
    text = re.sub(r'https?://\S+', ' link ', text)
    text = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', text)
    text = re.sub(r'[*`#]', '', text)
    tokens = TOKEN.findall(text)
    evidence = sum(token.lower() in SIGNALS for token in tokens)
    mixed = bool(re.search(r'[\u0900-\u097f]', text)) or evidence >= 2
    runs = []
    for token in tokens:
        low = token.lower()
        # Preserve capitalized acronyms and unknown English names/technical terms.
        if mixed and low in WORDS and not (token.isupper() and len(token) > 1):
            token = WORDS[low]
        lang = 'hi' if re.search(r'[\u0900-\u097f]', token) else 'en-us'
        if not re.search(r'[A-Za-z\u0900-\u097f]', token) and runs:
            runs[-1][1] += token
        elif runs and runs[-1][0] == lang:
            runs[-1][1] += token
        else:
            runs.append([lang, token])
    return runs
