#!/usr/bin/env bash
set -euo pipefail

SCRIPTS_DIR="/home/$USER/Projects/pipelines/scripts"
START_TIME=$(date)

echo "PIPELINE STARTING... $START_TIME"

python3 "$SCRIPTS_DIR/sc_1.py"

END_TIME=$(date)
echo "PIPELINE STOPPED... $END_TIME"
