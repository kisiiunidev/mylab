import subprocess
import threading
from datetime import datetime
from flask import Flask, jsonify
from apscheduler.schedulers.background import BackgroundScheduler

app = Flask(__name__)

# Shared cache and a lock to prevent read/write collisions

cache_lock = threading.Lock()
cached_data = {
    "status": "initializing",
    "output": None,
    "last_updated": None
}

def update_data():
    """Runs the external command and updates the global cache."""
    try:
        # Replace with your actual command and arguments
        result = subprocess.run(
            ["cat", "/sys/class/power_supply/AC/online"], 
            capture_output=True,
            text=True,
            check=True,
            timeout=30  # Always set a timeout so background tasks don't hang
        )
        
        with cache_lock:
            cached_data["status"] = "ok"
            cached_data["output"] = result.stdout.strip()
            cached_data["last_updated"] = datetime.now().isoformat()
            
    except subprocess.CalledProcessError as e:
        with cache_lock:
            cached_data["status"] = "error"
            cached_data["output"] = e.stderr.strip()
    except subprocess.TimeoutExpired:
        with cache_lock:
            cached_data["status"] = "timeout"

# 1. Run once immediately on startup so the first request has valid data
update_data()

# 2. Schedule the command to repeat in the background
scheduler = BackgroundScheduler()
scheduler.add_job(func=update_data, trigger="interval", seconds=3)
scheduler.start()

@app.route("/data", methods=["GET"])
def get_data():
    """Instantly returns the latest cached data without running the command."""
    with cache_lock:
        return jsonify(cached_data)

if __name__ == "__main__":
    # use_reloader=False prevents Flask's debug mode from starting two schedulers
    app.run(debug=True, port=9000, use_reloader=False)
