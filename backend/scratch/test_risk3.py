import sys
sys.path.insert(0, r'g:\Nova Presonal Agent\backend')
from modules.agents.prompt_creator import PromptCreatorAgent, RiskEngine
from modules.agent_registry import AgentAssignmentPacket

agent = PromptCreatorAgent()
p1 = agent.create_task_packet(AgentAssignmentPacket(
    task_id='t1', goal_id='g1', goal='Create folder at C:/tmp and file note.txt', subgoal='Create folder',
), 'os_system_agent')
ap = p1.to_agent_assignment_packet()
corpus = ap.goal + ' ' + ap.subgoal + ' ' + ' '.join(ap.constraints) + ' ' + str(ap.context)
print('Risk of transformed packet:', RiskEngine.evaluate_risk(corpus, ap.context))
for pat in RiskEngine._PRIVILEGED_PATTERNS:
    m = pat.search(corpus)
    if m:
        print('Matched privileged pattern:', pat.pattern, '->', repr(m.group(0)))
