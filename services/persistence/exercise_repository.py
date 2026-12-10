import hashlib
import hmac
import secrets
import sqlite3
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
import streamlit as st

_DB_PATH = str(Path(__file__).parent.parent / "data.db")
_DB_LOCK = threading.RLock()
_PBKDF2_ITERATIONS = 200_000


@st.cache_resource
def _get_connection():
    conn = sqlite3.connect(_DB_PATH, check_same_thread=False, timeout=10.0)
    conn.row_factory = sqlite3.Row
    with _DB_LOCK:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def hash_password(password: str) -> str:
    """Hash a plaintext password with a random salt using PBKDF2-HMAC-SHA256."""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        _PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2 hash."""
    if not stored_hash or not password:
        return False
    try:
        algorithm, iter_str, salt, expected_hex = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            iterations,
        )
        return hmac.compare_digest(dk.hex(), expected_hex)
    except (ValueError, TypeError):
        return False


def init_db():
    """Initialize SQLite tables, indexes, and non-destructive schema migrations."""
    conn = _get_connection()
    with _DB_LOCK:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT,
                    full_name TEXT,
                    last_login TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(users)").fetchall()
            }
            if "password_hash" not in existing_cols:
                conn.execute("ALTER TABLE users ADD COLUMN password_hash TEXT")
            if "full_name" not in existing_cols:
                conn.execute("ALTER TABLE users ADD COLUMN full_name TEXT")
            if "last_login" not in existing_cols:
                conn.execute("ALTER TABLE users ADD COLUMN last_login TIMESTAMP")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS exercises (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    exercise_name TEXT NOT NULL,
                    reps INTEGER NOT NULL DEFAULT 0,
                    sets INTEGER NOT NULL DEFAULT 0,
                    time INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_exercises_user_created
                ON exercises(user_id, created_at DESC)
                """
            )


def get_user(username: str):
    """Fetch a user by exact username, falling back to case-insensitive match."""
    cleaned = (username or "").strip()
    if not cleaned:
        return None
    conn = _get_connection()
    with _DB_LOCK:
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (cleaned,),
        ).fetchone()
        if user is None:
            user = conn.execute(
                "SELECT * FROM users WHERE LOWER(TRIM(username)) = LOWER(?)",
                (cleaned,),
            ).fetchone()
        return user


def get_user_by_id(user_id: int):
    if not user_id:
        return None
    conn = _get_connection()
    with _DB_LOCK:
        return conn.execute(
            "SELECT * FROM users WHERE id = ?",
            (int(user_id),),
        ).fetchone()


def create_user(username: str, password: str = None, full_name: str = None):
    cleaned = (username or "").strip()
    pw_hash = hash_password(password) if password else None
    display_name = (full_name or "").strip() or None
    conn = _get_connection()
    with _DB_LOCK:
        with conn:
            conn.execute(
                """
                INSERT INTO users (username, password_hash, full_name)
                VALUES (?, ?, ?)
                """,
                (cleaned, pw_hash, display_name),
            )
        return get_user(cleaned)


def get_or_create_user(username: str):
    user = get_user(username)
    if user is None:
        user = create_user(username)
    return user


def register_user(username: str, password: str, full_name: str = None):
    """Register a new password-protected user account."""
    cleaned = (username or "").strip()
    if len(cleaned) < 3:
        return None, "Username must be at least 3 characters long."
    if " " in cleaned:
        return None, "Username cannot contain spaces."
    if not password or len(password) < 6:
        return None, "Password must be at least 6 characters long."

    conn = _get_connection()
    with _DB_LOCK:
        existing = conn.execute(
            "SELECT id FROM users WHERE LOWER(TRIM(username)) = LOWER(?)",
            (cleaned,),
        ).fetchone()
        if existing is not None:
            return None, f"Username '{cleaned}' is already taken. Try signing in instead."

        user = create_user(cleaned, password=password, full_name=full_name)
        if user is not None:
            conn.execute(
                "UPDATE users SET last_login = CURRENT_TIMESTAMP WHERE id = ?",
                (user["id"],),
            )
            conn.commit()
            user = get_user_by_id(user["id"])
        return user, None


def authenticate_user(username: str, password: str):
    """
    Authenticate an existing user.
    Returns (status, user_row, message) where status is one of:
    'ok', 'needs_password_setup', or 'invalid'.
    """
    cleaned = (username or "").strip()
    if not cleaned:
        return "invalid", None, "Please enter your username."

    user = get_user(cleaned)
    if user is None:
        return "invalid", None, "Invalid username or password."

    stored_hash = user["password_hash"]
    if not stored_hash:
        return (
            "needs_password_setup",
            user,
            "This legacy account does not have a password yet. Set a password below to secure it.",
        )

    if not verify_password(password, stored_hash):
        return "invalid", None, "Invalid username or password."

    update_last_login(user["id"])
    return "ok", get_user_by_id(user["id"]), None


def set_user_password(user_id: int, password: str):
    """Set or update password for a user account (used when securing legacy accounts)."""
    if not password or len(password) < 6:
        return None, "Password must be at least 6 characters long."
    pw_hash = hash_password(password)
    conn = _get_connection()
    with _DB_LOCK:
        with conn:
            conn.execute(
                """
                UPDATE users
                SET password_hash = ?, last_login = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (pw_hash, int(user_id)),
            )
        return get_user_by_id(user_id), None


def update_last_login(user_id: int):
    if not user_id:
        return
    conn = _get_connection()
    with _DB_LOCK:
        with conn:
            conn.execute(
                "UPDATE users SET last_login = CURRENT_TIMESTAMP WHERE id = ?",
                (int(user_id),),
            )


def add_exercise(user_id, exercise_name, reps, sets, time):
    """Record or aggregate today's workout metrics for the authenticated user."""
    reps = int(reps or 0)
    sets = int(sets or 0)
    duration = max(0, int(time or 0))
    if reps <= 0 and sets <= 0:
        return

    if not user_id:
        username = st.session_state.get("username")
        if username:
            user = get_user(username)
            user_id = user["id"] if user else None
    if not user_id:
        return

    conn = _get_connection()
    with _DB_LOCK:
        with conn:
            existing = conn.execute(
                """
                SELECT id FROM exercises
                WHERE user_id = ? AND exercise_name = ?
                  AND DATE(created_at, 'localtime') = DATE('now', 'localtime')
                """,
                (int(user_id), exercise_name),
            ).fetchone()

            if existing:
                conn.execute(
                    """
                    UPDATE exercises
                    SET reps = reps + ?, sets = sets + ?, time = time + ?
                    WHERE id = ?
                    """,
                    (reps, sets, duration, existing["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO exercises (user_id, exercise_name, reps, sets, time)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (int(user_id), exercise_name, reps, sets, duration),
                )


def get_users_exercise(user_id=None, username=None):
    """Fetch workout logs strictly scoped to the specified user."""
    if not user_id:
        username = username or st.session_state.get("username")
        if username:
            user = get_user(username)
            if user:
                user_id = user["id"]

    if not user_id:
        return []

    conn = _get_connection()
    with _DB_LOCK:
        return conn.execute(
            """
            SELECT * FROM exercises
            WHERE user_id = ?
            ORDER BY created_at DESC
            """,
            (int(user_id),),
        ).fetchall()


def get_user_summary(user_id: int) -> dict:
    """Return aggregate workout totals for a user."""
    if not user_id:
        return {"sessions": 0, "total_reps": 0, "total_sets": 0, "total_time": 0}
    conn = _get_connection()
    with _DB_LOCK:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS sessions,
                COALESCE(SUM(reps), 0) AS total_reps,
                COALESCE(SUM(sets), 0) AS total_sets,
                COALESCE(SUM(time), 0) AS total_time
            FROM exercises
            WHERE user_id = ?
            """,
            (int(user_id),),
        ).fetchone()
        return {
            "sessions": int(row["sessions"]),
            "total_reps": int(row["total_reps"]),
            "total_sets": int(row["total_sets"]),
            "total_time": int(row["total_time"]),
        }


def get_weekly_exercise_progress(user_id: int) -> dict:
    """Return current Monday-Sunday weekly workout progress for a user."""
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    week_start_str = week_start.isoformat()
    empty = {
        "week_start": week_start_str,
        "by_exercise": {},
        "by_day_exercise": {},
        "active_days": set(),
        "completed_exercises": set(),
    }
    if not user_id:
        return empty

    conn = _get_connection()
    with _DB_LOCK:
        rows = conn.execute(
            """
            SELECT
                exercise_name,
                DATE(created_at, 'localtime') AS workout_date,
                COALESCE(SUM(reps), 0) AS reps,
                COALESCE(SUM(sets), 0) AS sets,
                COALESCE(SUM(time), 0) AS time
            FROM exercises
            WHERE user_id = ? AND DATE(created_at, 'localtime') >= ?
            GROUP BY exercise_name, DATE(created_at, 'localtime')
            """,
            (int(user_id), week_start_str),
        ).fetchall()

    by_exercise = {}
    by_day_exercise = {}
    active_days = set()
    completed_exercises = set()

    for row in rows:
        ex_name = row["exercise_name"]
        reps = int(row["reps"])
        sets = int(row["sets"])
        duration = int(row["time"])
        day_name = datetime.strptime(row["workout_date"], "%Y-%m-%d").strftime("%A")

        if reps > 0 or sets > 0:
            active_days.add(day_name)
            completed_exercises.add(ex_name)

        ex_entry = by_exercise.setdefault(ex_name, {"reps": 0, "sets": 0, "time": 0})
        ex_entry["reps"] += reps
        ex_entry["sets"] += sets
        ex_entry["time"] += duration

        by_day_exercise[(day_name, ex_name)] = {"reps": reps, "sets": sets, "time": duration}

    return {
        "week_start": week_start_str,
        "by_exercise": by_exercise,
        "by_day_exercise": by_day_exercise,
        "active_days": active_days,
        "completed_exercises": completed_exercises,
    }


get_users_exercises = get_users_exercise
