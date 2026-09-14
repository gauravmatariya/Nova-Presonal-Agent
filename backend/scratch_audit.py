import sys
sys.stdout.reconfigure(encoding='utf-8')
with open('backend/modules/automation.py', 'r', encoding='utf-8') as f:
    for i, line in enumerate(f):
        if line.strip().startswith('class ') or (line.strip().startswith('def ') and not line.startswith(' ')):
            print(f"{i+1}: {line.strip()}")
