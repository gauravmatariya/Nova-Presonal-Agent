#!/bin/bash
# ─────────────────────────────────────────────────
#  NOVA Startup Script — starts both servers
# ─────────────────────────────────────────────────

set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo ""
echo "  ┌─────────────────────────────────────┐"
echo "  │       NOVA OS v2.0 — Starting     │"
echo "  └─────────────────────────────────────┘"
echo ""

# ── Backend ──────────────────────────────────────
echo "▶  Starting NOVA Backend (port 8000)..."
cd "$SCRIPT_DIR/backend"

# Activate venv
if [ -f "venv/bin/activate" ]; then
  source venv/bin/activate
else
  echo "   ⚠️  No venv found. Creating one..."
  python3 -m venv venv
  source venv/bin/activate
  pip install fastapi uvicorn psutil --quiet
fi

# Kill any existing backend on 8000
lsof -ti:8000 | xargs kill -9 2>/dev/null || true

# Start backend in background with auto-restart loop
(
  while true; do
    uvicorn main:app --host 127.0.0.1 --port 8000
    echo "⚠️ Backend crashed or stopped. Restarting in 2s..."
    sleep 2
  done
) &
BACKEND_PID=$!
echo "   ✅ Backend PID: $BACKEND_PID (Auto-restart enabled)"

# ── Frontend ─────────────────────────────────────
echo "▶  Starting NOVA Frontend (port 5173)..."
cd "$SCRIPT_DIR/frontend"

# Kill any existing process on 5173
lsof -ti:5173 | xargs kill -9 2>/dev/null || true

# Start frontend in background with auto-restart loop
(
  while true; do
    npm run dev
    echo "⚠️ Frontend crashed or stopped. Restarting in 2s..."
    sleep 2
  done
) &
FRONTEND_PID=$!
echo "   ✅ Frontend PID: $FRONTEND_PID (Auto-restart enabled)"

# ── Done ─────────────────────────────────────────
echo ""
echo "  ✅ NOVA is starting up!"
echo "  ─────────────────────────────────────────"
echo "  Frontend  →  http://localhost:5173"
echo "  Backend   →  http://localhost:8000"
echo "  ─────────────────────────────────────────"
echo "  Press Ctrl+C to stop both servers."
echo ""

# Wait for both and trap Ctrl+C
trap "echo ''; echo '  Shutting down NOVA...'; kill -9 $BACKEND_PID $FRONTEND_PID 2>/dev/null; lsof -ti:8000 | xargs kill -9 2>/dev/null; lsof -ti:5173 | xargs kill -9 2>/dev/null; exit 0" INT
wait
