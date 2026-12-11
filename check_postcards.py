import sys
sys.path.insert(0, '.')
from bot.database import kv, postcards_key, get_postcards

user_id = 128247430
key = postcards_key(user_id)
raw = kv.get(key)
print(f'Raw Redis value for user {user_id}:')
print(repr(raw))
print()

cards = get_postcards(user_id)
print(f'Parsed count: {len(cards)}')
for i, c in enumerate(cards):
    fid = c.get("file_id", "")
    cap = c.get("caption", "")[:60]
    print(f'  [{i}] file_id len={len(fid)} caption={cap}')
    print(f'      file_id={fid[:80]}')
