import os

PRODUCTION = bool(os.getenv("VERCEL")) or os.getenv("ENV") == "production"
_url = os.getenv("DATABASE_URL", "sqlite:///./dev.db")
for _p in ("postgres://", "postgresql://"):
    if _url.startswith(_p):
        _url = "postgresql+psycopg://" + _url[len(_p):]
DATABASE_URL = _url
SECRET_KEY = os.getenv("SECRET_KEY", "dev-insecure-secret")
if PRODUCTION and SECRET_KEY == "dev-insecure-secret":
    raise RuntimeError("SECRET_KEY must be set in production")
SESSION_HOURS = 8

# ---- email (SMTP). Without SMTP_HOST the app runs in "log only" mode: emails are logged, not sent.
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "CareConnect <no-reply@example.com>")
SMTP_SECURITY = os.getenv("SMTP_SECURITY", "starttls").lower()  # starttls | ssl | none
APP_BASE_URL = os.getenv("APP_BASE_URL", "").rstrip("/")  # used for links inside emails

# ---- reminders & emergency alerts
EMERGENCY_NUMBER = os.getenv("EMERGENCY_NUMBER", "112")  # shown to the user; 112 in India, 911 in the US ...
ALERT_ESCALATION_MINUTES = int(os.getenv("ALERT_ESCALATION_MINUTES", "10"))
MORNING_HOUR = int(os.getenv("MORNING_HOUR", "8"))   # local hour used by slot=auto
EVENING_HOUR = int(os.getenv("EVENING_HOUR", "19"))
