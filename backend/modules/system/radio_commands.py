"""Local radio commands shared by restricted chat, streaming and NovaRouter."""
import re

_ALIASES = {
    "ब्लूटूथ": "bluetooth", "ब्लूटूथ्": "bluetooth", "वाईफाई": "wifi", "वाईफ़ाई": "wifi",
    "ऑन": "on", "ओन": "on", "ऑफ": "off", "ऑफ़": "off", "बंद": "band", "चालू": "chalu",
    "चलाओ": "on", "खोलो": "on", "हटाओ": "off",
    "कर": "kar", "दो": "do", "करो": "karo", "करना": "karna", "है": "hai",
    "बताओ": "batao", "क्या": "kya", "स्टेटस": "status", "को": "ko",
    "का": "ka", "मेरे": "mere", "लैपटॉप": "laptop", "में": "mein",
    "हे": "hey", "नोवा": "nova", "प्लीज": "please", "मत": "mat", "ना": "na", "नहीं": "nahi",
}
_SWITCH = r"(on|off|chaa?lu|band|enable|disable|toggle)"
_NOUN = r"(bluetooth|wifi)"
_VERB = r"(?: (?:karo|kar do|kardo|karna|kar de|karde|kar dena|kar dijiye))?"
_DEVICE = r"(?:(?:my|the|mera|mere|is) )?(?:(?:pc|laptop|computer|system)(?: ka| mein| me| par)? )?"
_NEGATION_RE = re.compile(r"\b(?:mat|na|nahi|nahin|never|don'?t|do not|cancel)\b", re.I)


def is_negated_radio(message):
    text = re.sub(r"[,!?.।\s-]+", " ", message.casefold()).strip()
    text = " ".join(_ALIASES.get(t, t) for t in text.split())
    return bool(re.search(r"\b(?:bluetooth|wifi|wi fi|blue tooth)\b", text) and _NEGATION_RE.search(text))


def parse_radio(message):
    """Only whole, unambiguous commands are allowed to mutate a Windows radio."""
    text = re.sub(r"[,!?.।\s-]+", " ", message.casefold()).strip()
    text = " ".join(_ALIASES.get(t, t) for t in text.split())
    text = re.sub(r"\b(?:blue tooth|blu tooth|blutooth|bluetooh|bluetuth)\b", "bluetooth", text)
    text = re.sub(r"\bwi fi\b|वाई फाई", "wifi", text)
    if not re.search(r"\b(?:bluetooth|wifi)\b", text):
        return None
    if _NEGATION_RE.search(text):
        return None
    text = re.sub(r"^(?:(?:hey )?(?:nova|noah) )?(?:please |abhi |zara )?", "", text)
    text = re.sub(r" please$", "", text)
    text = re.sub(r"^(?:can you |could you |would you )(?:please )?", "", text)
    status = re.fullmatch(r"(?:is |kya |check |what is |tell me )?" + _DEVICE + _NOUN +
                          r" (?:ka )?(?:status(?: batao| kya hai| check karo)?|(?:on|off|chalu|band|connected) hai(?: kya)?|on hai ya off|off ki on hai|on or off)", text)
    check = re.fullmatch(r"(?:is |kya )" + _DEVICE + _NOUN + r" (?:on|off|chalu|band|connected)", text)
    if status or check:
        return (status or check)[1], None
    normal = re.fullmatch(r"(?:turn |switch )?" + _DEVICE + _NOUN + r"(?: ko)? (?:bhi )?" + _SWITCH + _VERB, text)
    inverse = re.fullmatch(r"(?:turn |switch )?" + _SWITCH + " " + _DEVICE + _NOUN, text)
    if not (normal or inverse):
        return None
    name, switch = normal.groups() if normal else inverse.groups()[::-1]
    if switch == "toggle":
        return name, "Toggle"
    if message.rstrip().endswith('?') and normal and text.endswith(' ' + switch) and not text.startswith(('turn ', 'switch ')):
        return name, None
    return name, 'Off' if switch in {'off', 'band', 'disable'} else 'On'


def radio_command(message):
    if is_negated_radio(message):
        return None
    parsed = parse_radio(message)
    if not parsed:
        return None
    name, target = parsed
    label = 'Bluetooth' if name == 'bluetooth' else 'Wi-Fi'
    from modules.release_guard import restricted, permissions
    if restricted() and permissions().get('automation') is not True:
        action = name + '_' + (target or 'status').lower()
        msg = f'{label} ke liye Nova Settings mein Permissions se Desktop control allow karo.'
        return dict(intent='system_control_task', action=action, target=name, speak=msg,
                    result=dict(success=False, verified=False, message=msg, states=[]))
    from modules.nova_router import _windows_radio_state
    if target == "Toggle":
        current = _windows_radio_state('Bluetooth' if name == 'bluetooth' else 'WiFi', None)
        cur_states = sorted({item.get('state') or 'Unknown' for item in current.get('radios', [])})
        if 'On' in cur_states:
            target = 'Off'
        elif cur_states:
            target = 'On'
        else:
            target = None
    action = name + '_' + (target or 'status').lower()

    def report(text, success=False, states=None, error=None):
        res = dict(success=success, verified=success, message=text, states=states or [])
        if error:
            res['error'] = error
        return dict(intent='system_control_task', action=action, target=name, speak=text, result=res)

    result = _windows_radio_state('Bluetooth' if name == 'bluetooth' else 'WiFi', target)
    states = sorted({item.get('state') or 'Unknown' for item in result.get('radios', [])})
    if result.get('verified') and states and set(states) <= {'On', 'Off', 'Disabled'} and (not target or states == [target]):
        return report(f"{label} {', '.join(states).lower()} hai.", True, states)
    access_values = [str(result.get('access', ''))] + [str(a) for a in result.get('accesses', [])]
    if result.get('denied') or any(v.startswith('Denied') for v in access_values):
        return report(f'Windows ne {label} control ki permission nahi di.', states=states, error=result.get('error'))
    if not states and 'radios' in result:
        return report(f'Windows mein {label} adapter nahi mila.', error=result.get('error'))
    if states == ['Disabled'] and target == 'On':
        return report(f'{label} hardware switch ya Airplane mode se disabled hai.', states=states, error=result.get('error'))
    if target and len(states) == 1 and states[0] in ('On', 'Off', 'Disabled') and states[0] != target:
        return report(f'{label} abhi bhi {states[0].lower()} hai.', states=states, error=result.get('error'))
    err = result.get('error')
    if err:
        return report(f'Windows se {label} ka status verify nahi hua ({err[:120]}).', states=states, error=err)
    return report(f'Windows se {label} ka status verify nahi hua.', states=states)
