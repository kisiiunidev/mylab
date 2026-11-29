import json
import logging
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone

import websocket
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template

import database as db
from ml_model import make_features, train_and_evaluate

load_dotenv()
app = Flask(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("deriv-assistant")

WS_URL = "wss://api.derivws.com/trading/v1/options/ws/public"
SYMBOL = os.getenv("DERIV_SYMBOL", "1HZ100V")
HORIZON_SECONDS = 300
SAMPLE_INTERVAL_SECONDS = 10
HISTORY_COUNT = int(os.getenv("HISTORY_COUNT", "5000"))
MAX_TICKS = 1500

lock = threading.RLock()
prices = deque(maxlen=MAX_TICKS)
market = {
    "connected": False, "symbol": SYMBOL, "price": None, "epoch": None,
    "updated_at": None, "ticks_received": 0, "error": None,
    "model_ready": False, "signal": "COLLECTING", "probability_up": None,
    "probability_down": None, "model_version": None,
}
model_state = {"model": None, "version": None, "accuracy": None,
               "balanced_accuracy": None, "confusion_matrix": None,
               "train_samples": 0, "test_samples": 0,
               "labelled_samples": 0, "evaluated_at": None}
last_sample_epoch = 0
last_prediction_epoch = 0


def epoch_iso(epoch):
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc).isoformat()


def load_history_into_memory():
    history = db.get_recent_ticks(SYMBOL, MAX_TICKS)
    with lock:
        prices.clear()
        prices.extend(price for _, price in history)
        if history:
            market["price"] = history[-1][1]
            market["epoch"] = history[-1][0]
            market["updated_at"] = epoch_iso(history[-1][0])
            market["ticks_received"] = db.get_tick_count(SYMBOL)


def save_tick(epoch, price):
    global last_sample_epoch, last_prediction_epoch
    db.insert_ticks(SYMBOL, [(epoch, price)])
    with lock:
        prices.append(price)
        market.update(price=price, epoch=epoch, updated_at=epoch_iso(epoch),
                      ticks_received=market["ticks_received"] + 1, error=None)
        feature_prices = list(prices)
        model_snapshot = dict(model_state)

    features = make_features(feature_prices)
    if features is None:
        return

    # Sample every 10 seconds to reduce highly overlapping training examples.
    if epoch - last_sample_epoch >= SAMPLE_INTERVAL_SECONDS:
        db.add_sample(SYMBOL, epoch, features, HORIZON_SECONDS)
        last_sample_epoch = epoch

    db.resolve_samples(SYMBOL, epoch)

    # Do not emit a prediction until the model has enough labelled examples.
    if model_snapshot["model"] is not None and epoch - last_prediction_epoch >= SAMPLE_INTERVAL_SECONDS:
        try:
            probabilities = model_snapshot["model"].predict_proba([features])[0]
            classes = list(model_snapshot["model"].classes_)
            p_up = float(probabilities[classes.index(1)]) if 1 in classes else 0.0
            direction = "UP" if p_up >= 0.5 else "DOWN"
            db.add_prediction(SYMBOL, epoch, direction, p_up, features,
                              model_snapshot["version"], HORIZON_SECONDS)
            last_prediction_epoch = epoch
            with lock:
                market.update(signal=direction, probability_up=round(p_up * 100, 2),
                              probability_down=round((1 - p_up) * 100, 2),
                              model_ready=True, model_version=model_snapshot["version"])
        except Exception:
            logger.exception("Could not generate model prediction")


def import_history(data):
    history = data.get("history") or {}
    times = history.get("times") or []
    quotes = history.get("prices") or []
    rows = []
    for epoch, price in zip(times, quotes):
        try:
            rows.append((int(epoch), float(price)))
        except (TypeError, ValueError):
            continue
    if rows:
        inserted = db.insert_ticks(SYMBOL, rows)
        logger.info("Historical import: %s ticks received, %s new rows saved", len(rows), inserted)
        load_history_into_memory()
        # Create historical feature snapshots; future outcomes are labelled as data permits.
        all_ticks = db.get_recent_ticks(SYMBOL, 20000)
        epochs = [item[0] for item in all_ticks]
        all_prices = [item[1] for item in all_ticks]
        from bisect import bisect_left
        last_epoch = 0
        for index, epoch in enumerate(epochs):
            if epoch - last_epoch < SAMPLE_INTERVAL_SECONDS or index < 301:
                continue
            features = make_features(all_prices[max(0, index - 600):index + 1])
            if features is None:
                continue
            db.add_sample(SYMBOL, epoch, features, HORIZON_SECONDS)
            target_index = bisect_left(epochs, epoch + HORIZON_SECONDS, lo=index + 1)
            if target_index < len(epochs):
                # A tick at/after the target time is already present in the historical response.
                db.resolve_samples(SYMBOL, epochs[target_index])
            last_epoch = epoch
        logger.info("Historical samples prepared; %s labelled examples", db.get_sample_count(SYMBOL, True))


def on_open(ws):
    logger.info("Connected to Deriv public market-data WebSocket")
    with lock:
        market["connected"] = True
        market["error"] = None
    # Historical warm-up first, then subscribe to live ticks.
    ws.send(json.dumps({"ticks_history": SYMBOL, "count": HISTORY_COUNT,
                        "end": "latest", "style": "ticks", "req_id": 1}))
    ws.send(json.dumps({"ticks": SYMBOL, "subscribe": 1, "req_id": 2}))


def on_message(ws, message):
    try:
        data = json.loads(message)
    except json.JSONDecodeError:
        logger.warning("Received non-JSON WebSocket message")
        return
    if data.get("error"):
        error_message = data["error"].get("message", "Unknown Deriv API error")
        logger.error("Deriv API error: %s", error_message)
        with lock:
            market["error"] = error_message
        return
    if data.get("msg_type") == "history":
        import_history(data)
        return
    tick = data.get("tick")
    if not tick or tick.get("symbol", SYMBOL) != SYMBOL:
        return
    try:
        save_tick(int(tick["epoch"]), float(tick["quote"]))
    except (KeyError, TypeError, ValueError):
        logger.warning("Unexpected tick response: %s", data)


def on_error(ws, error):
    logger.error("WebSocket error: %s", error)
    with lock:
        market["error"] = str(error)


def on_close(ws, status_code, message):
    logger.warning("WebSocket closed: %s %s", status_code, message)
    with lock:
        market["connected"] = False


def websocket_worker():
    while True:
        ws = websocket.WebSocketApp(WS_URL, on_open=on_open, on_message=on_message,
                                    on_error=on_error, on_close=on_close)
        try:
            ws.run_forever(ping_interval=30, ping_timeout=10)
        except Exception:
            logger.exception("Unexpected WebSocket worker error")
        with lock:
            market["connected"] = False
        time.sleep(5)


def model_worker():
    """Refresh the evaluation and production model periodically."""
    while True:
        try:
            rows = db.get_training_rows(SYMBOL)
            trained = train_and_evaluate(rows)
            if trained:
                with lock:
                    model_state.update({key: value for key, value in trained.items() if key != "model"})
                    model_state["model"] = trained["model"]
                    market["model_ready"] = True
                    market["model_version"] = trained["version"]
                logger.info("Model trained: %s labelled samples; holdout accuracy %.2f%%",
                            trained["labelled_samples"], trained["accuracy"])
        except Exception:
            logger.exception("Model training failed")
        time.sleep(60)


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/market")
def market_data():
    with lock:
        snapshot = {key: value for key, value in market.items() if key != "model_ready"}
        snapshot["model_ready"] = market["model_ready"]
        snapshot["history"] = list(prices)[-300:]
    return jsonify(snapshot)


@app.get("/api/stats")
def stats():
    summary = db.get_db_summary(SYMBOL)
    summary.update(db.get_prediction_stats(SYMBOL))
    with lock:
        summary["model"] = {key: value for key, value in model_state.items() if key != "model"}
    return jsonify(summary)


@app.get("/api/predictions")
def predictions():
    rows = db.get_recent_predictions(SYMBOL)
    for row in rows:
        row["created_at_iso"] = epoch_iso(row["created_epoch"])
        row["target_at_iso"] = epoch_iso(row["target_epoch"])
    return jsonify(rows)


@app.get("/health")
def health():
    with lock:
        connected = market["connected"]
        error = market["error"]
    return jsonify({"status": "ok", "websocket_connected": connected,
                    "symbol": SYMBOL, "horizon_seconds": HORIZON_SECONDS,
                    "database": str(db.DB_PATH), "error": error})


# Initialize storage and load previously collected prices before starting workers.
db.init_db()
load_history_into_memory()

if __name__ == "__main__":
    threading.Thread(target=websocket_worker, daemon=True, name="deriv-websocket").start()
    threading.Thread(target=model_worker, daemon=True, name="model-trainer").start()
    app.run(host=os.getenv("FLASK_HOST", "127.0.0.1"),
            port=int(os.getenv("FLASK_PORT", "5000")), debug=False, threaded=True)
