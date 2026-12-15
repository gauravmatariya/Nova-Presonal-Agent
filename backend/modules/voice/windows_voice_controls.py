"""Windows user-session controls used by Nova desktop plugins."""
import contextlib
import os
import re

from modules.desktop_plugins import reply


@contextlib.contextmanager
def windows_com():
    import pythoncom
    pythoncom.CoInitialize()
    try:
        yield
    finally:
        pythoncom.CoUninitialize()


def volume_command(message):
    from pycaw.pycaw import AudioUtilities
    with windows_com():
        endpoint = AudioUtilities.GetSpeakers().EndpointVolume
        current = endpoint.GetMasterVolumeLevelScalar()
        number = re.search(r'\b(\d{1,3})\b', message)
        if number:
            expected = min(100, int(number[1])) / 100
        elif re.search(r'\b(unmute|mute|silent|band|chalu)\b', message):
            mute = bool(re.search(r'\b(mute|silent|band)\b', message))
            endpoint.SetMute(int(mute), None)
            ok = bool(endpoint.GetMute()) == mute
            return reply('volume_mute', ('Sound mute hai.' if mute else 'Sound unmute hai.') if ok else 'Mute state verify nahi hui.', ok)
        elif re.search(r'\b(badhao|up|increase|zyada)\b', message):
            expected = min(1., current + .10)
        elif re.search(r'\b(kam|down|decrease)\b', message):
            expected = max(0., current - .10)
        elif re.search(r'\b(full|maximum)\b', message):
            expected = 1.
        else:
            return reply('volume_read', f'System volume {round(current*100)} percent hai.', True)
        endpoint.SetMasterVolumeLevelScalar(expected, None)
        actual = endpoint.GetMasterVolumeLevelScalar()
        ok = abs(actual-expected) < .015
        return reply('volume_set', f'System volume ab {round(actual*100)} percent hai.', ok)


def app_controls(message, session, router, stop):
    match = re.fullmatch(r'(.{1,70}?) (?:mein|me|में) (?:(?:buttons|controls) (?:batao|dikhao)|(.{1,80}?) (button|tab|menu) (?:dabao|kholo|click karo))', message, re.I)
    if not match:
        return None
    from pywinauto import Desktop
    import psutil
    app, label, kind = match.groups()
    app = {'file manager':'explorer','settings':'systemsettings'}.get(app.lower(), app.lower())
    try:
        with windows_com():
            windows = []
            for win in Desktop(backend='uia').windows(visible_only=True):
                try:
                    process = os.path.splitext(psutil.Process(win.process_id()).name())[0].lower()
                    if process == app or win.window_text().lower() == app:
                        windows.append(win)
                except (psutil.Error, OSError):
                    continue
            if len(windows) != 1:
                return reply('app_controls',f'{app} ki ek khuli window chahiye. Abhi {len(windows)} mili.',False)
            types = {'button':'Button','tab':'TabItem','menu':'MenuItem'}
            controls = windows[0].descendants(control_type=types.get((kind or 'button').lower()))
            controls = [c for c in controls if c.is_visible() and c.is_enabled() and c.window_text().strip()]
            if not label:
                names = list(dict.fromkeys(c.window_text() for c in controls))[:12]
                return reply('list_buttons',', '.join(names) if names else 'Koi named button nahi mila.',bool(names))
            matches = [c for c in controls if c.window_text().strip().casefold()==label.strip().casefold()]
            if len(matches)!=1 or (stop and stop.is_set()):
                return reply('app_controls',f'{label} ka ek clear match nahi mila.',False)
            if kind.lower()=='tab':
                matches[0].select()
            else:
                matches[0].invoke()
            return reply('app_controls',f'{label} par action bhej diya.',True)
    except Exception:
        return reply('app_controls','Windows se is control par action verify nahi hua.',False)
