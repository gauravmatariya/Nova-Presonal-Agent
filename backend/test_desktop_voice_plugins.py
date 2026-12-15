from unittest.mock import patch, Mock
from modules.nova_router import NovaRouter
from modules.desktop_plugins import local_files


def test_device_commands_use_real_state_and_do_not_default_to_enable():
    router = NovaRouter.__new__(NovaRouter)
    with patch('modules.nova_router._windows_radio_state') as radio:
        radio.return_value = {'verified': True, 'radios': [{'state': 'Off'}]}
        assert router.route('Wi-Fi on hai?', 'live')['result']['states'] == ['Off']
        radio.assert_called_once_with('WiFi', None)
        radio.return_value = {'verified': False, 'radios': [{'state': 'On'}]}
        assert not router.route('turn off the wi fi', 'live')['result']['success']
        radio.assert_called_with('WiFi', 'Off')
        radio.reset_mock()
        assert not router._handle_system_control_task('wifi off mat karo')['result']['success']
        radio.assert_not_called()


def test_shutdown_ack_and_cancel_report_windows_result():
    router = NovaRouter.__new__(NovaRouter)
    with patch('modules.desktop_plugins.subprocess.run') as run:
        run.return_value.returncode = 0
        assert router.route('Nova, mere laptop ko shutdown karo', 'live')['result']['success']
        assert run.call_args.args[0] == ['shutdown.exe', '/s', '/t', '30']
        run.return_value.returncode = 1116
        assert not router.route('cancel shutdown', 'live')['result']['success']
        assert run.call_args.args[0] == ['shutdown.exe', '/a']


def test_screen_question_uses_vision_before_web_research():
    router = NovaRouter.__new__(NovaRouter)
    router._handle_vision_task = Mock(return_value={'intent': 'vision_task'})
    router._handle_background_answer = Mock()
    assert router.route('meri screen pe kya hai?', 'live')['intent'] == 'vision_task'
    router._handle_background_answer.assert_not_called()


def test_spoken_battery_followup_reads_windows_before_research():
    from modules.desktop_plugins import battery_status_request, research_question
    router = NovaRouter.__new__(NovaRouter)
    command = 'Battery status kya hai hamaara abhi'
    with patch('psutil.sensors_battery', return_value=Mock(percent=42, power_plugged=False)):
        result = router.route(command, 'wake')
    assert result['action'] == 'battery_status' and result['result']['percent'] == 42
    assert not research_question(command)
    assert battery_status_request('मेरे लैपटॉप की बैटरी कितनी बची है?')
    assert not battery_status_request('बैटरी क्या है?')
    assert not battery_status_request('lithium battery kya hai')
    assert not battery_status_request('mere phone ki battery kitni hai')


def test_hinglish_file_selection_memory_and_bookmark(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    for name in ('Goa beach.jpg', 'Goa trip.png', 'Goa plan.txt'):
        (tmp_path / name).touch()
    router = NovaRouter.__new__(NovaRouter)
    with patch('modules.desktop_plugins.locations', return_value=[tmp_path]), patch('os.startfile') as opened:
        result = router.route('mere laptop mein Goa ki photo dhoondo', 'photos')
        assert len(result['result']['matches']) == 2
        assert not opened.called
        assert local_files('doosri wali dikhao','other',None) is None
        chosen = router.route('doosri wali dikhao','photos')['result']['path']
        opened.assert_not_called()
        assert router.route('doosri wali kholo','photos')['result']['path'] == chosen
        assert opened.call_args.args == (chosen,)
        assert router.route('ye photo yaad rakho','photos')['result']['success']
        assert router.route('meri yaad rakhi photo dikhao','new-wake')['result']['path'] == chosen


def test_plan_stops_after_failed_launch():
    router = NovaRouter.__new__(NovaRouter)
    router._handle_open_app = Mock(return_value={'result':{'success':False},'speak':'App missing'})
    result = router.route('Notepad app kholo phir Notepad mein buttons batao','plan')
    assert result['action'] == 'desktop_plan'
    assert not result['result']['success']
    assert len(result['result']['steps']) == 1


def test_search_with_no_browser_context_uses_background_research():
    router = NovaRouter.__new__(NovaRouter)
    router._handle_background_answer = Mock(return_value={'action':'background_research'})
    assert router.route('semiconductor schemes search karo','fresh-research')['action']=='background_research'

def test_missing_name_and_hindi_selection(tmp_path):
    router=NovaRouter.__new__(NovaRouter)
    (tmp_path / 'Goa sunset.png').touch()
    with patch('modules.desktop_plugins.locations',return_value=[tmp_path]), patch('modules.desktop_plugins.indexed_names',return_value=[]), patch('os.startfile') as opened:
        assert not router.route('मेरे लैपटॉप में फोटो ढूंढो','hi-followup')['result']['success']
        assert router.route('Goa','hi-followup')['result']['success']
        opened.assert_not_called()
