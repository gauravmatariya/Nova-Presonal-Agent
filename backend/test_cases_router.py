from dotenv import load_dotenv
load_dotenv('g:/Nova Presonal Agent/backend/.env', override=True)
from modules.nova_router import NovaRouter, _is_creation_or_goal_intent

router = NovaRouter()

test_cases = [
    'Desktop par CD folder banao',
    'CD naam ka folder banao, usko VS Code me open karo aur usme calculator banane ka code likho',
    'Calculator kholo',
    'Python me calculator ka code banao',
    'YouTube kholo',
    'CD folder banao, VS Code me kholo aur calculator code likho',
    'Calculator ka code VS Code me likho',
    'calculator banane ka code likho',
    'calculator kaise banate hain samjhao'
]

for tc in test_cases:
    res = router.route(tc)
    intent = res.get('intent')
    action = res.get('action')
    target = res.get('target')
    print(f'INPUT: "{tc}"')
    print(f'  -> INTENT: {intent}, ACTION: {action}, TARGET: {target}')
