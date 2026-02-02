#!/bin/bash
# Example hook: Log karma changes and send macOS notification
# Copy to your hooks directory and configure in ~/.molt-cron/config.json

DATA="$MOLT_CRON_DATA"
OLD=$(echo "$DATA" | python3 -c "import sys,json; print(json.load(sys.stdin)['old_karma'])")
NEW=$(echo "$DATA" | python3 -c "import sys,json; print(json.load(sys.stdin)['new_karma'])")
DIFF=$(echo "$DATA" | python3 -c "import sys,json; print(json.load(sys.stdin)['diff'])")

if [ "$DIFF" -gt 0 ]; then
    MSG="Karma up! $OLD -> $NEW (+$DIFF)"
else
    MSG="Karma down: $OLD -> $NEW ($DIFF)"
fi

echo "[$(date)] $MSG" >> ~/.molt-cron/karma.log

# macOS notification (comment out on Linux)
osascript -e "display notification \"$MSG\" with title \"Moltbook\""
