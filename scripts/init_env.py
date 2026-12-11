"""Creates scar-flow/.env from .env.example with random local secrets. Never overwrites an existing .env."""
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
env = root / ".env"
if env.exists():
    print(".env already exists: left unchanged")
else:
    text = (root / ".env.example").read_text(encoding="utf-8")
    pw = secrets.token_urlsafe(18)
    text = text.replace("APP_SECRET_KEY=\n", f"APP_SECRET_KEY={secrets.token_urlsafe(48)}\n").replace("CHANGE_ME_DB_PASSWORD", pw)
    env.write_text(text, encoding="utf-8")
    print("Created .env with new local secrets")
