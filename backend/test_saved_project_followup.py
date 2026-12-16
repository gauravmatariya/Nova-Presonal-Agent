from unittest.mock import patch

from modules.nova_project_memory import ProjectMemoryStore, ProjectRecord
from modules.project_followup import simple_folder, stylesheet_request
from modules.nova_multitask_engine import decompose_multi_goal


def test_legacy_project_memory_import_is_repeatable_and_preserves_current_records(tmp_path, monkeypatch):
    from modules.memory import migrate_memory_table
    old = str(tmp_path / 'old.db')
    new = str(tmp_path / 'new.db')
    prior = ProjectRecord(name='Coffee', workspace_path=str(tmp_path / 'Coffee'))
    ProjectMemoryStore(old).save(prior)
    ProjectMemoryStore(new)
    # An authenticated profile must never import a shared installation's data.
    monkeypatch.setenv('NOVA_USER_DATA', str(tmp_path))
    migrate_memory_table(new, old, 'nova_projects')
    import sqlite3
    with sqlite3.connect(new) as conn:
        assert conn.execute('SELECT name FROM nova_projects').fetchall() == []
    # Only the legacy standalone flow should import this test database.
    monkeypatch.delenv('NOVA_USER_DATA')
    migrate_memory_table(new, old, 'nova_projects')
    with sqlite3.connect(new) as conn:
        assert conn.execute('SELECT name FROM nova_projects').fetchone()[0] == 'Coffee'
        conn.execute("UPDATE nova_projects SET name='Updated Coffee'")
    migrate_memory_table(new, old, 'nova_projects')
    with sqlite3.connect(new) as conn:
        assert conn.execute('SELECT name FROM nova_projects').fetchall() == [('Updated Coffee',)]


def test_unnamed_folder_waits_for_name():
    with patch('modules.nova_workspace_agent.get_workspace_agent') as agent:
        assert not simple_folder('desktop par ek folder banao', 'live')['result']['success']
        agent.assert_not_called()


def test_folder_and_its_website_are_one_job():
    request = 'Ek folder banao aur usme coffee ki website banao aur uski CSS likho'
    assert decompose_multi_goal(request) == [request]
    design = 'Existing coffee website mein photo add karo, with alt text and responsive styling. Preserve menu, content, JavaScript and tests.'
    assert decompose_multi_goal(design) == [design]


def test_one_site_plan_and_developer_rejects_second_package(tmp_path):
    from modules.nova_goal_planner import _rule_based_plan
    from modules.agents.coding import DeveloperAgent, DevTaskContract
    tasks = _rule_based_plan('Ek folder banao aur usme coffee ki website banao', str(tmp_path))
    assert [t['params']['path'] for t in tasks if t['tool'] == 'create_directory'] == [str(tmp_path)]
    developer, = [t['params'] for t in tasks if t['tool'] == 'develop_project']
    assert developer['single_site_root']
    contract = DevTaskContract(task_id='test', workspace=developer['workspace'], current_state=developer)
    agent = DeveloperAgent.__new__(DeveloperAgent)
    good = [{'file': 'package.json'}, {'file': 'assets/theme.css'}]
    assert agent._risk_check(contract, {'changes': good}, {})['ok']
    assert agent._risk_check(contract, {'changes': good + [{'file': 'copy/package.json'}]}, {})['blocking']


def test_coffee_stylesheet_recalled_in_new_session(tmp_path):
    root = tmp_path / 'Coffee'
    root.mkdir()
    assets = root / 'assets'
    assets.mkdir()
    css = assets / 'theme.css'
    css.write_text('body {color: red}')
    html = root / 'index.html'
    original = '<link rel="stylesheet" href="assets/theme.css">'
    html.write_text(original)
    database = str(tmp_path / 'history.db')
    ProjectMemoryStore(database).save(ProjectRecord(name='Coffee', workspace_path=str(root), session_id='yesterday'))
    with patch('modules.nova_project_memory.get_project_memory_store', return_value=ProjectMemoryStore(database)), patch('modules.agents.coding.DevModelRouter.complete', return_value='{"css":"body {color: blue}"}') as model:
        response = stylesheet_request('Nova wo kal tum ne wo website banai thi na coffe ki uski css file dekho aur usko rewrite karo', 'today', None)
    assert response['result'] == {'success': True, 'verified': True, 'message': response['speak'], 'path': str(css)}
    model.assert_called_once()
    assert css.read_text() == 'body {color: blue}'
    assert html.read_text() == original
    assert set(root.rglob('*')) == {assets, css, html}

    reopened = ProjectMemoryStore(database)
    with patch('modules.nova_project_memory.get_project_memory_store', return_value=reopened):
        followup = stylesheet_request('Isi website ki CSS dekho animation ke liye', 'yesterday', None)
    assert followup['result'] == {'success': True, 'verified': True, 'message': followup['speak'], 'path': str(css)}


def test_new_session_reuses_selected_project_for_later_style_edit(tmp_path):
    database = str(tmp_path / 'recall.db')
    store = ProjectMemoryStore(database)
    for folder, goal in [('SiteA', 'Coffee shop website banao'), ('SiteB', 'Bakery website banao')]:
        root = tmp_path / folder
        root.mkdir()
        (root / 'theme.css').write_text('body {color:red}')
        store.save(ProjectRecord(name=folder, workspace_path=str(root), session_id='old',
                                 requirements=[goal]))
    with patch('modules.nova_project_memory.get_project_memory_store', return_value=store):
        result = stylesheet_request('Kal ki coffee website ki CSS dekho', 'new', None)
        assert result['result']['path'] == str(tmp_path / 'SiteA' / 'theme.css')
    reopened = ProjectMemoryStore(database)
    assert reopened.get_active_for_session('old').name == 'SiteB'
    assert reopened.get_active_for_session('new').name == 'SiteA'
    with patch('modules.nova_project_memory.get_project_memory_store', return_value=reopened), patch(
        'modules.agents.coding.DevModelRouter.complete', return_value='{"css":"body {color:blue}"}'
    ):
        result = stylesheet_request('Isi website ki CSS mein blue color add karo', 'new', None)
        assert result['result']['success']
        assert (tmp_path / 'SiteA' / 'theme.css').read_text() == 'body {color:blue}'
        assert (tmp_path / 'SiteB' / 'theme.css').read_text() == 'body {color:red}'


def test_kal_wali_css_improve_works_on_nextjs_and_isolates_users(tmp_path, monkeypatch):
    root_a = tmp_path / 'UserA_NextStore'
    (root_a / 'src' / 'app').mkdir(parents=True)
    css_a = root_a / 'src' / 'app' / 'globals.css'
    css_a.write_text('body { background: #fff; }')
    (root_a / 'package.json').write_text('{"dependencies":{"next":"15.0.0"}}')

    root_b = tmp_path / 'UserB_PrivateStore'
    (root_b / 'src' / 'app').mkdir(parents=True)
    css_b = root_b / 'src' / 'app' / 'globals.css'
    css_b.write_text('body { background: #000; }')
    (root_b / 'package.json').write_text('{"dependencies":{"next":"15.0.0"}}')

    db = str(tmp_path / 'iso.db')
    store = ProjectMemoryStore(db)
    store.save(ProjectRecord(name='UserAStore', workspace_path=str(root_a), session_id='sa', owner_id='user_a'))
    store.save(ProjectRecord(name='UserBStore', workspace_path=str(root_b), session_id='sb', owner_id='user_b'))

    monkeypatch.setenv('NOVA_USER_ID', 'user_a')
    with patch('modules.nova_project_memory.get_project_memory_store', return_value=store), patch(
        'modules.agents.coding.DevModelRouter.complete', return_value='{"css":"body { background: #111; color: #f8fafc; }"}'
    ):
        res = stylesheet_request('kal wali website ki CSS improve karo', 'new-session-a', None)
    assert res['result']['success'] is True
    assert res['result']['path'] == str(css_a)
    assert '#111' in css_a.read_text()
    assert '#000' in css_b.read_text()


def test_kal_wali_css_skips_empty_failed_project_folder(tmp_path):
    valid_root = tmp_path / 'ecommerce'
    valid_root.mkdir()
    css = valid_root / 'styles.css'
    css.write_text('body { background: #fff; }')
    (valid_root / 'index.html').write_text('<link rel="stylesheet" href="styles.css">')

    empty_root = tmp_path / 'ECommerceApp'
    empty_root.mkdir()

    db = str(tmp_path / 'skip_empty.db')
    store = ProjectMemoryStore(db)
    store.save(ProjectRecord(name='ecommerce', workspace_path=str(valid_root), session_id='s1'))
    store.save(ProjectRecord(name='ECommerceApp', workspace_path=str(empty_root), session_id='s1'))

    with patch('modules.nova_project_memory.get_project_memory_store', return_value=store), patch(
        'modules.agents.coding.DevModelRouter.complete', return_value='{"css":"body { background: #222; }"}'
    ):
        res = stylesheet_request('kal wali website ki CSS improve karo', 's1', None)
    assert res['result']['success'] is True
    assert res['result']['path'] == str(css)
    assert '#222' in css.read_text()
