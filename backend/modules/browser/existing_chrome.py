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
_LAST_URL_BY_HWND = {}
_PAGE_REV_BY_HWND = {}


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

    def _chrome_fullscreen_state(self, win) -> tuple[bool, bool]:
        """Return (has_exit_button, omnibox_hidden_full_bounds)."""
        buttons = []
        try:
            buttons = win.descendants(control_type='Button')
        except Exception:
            buttons = []
        has_exit = any('exit full screen' in (b.window_text() or '').lower() for b in buttons)
        if has_exit:
            return True, True
        try:
            import ctypes
            rect = win.rectangle()
            sw = ctypes.windll.user32.GetSystemMetrics(0)
            sh = ctypes.windll.user32.GetSystemMetrics(1)
            fills_monitor = (rect.right - rect.left) >= max(800, sw - 4) and (rect.bottom - rect.top) >= max(600, sh - 4)
            return False, fills_monitor
        except Exception:
            return False, False

    def observe(self, win=None):
        win = win or self.window()
        for edit in win.descendants(control_type='Edit'):
            name = edit.window_text().lower()
            if any(word in name for word in ('address and search', 'address bar', 'omnibox', 'पता और खोज')):
                url = edit.get_value()
                prev = _LAST_URL_BY_HWND.get(win.handle)
                if url != prev:
                    _LAST_URL_BY_HWND[win.handle] = url
                    _PAGE_REV_BY_HWND[win.handle] = _PAGE_REV_BY_HWND.get(win.handle, 0) + 1
                rev = _PAGE_REV_BY_HWND.setdefault(win.handle, 1)
                return {
                    'url': url,
                    'title': win.window_text(),
                    'hwnd': win.handle,
                    'page_revision': rev,
                    'fullscreen': False,
                    'method': 'existing_chrome_uia',
                }
        has_exit, fills_monitor = self._chrome_fullscreen_state(win)
        cached_url = _LAST_URL_BY_HWND.get(win.handle, '')
        if (has_exit or fills_monitor) and cached_url:
            return {
                'url': cached_url,
                'title': win.window_text(),
                'hwnd': win.handle,
                'page_revision': _PAGE_REV_BY_HWND.get(win.handle, 1),
                'fullscreen': True,
                'method': 'existing_chrome_uia_fullscreen',
            }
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
        """Read actual accessible regular video links after readiness wait; exclude ads, shorts and channels."""
        with _lock:
            win = self.window()
            deadline = time.monotonic() + 4.5
            items = []
            observed = self.observe(win)
            while True:
                observed = self.observe(win)
                host = urllib.parse.urlsplit(
                    'https://' + observed['url'] if '://' not in observed['url'] else observed['url']
                ).hostname or ''
                if host.removeprefix('www.') != 'youtube.com':
                    return []
                items, seen = [], set()
                for link in win.descendants(control_type='Hyperlink'):
                    self.check_active()
                    try:
                        title = link.window_text().strip()
                        url = link.legacy_properties().get('Value', '')
                        low_title = title.lower()
                        low_url = url.lower()
                        if (not title or not url
                                or 'googleadservices' in low_url
                                or '/aclk' in low_url
                                or low_title.startswith(('sponsored', 'ad ·', 'ad •'))):
                            continue
                        parsed = urllib.parse.urlsplit(url)
                        if (parsed.hostname or '').removeprefix('www.') != 'youtube.com':
                            continue
                        if parsed.path != '/watch':
                            continue
                        video = urllib.parse.parse_qs(parsed.query).get('v', [''])[0]
                        if not video or video in seen:
                            continue
                        seen.add(video)
                        items.append({
                            'index': len(items) + 1,
                            'title': title,
                            'url': url,
                            'video_id': video,
                            'snippet': '',
                            'author_or_channel': '',
                            'hwnd': observed.get('hwnd'),
                            'page_revision': observed.get('page_revision', 1),
                        })
                        if len(items) >= 10:
                            break
                    except Exception:
                        continue
                if items or time.monotonic() >= deadline:
                    break
                time.sleep(0.35)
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
                    expected_vid = str(params.get('expected_video_id') or '').strip()
                    if expected_vid and 'v=' in observed.get('url', ''):
                        obs_vid = urllib.parse.parse_qs(urllib.parse.urlsplit(observed['url']).query).get('v', [''])[0]
                        if obs_vid and obs_vid != expected_vid:
                            return {
                                'success': False,
                                'verified': False,
                                'error': f"Opened video '{obs_vid}' does not match expected video '{expected_vid}'",
                                **observed,
                            }
                    want_pause = action == 'pause'
                    wanted = 'Pause' if want_pause else 'Play'
                    opposite = 'Play' if want_pause else 'Pause'
                    verified = False
                    consent_blocked = False
                    for _ in range(8):
                        buttons = win.descendants(control_type='Button')
                        btn_texts = [(b.window_text() or '') for b in buttons]
                        if any(t.startswith(opposite + ' (') for t in btn_texts):
                            verified = True
                            break
                        target = next((b for b in buttons if (b.window_text() or '').startswith(wanted + ' (')), None)
                        if target:
                            self.check_active()
                            target.invoke()
                            time.sleep(.25)
                            verified = any((b.window_text() or '').startswith(opposite + ' (') for b in win.descendants(control_type='Button'))
                            if verified:
                                break
                        elif any(k in ' '.join(btn_texts).lower() for k in ('accept all', 'reject all', 'i agree', 'sign in')):
                            consent_blocked = True
                        time.sleep(.25)
                    if not verified and consent_blocked:
                        return {
                            'success': False,
                            'verified': False,
                            'requires_user': True,
                            'status': 'NEEDS_USER',
                            'error': 'YouTube consent or login prompt requires confirmation in Chrome before playback.',
                            'action': action,
                            **observed,
                        }
                    return {'success': verified, 'verified': verified, 'action': action, **observed}
                if action in ('fullscreen', 'toggle_fullscreen', 'full_screen'):
                    has_exit, fills_monitor = self._chrome_fullscreen_state(win)
                    if has_exit or (observed.get('fullscreen') and fills_monitor):
                        return {'success': True, 'verified': True, 'fullscreen': True, 'action': 'fullscreen', **observed}
                    buttons = win.descendants(control_type='Button')
                    fs_btn = next((b for b in buttons if (b.window_text() or '').lower().startswith('full screen (')), None)
                    invoked = False
                    if fs_btn:
                        try:
                            self.check_active()
                            fs_btn.invoke()
                            invoked = True
                        except Exception:
                            invoked = False
                    if not invoked:
                        try:
                            doc = next(iter(documents), None)
                            if doc is not None:
                                doc.set_focus()
                            from modules.automation import ReliableTyper
                            self.check_active()
                            ReliableTyper().press_key('f')
                        except Exception:
                            pass
                    verified = False
                    for _ in range(8):
                        time.sleep(0.25)
                        self.check_active()
                        has_exit, fills_monitor = self._chrome_fullscreen_state(win)
                        if has_exit:
                            verified = True
                            break
                        if fills_monitor and not any(
                            any(w in (e.window_text() or '').lower() for w in ('address and search', 'address bar', 'omnibox', 'पता और खोज'))
                            for e in win.descendants(control_type='Edit')
                        ):
                            verified = True
                            break
                    if verified:
                        return {'success': True, 'verified': True, 'fullscreen': True, 'action': 'fullscreen', **self.observe(win)}
                    return {
                        'success': False,
                        'verified': False,
                        'fullscreen': False,
                        'requires_user': True,
                        'status': 'NEEDS_USER',
                        'action': 'fullscreen',
                        'error': "Fullscreen mode did not verify in Chrome (browser gesture may be required — click Full screen or press 'f').",
                        **observed,
                    }
                return {'success': False, 'verified': False, 'unsupported': True,
                        'error': 'This control is not yet supported in the existing Chrome connection'}
            except Exception as exc:
                return {'success': False, 'verified': False, 'error': str(exc),
                        'no_browser': isinstance(exc, NoChromeWindow)}
