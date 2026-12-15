"""Exercise registered tools against local fixtures, without external accounts."""
import hashlib
import json
import subprocess
import sqlite3
from pathlib import Path
from uuid import uuid4

import pytest

from modules.agent_registry import AgentAssignmentPacket, get_agent_registry


@pytest.fixture(autouse=True, scope='module')
def local_agent_databases(tmp_path_factory):
    directory = tmp_path_factory.mktemp('agent-databases')
    connect = sqlite3.connect
    backend = Path(__file__).resolve().parent

    def isolated_connect(database, *args, **kwargs):
        path = Path(database)
        if path.parent == backend and path.match('nova_*.db'):
            database = directory / path.name
        return connect(database, *args, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sqlite3, 'connect', isolated_connect)
        yield


def dispatch(name, goal, **context):
    key = uuid4().hex
    packet = AgentAssignmentPacket(key, key, goal, goal, context=context, timeout=30)
    result = get_agent_registry().dispatch_to_agent(name, packet)
    assert result.get('success') is True, (result.get('status'), result.get('error'), result.get('errors'))
    assert result.get('task_id', key) == key
    return result


@pytest.mark.parametrize('name,model', [('image_agent', 'synthetic-pattern-engine'),
                                        ('video_media_agent', 'synthetic-timeline-renderer')])
def test_media_render(name, model, tmp_path):
    result = dispatch(name, 'Create a 2 second local test pattern ' + name,
                      output_directory=str(tmp_path), filename='sample', provider='local', model=model,
                      duration=2, frame_rate=8, aspect_ratio='1:1')
    artifact, = result['artifacts']
    target = Path(artifact['file_path'])
    assert target.parent == tmp_path and target.stem.startswith('sample')
    assert target.suffix.lower() == ('.png' if name == 'image_agent' else '.mp4')
    assert target.stat().st_size > 500
    assert hashlib.sha256(target.read_bytes()).hexdigest() == artifact['sha256_hash']
    if name == 'video_media_agent':
        probe = subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-show_format',
                                         '-of', 'json', str(target)])
        metadata = json.loads(probe)
        assert 'mp4' in metadata['format']['format_name']
        assert float(metadata['format']['duration']) == pytest.approx(2, abs=0.15)
        assert {stream['codec_type'] for stream in metadata['streams']} == {'audio', 'video'}


def test_calculation():
    result = dispatch('finance_agent', 'Calculate gross margin for a sample shop',
                      inputs={'revenue': 100, 'cogs': 60})
    assert result['metrics'][0]['result'] == pytest.approx(0.4)


def test_undefined_margin_is_not_a_success():
    key = uuid4().hex
    packet = AgentAssignmentPacket(key, key, 'Calculate gross margin', 'Verify zero revenue',
                                   context={'revenue': 0, 'cogs': 5})
    result = get_agent_registry().dispatch_to_agent('finance_agent', packet)
    assert not result['success'] and 'Zero revenue' in result['error']


def test_local_release_preflight(tmp_path):
    artifact = tmp_path / 'release.txt'
    artifact.write_bytes(b'local fixture')
    result = dispatch('devops_deployment_agent', 'Verify the local release artifact',
                      artifact_path=str(artifact), action='verify_artifact')
    assert not result['deployed']
    assert result['evidence']['sha256'] == hashlib.sha256(b'local fixture').hexdigest()


def test_draft():
    result = dispatch('communications_agent', 'Draft email for local review', channel='EMAIL',
                      action='draft', recipient='test@example.invalid', body='Local test')
    assert result['delivery_state'] == 'NOT_SENT'
    assert result['final_result']['body'] == 'Local test'


def test_security(tmp_path):
    result = dispatch('security_agent', 'Evaluate reading a local test file',
                      tool='read_file', path=str(tmp_path / 'sample.txt'))
    assert result['decision'] in ('ALLOW', 'ALLOW_WITH_MONITORING')


def test_developer(tmp_path):
    (tmp_path / 'sample.test.cjs').write_text(
        "require('node:test')('sum', () => require('node:assert').equal(1 + 1, 2))")
    result = dispatch('developer_agent', 'Run tests for the sample project',
                      workspace=str(tmp_path), task_type='test', test_command='node --test sample.test.cjs')
    assert result['tests_run'][0]['passed'] == 1


@pytest.mark.parametrize('name', ['os_agent', 'os_system_agent'])
def test_os_folder(name, tmp_path, monkeypatch):
    def offline():
        raise RuntimeError('Offline test')
    monkeypatch.setattr('modules.brain.get_brain', offline)
    folder = tmp_path / name
    dispatch(name, f'Create folder {folder}', tool='create_directory', path=str(folder))
    assert folder.is_dir()


def test_research_with_offline_index(monkeypatch):
    from modules.agents import research
    monkeypatch.delenv('GROQ_API_KEY', raising=False)
    monkeypatch.setattr('modules.model_router.get_model_router', lambda: None)
    monkeypatch.setattr(research.MultiStrategySearcher, 'search', lambda *args, **kwargs: [
        {'title': 'Python documentation', 'url': 'https://docs.python.org/3/',
         'body': 'Python is a programming language.'}])
    monkeypatch.setattr(research.PageContentExtractor, 'extract', lambda *args, **kwargs: 'Python documentation')
    result = dispatch('research_agent', 'What is Python?', spoken_answer=True)
    assert result['evidence_count'] == 1 and result['sources'][0]['domain'] == 'docs.python.org'


def test_browser_local_page(tmp_path, monkeypatch):
    from playwright.sync_api import sync_playwright
    from modules.agents import web_browsing
    local = tmp_path / 'index.html'
    local.write_text('<title>Nova local fixture</title>')
    agent = web_browsing.WebBrowsingAgent(web_browsing.WebBrowsingDB(str(tmp_path / 'web.db')))
    monkeypatch.setattr(web_browsing, 'get_web_browsing_agent', lambda: agent)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True, timeout=12000)
        try:
            page = browser.new_page()
            agent.engine._active_page = page
            result = dispatch('web_browsing_agent', 'Navigate to the local sample page',
                              target_url=local.as_uri(), action_type='navigate')
            assert page.title() == 'Nova local fixture'
            assert result['evidence']['url'] == local.as_uri()
        finally:
            browser.close()
