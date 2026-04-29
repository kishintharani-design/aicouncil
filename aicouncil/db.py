"""SQLite-backed session and turn store.

A session is a logical grouping (could be one or many turns). A turn is one
user prompt → council response cycle. We store the full transcript per turn
plus token/cost telemetry so the user can revisit any past interaction.

Schema is intentionally minimal — single-user, local, no migrations beyond
ensuring tables exist on connect.
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .config import CONFIG_DIR

DB_PATH = CONFIG_DIR / "history.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    title TEXT,
    starred INTEGER DEFAULT 0,
    archived INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    mode TEXT NOT NULL,
    prompt TEXT NOT NULL,
    brain_ids TEXT NOT NULL,
    transcripts TEXT NOT NULL,
    synth TEXT,
    tally TEXT,
    cost_cents INTEGER DEFAULT 0,
    tokens_in INTEGER DEFAULT 0,
    tokens_out INTEGER DEFAULT 0,
    elapsed_ms INTEGER DEFAULT 0,
    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id);
CREATE INDEX IF NOT EXISTS idx_turns_created ON turns(created_at);

CREATE TABLE IF NOT EXISTS game_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at INTEGER NOT NULL,
    game_type TEXT NOT NULL,
    challenge_id TEXT,
    challenge_prompt TEXT,
    difficulty TEXT,
    brain_id TEXT NOT NULL,
    brain_label TEXT,
    brain_model TEXT,
    answer TEXT,
    correct INTEGER DEFAULT 0,
    score INTEGER DEFAULT 0,
    rank INTEGER DEFAULT 0,
    elapsed_ms INTEGER DEFAULT 0,
    cost_cents INTEGER DEFAULT 0,
    tokens_in INTEGER DEFAULT 0,
    tokens_out INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_game_results_brain ON game_results(brain_id);
CREATE INDEX IF NOT EXISTS idx_game_results_type ON game_results(game_type);
CREATE INDEX IF NOT EXISTS idx_game_results_created ON game_results(created_at);

CREATE TABLE IF NOT EXISTS user_challenges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at INTEGER NOT NULL,
    game_type TEXT NOT NULL,           -- 'riddle' | 'trivia' | 'speed_math'
    prompt TEXT NOT NULL,
    accepted_answers TEXT NOT NULL,    -- JSON array of strings
    difficulty TEXT DEFAULT 'medium',
    answer_format TEXT,                -- override; falls back to type default
    explanation TEXT,
    times_used INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_user_challenges_type ON user_challenges(game_type);
"""


def _init() -> None:
    CONFIG_DIR.mkdir(mode=0o700, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript(SCHEMA)


@contextmanager
def conn():
    _init()
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def now_ms() -> int:
    return int(time.time() * 1000)


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------
def create_session(title: str = "") -> int:
    t = now_ms()
    with conn() as c:
        cur = c.execute(
            "INSERT INTO sessions (created_at, updated_at, title) VALUES (?, ?, ?)",
            (t, t, title or ""),
        )
        return cur.lastrowid


def list_sessions(limit: int = 100, archived: bool = False) -> list[dict]:
    with conn() as c:
        rows = c.execute(
            """SELECT s.*,
                      (SELECT COUNT(*) FROM turns WHERE session_id = s.id) AS turn_count,
                      (SELECT prompt FROM turns WHERE session_id = s.id
                       ORDER BY created_at DESC LIMIT 1) AS last_prompt,
                      (SELECT SUM(cost_cents) FROM turns WHERE session_id = s.id) AS cost_cents
               FROM sessions s
               WHERE archived = ?
               ORDER BY updated_at DESC LIMIT ?""",
            (1 if archived else 0, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def get_session(session_id: int) -> dict | None:
    with conn() as c:
        s = c.execute("SELECT * FROM sessions WHERE id = ?",
                      (session_id,)).fetchone()
        if not s:
            return None
        turns = c.execute(
            "SELECT * FROM turns WHERE session_id = ? ORDER BY created_at ASC",
            (session_id,),
        ).fetchall()
        out = dict(s)
        out["turns"] = [_decode_turn(dict(t)) for t in turns]
        return out


def update_session(session_id: int, *, title: str | None = None,
                    starred: bool | None = None,
                    archived: bool | None = None) -> None:
    sets = []
    args: list = []
    if title is not None:
        sets.append("title = ?"); args.append(title)
    if starred is not None:
        sets.append("starred = ?"); args.append(1 if starred else 0)
    if archived is not None:
        sets.append("archived = ?"); args.append(1 if archived else 0)
    if not sets:
        return
    sets.append("updated_at = ?"); args.append(now_ms())
    args.append(session_id)
    with conn() as c:
        c.execute(f"UPDATE sessions SET {', '.join(sets)} WHERE id = ?", args)


def delete_session(session_id: int) -> None:
    with conn() as c:
        c.execute("DELETE FROM turns WHERE session_id = ?", (session_id,))
        c.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


def search(query: str, limit: int = 50) -> list[dict]:
    if not query.strip():
        return []
    q = f"%{query.strip()}%"
    with conn() as c:
        rows = c.execute(
            """SELECT t.id AS turn_id, t.session_id, t.created_at, t.mode,
                      t.prompt, t.transcripts, s.title
               FROM turns t JOIN sessions s ON s.id = t.session_id
               WHERE t.prompt LIKE ? OR t.transcripts LIKE ? OR s.title LIKE ?
               ORDER BY t.created_at DESC LIMIT ?""",
            (q, q, q, limit),
        ).fetchall()
        return [_decode_turn(dict(r)) for r in rows]


# ---------------------------------------------------------------------------
# Turns
# ---------------------------------------------------------------------------
def save_turn(session_id: int, *, mode: str, prompt: str,
              brain_ids: list[str], transcripts: dict[str, str],
              synth: str = "", tally: dict | None = None,
              cost_cents: int = 0, tokens_in: int = 0,
              tokens_out: int = 0, elapsed_ms: int = 0) -> int:
    t = now_ms()
    with conn() as c:
        cur = c.execute(
            """INSERT INTO turns
               (session_id, created_at, mode, prompt, brain_ids, transcripts,
                synth, tally, cost_cents, tokens_in, tokens_out, elapsed_ms)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (session_id, t, mode, prompt,
             json.dumps(brain_ids), json.dumps(transcripts),
             synth or "", json.dumps(tally) if tally else None,
             cost_cents, tokens_in, tokens_out, elapsed_ms),
        )
        c.execute("UPDATE sessions SET updated_at = ? WHERE id = ?",
                  (t, session_id))
        return cur.lastrowid


def _decode_turn(row: dict) -> dict:
    for k in ("transcripts", "tally", "brain_ids"):
        if k in row and isinstance(row[k], str) and row[k]:
            try:
                row[k] = json.loads(row[k])
            except json.JSONDecodeError:
                pass
    return row


# ---------------------------------------------------------------------------
# Arena / games
# ---------------------------------------------------------------------------
def save_game_result(*, game_type: str, challenge_id: str,
                     challenge_prompt: str, difficulty: str,
                     brain_id: str, brain_label: str, brain_model: str,
                     answer: str, correct: bool, score: int, rank: int,
                     elapsed_ms: int = 0, cost_cents: int = 0,
                     tokens_in: int = 0, tokens_out: int = 0) -> int:
    t = now_ms()
    with conn() as c:
        cur = c.execute(
            """INSERT INTO game_results
               (created_at, game_type, challenge_id, challenge_prompt,
                difficulty, brain_id, brain_label, brain_model, answer,
                correct, score, rank, elapsed_ms, cost_cents,
                tokens_in, tokens_out)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (t, game_type, challenge_id, challenge_prompt, difficulty,
             brain_id, brain_label, brain_model, answer,
             1 if correct else 0, score, rank, elapsed_ms, cost_cents,
             tokens_in, tokens_out),
        )
        return cur.lastrowid


def arena_leaderboard(game_type: str | None = None) -> list[dict]:
    """Per-brain stats: total rounds, wins (rank=1), accuracy, avg latency."""
    where = ""
    args: list = []
    if game_type:
        where = "WHERE game_type = ?"
        args = [game_type]
    with conn() as c:
        rows = c.execute(
            f"""SELECT brain_id,
                       COALESCE(brain_label, brain_id) AS label,
                       brain_model AS model,
                       COUNT(*) AS rounds,
                       SUM(CASE WHEN rank = 1 THEN 1 ELSE 0 END) AS wins,
                       SUM(correct) AS correct_count,
                       AVG(elapsed_ms) AS avg_ms,
                       AVG(score) AS avg_score,
                       SUM(cost_cents) AS cost_cents
               FROM game_results {where}
               GROUP BY brain_id, brain_label, brain_model
               ORDER BY wins DESC, correct_count DESC, avg_ms ASC""",
            args,
        ).fetchall()
        return [dict(r) for r in rows]


def save_user_challenge(*, game_type: str, prompt: str,
                          accepted_answers: list[str],
                          difficulty: str = "medium",
                          answer_format: str = "",
                          explanation: str = "") -> int:
    if game_type not in ("riddle", "trivia", "speed_math"):
        raise ValueError(f"Unknown game type: {game_type}")
    if not prompt.strip():
        raise ValueError("Prompt cannot be empty")
    cleaned = [a.strip() for a in (accepted_answers or []) if a.strip()]
    if not cleaned:
        raise ValueError("At least one accepted answer is required")
    t = now_ms()
    with conn() as c:
        cur = c.execute(
            """INSERT INTO user_challenges
               (created_at, game_type, prompt, accepted_answers,
                difficulty, answer_format, explanation)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (t, game_type, prompt.strip(), json.dumps(cleaned),
             difficulty, answer_format, explanation),
        )
        return cur.lastrowid


def list_user_challenges(game_type: str | None = None) -> list[dict]:
    where = ""
    args: list = []
    if game_type:
        where = "WHERE game_type = ?"
        args = [game_type]
    with conn() as c:
        rows = c.execute(
            f"SELECT * FROM user_challenges {where} ORDER BY created_at DESC",
            args,
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["accepted_answers"] = json.loads(d["accepted_answers"])
            except json.JSONDecodeError:
                d["accepted_answers"] = []
            out.append(d)
        return out


def delete_user_challenge(challenge_id: int) -> None:
    with conn() as c:
        c.execute("DELETE FROM user_challenges WHERE id = ?", (challenge_id,))


def increment_user_challenge_uses(challenge_id: int) -> None:
    with conn() as c:
        c.execute(
            "UPDATE user_challenges SET times_used = times_used + 1 WHERE id = ?",
            (challenge_id,),
        )


def arena_recent(limit: int = 20) -> list[dict]:
    """Recent rounds, grouped by challenge_id + created_at minute bucket."""
    with conn() as c:
        rows = c.execute(
            """SELECT * FROM game_results
               ORDER BY created_at DESC LIMIT ?""",
            (limit * 6,),  # gather extra so we can group
        ).fetchall()
        out = []
        seen: set = set()
        for r in rows:
            key = (r["challenge_id"], (r["created_at"] // 60_000))
            if key in seen:
                continue
            seen.add(key)
            out.append(dict(r))
            if len(out) >= limit:
                break
        return out


# ---------------------------------------------------------------------------
# Aggregate stats
# ---------------------------------------------------------------------------
def stats() -> dict:
    with conn() as c:
        s = c.execute(
            """SELECT COUNT(*) AS sessions FROM sessions WHERE archived = 0"""
        ).fetchone()
        t = c.execute(
            """SELECT COUNT(*) AS turns,
                      COALESCE(SUM(cost_cents), 0) AS cost_cents,
                      COALESCE(SUM(tokens_in), 0) AS tokens_in,
                      COALESCE(SUM(tokens_out), 0) AS tokens_out
               FROM turns"""
        ).fetchone()
        by_mode = c.execute(
            """SELECT mode, COUNT(*) AS n FROM turns GROUP BY mode
               ORDER BY n DESC"""
        ).fetchall()
        return {
            "sessions": s["sessions"],
            "turns": t["turns"],
            "cost_cents": t["cost_cents"],
            "tokens_in": t["tokens_in"],
            "tokens_out": t["tokens_out"],
            "by_mode": [dict(r) for r in by_mode],
        }
