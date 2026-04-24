#!/bin/bash
# ─────────────────────────────────────────────────
#  JARVIS Startup Script — starts both servers
# ─────────────────────────────────────────────────

set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo ""
echo "  ┌─────────────────────────────────────┐"
echo "  │       JARVIS OS v2.0 — Starting     │"
echo "  └─────────────────────────────────────┘"
echo ""

# ── Backend ──────────────────────────────────────
echo "▶  Starting JARVIS Backend (port 8000)..."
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

# Start backend in background
uvicorn main:app --host 127.0.0.1 --port 8000 --reload &
BACKEND_PID=$!
echo "   ✅ Backend PID: $BACKEND_PID"

# ── Frontend ─────────────────────────────────────
echo "▶  Starting JARVIS Frontend (port 5173)..."
cd "$SCRIPT_DIR/frontend"

# Kill any existing process on 5173
lsof -ti:5173 | xargs kill -9 2>/dev/null || true

# Start frontend
npm run dev &
FRONTEND_PID=$!
echo "   ✅ Frontend PID: $FRONTEND_PID"

# ── Done ─────────────────────────────────────────
echo ""
echo "  ✅ JARVIS is starting up!"
echo "  ─────────────────────────────────────────"
echo "  Frontend  →  http://localhost:5173"
echo "  Backend   →  http://localhost:8000"
echo "  ─────────────────────────────────────────"
echo "  Press Ctrl+C to stop both servers."
echo ""

# Wait for both and trap Ctrl+C
trap "echo ''; echo '  Shutting down JARVIS...'; kill $BACKEND_PID $FRONTEND_PID 2>/dev/null; exit 0" INT
wait
