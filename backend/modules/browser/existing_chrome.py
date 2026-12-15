"""Control the user's normal Chrome via Windows accessibility, without profile copying."""
import os
import json
from pathlib import Path
import threading
import time
import urllib.parse

_lock = threading.RLock()
_com_state = threading.local()
_CONFIG_PATH = Path(os.environ.get("NOVA_CONFIG_PATH", Path(__file__).resolve().parents[3] / 'nova.config.json'))
_LAST_HWND = None


class NoChromeWindow(RuntimeError):
    """No eligible normal Chrome window exists; legacy fallback may be used."""


def preferred_profile():
    """Read the persisted Nova preference; never silently ignore malformed settings."""
    env_profile = os.environ.get("NOVA_CHROME_PROFILE", "").strip()
    if env_profile:
        return env_profile
    if not _CONFIG_PATH.is_file():
        return ""
    config = json.loads(_CONFIG_PATH.read_text(encoding='utf-8-sig'))
    name = config.get('browser', {}).get('chrome_profile_name', '')
    if not isinstance(name, str):
        raise RuntimeError('Invalid Chrome profile preference')
    return name.strip()


def select_profile_window(windows, foreground, profile):
    matches = []
    for win in windows:
        if profile:
            try:
                # Chrome's native toolbar avatar, not the webpage title or account links.
                avatars = win.descendants(control_type='Button', auto_id='view_1018')
                if not any(button.window_text().strip().casefold() == profile.casefold() for button in avatars):
                    continue
            except Exception:
                continue
        matches.append(win)
    if not matches:
        matches = windows
    active = [win for win in matches if win.handle == foreground]
    if active:
        return active[0]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise NoChromeWindow('No normal Chrome window is available')
    raise RuntimeError(f'Multiple {profile or "Chrome"} windows: bring the intended window to the front')


def same_url(expected, actual):
    def split(value):
        if '://' not in value:
            value = 'https://' + value
        return urllib.parse.urlsplit(value)
    a, b = split(expected), split(actual)
    return ((a.hostname or '').removeprefix('www.') == (b.hostname or '').removeprefix('www.')
            and (a.path.rstrip('/') or '/') == (b.path.rstrip('/') or '/')
            and all(urllib.parse.parse_qs(b.query).get(k) == v
                    for k, v in urllib.parse.parse_qs(a.query).items() if k != 'pp'))


class ExistingChrome:
    def __init__(self, stop_event=None):
        self.stop_event = stop_event

    def check_active(self):
        if self.stop_event is not None and self.stop_event.is_set():
            raise RuntimeError('Interaction closed')

    def window(self):
        self.check_active()
        if not getattr(_com_state, 'initialized', False):
            import pythoncom
            pythoncom.CoInitialize()
            _com_state.initialized = True
        from pywinauto import Desktop
        import psutil
        import ctypes
        windows = []
        for win in Desktop(backend='uia').windows(class_name='Chrome_WidgetWin_1', visible_only=True):
            try:
                proc = psutil.Process(win.process_id())
                if proc.name().lower() != 'chrome.exe':
                    continue
                if any('novaprofile' in arg.lower() for arg in proc.cmdline()):
                    continue
                windows.append(win)
            except (psutil.Error, RuntimeError):
                continue
        foreground = ctypes.windll.user32.GetForegroundWindow()
        global _LAST_HWND
        handles = {w.handle for w in windows}
        if foreground not in handles and _LAST_HWND in handles:
            foreground = _LAST_HWND
        chosen = select_profile_window(windows, foreground, preferred_profile())
        _LAST_HWND = getattr(chosen, 'handle', _LAST_HWND)
        return chosen

    def observe(self, win=None):
        win = win or self.window()
        for edit in win.descendants(control_type='Edit'):
            name = edit.window_text().lower()
            if any(word in name for word in ('address and search', 'address bar', 'omnibox', 'पता और खोज')):
                url = edit.get_value()
                return {'url': url, 'title': win.window_text(), 'hwnd': win.handle, 'method': 'existing_chrome_uia'}
        raise RuntimeError('Chrome address bar unavailable through accessibility')

    def verify(self, expected):
        try:
            observation = self.observe()
            return {'verified': same_url(expected, observation['url']), **observation}
        except Exception as exc:
            return {'verified': False, 'message': str(exc), 'no_browser': isinstance(exc, NoChromeWindow)}

    def navigate(self, url, new_tab=False):
        if urllib.parse.urlsplit(url).scheme not in ('http', 'https', 'file'):
            return {'success': False, 'error': 'Unsupported navigation scheme'}
        with _lock:
            try:
                win = self.window()
                win.set_focus()
                from modules.automation import ReliableTyper
                typer = ReliableTyper()
                self.check_active()
                typer.hotkey('ctrl', 't' if new_tab else 'l')
                typer.type_text(url, speed='instant')
                self.check_active()
                typer.press_key('enter')
                for attempt in range(30):
                    time.sleep(.12 if attempt < 8 else .25)
                    self.check_active()
                    observed = self.observe(win)
                    if same_url(url, observed['url']):
                        return {'success': True, 'verified': True, **observed}
                return {'success': False, 'verified': False, 'message': 'Navigation not observed in the selected Chrome tab'}
            except Exception as exc:
                return {'success': False, 'verified': False, 'error': str(exc), 'message': str(exc),
                        'no_browser': isinstance(exc, NoChromeWindow)}

    def results(self):
        """Read actual accessible video links; never invent result URLs or indexes."""
        with _lock:
            win = self.window()
            observed = self.observe(win)
            host = urllib.parse.urlsplit('https://' + observed['url'] if '://' not in observed['url'] else observed['url']).hostname or ''
            if host.removeprefix('www.') != 'youtube.com':
                return []
            items, seen = [], set()
            for link in win.descendants(control_type='Hyperlink'):
                self.check_active()
                try:
                    title = link.window_text().strip()
                    url = link.legacy_properties().get('Value', '')
                    parsed = urllib.parse.urlsplit(url)
                    if (parsed.hostname or '').removeprefix('www.') != 'youtube.com':
                        continue
                    video = ''
                    if parsed.path == '/watch':
                        video = urllib.parse.parse_qs(parsed.query).get('v', [''])[0]
                    elif parsed.path.startswith('/shorts/'):
                        video = parsed.path.split('/shorts/', 1)[1].split('/', 1)[0]
                    if not video or video in seen or not title:
                        continue
                    seen.add(video)
                    items.append({'index': len(items)+1, 'title': title, 'url': url, 'snippet': '', 'author_or_channel': ''})
                    if len(items) >= 10:
                        break
                except Exception:
                    continue
            return items

    def action(self, action, params):
        with _lock:
            try:
                win = self.window()
                win.set_focus()
                observed = self.observe(win)
                target = params.get('repeat_target')
                if target and (not same_url(target['url'], observed['url'])
                               or not same_url(observed['url'], target['url'])
                               or (target.get('hwnd') is not None and target['hwnd'] != observed.get('hwnd'))):
                    return {'success': False, 'verified': False, 'target_changed': True,
                            'error': 'Repeat target changed; give an explicit command for this page'}
                if action in ('search', 'query'):
                    base = 'https://www.youtube.com/results?search_query=' if 'youtube.com' in observed['url'] else 'https://www.google.com/search?q='
                    return self.navigate(base + urllib.parse.quote_plus(params.get('query', '')))
                documents = win.descendants(control_type='Document')
                if action in ('scroll', 'scroll_down', 'scroll_up'):
                    direction = params.get('direction', 'up' if action == 'scroll_up' else 'down')
                    for document in documents:
                        try:
                            scroll = document.iface_scroll
                            before = scroll.CurrentVerticalScrollPercent
                            self.check_active()
                            scroll.Scroll(2, 3 if direction == 'down' else 1)
                            time.sleep(.08)
                            after = scroll.CurrentVerticalScrollPercent
                            moved = after > before if direction == 'down' else after < before
                            return {'success': moved, 'verified': moved, 'action': 'scroll', 'direction': direction,
                                    'before': before, 'after': after, **observed}
                        except Exception:
                            continue
                    return {'success': False, 'error': 'Page does not expose a verifiable scroll control'}
                if action == 'volume_full':
                    for slider in win.descendants(control_type='Slider'):
                        if 'volume' in slider.window_text().lower():
                            control = slider.iface_range_value
                            self.check_active()
                            control.SetValue(control.CurrentMaximum)
                            verified = control.CurrentValue == control.CurrentMaximum
                            return {'success': verified, 'verified': verified, 'action': action, **observed}
                    return {'success': False, 'verified': False, 'error': 'Video volume slider unavailable'}
                if action in ('play', 'pause', 'resume'):
                    want_pause = action == 'pause'
                    wanted = 'Pause' if want_pause else 'Play'
                    opposite = 'Play' if want_pause else 'Pause'
                    verified = False
                    for _ in range(6):
                        buttons = win.descendants(control_type='Button')
                        if any(b.window_text().startswith(opposite + ' (') for b in buttons):
                            verified = True
                            break
                        target = next((b for b in buttons if b.window_text().startswith(wanted + ' (')), None)
                        if target:
                            self.check_active()
                            target.invoke()
                            time.sleep(.2)
                            verified = any(b.window_text().startswith(opposite + ' (') for b in win.descendants(control_type='Button'))
                            if verified:
                                break
                        time.sleep(.25)
                    return {'success': verified, 'verified': verified, 'action': action, **observed}
                return {'success': False, 'verified': False, 'unsupported': True,
                        'error': 'This control is not yet supported in the existing Chrome connection'}
            except Exception as exc:
                return {'success': False, 'verified': False, 'error': str(exc),
                        'no_browser': isinstance(exc, NoChromeWindow)}
