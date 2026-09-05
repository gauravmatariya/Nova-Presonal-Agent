import sys
sys.path.insert(0, r'g:\Nova Presonal Agent\backend')
from modules.agents.prompt_creator import RiskEngine

p = r'C:\Users\gaura\AppData\Local\Temp\pytest-of-gaura\pytest-14\test_10_real_nova_prompt_creat0\nova_prompt_created_dir'
goal = f"Create folder at '{p}' and create file at '{p}\\note.txt' with content 'Nova Verified'"
subgoal = 'Create directory and text file'
constraints = ['Do not touch outside directories']
raw_context = {
    'working_directory': r'C:\Users\gaura\AppData\Local\Temp\pytest-of-gaura\pytest-14\test_10_real_nova_prompt_creat0',
    'target_path': p,
    'file_path': f'{p}\\note.txt',
    'file_content': 'Nova Verified Physical Content',
}
corpus = f"{goal} {subgoal} {' '.join(constraints)} {raw_context}"
print('Risk:', RiskEngine.evaluate_risk(corpus, raw_context))
for pat in RiskEngine._PRIVILEGED_PATTERNS:
    m = pat.search(corpus)
    if m:
        print('Matched privileged pattern:', pat.pattern, '->', repr(m.group(0)))
for pat in RiskEngine._DESTRUCTIVE_PATTERNS:
    m = pat.search(corpus)
    if m:
        print('Matched destructive pattern:', pat.pattern, '->', repr(m.group(0)))
