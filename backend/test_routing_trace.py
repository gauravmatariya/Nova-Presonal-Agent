"""
Deep diagnostic: trace exactly which path each command takes
"""
import sys, os
sys.stdout.reconfigure(encoding='utf-8', errors='replace') if hasattr(sys.stdout, 'reconfigure') else None
sys.path.insert(0, os.path.dirname(__file__))
os.chdir(os.path.dirname(__file__))

try:
    from dotenv import load_dotenv
    load_dotenv('.env', override=True)
except: pass

from modules.nova_router import NovaRouter, _is_creation_or_goal_intent, _is_multi_step

r = NovaRouter()

commands = [
    "YouTube kholo",
    "youtube kholo",
    "YouTube open karo",
    "Open YouTube",
    "youtube",
    "Notepad kholo",
    "Bluetooth on karo",
    "Jethalal funny episodes search karo",
    "pause",
    "volume kam karo",
    "Desktop par Notes folder banao",
    "Pehla wala kholo",
]

print("=== COMMAND ROUTING TRACE ===")
print()

for cmd in commands:
    is_create = _is_creation_or_goal_intent(cmd)
    is_multi = _is_multi_step(cmd)
    
    try:
        result = r.route(cmd, session_id='trace_test')
        intent = result.get('intent')
        action = result.get('action')
        speak = (result.get('speak') or '')[:80]
        res = result.get('result') or {}
        success = res.get('success', 'N/A')
    except Exception as e:
        intent = f'ERROR: {e}'
        action = ''
        speak = ''
        success = 'ERROR'
    
    if intent in ('os_task', 'web_task', 'system_control_task', 'system_power_task'):
        status = "PASS"
    elif intent == 'multi_step':
        status = "MULTI"
    else:
        status = "CHAT"
    
    print(f"{status} CMD: '{cmd}'")
    print(f"   is_creation={is_create} is_multi={is_multi}")
    print(f"   -> intent={intent} action={action} success={success}")
    if speak:
        print(f"   speak: {speak}")
    print()
