from unittest.mock import Mock, patch
from modules.nova_goal_planner import NovaGoalPlanner
from modules.agents.coding import DevTaskResult, DevTaskContract, DeveloperAgent, CommandExecutor, TestRunner as DevTestRunner, BuildRunner
from modules.agents.testing_qa import TestingQAAgent, QATaskContract
from modules.agents.testing_qa_db import TestingQADB


def test_website_plan_delegates_code_then_qa_instead_of_writing_stub():
    with patch('modules.nova_goal_planner._call_groq') as planner_llm:
        graph = NovaGoalPlanner().plan('Build an e-commerce website named RecoveryPlanTest')
    planner_llm.assert_not_called()
    nodes = {n.tool:n for n in graph.nodes.values()}
    assert nodes['develop_project'].agent_id == 'developer_agent'
    assert nodes['qa_project'].agent_id == 'testing_qa_agent'
    assert nodes['qa_project'].dependencies == [nodes['develop_project'].task_id]
    assert 'preview_project' not in nodes
    assert nodes['verify_path'].dependencies == [nodes['qa_project'].task_id]
    assert not any(n.tool == 'write_file' for n in graph.nodes.values())
    assert nodes['develop_project'].params['test_command'] == 'npm test'
    second = NovaGoalPlanner().plan('Build an e-commerce website named RecoveryPlanTest and show a preview')
    assert any(n.tool == 'preview_project' for n in second.nodes.values())
    assert not set(graph.nodes).intersection(second.nodes)


def test_developer_missing_workspace_fails_before_discovery():
    agent = DeveloperAgent.__new__(DeveloperAgent)
    agent._db, agent._discovery = Mock(), Mock()
    result = agent._run_pipeline(DevTaskContract(task_id='missing', objective='Build website'))
    assert result.status == 'FAILED'
    assert 'workspace' in result.error
    agent._discovery.discover.assert_not_called()


def test_browser_words_in_website_requirements_do_not_authorize_preview(tmp_path):
    planner = NovaGoalPlanner()
    for command in ('coffee website banao, menu mein prices dikhao',
                    'Build a coffee website and show a menu',
                    'Build a coffee website with a preview button, browser mat kholo'):
        nodes = {n.tool:n for n in planner.plan(command,str(tmp_path)).nodes.values()}
        assert 'preview_project' not in nodes
        assert nodes['verify_path'].dependencies == [nodes['qa_project'].task_id]


def test_existing_website_run_uses_build_without_regeneration():
    with patch('modules.nova_goal_planner._call_groq') as llm:
        graph = NovaGoalPlanner().plan('Run existing website named RecoveryPlanTest')
    llm.assert_not_called()
    assert next(n for n in graph.nodes.values() if n.tool == 'develop_project').params['task_type'] == 'build'


def test_project_dispatch_creates_directory_and_checks_real_preview(tmp_path):
    from modules.nova_orchestrator import ToolDispatcher, TaskNode
    dispatcher = ToolDispatcher()
    dispatcher._get_engine = Mock()
    root = tmp_path / 'project'
    result = dispatcher.dispatch(TaskNode(task_id='folder', description='Create project folder', tool='create_directory', params={'path':str(root)}), {})
    assert result['success'] and root.is_dir()
    (root / 'index.html').write_text('<title>Test</title><body>Store</body>')
    browser = Mock()
    browser.open_tab.return_value = {'success':True}
    browser._active_page.evaluate.return_value = {'url':(root/'index.html').as_uri(), 'ready':'complete', 'text':10}
    with patch('modules.browser_agent.get_browser_agent', return_value=browser):
        result = dispatcher.dispatch(TaskNode(task_id='preview', description='Preview project', tool='preview_project', agent_id='action_engine', params={'workspace':str(root)}), {})
    assert result['success']


def test_rejected_prompt_packet_never_reaches_worker():
    import threading
    from modules.agent_registry import AgentRegistry, AgentAssignmentPacket, AgentStatus
    registry = AgentRegistry.__new__(AgentRegistry)
    registry._lock = threading.RLock()
    agent = Mock(availability=True, status=AgentStatus.ONLINE)
    registry.get_agent = Mock(return_value=agent)
    packet = AgentAssignmentPacket(task_id='t', goal_id='g', goal='Build website', subgoal='Implement')
    rejected = AgentAssignmentPacket(task_id='t', goal_id='g', goal='Build website', subgoal='Implement',
        context={'rejection_status':'DUPLICATE_DETECTED', 'rejection_reason':'Duplicate packet'})
    with patch('modules.agent_registry.get_prompt_creator_bridge') as bridge:
        bridge.return_value.transform_task_packet.return_value = rejected
        result = registry.dispatch_to_agent('developer_agent', packet)
    assert not result['success']
    agent.adapter.assert_not_called()


def test_developer_result_has_explicit_truthful_success():
    assert DevTaskResult(task_id='t', status='SUCCEEDED').to_dict()['success']
    assert not DevTaskResult(task_id='t', status='SUCCEEDED', failures=['build failed']).to_dict()['success']
    assert not DevTaskResult(task_id='t', status='FAILED').to_dict()['success']


def test_developer_recovers_inspection_only_plan_without_reading_outside_project(tmp_path):
    import json
    root = tmp_path / 'project'
    root.mkdir()
    (root / 'app.js').write_text('actual source')
    (tmp_path / 'private.txt').write_text('outside source')
    agent = DeveloperAgent.__new__(DeveloperAgent)
    agent._llm, agent._editor, agent._search = Mock(), Mock(), Mock()
    agent._is_cancelled = Mock(return_value=False)
    agent._editor.read_file.return_value = ('actual source', 'hash')
    agent._llm.complete.side_effect = [
        json.dumps({'changes': [], 'files_to_read': ['app.js', '../private.txt']}),
        json.dumps({'changes': [{'file':'app.js', 'action':'modify', 'new_code':'fixed'}]})]
    result = agent._plan_implementation(DevTaskContract(task_id='t', workspace=str(root), objective='Fix app'), {}, {}, {})
    assert result['changes'][0]['new_code'] == 'fixed'
    assert agent._llm.complete.call_count == 2
    assert 'No executable changes' in agent._llm.complete.call_args.args[1]
    assert all('private.txt' not in c.args[0] for c in agent._editor.read_file.call_args_list)


def test_developer_empty_plan_recovery_is_bounded(tmp_path):
    agent = DeveloperAgent.__new__(DeveloperAgent)
    agent._llm, agent._editor, agent._search = Mock(), Mock(), Mock()
    agent._is_cancelled = Mock(return_value=False)
    agent._llm.complete.return_value = '{"changes": []}'
    result = agent._plan_implementation(DevTaskContract(task_id='t', workspace=str(tmp_path)), {}, {}, {})
    assert not result['changes']
    assert agent._llm.complete.call_count == 2


def test_developer_command_keeps_cwd_and_real_tool_failure(tmp_path):
    result = Mock(success=False, stdout='actual output', stderr='test failed', error='', exit_code=2, duration_ms=3)
    with patch('modules.os_command_engine.CMDEngine.run', return_value=result) as run:
        output = CommandExecutor().run('npm test', cwd=str(tmp_path))
    assert run.call_args.kwargs['cwd'] == str(tmp_path)
    assert output['returncode'] == 2
    assert output['stdout'] == 'actual output'
    assert not output['success']


def test_empty_test_run_cannot_report_success():
    executor = Mock()
    executor.run.return_value = {'returncode':0, 'stdout':'# tests 0\n# pass 0\n# fail 0'}
    assert not DevTestRunner(executor).run_tests('npm test', '.', 't')['success']
    executor.run.return_value['stdout'] = '# tests 4\n# pass 4\n# fail 0'
    assert DevTestRunner(executor).run_tests('npm test', '.', 't')['success']


def test_provider_fallback_rejects_semantically_empty_success():
    from modules.model_router import CentralModelRouter, ModelDescriptor, NormalizedModelResponse, RouterErrorCode
    router = CentralModelRouter.__new__(CentralModelRouter)
    first = ModelDescriptor('first', 'a', 'a')
    second = ModelDescriptor('second', 'b', 'b')
    router.select_route = Mock(return_value=(first, [second], RouterErrorCode.NONE))
    router.record_outcome = Mock()
    router._invoke_provider = Mock(side_effect=[
        NormalizedModelResponse(content='{"changes":[]}'),
        NormalizedModelResponse(content='{"changes":[{"file":"app.js"}]}')])
    def validate(content):
        import json
        if not json.loads(content)['changes']:
            raise ValueError('No executable changes')
    response = router.execute_agent_request('developer_agent', [], require_structured_output=True,
                                            response_validator=validate)
    assert 'app.js' in response.content
    assert router._invoke_provider.call_count == 2
    assert 'No executable changes' in response.fallback_history[0]


def test_project_verifier_reruns_checks_instead_of_trusting_worker(tmp_path):
    from modules.agents.task_verification import CodeVerifier
    (tmp_path / 'app.js').write_text('valid code')
    with patch('modules.agents.coding.CommandExecutor.run', return_value={'returncode':0}), \
         patch('modules.agents.coding.BuildRunner.run_build', return_value={'success':True}) as build, \
         patch('modules.agents.coding.TestRunner.run_tests', return_value={'success':False}) as tests:
        observed = CodeVerifier.verify_project(str(tmp_path), 'npm test', 'npm run build')
    assert observed['syntax_valid']
    assert observed['build_succeeds']
    assert not observed['behavior_verified']
    assert not observed['no_regression']
    assert build.call_count == tests.call_count == 1


def test_repair_does_not_treat_writing_a_fix_as_test_success(tmp_path):
    import json
    agent = DeveloperAgent.__new__(DeveloperAgent)
    agent._db, agent._editor, agent._llm, agent._test_runner = Mock(), Mock(), Mock(), Mock()
    agent._db.find_known_fix.return_value = {'fix_applied':'historical patch'}
    agent._editor.read_file.return_value = ('old', 'hash')
    agent._editor.write_file.return_value = {'success': True}
    agent._llm.complete.return_value = json.dumps({'fix':{'file':'app.js','new_code':'new'},'confidence':0.9})
    agent._test_runner.run_tests.return_value = {'success':False,'command':'npm test','stdout':'still failing'}
    result = agent._debug_loop(DevTaskContract(task_id='t',workspace=str(tmp_path)), {}, {},
        {'command':'npm test','stdout':'failed'}, 't', str(tmp_path))
    assert not result['resolved']
    assert result['attempts'] == 3
    assert agent._test_runner.run_tests.call_count == 3


def test_build_checks_its_own_exit_code(tmp_path):
    executor = Mock()
    executor.run.return_value = {'returncode':0, 'stdout':'Assets built'}
    assert BuildRunner(executor).run_build('npm run build', str(tmp_path), 't')['success']
    executor.run.return_value['returncode'] = 1
    assert not BuildRunner(executor).run_build('npm run build', str(tmp_path), 't')['success']


def test_node_directory_test_failure_recovers_without_model_or_weakened_tests(tmp_path):
    import json
    package = tmp_path / 'package.json'
    package.write_text(json.dumps({'scripts': {'test': 'node --test tests/'}}))
    agent = DeveloperAgent.__new__(DeveloperAgent)
    agent._db, agent._editor, agent._llm, agent._test_runner = Mock(), Mock(), Mock(), Mock()
    agent._editor.read_file.return_value = (package.read_text(), 'hash')
    agent._editor.write_file.return_value = {'success': True}
    agent._test_runner.run_tests.return_value = {'success': True, 'passed': 4}
    result = agent._debug_loop(DevTaskContract(task_id='t', workspace=str(tmp_path)), {}, {},
        {'command':'npm test', 'stderr':'MODULE_NOT_FOUND: Cannot find module tests'}, 't', str(tmp_path))
    assert result['resolved']
    assert json.loads(agent._editor.write_file.call_args.args[1])['scripts']['test'] == 'node --test'
    agent._llm.complete.assert_not_called()
    agent._test_runner.run_tests.assert_called_once()


def test_missing_project_cannot_run_in_default_directory(tmp_path):
    from modules.os_command_engine import CMDEngine
    with patch('modules.os_command_engine.subprocess.Popen') as spawn:
        result = CMDEngine().run('npm test', cwd=str(tmp_path/'missing'))
    assert not result.success
    spawn.assert_not_called()


def test_developer_rejects_writes_outside_assigned_project(tmp_path):
    agent = DeveloperAgent.__new__(DeveloperAgent)
    agent._db = Mock()
    agent._editor = Mock()
    result = agent._execute_edits(DevTaskContract(task_id='t', workspace=str(tmp_path)),
        {'changes':[{'action':'create', 'file':'../outside.txt', 'new_code':'bad'}]}, {}, 't')
    assert result['conflict']
    agent._editor.write_file.assert_not_called()


def test_qa_without_executable_tests_fails_without_echo_simulation(tmp_path):
    agent = TestingQAAgent(db=TestingQADB(str(tmp_path/'qa.db')))
    with patch('modules.agents.testing_qa.EnvironmentInspector.inspect', return_value={
        'os_name':'test', 'os_version':'test', 'python_version':'test', 'node_version':'test',
        'active_ports':[], 'git_commit':'', 'git_branch':''}), \
         patch('modules.agents.testing_qa.TestExecutionEngine.execute_command') as execute:
        result = agent.execute_contract(QATaskContract(task_id='qa', goal_id='g', objective='Verify cart', system_under_test=str(tmp_path)))
    execute.assert_not_called()
    assert result.final_verdict == 'FAIL'


def test_qa_decodes_real_node_test_output_as_utf8(tmp_path):
    from modules.agents.testing_qa import TestExecutionEngine
    script = tmp_path / 'encoding.cjs'
    script.write_text("process.stdout.write('\\u2139 pass 14\\n');", encoding='utf-8')
    result = TestExecutionEngine.execute_command(f'node "{script}"', cwd=str(tmp_path))
    assert result['exit_code'] == 0
    assert result['stdout'] == '\u2139 pass 14\n'


def test_named_website_resume_does_not_replay_creation_goal():
    from modules.nova_router import NovaRouter
    router = NovaRouter.__new__(NovaRouter)
    router._handle_task_resume = Mock(return_value={'intent':'task_resume'})
    with patch('modules.nova_conversation_engine.get_conversation_engine') as conversation:
        result = router._route('Website wala continue karo', session_id='project-session')
    conversation.assert_not_called()
    assert result['intent'] == 'task_resume'
    router._handle_task_resume.assert_called_once_with('Website wala continue karo', target_app='website', session_id='project-session')
