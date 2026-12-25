import pathlib
p = pathlib.Path('backend/app/services/ollama_assistant_adapter.py')
lines = p.read_text(encoding='utf-8').splitlines(keepends=True)
out = []
i = 0
while i < len(lines):
    line = lines[i]
    # Broken line 1: ends with 'emoji.' then next line is '"' alone
    if line.rstrip('\r\n').endswith('emoji.') and i + 1 < len(lines) and lines[i+1].strip() == '"':
        out.append(line.rstrip('\r\n') + '\\n"\n')
        i += 2
        continue
    # Broken line 2: ends with '.' (Arabic, no quote) then next line is '"' alone, followed by Tools line
    if line.rstrip('\r\n').endswith('.') and i + 1 < len(lines) and lines[i+1].strip() == '"' and 'Tools and arguments' in ''.join(lines[i+1:i+3]):
        out.append(line.rstrip('\r\n') + '\\n"\n')
        i += 2
        continue
    out.append(line)
    i += 1
p.write_text(''.join(out), encoding='utf-8')
print('fixed', len(out))
