from flask import Flask
from apscheduler.schedulers.background import BackgroundScheduler
import threading
from datetime import datetime
from flask_restful import Api, Resource
import subprocess
import json

app = Flask(__name__)
api = Api(app)

cache_lock = threading.Lock()
cached_data = {"status": "init", "data": None, "last_updated": None}

def data_updater():
   print("updating...")
   cmd = subprocess.run(["nmap", "-sn", "192.168.100.0/24", "|", "python3", "/home/$USER/scripts/.mapjson.py"], capture_output=True, text=True, check=True, timeout=60)
   with cache_lock:
        cached_data["data"] = cmd.stdout.strip()
        cached_data["last_updated"] = datetime.now().isoformat()

thread = BackgroundScheduler()
thread.add_job(func=data_updater, trigger="interval", seconds=20)
thread.start()


class DefaultClass(Resource):
    def get(self):
        with cache_lock:
            return cached_data


api.add_resource(DefaultClass, "/data")


data_updater()
