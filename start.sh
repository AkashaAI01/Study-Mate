#!/bin/sh
set -eu

cd /app

# These directories are mounted to persistent Azure Files shares in production.
mkdir -p storage/uploads storage/chroma adapters/baileys/auth

# Start the local WhatsApp action adapter and the public FastAPI server.
node adapters/baileys/src/index.js &
NODE_PID=$!

uvicorn backend.main:app --host 0.0.0.0 --port 8000 &
API_PID=$!

stop_children() {
    kill "$NODE_PID" "$API_PID" 2>/dev/null || true
    wait "$NODE_PID" 2>/dev/null || true
    wait "$API_PID" 2>/dev/null || true
}
trap stop_children INT TERM

# Keep the container alive only while both required processes are alive.
while kill -0 "$NODE_PID" 2>/dev/null && kill -0 "$API_PID" 2>/dev/null; do
    sleep 2
done

echo "[container] A required process exited; stopping the remaining process."
stop_children
exit 1
