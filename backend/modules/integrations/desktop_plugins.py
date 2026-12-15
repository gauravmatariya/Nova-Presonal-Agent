"""Voice tools for local discovery. Keep numbered results inside their Live conversation."""
import os
import re
import subprocess
import time
from collections import deque
from pathlib import Path

from modules.nova_context_engine import get_active_context

IMAGES = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp', '.tif', '.tiff', '.heic'}
FILE = r'(?:screenshots?|files?|photos?|pictures?|images?|tasveer|तस्वीर|फोटो|इमेज|फ़ाइल|फाइल)'
FIND = r'(?:find|search|look for|dhund\w*|dhoond\w*|dund\w*|khoj\w*|ढूंढो|ढूँढो|खोजो)'
ORDINALS = {'pehli': 0, 'pehla': 0, 'first': 0, 'पहली': 0, 'dusri': 1, 'doosri': 1,
            'dusra': 1, 'second': 1, 'दूसरी': 1, 'teesri': 2, 'third': 2, 'तीसरी': 2}
SKIP = {'node_modules', 'appdata', 'windows', 'program files', 'program files (x86)',
        'programdata', 'system volume information', '$recycle.bin', 'venv', '__pycache__'}


def profile_store():
    """Use the signed-in profile. Keep legacy paths for standalone runs only."""
    return Path(os.getenv('NOVA_USER_DATA') or (Path(os.getenv('LOCALAPPDATA') or Path.home()) / 'Nova'))


def locations():
    config = profile_store() / 'search-folders.txt'
    if not config.is_file():
        return []
    roots = []
    for line in config.read_text(encoding='utf-8-sig').splitlines():
        path = Path(line.strip())
        if path.is_absolute() and not str(path).startswith('\\\\') and path.is_dir():
            root = path.resolve()
            if root.parent != root and not any(part.lower() in SKIP or part.startswith('.') for part in root.parts):
                roots.append(root)
    return roots


def approved(path):
    return any(path.resolve().is_relative_to(root.resolve()) for root in locations())


def previews(paths):
    import base64
    from io import BytesIO
    from PIL import Image, ImageOps
    items = []
    for path in paths:
        if not approved(path) or not path.is_file():
            continue
        item = {'title': path.name}
        if path.suffix.lower() in IMAGES:
            try:
                with Image.open(path) as im:
                    if im.width * im.height <= 24_000_000:
                        im.thumbnail((144,96))
                        data = BytesIO()
                        ImageOps.exif_transpose(im).convert('RGB').save(data, 'JPEG', quality=75)
                        item['thumbnail'] = base64.b64encode(data.getvalue()).decode('ascii')
            except (OSError, ValueError, Image.DecompressionBombError):
                pass
        items.append(item)
    return items


def indexed_names(query, images, stop):
    """Read Windows Search first; unindexed folders still get a filesystem pass."""
    if os.name != 'nt' or not re.fullmatch(r'[\w .-]{1,150}', query) or '_' in query:
        return []
    hits = []
    try:
        from modules.windows_voice_controls import windows_com
        from win32com.client import Dispatch
        with windows_com():
            db = Dispatch('ADODB.Connection')
            db.ConnectionTimeout = 1
            db.CommandTimeout = 2
            db.Open('Provider=Search.CollatorDSO;Extended Properties="Application=Windows";')
            try:
                where = ' AND '.join(f"System.FileName LIKE '%{word}%'" for word in query.split())
                if images:
                    where += " AND System.Kind = 'picture'"
                roots = locations()
                if not roots:
                    return []
                scopes = ["SCOPE='file:" + str(root).replace("'", "''") + "'" for root in roots]
                where += ' AND (' + ' OR '.join(scopes) + ')'
                rows, _ = db.Execute('SELECT TOP 12 System.ItemPathDisplay FROM SYSTEMINDEX WHERE '+where)
                while not rows.EOF and len(hits)<5:
                    if stop and stop.is_set():
                        break
                    value = rows.Fields.Item(0).Value
                    if value:
                        path = Path(value)
                        if path.drive and approved(path) and not str(path).startswith('\\\\') and path.is_file() and (not images or path.suffix.lower() in IMAGES):
                            hits.append(path)
                    rows.MoveNext()
            finally:
                db.Close()
    except Exception:
        pass  # Windows Search can be disabled.
    return hits


def search_names(query, images, stop, dates=None):
    hits = indexed_names(query, images, stop)
    if dates:
        hits = [p for p in hits if dates[0] <= p.stat().st_mtime < dates[1]]
    pending, visited = deque(locations()), set()
    tokens = query.casefold().split()
    deadline = time.monotonic() + 5
    while pending and time.monotonic() < deadline and len(hits) < 5:
        folder = pending.popleft()
        if folder in visited:
            continue
        visited.add(folder)
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if stop and stop.is_set():
                        return [], False
                    if time.monotonic() >= deadline:
                        return hits, True
                    if entry.name.startswith(('.', '$')) or entry.name.casefold() in SKIP:
                        continue
                    if entry.is_symlink() or Path(entry.path).is_junction():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False) and all(t in entry.name.casefold() for t in tokens):
                        if dates and not dates[0] <= entry.stat().st_mtime < dates[1]:
                            continue
                        path = Path(entry.path)
                        if path not in hits and (not images or path.suffix.lower() in IMAGES):
                            hits.append(path)
                            if len(hits) == 5:
                                break
        except OSError:
            continue
    return hits, bool(pending)


def reply(action, text, success, **details):
    target = details.pop('target', '')
    verified = details.pop('verified', success)
    message = details.pop('message', text if success else '')
    return dict(intent='system_control_task', action=action, target=target, speak=text,
                result=dict(success=success, verified=verified, message=message, **details))


def battery_status_request(message):
    words = re.findall(r"(?:[^\W_]|[\u0900-\u097f])+", message.casefold().replace("।", " "))
    if not {"battery", "बैटरी", "charger", "चार्जर"}.intersection(words):
        return False
    # Permit spoken filler on either side while leaving questions about battery
    # chemistry, other devices and battery-saving tips with the regular router.
    joined = " ".join(words)
    if joined in {"battery kya hai", "what is battery", "what s battery", "बैटरी क्या है"}:
        return False
    if re.search(r"\b(?:why|kaise|bachaye|save|replace|health|drain\s+kyu|khrab|kharab)\b", joined):
        return False
    vocabulary = set("hey nova please abhi hamara hamaara hamari humaari humara mera meri mere mereko mujhe muje laptop pc computer system ki ka ke mein me on my the this our device battery charger power plugged plug laga lagi connected connection status level percentage percent charge charging kitna kitni kitne chal bacha bachi baki baaki hai hain kya bata batao batana dikhao check karo kar do what s is current how much remaining left right now tell me at बैटरी चार्जर स्टेटस क्या है अभी हमारी कितने कितनी बची प्रतिशत बताओ मेरे लैपटॉप की कितना चार्ज लगा".split())
    return all(word in vocabulary for word in words)


def desktop_control(message, router):
    """Handle direct device commands locally before general knowledge routing."""
    from modules.system.radio_commands import radio_command
    radio = radio_command(message)
    if radio:
        return radio
    cmd = re.sub(r'^(?:(?:hey )?nova[ ,]+)?(?:please )?', '', message.lower().strip()).strip(' .?!')
    cmd = re.sub(r'\bwi[- ]?fi\b', 'wifi', cmd)
    if battery_status_request(cmd):
        import psutil
        try:
            battery = psutil.sensors_battery()
        except (OSError, NotImplementedError):
            battery = None
        if battery is None:
            return reply('battery_status', 'Windows se battery reading nahi mili.', False)
        charger = 'Charger connected hai.' if battery.power_plugged else 'Charger connected nahi hai.'
        return reply('battery_status', f'Battery {round(battery.percent)} percent hai. {charger}',
                     True, percent=battery.percent)
    device = r'(?:(?:my|the|mera|mere) )?(?:pc|computer|laptop|system)'
    verb = r'(?: (?:karo|kar do|kardo|karna))?'
    cancel = re.fullmatch(r'(?:cancel (?:the )?shutdown|shutdown (?:cancel|abort|roko)' + verb + r')', cmd)
    power = re.fullmatch(r'(?:shut ?down ' + device + r'|' + device + r'(?: ko)? (?:shut ?down|band)' + verb + r')', cmd)
    if cancel or power:
        action = 'cancel_shutdown' if cancel else 'schedule_shutdown'
        try:
            args = ['/a'] if cancel else ['/s', '/t', '30']
            completed = subprocess.run(['shutdown.exe', *args], capture_output=True, timeout=5,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if completed.returncode:
                return reply(action, 'Windows ne shutdown request accept nahi ki.', False, code=completed.returncode)
        except (OSError, subprocess.TimeoutExpired):
            return reply(action, 'Windows shutdown service se jawab nahi mila.', False)
        return reply(action, 'Shutdown cancel ho gaya.' if cancel else
                     'Windows 30 second mein band hoga. Rokne ke liye bolo cancel shutdown.', True)

    if re.fullmatch(r'(?:active|current) window(?: ka naam)?(?: batao)?|(?:meri |mere )?screen (?:par|pe) kaunsi (?:app|window) khuli hai', cmd):
        from modules.automation import get_window_manager
        title = get_window_manager().get_active_window()
        return reply('active_window', f'Active window ka naam {title} hai.' if title else
                     'Active window ka title nahi mila.', bool(title), window=title)
    if re.fullmatch(r"(?:meri |mera |my )?screen (?:padho|par kya likha hai|pe kya likha hai)|read (?:my|the) screen", cmd):
        import asyncio
        from modules.integrations.local_image_index import read_visible_text
        try:
            text = asyncio.run(read_visible_text()).strip()
        except (ImportError, OSError, RuntimeError):
            return reply('read_screen', 'Windows se screen ka text padh nahi paayi.', False)
        if not text:
            return reply('read_screen', 'Screen par padhne layak text nahi mila.', False)
        return reply('read_screen', 'Screen par ye likha hai. ' + text[:700], True, screen_text=text)
    if re.fullmatch(r"(?:meri |mera |my )?screen (?:dekho|analyze karo)|(?:analyze|look at) my screen|what(?:'s| is) on my screen|(?:meri |mere )?screen (?:par|pe|mein) kya (?:hai|khula hai|dikh raha hai)", cmd):
        return router._handle_vision_task(message)
    return None


def show(path, stop):
    if not approved(path) or not path.is_file() or (stop and stop.is_set()):
        return reply('show_local_file', 'Ab ye file available nahi hai.', False)
    try:
        if path.suffix.lower() in IMAGES:
            os.startfile(str(path))
        else:
            subprocess.Popen(['explorer.exe', '/select,', str(path)])
    except OSError:
        return reply('show_local_file', 'File mili, lekin Windows preview khol nahi paaya.', False)
    return reply('show_local_file', f'{path.name} mili. Windows ko dikhane ke liye bhej diya.', True, path=str(path))


def local_files(message, session_id, stop):
    ctx = get_active_context(session_id)
    pending = getattr(ctx, 'pending_local_kind', None)
    if pending:
        ctx.pending_local_kind = None
        if (len(message.split()) <= 8 and
                not re.search(r'\b(?:kholo|open|cancel|chhodo|stop|batao|search|karo|run|launch|research|dikhao|play)\b', message, re.I)
                and not re.search(FIND, message, re.I)):
            name = re.sub(r'^(?:uska |iska )?naam\s+|\s+hai[.!]?$','',message.strip(),flags=re.I)
            message = f'find {pending} "{name}"'
    ordinal = re.fullmatch(r'(' + '|'.join(ORDINALS) + r'|[1-5])\s+(?:(?:wali|wala|वाली)\s+)?(?:' + FILE + r'\s+)?(?:kholo|dikhao|open|खोलो|दिखाओ)[.!?]*', message, re.I)
    previous = (re.search(r'(?:abhi|previous|last|woh|wohi|just found)', message, re.I)
                and re.search(FILE, message, re.I) and re.search(r'dikhao|show|preview', message, re.I))
    if previous and getattr(ctx, 'local_file_choices', ()):
        selected = getattr(ctx,'last_selected_local_file',None) or ctx.local_file_choices[0]
        if not approved(selected) or not selected.is_file():
            return reply('select_local_file','Pichhla result ab available nahi hai.',False)
        return reply('select_local_file', selected.name, True, items=previews([selected]))
    if ordinal:
        hits = getattr(ctx, 'local_file_choices', ())
        if not hits:
            return None
        word = ordinal[1].lower()
        idx = int(word)-1 if word.isdigit() else ORDINALS[word]
        if idx >= len(hits):
            return reply('select_local_file', 'Is number ki file list mein nahi hai.', False)
        if not approved(hits[idx]) or not hits[idx].is_file():
            return reply('select_local_file','Ye result ab available nahi hai.',False)
        result = (show(hits[idx], stop) if re.search(r'kholo|open|खोलो', message, re.I)
                  else reply('select_local_file', hits[idx].name, True, path=str(hits[idx]), items=previews([hits[idx]])))
        if result['result']['success']:
            ctx.last_selected_local_file = hits[idx]
        return result
    if not re.search(r'\b'+FILE+r'\b', message, re.I) or not re.search(FIND, message, re.I):
        return None
    if re.search(r'\b(?:web|google|youtube|browser|online|drive par|internet)\b', message, re.I):
        return None
    ctx.local_file_choices = ()
    ctx.last_selected_local_file = None
    images = bool(re.search(r'screenshot|photo|image|picture|tasveer|तस्वीर|फोटो|इमेज', message, re.I))
    quoted = re.search(r'["“]([^"”]+)["”]', message)
    query = re.sub(r'\b(?:'+FIND+'|'+FILE+r'|ek|hai|usko|jisme|thi|wala|mere|mera|meri|mujhe|muje|my|the|named|called|naam|nam|ki|ka|ke|wali|wala|laptop|computer|pc|desktop|mein|main|me|se|par|pe|on|in|for|ye|yeh|karo|kar|do|aur|dikhao|lao|please|nova|मेरे|में|नाम|की|वाली|करो|दिखाओ)\b',' ',message,flags=re.I)
    query = quoted[1] if quoted else ' '.join(re.sub(r'\b(?:showing|containing|with|an?|of)\b',' ',query,flags=re.I).strip(' .?!').split())
    if re.search(r'[A-Za-z]:[\\/]|\\\\|(?:^|[\\/])\.\.(?:[\\/]|$)',message):
        return reply('find_local_file','Search ke liye approved folder aur file ka naam use karo.',False)
    from datetime import datetime, timedelta
    when = None if quoted else re.search(r'\b(yesterday|kal|last week|last month)\b', query, re.I)
    dates = None
    if when:
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        if when[0].lower() == 'last month':
            end = today.replace(day=1)
            begin = (end - timedelta(days=1)).replace(day=1)
        elif when[0].lower() == 'last week':
            end = today - timedelta(days=today.weekday())
            begin = end - timedelta(days=7)
        else:
            begin, end = today - timedelta(days=1), today
        dates = begin.timestamp(), end.timestamp()
        query = (query[:when.start()] + query[when.end():]).strip()
    if not query and not dates:
        ctx.pending_local_kind = 'photo' if images else 'file'
        return reply('find_local_file','File ya photo ke naam ka koi hissa batao, jaise “Goa photo dhoondo”.',False)
    if not locations():
        return reply('find_local_file','Search ke liye pehle Nova ke search-folders.txt mein folder choose karo.',False)
    hits, limited = search_names(query, images, stop, dates)
    if stop and stop.is_set():
        return {'intent':'cancelled','success':False}
    if images and not hits and query:
        from modules.integrations.local_image_index import visual_search
        try:
            hits, limited = visual_search(query, locations(), stop, screenshot='screenshot' in message.lower(), dates=dates)
        except Exception:
            limited = True
    if stop and stop.is_set():
        return {'intent':'cancelled','success':False}
    ctx.local_file_choices = tuple(hits)
    if not hits:
        return reply('find_local_file','Allowed folders mein match nahi mila.' + (' Search coverage adhuri hai.' if limited else ''),False)
    if len(hits)==1:
        ctx.last_selected_local_file = hits[0]
    return reply('find_local_file', f'{len(hits)} possible matches mile. Pehla hai {hits[0].name}.',
                 True, matches=[str(p) for p in hits], items=previews(hits), limited=limited)



def active_search_platform(session_id):
    from urllib.parse import urlsplit
    ctx = get_active_context(session_id)
    if ctx.current_application.lower() not in ('', 'chrome', 'edge', 'browser', 'firefox', 'brave'):
        return None
    try:
        host = urlsplit(ctx.current_page or getattr(ctx, 'current_url', '')).hostname or ''
    except ValueError:
        return None
    for name, domain in (('youtube', 'youtube.com'), ('spotify', 'spotify.com'),
                         ('amazon', 'amazon.in'), ('amazon', 'amazon.com')):
        if host == domain or host.endswith('.' + domain):
            return name
    return None


def background_research(message, session_id, router):
    if research_question(message):
        return router._handle_background_answer(message, session_id)
    if re.search(r'\b(?:chrome|youtube|browser|google maps|tab|spotify|amazon)\b', message, re.I):
        return None
    match = re.fullmatch(r'(?:web\s+)?(?:search(?: for)?|research)\s+(.+)|(.+?)\s+(?:web\s+)?(?:search|research)\s+(?:karo|kar do)[.!?]*',message,re.I)
    if not match:
        return None
    # A bare search after opening YouTube belongs to that conversation's current tab.
    if not re.search(r'\b(?:web|research|batao|jawab|tell me|answer)\b', message, re.I):
        if active_search_platform(session_id):
            return router._detect_search_or_action_intent(message, session_id)
    return router._handle_background_answer(message, session_id)


def research_topic(message):
    """Remove navigation constraints before classifying or researching the topic."""
    return re.sub(
        r"\b(?:chrome|google|browser|tab)\s+(?:(?:mat|nahi)\s+(?:kholo|kholna|open(?:\s+karna)?)|open\s+mat\s+karna)\b"
        r"|\b(?:do not|don't|without)\s+(?:open|opening|launch|launching)\s+(?:the\s+)?(?:browser|chrome|google)\b",
        " ", message, flags=re.I).strip(" ,.")


def research_question(message):
    from modules.memory_agent import personal_fact_key
    if personal_fact_key(message):
        return False
    from modules.system.radio_commands import parse_radio
    if parse_radio(message):
        return False
    if re.fullmatch(r'(?:current task|tasks ka status|status) kya hai[?.!]*', message.strip(), re.I):
        return False
    if battery_status_request(message):
        return False
    message = research_topic(message)
    if re.search(r'\b(?:youtube|chrome|google|amazon|spotify|browser|tab)\s+(?:pe|par|mein|me)\b|\bon (?:youtube|google|amazon|spotify)\b',message,re.I):
        return False
    if re.search(r'\b(?:aur|and|then|phir)\s+(?:open|launch|play|scroll|build|create)\b',message,re.I):
        return False
    if re.search(r'\b(?:kholo|launch|save|likho|notepad|write to|file mein|notes mein|banao|build|create)\b',message,re.I):
        return False
    if re.search(FIND + r'.*' + FILE + r'|' + FILE + r'.*' + FIND, message, re.I):
        return False
    return bool(re.search(r'^(?:please\s+)?(?:explain|tell me about|what (?:is|are)|who (?:is|won)|how (?:does|do|many|much)|why (?:is|does)|research)\b|\b(?:research|reserch|samjhao|kya (?:hai|hota|hoti)|k[ao]un (?:jeeta|jita)|latest .{0,80}(?:batao|updates?)|ke (?:baare|bare) (?:me|mein))\b|समझाओ|क्या (?:है|होता)|जानकारी दो', message, re.I))


def applications(message, session_id, router):
    match = re.fullmatch(r'(?:open|launch) (.+?) app|(.+?) app (?:kholo|open karo)|(?:open (settings|file manager|chatgpt)|(settings|file manager|chatgpt) kholo)[.!?]*',message,re.I)
    if match:
        app = next(s for s in match.groups() if s).strip()
        if app.lower()=='settings':
            try:
                os.startfile('ms-settings:')
                return reply('open_settings','Windows settings kholne ki request bhej di.',True)
            except OSError:
                return reply('open_settings','Windows settings nahi khul paayi.',False)
        return router._handle_open_app({'file manager':'explorer'}.get(app.lower(),app),message,session_id)
    return None


def dispatch(message, session_id, router, stop):
    # STT can return Hindi command words in either script. Preserve file names
    # in quotes and leave the original transcript intact for the overlay.
    words = {'मेरे':'mere','मेरी':'meri','में':'mein','से':'se','पर':'par','नाम':'naam','की':'ki',
             'वाली':'wali','फोटो':'photo','फ़ोटो':'photo','तस्वीर':'photo','फाइल':'file','फ़ाइल':'file',
             'लैपटॉप':'laptop','पीसी':'pc','ढूंढो':'dhoondo','ढूँढो':'dhoondo','खोजो':'khojo',
             'दूसरी':'doosri','पहली':'pehli','तीसरी':'teesri','खोलो':'kholo','दिखाओ':'dikhao',
             'बताओ':'batao','करो':'karo','याद':'yaad','रखो':'rakho','फिर':'phir','और':'aur',
             'सेटिंग्स':'settings','ऐप':'app','सर्च':'search','ये':'ye','बटन':'button','दबाओ':'dabao'}
    message = re.sub(r'["“][^"”]*["”]|[\u0900-\u097f]+', lambda m: words.get(m[0],m[0]), message).strip().rstrip('।!?')
    parts = re.split(r'\s+(?:(?:aur|and)\s+)?(?:phir|fir|then|uske baad)\s+', message, flags=re.I)
    # Only claim plans whose operations are known before any tool is run.
    if 1 < len(parts) <= 5 and all(re.fullmatch(
        r'(?:[\w .-]+ app (?:kholo|open karo)|(?:settings|file manager|chatgpt) kholo|'
        r'[\w .-]+ (?:mein|me) (?:buttons|controls) (?:batao|dikhao)|'
        r'[\w .-]+ (?:file|photo|image) (?:dhundo|dhoondo|dundo)|'
        r'(?:pehli|doosri|dusri|teesri) wali (?:dikhao|kholo)|ye (?:file|photo) yaad rakho)', part, re.I
    ) for part in parts):
        completed = []
        for part in parts:
            if stop and stop.is_set():
                return {'intent': 'cancelled', 'success': False}
            outcome = dispatch(part, session_id, router, stop)
            ok = bool(outcome and (outcome.get('result') or {}).get('success'))
            completed.append({'command':part, 'success':ok, 'message':(outcome or {}).get('speak') or 'Step verify nahi hua.'})
            if not ok:
                break
        return reply('desktop_plan', ' '.join(step['message'] for step in completed),
                     all(step['success'] for step in completed), steps=completed, plan=parts)
    if re.fullmatch(r'(?:mere |nova )?plugins? (?:dikhao|batao)|list plugins', message, re.I):
        return reply('list_plugins','Files aur photos dhoond sakti hoon, file yaad rakh sakti hoon, apps khol sakti hoon, unke named buttons use kar sakti hoon aur background mein web research kar sakti hoon.',True,plugins=list(PLUGINS))
    if re.search(r'\b(?:mat|nahi|do not|don.t)\b',message,re.I):
        return None
    if re.search(r'\b(?:phir|fir|then|uske baad)\b',message,re.I):
        return None  # Keep compound goals intact for the planner.
    for plugin in PLUGINS.values():
        result = plugin(message, session_id, router, stop)
        if result is not None:
            return result
    return None


def app_controls(message, session_id, router, stop):
    from modules.windows_voice_controls import app_controls as operate
    return operate(message, session_id, router, stop)


def bookmark(message, sid, router, stop):
    save = re.fullmatch(r'(?:ye|yeh|is) (?:file|photo) yaad (?:rakho|rakhna)', message, re.I)
    recall = re.fullmatch(r'(?:meri )?yaad rakhi (?:file|photo) (?:dikhao|kholo)', message, re.I)
    if not save and not recall:
        return None
    import sqlite3
    from contextlib import closing
    directory = profile_store()
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / 'voice-bookmarks.sqlite3')) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS bookmark (id INTEGER PRIMARY KEY, path TEXT NOT NULL)')
        if save:
            path = getattr(get_active_context(sid), 'last_selected_local_file', None)
            if not path or not path.is_file():
                return reply('remember_file','Pehle ek search result chuno.',False)
            db.execute('INSERT OR REPLACE INTO bookmark VALUES (1, ?)', (str(path),))
            return reply('remember_file',f'{path.name} yaad rakh li.',True)
        row = db.execute('SELECT path FROM bookmark WHERE id=1').fetchone()
        if row:
            path = Path(row[0])
            if 'kholo' in message.lower():
                return show(path,stop)
            items = previews([path])
            if items:
                return reply('recall_file', path.name, True, path=str(path), items=items)
        return reply('recall_file','Abhi koi available file yaad nahi hai.',False)


PLUGINS = {
    'bookmarks': bookmark,
    'window_controls': app_controls,
    'local_files': lambda msg, sid, router, stop: local_files(msg, sid, stop),
    'applications': lambda msg, sid, router, stop: applications(msg, sid, router),
    'research': lambda msg, sid, router, stop: background_research(msg, sid, router),
}
