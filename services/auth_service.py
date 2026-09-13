import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

# Environments in which it is acceptable to fall back to a well-known,
# source-controlled secret. Anything else MUST supply a real JWT_SECRET.
_INSECURE_DEFAULT_ALLOWED_ENVIRONMENTS = {"development", "dev", "local", "test", "testing"}
_INSECURE_DEV_SECRET = "optiwealth-dev-secret-change-in-production"

ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()

JWT_SECRET = os.getenv("JWT_SECRET")
if not JWT_SECRET:
    if ENVIRONMENT not in _INSECURE_DEFAULT_ALLOWED_ENVIRONMENTS:
        raise RuntimeError(
            "JWT_SECRET is not set and ENVIRONMENT="
            f"'{ENVIRONMENT}' is not a recognized local/dev environment. "
            "Refusing to start with a public, source-controlled default JWT "
            "secret. Set the JWT_SECRET environment variable (e.g. from a "
            "secrets manager) before starting the service."
        )
    JWT_SECRET = _INSECURE_DEV_SECRET

JWT_ALGORITHM = "HS256"
JWT_EXPIRE_HOURS = int(os.getenv("JWT_EXPIRE_HOURS", str(24 * 7)))


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(
        password.encode("utf-8"),
        password_hash.encode("utf-8"),
    )


def create_access_token(user_id: int, email: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRE_HOURS)
    payload = {
        "sub": str(user_id),
        "email": email,
        "exp": expire,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
