"""Kalıcı hafıza: PostgreSQL (Railway) veya yerel SQLite (geliştirme / test)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS setups (
        id TEXT PRIMARY KEY,
        created DOUBLE PRECISION NOT NULL,
        bar_time BIGINT NOT NULL,
        market TEXT NOT NULL,
        state TEXT NOT NULL,
        direction INTEGER NOT NULL,
        grade TEXT NOT NULL,
        entry DOUBLE PRECISION NOT NULL,
        stop DOUBLE PRECISION NOT NULL,
        tp1 DOUBLE PRECISION NOT NULL,
        tp2 DOUBLE PRECISION NOT NULL,
        tp3 DOUBLE PRECISION NOT NULL,
        prob DOUBLE PRECISION,
        ev_r DOUBLE PRECISION,
        p_tp1 DOUBLE PRECISION,
        alerted INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'BEKLIYOR',
        outcome_r DOUBLE PRECISION,
        closed DOUBLE PRECISION,
        payload TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS setups_status ON setups(status)",
    "CREATE INDEX IF NOT EXISTS setups_ms ON setups(market, state)",
    """CREATE TABLE IF NOT EXISTS kv (
        k TEXT PRIMARY KEY,
        v TEXT NOT NULL,
        updated DOUBLE PRECISION NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS paper_trades (
        id TEXT PRIMARY KEY,
        market TEXT NOT NULL,
        direction INTEGER NOT NULL,
        opened DOUBLE PRECISION NOT NULL,
        closed DOUBLE PRECISION NOT NULL,
        entry DOUBLE PRECISION NOT NULL,
        exit DOUBLE PRECISION NOT NULL,
        gross DOUBLE PRECISION NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS signal_trades (
        id TEXT PRIMARY KEY,
        strategy TEXT NOT NULL,
        market TEXT NOT NULL,
        direction INTEGER NOT NULL,
        opened DOUBLE PRECISION NOT NULL,
        closed DOUBLE PRECISION NOT NULL,
        entry DOUBLE PRECISION NOT NULL,
        stop DOUBLE PRECISION NOT NULL,
        exit DOUBLE PRECISION NOT NULL,
        r DOUBLE PRECISION NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS journal (
        id BIGINT PRIMARY KEY,
        ts DOUBLE PRECISION NOT NULL,
        kind TEXT NOT NULL,
        text TEXT NOT NULL
    )""",
]


class Store:
    def __init__(self, url: str = ""):
        self.pg = url.startswith("postgres")
        self._lock = threading.Lock()
        if self.pg:
            import psycopg
            self._url = url
            self._conn = psycopg.connect(url, autocommit=True)
        else:
            self._conn = sqlite3.connect(url or "quantum.db", check_same_thread=False)
        for stmt in SCHEMA:
            self.exec(stmt)

    def _q(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.pg else sql

    def exec(self, sql: str, params: tuple = ()) -> None:
        with self._lock:
            if self.pg and self._conn.closed:
                self._reconnect()
            cur = self._conn.cursor()
            try:
                cur.execute(self._q(sql), params)
                if not self.pg:
                    self._conn.commit()
            except sqlite3.Error:
                self._conn.rollback()
                raise
            finally:
                cur.close()

    def query(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            try:
                return self._query(sql, params)
            except Exception:
                if not self.pg or not self._conn.closed:
                    raise
                self._reconnect()
                return self._query(sql, params)

    def _query(self, sql: str, params: tuple) -> list[dict[str, Any]]:
        cur = self._conn.cursor()
        try:
            cur.execute(self._q(sql), params)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
        finally:
            cur.close()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _reconnect(self) -> None:
        import psycopg
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001
            pass
        self._conn = psycopg.connect(self._url, autocommit=True)

    # --- anahtar/değer
    def get(self, k: str, default: Any = None) -> Any:
        rows = self.query("SELECT v FROM kv WHERE k = ?", (k,))
        return json.loads(rows[0]["v"]) if rows else default

    def set(self, k: str, v: Any) -> None:
        self.exec("INSERT INTO kv (k, v, updated) VALUES (?, ?, ?) "
                  "ON CONFLICT (k) DO UPDATE SET v = excluded.v, updated = excluded.updated",
                  (k, json.dumps(v), time.time()))

    def note(self, kind: str, text: str) -> None:
        self.exec("INSERT INTO journal (id, ts, kind, text) VALUES (?, ?, ?, ?)",
                  (time.time_ns() // 1000, time.time(), kind, text))
