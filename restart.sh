#!/bin/bash
# ─────────────────────────────────────────────────
#  NOVA Restart Script — One-Click Service Reset
# ─────────────────────────────────────────────────

set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "🔄 Restarting NOVA Services..."

# 1. Kill existing backend (port 8000)
echo "Stopping Backend..."
lsof -ti:8000 | xargs kill -9 2>/dev/null || true

# 2. Kill existing frontend (port 5173)
echo "Stopping Frontend..."
lsof -ti:5173 | xargs kill -9 2>/dev/null || true

# 3. Wait a moment for ports to clear
sleep 1

# 4. Start services again via start.sh
echo "✅ Old services stopped. Launching start.sh..."
exec "$SCRIPT_DIR/start.sh"
