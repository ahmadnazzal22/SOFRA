import os, re

fname = r'c:\tmp\runtime_final.txt'
with open(fname, 'r', encoding='utf-16le') as f:
    c = f.read()

s = re.search(r'SUMMARY total=(\d+) pass=(\d+) fail=(\d+)', c)
if s:
    print('Summary:', s.group(1), s.group(2), s.group(3))
else:
    print('No summary found')

# Find all PASS/FAIL test lines
m = re.findall(r'(PASS|FAIL) (M-\d+|H-\d+[^\n]*)', c)
print('\nAll tests:')
for x in m:
    print(f'  {x[0]} {x[1].strip()[:80]}')

# Specifically check H-04 tests
print('\nH-04 tests:')
h04 = [x for x in m if x[1].startswith('H-04')]
for x in h04:
    print(f'  {x[0]} {x[1].strip()[:80]}')

# Specifically check M-22 tests
print('\nM-22 tests:')
m22 = [x for x in m if x[1].startswith('M-22')]
for x in m22:
    print(f'  {x[0]} {x[1].strip()[:80]}')

# Specifically check H-05 tests
print('\nH-05 tests:')
h05 = [x for x in m if x[1].startswith('H-05')]
for x in h05:
    print(f'  {x[0]} {x[1].strip()[:80]}')

# Specifically check H-06 tests
print('\nH-06 tests:')
h06 = [x for x in m if x[1].startswith('H-06')]
for x in h06:
    print(f'  {x[0]} {x[1].strip()[:80]}')