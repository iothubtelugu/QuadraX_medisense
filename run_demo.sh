#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

echo "================================================================"
echo "  MediSense AI - Intelligent Medication Dispenser (Local Demo)"
echo "================================================================"

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] python3 is not installed. Please install Python 3.10+."
  exit 1
fi

PYTHON=python3
if [ -x .venv/bin/python ] && .venv/bin/python -c "import fastapi, uvicorn, pydantic, httpx, websockets, qrcode" >/dev/null 2>&1; then
  PYTHON=.venv/bin/python
fi
if ! "$PYTHON" -c "import fastapi, uvicorn, pydantic, httpx, websockets, qrcode" >/dev/null 2>&1; then
  echo "[ERROR] Missing Python packages. See README.md for offline setup."
  exit 1
fi

LOCAL_IP="$("$PYTHON" -c 'from config import get_local_ip; print(get_local_ip())')"
PORT="${PORT:-8000}"

echo ""
echo "STARTING SERVER"
echo "MediSense AI - Two Device Demo"
echo ""
echo "Dispenser:            http://127.0.0.1:${PORT}/device"
echo "Caregiver Dashboard:  http://127.0.0.1:${PORT}/dashboard"
echo "Smartphone URL:       http://${LOCAL_IP}:${PORT}/dashboard"
echo "QR Code URL:          http://127.0.0.1:${PORT}/api/qr?target=dashboard"
echo ""

if [[ -z "${MEDISENSE_NO_BROWSER:-}" ]] && command -v xdg-open >/dev/null 2>&1; then
  (sleep 1 && xdg-open "http://127.0.0.1:${PORT}/device" >/dev/null 2>&1) &
fi

exec "$PYTHON" -m uvicorn app:app --host 0.0.0.0 --port "${PORT}"
