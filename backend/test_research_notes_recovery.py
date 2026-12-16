from unittest.mock import patch, Mock
from modules.nova_goal_planner import NovaGoalPlanner, _rule_based_plan
from modules.agents.research import VerifiedResearchPacket
from modules.nova_orchestrator import ToolDispatcher


def test_off_topic_provider_results_fall_through_to_relevant_sources():
    from modules.agents.research import MultiStrategySearcher
    search = MultiStrategySearcher()
    unrelated = {'title': 'Outlook email configuration', 'body': 'Account definition', 'url': 'https://example.org/mail'}
    relevant = {'title': 'Semiconductors', 'body': 'Electronic materials', 'url': 'https://example.org/chips'}
    with patch.object(search, '_brave', return_value=[unrelated]), patch.object(search, '_searxng', return_value=[relevant]):
        assert search.search('semiconductor definition') == [relevant]

REQUEST = 'muje semiconducter me start up karna hai india me kya sceem cost lagega puri reserch karo or note me write kardo'

def test_research_notes_delegates_and_writes_actual_agent_output():
    with patch('modules.nova_goal_planner._call_groq') as model:
        graph = NovaGoalPlanner().plan(REQUEST)
    model.assert_not_called()
    nodes = list(graph.nodes.values())
    assert [n.tool for n in nodes] == ['research_report', 'write_file', 'open_note']
    assert nodes[0].agent_id == 'research_agent'
    assert nodes[1].dependencies == [nodes[0].task_id]
    resolved = ToolDispatcher()._resolve_params(nodes[1].params, {'task_results': {nodes[0].task_id: {'output': 'Actual sourced research'}}})
    assert resolved['content'] == 'Actual sourced research'
    assert 'AutoTestProject' not in str(graph.to_dict())
    assert not set(graph.nodes).intersection(NovaGoalPlanner().plan(REQUEST).nodes)

def test_unknown_goal_does_not_create_unrelated_python_project():
    assert _rule_based_plan('Compare two business opportunities for me') == []

def test_saved_research_keeps_findings_uncertainties_and_source_links():
    packet = VerifiedResearchPacket('t','g','Objective','Summary',key_findings=['Finding'],
        uncertainty=['Cost remains unverified'], sources=[{'title':'Official source','url':'https://example.gov/report'}])
    note = packet.to_saved_note()
    assert all(text in note for text in ('Finding','Cost remains unverified','https://example.gov/report'))

def test_provider_cooldown_retries_same_request_once():
    from modules.model_router import CentralModelRouter, ModelDescriptor
    router = CentralModelRouter.__new__(CentralModelRouter)
    limited = Mock(status_code=429, headers={'retry-after': '2'}, text='Rate limit reached')
    ready = Mock(status_code=200)
    ready.json.return_value = {'choices': [{'message': {'content': '{"summary":"ready"}'}}]}
    model = ModelDescriptor(provider='groq', model_id='test-model', display_name='Test')
    with patch.dict('os.environ', {'GROQ_API_KEY':'test-key'}), \
         patch('requests.post', side_effect=[limited, ready]) as post, \
         patch('modules.model_router.time.sleep') as sleep:
        result = router._invoke_provider(model, [{'role':'user','content':'test'}], 'system', 10, max_tokens=900)
    sleep.assert_called_once_with(2.0)
    assert post.call_count == 2
    assert post.call_args_list[0].kwargs['json'] == post.call_args_list[1].kwargs['json']
    assert not result.error
def test_freshness_uses_real_publication_dates():
    from datetime import date
    from modules.agents.research import EvidenceItem, EvidenceScorer, publication_day
    ev = EvidenceItem('id', 'query', 'A proposal', 'Plans for 2029', 'https://example.org', 'example.org')
    scorer = EvidenceScorer()
    assert scorer._freshness(ev) == 0.45
    assert publication_day('2099-01-01') == ''
    ev.published = date.today().isoformat()
    assert scorer._freshness(ev) == 1




def test_search_keeps_output_format_out_of_the_topic():
    from modules.agents.research import ResearchQueryPlanner
    plan = ResearchQueryPlanner().plan_queries
    request = 'explain recursion in two short sentences with one example'
    assert plan(request, {'spoken_answer': True}) == ['recursion definition']
    assert plan('explain voting in India', {'spoken_answer': True}) == ['voting in India definition']
