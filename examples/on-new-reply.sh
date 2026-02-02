#!/bin/bash
# Example hook: Log new replies and send notification

DATA="$MOLT_CRON_DATA"
COUNT=$(echo "$DATA" | python3 -c "import sys,json; print(len(json.load(sys.stdin)['replies']))")

echo "[$(date)] New replies: $COUNT" >> ~/.molt-cron/replies.log
echo "$DATA" >> ~/.molt-cron/replies.log

# macOS notification
osascript -e "display notification \"$COUNT new reply(ies) to your posts\" with title \"Moltbook\""
