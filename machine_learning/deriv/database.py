"""SQLite persistence for Deriv ticks, five-minute samples and predictions."""
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("DATABASE_PATH", BASE_DIR / "database" / "deriv.sqlite3"))


def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def connection():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with connection() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS ticks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            epoch INTEGER NOT NULL,
            price REAL NOT NULL,
            UNIQUE(symbol, epoch, price)
        );
        CREATE INDEX IF NOT EXISTS idx_ticks_symbol_epoch ON ticks(symbol, epoch);

        CREATE TABLE IF NOT EXISTS samples (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            sample_epoch INTEGER NOT NULL,
            target_epoch INTEGER NOT NULL,
            features_json TEXT NOT NULL,
            label INTEGER,
            target_price REAL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(symbol, sample_epoch)
        );
        CREATE INDEX IF NOT EXISTS idx_samples_training ON samples(symbol, label, sample_epoch);

        CREATE TABLE IF NOT EXISTS predictions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            created_epoch INTEGER NOT NULL,
            target_epoch INTEGER NOT NULL,
            predicted_direction TEXT NOT NULL,
            probability_up REAL NOT NULL,
            probability_down REAL NOT NULL,
            model_version TEXT NOT NULL,
            features_json TEXT NOT NULL,
            actual_direction TEXT,
            actual_price REAL,
            resolved INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_predictions_recent ON predictions(symbol, created_epoch DESC);
        CREATE INDEX IF NOT EXISTS idx_predictions_pending ON predictions(symbol, resolved, target_epoch);
        """)


def insert_ticks(symbol, ticks):
    if not ticks:
        return 0
    rows = [(symbol, int(epoch), float(price)) for epoch, price in ticks]
    with connection() as conn:
        before = conn.total_changes
        conn.executemany(
            "INSERT OR IGNORE INTO ticks(symbol, epoch, price) VALUES (?, ?, ?)", rows
        )
        return conn.total_changes - before


def get_recent_ticks(symbol, limit=1200):
    with connection() as conn:
        rows = conn.execute(
            "SELECT epoch, price FROM ticks WHERE symbol=? ORDER BY epoch DESC, id DESC LIMIT ?",
            (symbol, limit),
        ).fetchall()
    return [(int(row["epoch"]), float(row["price"])) for row in reversed(rows)]


def get_tick_count(symbol):
    with connection() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM ticks WHERE symbol=?", (symbol,)).fetchone()[0])


def get_sample_count(symbol, labelled_only=False):
    query = "SELECT COUNT(*) FROM samples WHERE symbol=?"
    if labelled_only:
        query += " AND label IS NOT NULL"
    with connection() as conn:
        return int(conn.execute(query, (symbol,)).fetchone()[0])


def add_sample(symbol, epoch, features, horizon=300):
    with connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO samples(symbol, sample_epoch, target_epoch, features_json) VALUES (?, ?, ?, ?)",
            (symbol, int(epoch), int(epoch) + horizon, json.dumps(features, separators=(",", ":"))),
        )


def resolve_samples(symbol, now_epoch):
    """Label samples using the first observed tick at/after their 5-minute target."""
    with connection() as conn:
        conn.execute("""
            UPDATE samples
               SET label = CASE WHEN (
                    SELECT t.price FROM ticks t
                     WHERE t.symbol=samples.symbol AND t.epoch>=samples.target_epoch
                     ORDER BY t.epoch ASC, t.id ASC LIMIT 1
               ) > (
                    SELECT s.price FROM ticks s
                     WHERE s.symbol=samples.symbol AND s.epoch<=samples.sample_epoch
                     ORDER BY s.epoch DESC, s.id DESC LIMIT 1
               ) THEN 1 ELSE 0 END,
                   target_price = (
                    SELECT t.price FROM ticks t
                     WHERE t.symbol=samples.symbol AND t.epoch>=samples.target_epoch
                     ORDER BY t.epoch ASC, t.id ASC LIMIT 1
                   )
             WHERE symbol=? AND label IS NULL AND target_epoch<=?
               AND EXISTS (SELECT 1 FROM ticks t WHERE t.symbol=samples.symbol AND t.epoch>=samples.target_epoch)
        """, (symbol, int(now_epoch)))
        conn.execute("""
            UPDATE predictions
               SET actual_price=(SELECT t.price FROM ticks t
                    WHERE t.symbol=predictions.symbol AND t.epoch>=predictions.target_epoch
                    ORDER BY t.epoch ASC, t.id ASC LIMIT 1),
                   actual_direction=CASE WHEN (
                    SELECT t.price FROM ticks t WHERE t.symbol=predictions.symbol
                    AND t.epoch>=predictions.target_epoch ORDER BY t.epoch ASC, t.id ASC LIMIT 1
                   ) > (
                    SELECT t.price FROM ticks t WHERE t.symbol=predictions.symbol
                    AND t.epoch<=predictions.created_epoch ORDER BY t.epoch DESC, t.id DESC LIMIT 1
                   ) THEN 'UP' ELSE 'DOWN' END,
                   resolved=1
             WHERE symbol=? AND resolved=0 AND target_epoch<=?
               AND EXISTS (SELECT 1 FROM ticks t WHERE t.symbol=predictions.symbol AND t.epoch>=predictions.target_epoch)
        """, (symbol, int(now_epoch)))


def add_prediction(symbol, epoch, direction, p_up, features, model_version, horizon=300):
    with connection() as conn:
        conn.execute("""
            INSERT INTO predictions(
                symbol, created_epoch, target_epoch, predicted_direction,
                probability_up, probability_down, model_version, features_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (symbol, int(epoch), int(epoch) + horizon, direction, float(p_up),
              1.0 - float(p_up), model_version,
              json.dumps(features, separators=(",", ":"))))


def get_training_rows(symbol):
    with connection() as conn:
        rows = conn.execute(
            "SELECT sample_epoch, features_json, label FROM samples WHERE symbol=? AND label IS NOT NULL ORDER BY sample_epoch ASC",
            (symbol,),
        ).fetchall()
    return [(int(r["sample_epoch"]), json.loads(r["features_json"]), int(r["label"])) for r in rows]


def get_recent_predictions(symbol, limit=30):
    with connection() as conn:
        rows = conn.execute("""
            SELECT created_epoch, target_epoch, predicted_direction, probability_up,
                   probability_down, actual_direction, resolved, model_version
              FROM predictions WHERE symbol=? ORDER BY created_epoch DESC LIMIT ?
        """, (symbol, limit)).fetchall()
    return [dict(row) for row in rows]


def get_prediction_stats(symbol):
    with connection() as conn:
        row = conn.execute("""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN resolved=1 THEN 1 ELSE 0 END) AS resolved,
                   SUM(CASE WHEN resolved=1 AND predicted_direction=actual_direction THEN 1 ELSE 0 END) AS correct
              FROM predictions WHERE symbol=?
        """, (symbol,)).fetchone()
    total = int(row["total"] or 0)
    resolved = int(row["resolved"] or 0)
    correct = int(row["correct"] or 0)
    return {"total": total, "resolved": resolved, "correct": correct,
            "accuracy": round(correct / resolved * 100, 2) if resolved else None}


def get_db_summary(symbol):
    with connection() as conn:
        row = conn.execute("""
            SELECT MIN(epoch) AS first_epoch, MAX(epoch) AS last_epoch
              FROM ticks WHERE symbol=?
        """, (symbol,)).fetchone()
    return {"tick_count": get_tick_count(symbol),
            "sample_count": get_sample_count(symbol),
            "labelled_samples": get_sample_count(symbol, True),
            "first_epoch": row["first_epoch"], "last_epoch": row["last_epoch"]}
