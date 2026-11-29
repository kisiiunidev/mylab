"""Feature engineering and chronological Random Forest evaluation."""
from datetime import datetime, timezone
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, confusion_matrix

FEATURE_NAMES = [
    "return_5", "return_20", "return_60", "return_300",
    "sma_gap_5_20", "sma_gap_20_60", "volatility_20", "volatility_60",
    "rsi_14", "momentum_10", "range_60",
]


def make_features(prices):
    values = np.asarray(prices, dtype=float)
    if len(values) < 301 or np.any(~np.isfinite(values)):
        return None
    if np.any(values <= 0):
        return None

    def ret(period):
        return float(values[-1] / values[-1-period] - 1.0)

    returns = np.diff(np.log(values))
    sma5 = float(np.mean(values[-5:]))
    sma20 = float(np.mean(values[-20:]))
    sma60 = float(np.mean(values[-60:]))
    rsi_changes = np.diff(values[-15:])
    gains = np.clip(rsi_changes, 0, None).mean()
    losses = np.abs(np.clip(rsi_changes, None, 0)).mean()
    rsi = 100.0 if losses == 0 and gains > 0 else (50.0 if losses == 0 else 100 - 100 / (1 + gains / losses))
    feats = [
        ret(5), ret(20), ret(60), ret(300),
        sma5 / sma20 - 1.0, sma20 / sma60 - 1.0,
        float(np.std(returns[-20:])), float(np.std(returns[-60:])),
        float(rsi / 100.0), ret(10),
        float((np.max(values[-60:]) - np.min(values[-60:])) / values[-1]),
    ]
    if not np.all(np.isfinite(feats)):
        return None
    return [float(x) for x in feats]


def train_and_evaluate(rows):
    """Train on earlier samples, evaluate on later samples, then fit final model."""
    if len(rows) < 100:
        return None
    X = np.asarray([row[1] for row in rows], dtype=float)
    y = np.asarray([row[2] for row in rows], dtype=int)
    split = int(len(rows) * 0.8)
    if split < 50 or len(np.unique(y[:split])) < 2 or len(np.unique(y[split:])) < 2:
        return None

    eval_model = RandomForestClassifier(
        n_estimators=160, max_depth=8, min_samples_leaf=3,
        class_weight="balanced_subsample", random_state=42, n_jobs=-1,
    )
    eval_model.fit(X[:split], y[:split])
    predicted = eval_model.predict(X[split:])
    accuracy = accuracy_score(y[split:], predicted)
    balanced = balanced_accuracy_score(y[split:], predicted)
    matrix = confusion_matrix(y[split:], predicted, labels=[0, 1]).tolist()

    final_model = RandomForestClassifier(
        n_estimators=160, max_depth=8, min_samples_leaf=3,
        class_weight="balanced_subsample", random_state=42, n_jobs=-1,
    )
    final_model.fit(X, y)
    return {
        "model": final_model,
        "version": "rf-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        "accuracy": round(float(accuracy) * 100, 2),
        "balanced_accuracy": round(float(balanced) * 100, 2),
        "confusion_matrix": matrix,
        "train_samples": int(split),
        "test_samples": int(len(rows) - split),
        "labelled_samples": int(len(rows)),
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }
