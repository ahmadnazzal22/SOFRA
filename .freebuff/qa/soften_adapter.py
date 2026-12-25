import pathlib
p = pathlib.Path('backend/app/services/ollama_assistant_adapter.py')
s = p.read_text(encoding='utf-8')
old = '''        tool_guidance = (
            "Return one JSON object only: `action` (tool|reply), `tool_name`, "
            "`arguments`, `text`. Decide in this order: (1) if the customer names "
            "a dish or food category and no tool result for it is already in the "
            "conversation, you MUST set action=tool, tool_name=search_catalog, "
            "arguments={\\"query\\": \\"<the customer's own words for the dish, in "
            "their original Arabic; never translate it>\\", \\"browse\\": false}, text=\\"\\". "
            "Do not reply in text about that dish before the search. (2) Set "
            "action=reply, tool_name=none, arguments={} only for a greeting, a "
            "clarification question, or an answer based on a tool result already "
            "in the conversation. For a tool call put only the listed argument "
            "names in arguments and set text to an empty string. "
            "Never use search_restaurants for a dish; "
            "it is only for branches in an area. Call track_order for an order "
            "status. Ask in text when an order id, branch or location is missing. If a "
            "tool returns clarification_required or empty results, answer in text; do "
            "not repeat the call. Never invent items, prices, order states or delivery "
            "results. Write short Jordanian Arabic; no Chinese and no Latin letters "
            "inside Arabic words; at most one emoji.\\n"
            "إذا سمى العميل أكلة أو صنفاً ولم توجد نتيجة أداة له بعد، اختر "
            "action=tool وtool_name=search_catalog فوراً بقيمة query عربية كما قالها "
            "(مثلاً query = شاورما دجاج) ولا ترد نصاً قبل البحث.\\n"
            "Tools and arguments: "
'''
new = '''        tool_guidance = (
            "Return one JSON object only: `action` (tool|reply), `tool_name`, "
            "`arguments`, `text`. For a tool call set action=tool, tool_name to one "
            "listed name, put only the listed argument names in arguments, keep the "
            "customer's Arabic words in the arguments (never translate a dish name), "
            "and set text to an empty string. For a "
            "greeting, a general question, a clarification, or an answer based on a "
            "tool result already in the conversation, set action=reply, "
            "tool_name=none, arguments={} and write the answer in text. "
            "Call search_catalog when the customer names a dish or food category and "
            "no tool result is present yet. Never use search_restaurants for a dish; "
            "it is only for branches in an area. Call track_order for an order "
            "status. Ask in text when an order id, branch or location is missing. If a "
            "tool returns clarification_required or empty results, answer in text; do "
            "not repeat the call. Never invent items, prices, order states or delivery "
            "results. Write short Jordanian Arabic; no Chinese and no Latin letters "
            "inside Arabic words; at most one emoji.\\n"
            "إذا حكى العميل بالعربي، اكتب قيمة query بالعربية كما قالها ولا تترجم "
            "اسم الأكلة (مثلاً query = شاورما دجاج).\\n"
            "Tools and arguments: "
'''
assert old in s, 'old guidance not found'
s = s.replace(old, new, 1)
p.write_text(s, encoding='utf-8')
print('softened')
