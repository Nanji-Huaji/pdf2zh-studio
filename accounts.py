"""Local sessions for accounts configured in pdf2zh2's Gradio auth file."""

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from fastapi import HTTPException


class Accounts:
    def __init__(self, state):
        self.database = state / "accounts.sqlite3"
        self.auth_file = Path(os.environ.get("STUDIO_AUTH_FILE", Path.home() / "pdfmathtranslate-auth.txt"))

    def initialize(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    digest TEXT PRIMARY KEY, username TEXT NOT NULL, expires REAL NOT NULL, revision TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS preferences (username TEXT PRIMARY KEY, settings TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS login_failures (name TEXT, at REAL);
                CREATE INDEX IF NOT EXISTS login_failures_name ON login_failures(name, at);
            """)
            db.execute("DELETE FROM sessions WHERE expires <= ?", (time.time(),))

    @staticmethod
    def revision(stat):
        return f"{stat.st_dev}:{stat.st_ino}:{stat.st_mtime_ns}:{stat.st_size}"

    @staticmethod
    def digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    def authenticate(self, username, password, remember):
        now = time.time()
        if not username or len(username) > 256 or not password or len(password) > 4096:
            raise HTTPException(401, "账号或密码不正确。")
        bucket = self.digest(username)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("DELETE FROM login_failures WHERE at <= ?", (now - 60,))
            attempts = db.execute("SELECT count(*) FROM login_failures WHERE name = ?", (bucket,)).fetchone()[0]
        if attempts >= 10:
            raise HTTPException(429, "尝试次数过多，请在一分钟后再试。")
        try:
            with self.auth_file.open(encoding="utf-8") as stream:
                revision = self.revision(os.fstat(stream.fileno()))
                # pdf2zh2's parse_user_passwd uses one username,password pair per line.
                users = dict(line.strip().split(",") for line in stream if line.strip())
        except (OSError, ValueError):
            raise HTTPException(503, "服务器暂时无法读取 pdf2zh2 的登录配置。")
        existing = users.get(username)
        matches = hmac.compare_digest((existing or "").encode(), password.encode())
        if existing is None or not matches:
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("INSERT INTO login_failures VALUES (?, ?)", (bucket, now))
            raise HTTPException(401, "账号或密码不正确。")
        raw = secrets.token_urlsafe(32)
        ttl = 7 * 86400 if remember else 12 * 3600
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("DELETE FROM login_failures WHERE name = ?", (bucket,))
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)", (self.digest(raw), username, now + ttl, revision))
        return raw, ttl

    def user(self, token):
        if not token or len(token) > 128:
            return None
        try:
            revision = self.revision(self.auth_file.stat())
        except OSError:
            return None
        with closing(sqlite3.connect(self.database)) as db:
            row = db.execute("SELECT username FROM sessions WHERE digest = ? AND expires > ? AND revision = ?",
                             (self.digest(token), time.time(), revision)).fetchone()
        return row[0] if row else None

    def logout(self, token):
        if token:
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("DELETE FROM sessions WHERE digest = ?", (self.digest(token),))

    def preferences(self, username):
        with closing(sqlite3.connect(self.database)) as db:
            row = db.execute("SELECT settings FROM preferences WHERE username = ?", (username,)).fetchone()
        return json.loads(row[0]) if row else {}

    def save_preferences(self, username, values):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT OR REPLACE INTO preferences VALUES (?, ?)", (username, json.dumps(values)))
