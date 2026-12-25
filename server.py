#!/usr/bin/env python3
"""
خادم هيكلي بسيط للعبة مسابقات ذكرني — Python stdlib فقط، بلا حزم خارجية.

- يخدم ملفات التطبيق المصغّر (index.html).
- واجهات JSON: فحص الصحة، لوحة صدارة، تسجيل نتيجة (SQLite).
- نقطة Webhook اختيارية لبوت تيليغرام: ترد على /start بزر فتح التطبيق
  إذا ضُبط BOT_TOKEN وPUBLIC_URL في البيئة. لا يعمل أي بوت دون ضبطهما.

التشغيل المحلي:  python3 server.py   (المنفذ الافتراضي 8080)
للنشر يلزم HTTPS (وكيل عكسي أو منصة استضافة) لأن تيليغرام يشترطه.
"""
import json
import os
import re
import sqlite3
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("QUIZ_DB", ROOT / "quiz.db"))
PORT = int(os.environ.get("PORT", "8080"))
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0") or 0)
STATIC = {"/": "index.html", "/index.html": "index.html", "/questions.json": "questions.json"}


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS scores(
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               name TEXT NOT NULL,
               score INTEGER NOT NULL,
               mode TEXT NOT NULL,
               created_at TEXT NOT NULL DEFAULT (datetime('now'))
           )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS users(
               user_id INTEGER PRIMARY KEY,
               name TEXT NOT NULL DEFAULT '',
               username TEXT NOT NULL DEFAULT '',
               first_seen TEXT NOT NULL DEFAULT (datetime('now')),
               last_seen TEXT NOT NULL DEFAULT (datetime('now')),
               blocked INTEGER NOT NULL DEFAULT 0
           )"""
    )
    return conn


def send_telegram_start(chat_id: int) -> None:
    """يرسل رسالة ترحيب بزر فتح التطبيق المصغّر (عند ضبط التوكن والرابط)."""
    if not BOT_TOKEN or not PUBLIC_URL:
        return
    payload = {
        "chat_id": chat_id,
        "text": "أهلاً بك في «مسابقات ذكرني — نور الليل»\nاختبر معلوماتك واجمع النقاط وتحدَّ أصدقاءك.",
        "reply_markup": {
            "inline_keyboard": [[
                {"text": "العب الآن", "web_app": {"url": PUBLIC_URL + "/"}}
            ]]
        },
    }
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except Exception:
        pass  # لا نُسقط الخادم بسبب فشل إرسال رسالة واحدة


def tg_send(chat_id: int, text: str, markup=None) -> bool:
    if not BOT_TOKEN:
        return False
    payload = {"chat_id": chat_id, "text": text}
    if markup:
        payload["reply_markup"] = markup
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10):
            return True
    except Exception:
        return False


def record_user(user: dict) -> None:
    uid = user.get("id")
    if not uid:
        return
    name = " ".join(x for x in [user.get("first_name", ""), user.get("last_name", "")] if x)[:60]
    with db() as conn:
        conn.execute(
            """INSERT INTO users(user_id,name,username) VALUES (?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET name=excluded.name,
                 username=excluded.username, last_seen=datetime('now'), blocked=0""",
            (int(uid), name, str(user.get("username", ""))[:40]))


def stats_text() -> str:
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        week = conn.execute(
            "SELECT COUNT(*) FROM users WHERE last_seen >= datetime('now','-7 days')").fetchone()[0]
        today = conn.execute(
            "SELECT COUNT(*) FROM users WHERE last_seen >= datetime('now','-1 day')").fetchone()[0]
        new_week = conn.execute(
            "SELECT COUNT(*) FROM users WHERE first_seen >= datetime('now','-7 days')").fetchone()[0]
    return (f"📊 إحصائية مسابقات ذكرني\nالمستخدمون كلهم: {total}\n"
            f"النشطون هذا الأسبوع: {week}\nالنشطون آخر 24 ساعة: {today}\n"
            f"الجدد هذا الأسبوع: {new_week}")


def broadcast(text: str) -> tuple:
    import time
    with db() as conn:
        ids = [r[0] for r in conn.execute(
            "SELECT user_id FROM users WHERE blocked=0").fetchall()]
    sent = failed = 0
    for uid in ids:
        if tg_send(uid, text):
            sent += 1
        else:
            failed += 1
            with db() as conn:
                conn.execute("UPDATE users SET blocked=1 WHERE user_id=?", (uid,))
        time.sleep(0.05)  # احترام حد تيليغرام للإرسال
    return sent, failed


class Handler(BaseHTTPRequestHandler):
    server_version = "DhikrniQuiz/1.0"

    def log_message(self, fmt, *args):  # إسكات سجل الطلبات الافتراضي
        pass

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/health":
            return self._json(200, {"ok": True, "app": "dhikrni-quiz"})
        if path == "/api/leaderboard":
            with db() as conn:
                rows = conn.execute(
                    "SELECT name, MAX(score) AS best FROM scores "
                    "GROUP BY name ORDER BY best DESC LIMIT 20"
                ).fetchall()
            return self._json(200, {"leaderboard": [
                {"name": n, "score": s} for n, s in rows]})
        name = STATIC.get(path)
        if name:
            file = ROOT / name
            if file.is_file():
                ctype = ("text/html; charset=utf-8" if name.endswith(".html")
                         else "application/json; charset=utf-8")
                return self._send(200, file.read_bytes(), ctype)
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        if length > 64 * 1024:
            return self._json(413, {"error": "payload too large"})
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return self._json(400, {"error": "invalid json"})

        if path == "/api/score":
            name = re.sub(r"\s+", " ", str(data.get("name", ""))).strip()[:40]
            mode = str(data.get("mode", ""))[:20]
            try:
                score = int(data.get("score"))
            except (TypeError, ValueError):
                return self._json(400, {"error": "invalid score"})
            if not name or not (0 <= score <= 100000) or mode not in {
                    "daily", "category", "friend", "survival"}:
                return self._json(400, {"error": "invalid fields"})
            with db() as conn:
                conn.execute(
                    "INSERT INTO scores(name, score, mode) VALUES (?,?,?)",
                    (name, score, mode))
            return self._json(201, {"ok": True})

        if path == "/telegram/webhook":
            if WEBHOOK_SECRET and self.headers.get(
                    "X-Telegram-Bot-Api-Secret-Token") != WEBHOOK_SECRET:
                return self._json(403, {"error": "forbidden"})
            message = data.get("message") or {}
            text = str(message.get("text", ""))
            chat_id = (message.get("chat") or {}).get("id")
            user = message.get("from") or {}
            if user:
                record_user(user)
            if chat_id and text.startswith("/start"):
                send_telegram_start(int(chat_id))
            elif chat_id and ADMIN_ID and int(user.get("id", 0)) == ADMIN_ID:
                if text.startswith("/stats"):
                    tg_send(int(chat_id), stats_text())
                elif text.startswith("/broadcast "):
                    body = text[len("/broadcast "):].strip()
                    if body:
                        sent, failed = broadcast(body)
                        tg_send(int(chat_id),
                                f"تم البث: وصل {sent} مستخدماً، وتعذر {failed}.")
            return self._json(200, {"ok": True})

        return self._json(404, {"error": "not found"})


if __name__ == "__main__":
    db().close()
    print(f"خادم مسابقات ذكرني يعمل على المنفذ {PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
