with open('cwEnergyModular/tools/run_gate_p44.py', 'r', encoding='utf-8') as f:
    content = f.read()

# Fix the remaining 12-space indentation for "budget_base_w"
old = '''        "baseline": b,
                "budget_base_w": budget_w,'''

new = '''        "baseline": b,
        "budget_base_w": budget_w,'''

if old in content:
    content = content.replace(old, new)
    with open('cwEnergyModular/tools/run_gate_p44.py', 'w', encoding='utf-8') as f:
        f.write(content)
    print('Fixed budget_base_w!')
else:
    print('Pattern not found - searching...')
    import re
    matches = list(re.finditer(r'^( {12})"budget_base_w"', content, re.MULTILINE))
    for m in matches:
        print(f'Found at {m.start()}: {repr(content[m.start():m.start()+50])}')