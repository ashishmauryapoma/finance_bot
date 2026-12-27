"""
Authentication — password verification and in-memory session management.

Sessions persist only while the process is running. A restart logs everyone out.
To make sessions persistent, replace the _sessions dict with a file or Redis store;
the public interface (is_authenticated, set_authenticated) is unchanged.
"""

import os
import hashlib
import logging
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_sessions: dict[str, bool] = {}

# Telegram user IDs that skip the password prompt entirely.
# Set via AUTHORIZED_USER_IDS env var as comma-separated IDs.
_AUTHORIZED_IDS: set[str] = {
    uid.strip()
    for uid in os.getenv("AUTHORIZED_USER_IDS", "").split(",")
    if uid.strip()
}


def _hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def verify_password(entered: str) -> bool:
    """
    Accept plaintext or SHA-256 hex digest stored in BOT_PASSWORD.
    If BOT_PASSWORD is unset, all attempts are rejected.
    """
    stored = os.getenv("BOT_PASSWORD", "")
    if not stored:
        logger.warning("BOT_PASSWORD not set — all passwords rejected.")
        return False
    return entered == stored or _hash_password(entered) == stored


def is_authorized_user(user_id: str) -> bool:
    return str(user_id) in _AUTHORIZED_IDS


def is_authenticated(user_id: str) -> bool:
    if is_authorized_user(user_id):
        return True
    return _sessions.get(str(user_id), False)


def set_authenticated(user_id: str, status: bool):
    _sessions[str(user_id)] = status
    logger.info(f"User {user_id} {'authenticated' if status else 'logged out'}")


def get_all_sessions() -> dict:
    return dict(_sessions)
