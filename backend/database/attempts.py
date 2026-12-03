"""SQLite transactions are deliberately short; guest I/O is always outside them."""
import json
import sqlite3
import time
import uuid
from contextlib import closing


class Attempts:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS attempts (
                  id TEXT PRIMARY KEY, exam TEXT NOT NULL, mode TEXT NOT NULL,
                  state TEXT NOT NULL, started REAL, deadline REAL, ended REAL,
                  marks TEXT NOT NULL DEFAULT '{}', checkpoint TEXT NOT NULL DEFAULT '{}',
                  report TEXT, error TEXT, generation TEXT NOT NULL DEFAULT '{}');
                CREATE UNIQUE INDEX IF NOT EXISTS one_current ON attempts((1))
                  WHERE state IN ('preparing','active','grading','review');
            """)

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def rows(self, where="", params=()):
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute("SELECT * FROM attempts " + where, params)]

    def update(self, query, args):
        with closing(self.connect()) as db, db:
            return db.execute(query, args).rowcount

    def reserve(self, exam, mode):
        ident = uuid.uuid4().hex
        self.update("INSERT INTO attempts(id,exam,mode,state) VALUES (?,?,?,'preparing')",
                    (ident, exam, mode))
        return ident

    def activate(self, ident, minutes, generation):
        now = time.time()
        self.update("UPDATE attempts SET state='active',started=?,deadline=?,generation=? WHERE id=? AND state='preparing'",
                    (now, now + minutes*60 if minutes else None, json.dumps(generation), ident))

    def expire(self):
        now = time.time()
        self.update("UPDATE attempts SET state='grading',ended=deadline WHERE state='active' AND deadline<=?", (now,))

    def is_open(self, ident):
        with closing(self.connect()) as db:
            return db.execute("SELECT 1 FROM attempts WHERE id=? AND state='active' AND "
                              "(deadline IS NULL OR deadline>?)", (ident, time.time())).fetchone() is not None

    def get(self, ident):
        self.expire()
        rows = self.rows("WHERE id=?", (ident,))
        if not rows:
            raise KeyError("Unknown attempt")
        return rows[0]

    def mark(self, ident, question, completed, flagged):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT marks FROM attempts WHERE id=? AND state='active' AND (deadline IS NULL OR deadline>?)",
                             (ident, time.time())).fetchone()
            if not row:
                raise ValueError("Attempt is closed")
            marks = json.loads(row[0])
            marks[question] = dict(completed=completed, flagged=flagged)
            db.execute("UPDATE attempts SET marks=? WHERE id=?", (json.dumps(marks), ident))


def public(row):
    return {k: json.loads(row[k]) if k in ("marks", "report") and row[k] else row[k]
            for k in ("id","exam","mode","state","started","deadline","ended","marks","report","error")}
