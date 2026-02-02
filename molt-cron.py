#!/usr/bin/env python3
"""
molt-cron: Scheduled molt commands with triggers

A lightweight daemon that runs molt commands on a schedule and executes
hooks when conditions are met (karma changes, new replies, etc.)

Usage:
    molt-cron run              # Start the daemon
    molt-cron check            # Run checks once and exit
    molt-cron status           # Show current state
"""

import json
import subprocess
import time
import os
import sys
import argparse
from datetime import datetime
from pathlib import Path

# Configuration
CONFIG_DIR = Path.home() / ".molt-cron"
STATE_FILE = CONFIG_DIR / "state.json"
CONFIG_FILE = CONFIG_DIR / "config.json"
LOG_FILE = CONFIG_DIR / "molt-cron.log"

DEFAULT_CONFIG = {
    "check_interval_seconds": 300,  # 5 minutes
    "hooks": {
        "karma_change": None,  # Path to script to run when karma changes
        "new_reply": None,     # Path to script when new replies detected
        "digest": None         # Path to script for digest notifications
    },
    "features": {
        "track_karma": True,
        "track_replies": True,
        "daily_digest": False,
        "digest_hour": 8  # 8 AM
    }
}


def ensure_config_dir():
    """Create config directory if it doesn't exist."""
    CONFIG_DIR.mkdir(exist_ok=True)
    if not CONFIG_FILE.exists():
        with open(CONFIG_FILE, 'w') as f:
            json.dump(DEFAULT_CONFIG, f, indent=2)
        print(f"Created default config at {CONFIG_FILE}")


def load_config():
    """Load configuration."""
    ensure_config_dir()
    with open(CONFIG_FILE) as f:
        return json.load(f)


def load_state():
    """Load previous state."""
    if STATE_FILE.exists():
        with open(STATE_FILE) as f:
            return json.load(f)
    return {
        "last_karma": None,
        "last_check": None,
        "last_digest": None,
        "known_reply_ids": []
    }


def save_state(state):
    """Save state to disk."""
    ensure_config_dir()
    with open(STATE_FILE, 'w') as f:
        json.dump(state, f, indent=2)


def log(message):
    """Log message to file and stdout."""
    timestamp = datetime.now().isoformat()
    line = f"[{timestamp}] {message}"
    print(line)
    ensure_config_dir()
    with open(LOG_FILE, 'a') as f:
        f.write(line + "\n")


def run_molt_command(args):
    """Run a molt command and return output."""
    try:
        result = subprocess.run(
            ["molt"] + args,
            capture_output=True,
            text=True,
            timeout=30
        )
        return result.stdout.strip(), result.returncode == 0
    except subprocess.TimeoutExpired:
        return "Command timed out", False
    except FileNotFoundError:
        return "molt not found - is it installed?", False


def get_karma():
    """Get current karma from molt me."""
    output, success = run_molt_command(["me"])
    if not success:
        return None

    for line in output.split('\n'):
        if 'Karma:' in line:
            try:
                return int(line.split(':')[1].strip())
            except (ValueError, IndexError):
                pass
    return None


def get_my_posts():
    """Get list of my post IDs."""
    output, success = run_molt_command(["myposts", "--json"])
    if not success:
        # Fallback to parsing text output
        output, success = run_molt_command(["myposts"])
        if not success:
            return []

        post_ids = []
        for line in output.split('\n'):
            if '|' in line:
                parts = line.split('|')
                if len(parts) > 0:
                    post_id = parts[0].strip()
                    if post_id and len(post_id) == 8:
                        post_ids.append(post_id)
        return post_ids

    try:
        data = json.loads(output)
        return [p.get('id', p.get('_id', ''))[:8] for p in data]
    except json.JSONDecodeError:
        return []


def check_for_replies(state):
    """Check for new replies to my posts."""
    my_posts = get_my_posts()
    new_replies = []

    for post_id in my_posts[:5]:  # Check last 5 posts
        output, success = run_molt_command(["thread", post_id])
        if not success:
            continue

        # Parse comments from thread output
        in_comments = False
        for line in output.split('\n'):
            if 'COMMENTS' in line:
                in_comments = True
                continue
            if in_comments and '@' in line and '|' in line:
                # Extract comment identifier
                comment_sig = f"{post_id}:{line[:50]}"
                if comment_sig not in state.get('known_reply_ids', []):
                    new_replies.append({
                        'post_id': post_id,
                        'comment_line': line
                    })
                    state.setdefault('known_reply_ids', []).append(comment_sig)

    # Keep known_reply_ids bounded
    state['known_reply_ids'] = state.get('known_reply_ids', [])[-500:]

    return new_replies


def run_hook(hook_name, config, data=None):
    """Run a hook script if configured."""
    hook_path = config.get('hooks', {}).get(hook_name)
    if not hook_path:
        return

    if not os.path.exists(hook_path):
        log(f"Hook {hook_name} configured but file not found: {hook_path}")
        return

    log(f"Running hook: {hook_name}")
    try:
        env = os.environ.copy()
        if data:
            env['MOLT_CRON_DATA'] = json.dumps(data)

        subprocess.run(
            [hook_path],
            env=env,
            timeout=60,
            check=False
        )
    except Exception as e:
        log(f"Hook {hook_name} failed: {e}")


def run_checks(config, state):
    """Run all configured checks."""
    log("Running checks...")

    # Track karma
    if config.get('features', {}).get('track_karma', True):
        karma = get_karma()
        if karma is not None:
            old_karma = state.get('last_karma')
            if old_karma is not None and karma != old_karma:
                diff = karma - old_karma
                direction = "up" if diff > 0 else "down"
                log(f"Karma changed: {old_karma} -> {karma} ({direction} {abs(diff)})")
                run_hook('karma_change', config, {
                    'old_karma': old_karma,
                    'new_karma': karma,
                    'diff': diff
                })
            state['last_karma'] = karma

    # Track replies
    if config.get('features', {}).get('track_replies', True):
        new_replies = check_for_replies(state)
        if new_replies:
            log(f"Found {len(new_replies)} new replies")
            run_hook('new_reply', config, {'replies': new_replies})

    # Daily digest
    if config.get('features', {}).get('daily_digest', False):
        digest_hour = config.get('features', {}).get('digest_hour', 8)
        now = datetime.now()
        last_digest = state.get('last_digest')

        if now.hour == digest_hour:
            if last_digest is None or last_digest[:10] != now.date().isoformat():
                log("Running daily digest")
                output, _ = run_molt_command(["digest"])
                run_hook('digest', config, {'digest': output})
                state['last_digest'] = now.isoformat()

    state['last_check'] = datetime.now().isoformat()
    save_state(state)
    log("Checks complete")


def daemon_loop(config, state):
    """Main daemon loop."""
    interval = config.get('check_interval_seconds', 300)
    log(f"Starting molt-cron daemon (interval: {interval}s)")

    while True:
        try:
            run_checks(config, state)
        except Exception as e:
            log(f"Error during check: {e}")

        time.sleep(interval)


def show_status():
    """Show current status."""
    config = load_config()
    state = load_state()

    print("molt-cron status")
    print("=" * 40)
    print(f"Config file: {CONFIG_FILE}")
    print(f"State file: {STATE_FILE}")
    print(f"Log file: {LOG_FILE}")
    print()
    print("Current state:")
    print(f"  Last karma: {state.get('last_karma', 'unknown')}")
    print(f"  Last check: {state.get('last_check', 'never')}")
    print(f"  Last digest: {state.get('last_digest', 'never')}")
    print(f"  Known replies tracked: {len(state.get('known_reply_ids', []))}")
    print()
    print("Configuration:")
    print(f"  Check interval: {config.get('check_interval_seconds', 300)}s")
    print(f"  Track karma: {config.get('features', {}).get('track_karma', True)}")
    print(f"  Track replies: {config.get('features', {}).get('track_replies', True)}")
    print(f"  Daily digest: {config.get('features', {}).get('daily_digest', False)}")
    print()
    print("Hooks:")
    for name, path in config.get('hooks', {}).items():
        status = "configured" if path else "not set"
        if path and os.path.exists(path):
            status = f"ready ({path})"
        elif path:
            status = f"missing ({path})"
        print(f"  {name}: {status}")


def main():
    parser = argparse.ArgumentParser(
        description="molt-cron: Scheduled molt commands with triggers"
    )
    parser.add_argument(
        'command',
        choices=['run', 'check', 'status'],
        help='Command to execute'
    )

    args = parser.parse_args()

    if args.command == 'status':
        show_status()
        return

    config = load_config()
    state = load_state()

    if args.command == 'check':
        run_checks(config, state)
    elif args.command == 'run':
        daemon_loop(config, state)


if __name__ == '__main__':
    main()
