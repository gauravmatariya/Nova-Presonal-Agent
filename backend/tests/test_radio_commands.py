from unittest.mock import patch

import pytest
from modules.nova_router import NovaRouter
from modules.system.radio_commands import parse_radio, radio_command


def test_radio_does_not_depend_on_shell_path(monkeypatch, tmp_path):
    from modules.nova_router import _windows_radio_state
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    monkeypatch.setenv("PATH", "")
    with patch("subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = '{"verified":true}'
        assert _windows_radio_state("Bluetooth", None)["verified"]
        assert run.call_args.args[0][0] == str(
            tmp_path / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")


@pytest.mark.parametrize("text,target", [
    ("Hey Noah, blutooth on kar do", "On"),
    ("हे नोवा, मेरे लैपटॉप का ब्लूटूथ चालू कर दो।", "On"),
    ("Nova blue tooth ko band karo", "Off"),
    ("ब्लूटूथ ऑफ़ करो", "Off"),
    ("please switch off my bluetooth", "Off"),
    ("bluetooth on hai kya?", None),
    ("is Bluetooth on?", None),
    ("मेरे लैपटॉप में ब्लूटूथ ऑन है?", None),
    ("Bluetooth ka status kya hai?", None),
])
def test_router_calls_verified_windows_radio_before_research(text, target):
    with patch('modules.nova_router._windows_radio_state') as radio:
        radio.return_value = {'verified': True, 'radios': [{'state': target or 'Off'}]}
        result = NovaRouter.__new__(NovaRouter).route(text, 'test')
        radio.assert_called_once_with('Bluetooth', target)
        assert result['result']['verified'] and result['action'] == 'bluetooth_' + (target or 'status').lower()


@pytest.mark.parametrize("text", [
    'Bluetooth off mat karo', 'Bluetooth on kaise karu', 'bluetooth on aur off',
    'bluetooth on karne ko bola', 'bluetooth connect', 'why is bluetooth off',
    'bluetooth on button wali website banao', 'disable bluetooth tips',
])
def test_no_mutation_on_negation_or_ambiguous_request(text):
    assert parse_radio(text) is None
    with patch('modules.nova_router._windows_radio_state') as radio:
        result = NovaRouter.__new__(NovaRouter)._handle_system_control_task(text)
        assert not result['result']['success']
        radio.assert_not_called()


def test_restricted_session_needs_desktop_permission_only(monkeypatch):
    with patch('modules.nova_router._windows_radio_state') as radio:
        monkeypatch.setenv('NOVA_PERMISSIONS', '{"automation":false}')
        assert 'Desktop control' in radio_command('bluetooth on karo')['speak']
        radio.assert_not_called()
        monkeypatch.setenv('NOVA_PERMISSIONS', '{"automation":true}')
        radio.return_value = {'verified': True, 'radios': [{'state': 'Off'}]}
        assert not radio_command('bluetooth on karo')['result']['success']
        radio.assert_called_once_with('Bluetooth', 'On')
        radio.return_value = {'verified': False, 'access': 'DeniedBySystem'}
        assert 'permission' in radio_command('bluetooth on karo')['speak']
