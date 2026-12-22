"""Settings, read from environment variables (or a local .env file)."""
import os
import secrets

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

SESSION_MINUTES = 60              # all sessions have the same length
REGISTRATION_WINDOW_DAYS = 14
WEEKLY_REGULAR_LIMIT = 3
MONTHLY_FREE_SPECIALS = 2
REGULAR_CAPACITY = 20
TIMEZONE = "Asia/Jerusalem"

DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("DB_PORT", "3306"))
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_NAME = os.getenv("DB_NAME", "fittau")
DB_SSL_CA = os.getenv("DB_SSL_CA") or None

# Without SECRET_KEY everyone is logged out when the server restarts
SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)
