import sys
sys.path.insert(0, '.')
from bot.database import kv, postcards_key

# Ваш user_id (ADMIN_ID из .env)
USER_ID = 128247430

key = postcards_key(USER_ID)
kv.delete(key)
print(f"Deleted postcards for user {USER_ID}")
print(f"Key was: {key}")

# Проверка
val = kv.get(key)
print(f"Value after delete: {val}")
