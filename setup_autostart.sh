#!/bin/bash
# ─────────────────────────────────────────────────
#  NOVA Auto-Start Setup (macOS)
# ─────────────────────────────────────────────────

set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLIST_PATH="$HOME/Library/LaunchAgents/com.nova.assistant.plist"

echo "⚙️  Configuring NOVA to start automatically on login..."

cat > "$PLIST_PATH" << EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.nova.assistant</string>
    <key>ProgramArguments</key>
    <array>
        <string>$SCRIPT_DIR/start.sh</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <false/>
    <key>StandardOutPath</key>
    <string>$SCRIPT_DIR/nova.log</string>
    <key>StandardErrorPath</key>
    <string>$SCRIPT_DIR/nova_error.log</string>
</dict>
</plist>
EOF

# Load the plist to apply immediately
launchctl unload "$PLIST_PATH" 2>/dev/null || true
launchctl load "$PLIST_PATH"

echo "✅ NOVA Auto-Start configured!"
echo "If you ever wish to disable it, run: launchctl unload $PLIST_PATH"
