# Deriv Market Learning Assistant

A Flask monitoring application for Deriv's public market-data API. It collects ticks for **Volatility 100 (1s), `1HZ100V`**, stores them in SQLite, builds five-minute UP/DOWN training examples, and trains/evaluates a Random Forest classifier.

**Monitoring-only:** the application does not authenticate to a Deriv account, request an account token, place orders, or execute trades.

## What it does

- Connects to Deriv's public WebSocket endpoint (no account token required).
- Requests up to 5,000 historical ticks on connection, then subscribes to live ticks.
- Stores raw ticks in `database/deriv.sqlite3`.
- Builds feature snapshots every 10 seconds from rolling price history.
- Labels each sample by comparing its price with the first available tick at or after 300 seconds (five minutes) later.
- Trains a Random Forest once at least 100 labelled samples are available.
- Uses chronological 80/20 train/test separation; the dashboard shows holdout accuracy and balanced accuracy.
- Logs live model predictions and resolves their outcomes after five minutes.
- Shows collection status, model evaluation and resolved prediction accuracy.

## Requirements

- Python 3.10+
- Internet connection
- Deriv public market-data API access

## Install on Kali Linux / Ubuntu

```bash
unzip deriv-assistant.zip
cd deriv-assistant
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
python app.py
```

Open `http://127.0.0.1:5000`.

## Install on Windows PowerShell

```powershell
py -m venv venv
venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env
python app.py
```

Open `http://127.0.0.1:5000`.

## Configuration

The requested market and horizon are set by default:

- Symbol: `1HZ100V`
- Forecast horizon: 300 seconds (5 minutes)
- Sample spacing: 10 seconds
- Historical warm-up request: 5,000 ticks

Optional `.env` settings:

```env
DERIV_SYMBOL=1HZ100V
HISTORY_COUNT=5000
FLASK_HOST=127.0.0.1
FLASK_PORT=5000
# DATABASE_PATH=/absolute/path/to/deriv.sqlite3
```

The five-minute horizon is intentionally fixed in `app.py` so that the sample labels, evaluation and dashboard remain consistent.

## API endpoints

- `GET /` — dashboard
- `GET /api/market` — live market state and recent price history
- `GET /api/stats` — tick counts, training counts, model evaluation and prediction accuracy
- `GET /api/predictions` — recent model predictions and their resolved outcomes
- `GET /health` — WebSocket and database status

## Database tables

- `ticks`: timestamped raw market prices
- `samples`: engineered feature vectors and five-minute UP/DOWN labels
- `predictions`: model forecasts, probabilities and resolved outcomes

SQLite uses WAL mode. Back up the database file while the application is stopped for a consistent copy.

## How the label works

For each sampled tick, the application looks for the first recorded tick at or after `sample timestamp + 300 seconds`. If that future price is greater than the sample price, the label is UP; otherwise it is DOWN. If the future tick has not arrived yet, the sample remains pending and is labelled when enough data arrives.

The model uses past returns, moving-average gaps, rolling volatility, RSI-like momentum and recent price range. It does not use future prices as input features.

## Important interpretation limits

- A Random Forest is not guaranteed to predict future movements accurately.
- A 5-minute forecast on a 1-second synthetic index can be noisy; correlated samples can make results look stronger than they generalize.
- The holdout evaluation is chronological, but repeated model retraining and market regime changes mean future performance may differ.
- A directional accuracy score is not a profitability score. It excludes payout terms, execution, spreads, fees and risk management.
- Collect data over multiple market periods and inspect the number of resolved predictions before drawing conclusions.
- This application does not place trades. Do not add live-account credentials to this project.

## Project structure

```text
deriv-assistant/
├── app.py
├── database.py
├── ml_model.py
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
├── templates/
│   └── index.html
└── database/
    └── deriv.sqlite3   # created automatically at runtime
```
