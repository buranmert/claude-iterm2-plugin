#!/usr/bin/env python
"""
Usage:
    iterm.py <state>

States:
    ready       - Session started/idle (green)
    working     - Task in progress (light blue)
    error       - Task failed (red)
    done        - Task done (bright green)
    question    - Needs input (yellow)
    session_end - Session ended (restores default profile)

Requirements:
    - iTerm2 with Python API enabled (Settings > General > Magic > Enable Python API)
    - iterm2 Python module: pip install iterm2
    - terminal-notifier: brew install terminal-notifier
"""

import os
import sys
import json
import select
import subprocess
import asyncio

import iterm2
from iterm_shared import get_session_id, get_session

# State configuration: state -> (r, g, b, badge, title, notify)
STATES = {
    "ready":     (120, 240, 120, "✓ Ready",     "✓ Claude", False),
    "thinking":  (100, 150, 255, "💭 Thinking", "💭 Claude", False),
    "working":   (150, 200, 255, "⚙️ Working",  "⚙️ Claude", False),
    "error":     (255, 100, 100, "❌ Error",    "❌ Claude", True),
    "done":      (100, 255, 150, "✅ Done",     "✅ Claude", True),
    "question":  (255, 200, 100, "❓ Question", "❓ Claude", True),
}

# iTerm2

async def set_iterm_session(r: int, g: int, b: int, badge: str, subtitle: str) -> None:
    """Apply color, badge, and subtitle to the current session via the iTerm2 API.

    Sets both combined and separate light/dark tab color properties to avoid
    a profile read round-trip. Uses session-local profile properties to avoid
    affecting other tabs that share the same base profile.
    """
    _, session, _, _ = await get_session()
    if not session:
        return

    color = iterm2.Color(r, g, b)
    local_profile = iterm2.LocalWriteOnlyProfile()
    local_profile.set_badge_text(badge)
    local_profile.set_subtitle(subtitle)
    local_profile.set_tab_color(color)
    local_profile.set_use_tab_color(True)
    local_profile.set_tab_color_dark(color)
    local_profile.set_tab_color_light(color)
    local_profile.set_use_tab_color_dark(True)
    local_profile.set_use_tab_color_light(True)

    await session.async_set_profile_properties(local_profile)

async def reset_iterm_session() -> None:
    """Restore the current session to its default profile state.

    Disables all custom tab color variants, clears the badge and subtitle so
    iTerm2 falls back to whatever the base profile defines.
    """
    _, session, _, _ = await get_session()
    if not session:
        return

    local_profile = iterm2.LocalWriteOnlyProfile()
    local_profile.set_badge_text("")
    local_profile.set_subtitle("")
    local_profile.set_use_tab_color(False)
    local_profile.set_use_tab_color_dark(False)
    local_profile.set_use_tab_color_light(False)

    await session.async_set_profile_properties(local_profile)

def reset_after_delay(delay_seconds: int = 10) -> None:
    """Spawn a detached background process to transition to ready state after a delay.

    Called after the 'done' state so the badge signals "ready for new input"
    once the done indicator has been visible long enough.
    """
    script = os.path.abspath(__file__)
    subprocess.Popen(
        [sys.executable, "-c",
         f"import time; time.sleep({delay_seconds}); "
         f"import subprocess, sys; "
         f"subprocess.run([sys.executable, {repr(script)}, 'ready'])"],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

# git info

def get_project_name() -> str:
    """Get the project name from PWD or CLAUDE_PROJECT_DIR."""
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or os.environ.get("PWD", "")
    if project_dir:
        return os.path.basename(project_dir)
    return "Claude"

def get_git_branch() -> str:
    """Get the current git branch name."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=2,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:
        return ""
    return ""

def get_git_status_summary() -> str:
    """Get a short summary of git status (modified/staged/untracked counts)."""
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True, text=True, timeout=2,
        )
        if result.returncode == 0 and result.stdout.strip():
            lines = result.stdout.strip().split('\n')
            modified = sum(1 for l in lines if l and l[1] == 'M')
            staged = sum(1 for l in lines if l and l[0] in 'MADRC')
            untracked = sum(1 for l in lines if l.startswith('??'))

            parts = []
            if staged:
                parts.append(f"+{staged}")
            if modified:
                parts.append(f"~{modified}")
            if untracked:
                parts.append(f"?{untracked}")

            if parts:
                return " ".join(parts)
    except Exception:
        return ""
    return ""

# Last user prompt

async def save_prompt_to_session(prompt: str) -> None:
    """Store the user prompt as a session variable.

    Saved under 'user.claude_prompt', referenceable in iTerm2 badge/title
    format strings as '\\(user.claude_prompt)'.
    """
    _, session, _, _ = await get_session()
    if not session:
        return
    await session.async_set_variable("user.claude_prompt", prompt)

async def read_prompt_from_session() -> str:
    """Read the last user prompt from the session variable 'user.claude_prompt'."""
    _, session, _, _ = await get_session()
    if not session:
        return ""
    try:
        raw = await session.async_get_variable("user.claude_prompt")
        prompt = ""
        if raw:
            prompt = str(raw)[:100]
            if len(str(raw)) > 100:
                prompt += "…"
        return prompt
    except Exception:
        return "user prompt"

# macOS notification

async def notify(title: str = "", message: str = "", timeout: int = 60) -> None:
    project = get_project_name()
    last_prompt = await read_prompt_from_session()
    session_id = get_session_id()
    alerter_args = [
        "alerter",
        "--title", f"{title} {project}",
        "--message", last_prompt,
        "--subtitle", message,
        "--actions", "View",
        "--group", session_id,
        "--timeout", str(timeout),
    ]
    bg_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alerter_background.py")
    env = os.environ.copy()
    env["ITERM_SESSION_ID"] = session_id
    subprocess.Popen(
        [sys.executable, bg_script] + alerter_args,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )

async def main():
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <state>", file=sys.stderr)
        print(f"States: {', '.join(STATES.keys())}", file=sys.stderr)
        sys.exit(1)

    state = sys.argv[1].lower()

    # Read stdin payload before any async work to avoid losing data while
    # iTerm2 API calls run.
    stdin_payload = {}
    try:
        ready, _, _ = select.select([sys.stdin], [], [], 0.1)
        if ready:
            stdin_payload = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, ValueError):
        pass

    if state == "session_end":
        await reset_iterm_session()
        try:
            subprocess.run(["alerter", "--remove", get_session_id()])
        except Exception:
            pass
        return

    if state not in STATES:
        print(f"Unknown state: {state}", file=sys.stderr)
        print(f"Valid states: {', '.join(STATES.keys())}", file=sys.stderr)
        sys.exit(1)

    r, g, b, badge_base, title_base, should_notify = STATES[state]

    project = get_project_name()
    branch = get_git_branch()
    git_status = get_git_status_summary()

    emoji = title_base.split()[0]
    subtitle_parts = [f"{emoji} {project}"]
    if branch and branch != "HEAD":
        subtitle_parts.append(f"({branch})")
    if git_status:
        subtitle_parts.append(git_status)
    subtitle = " ".join(subtitle_parts)

    badge = f"⚙️ {project}" if state == "working" else badge_base

    await set_iterm_session(r, g, b, badge, subtitle)

    if state == "thinking":
        await save_prompt_to_session(stdin_payload.get("prompt", ""))
    elif state == "done":
        await notify("✅", "")
    elif state == "question":
        n_title = stdin_payload.get("title", "")
        n_message = stdin_payload.get("message", "")
        await notify(f"⁉️ {n_title}", n_message)
    elif state == "error":
        n_title = stdin_payload.get("title", "")
        n_message = stdin_payload.get("message", "")
        await notify(f"❌ {n_title}", n_message)

    if state == "done":
        reset_after_delay(10)


if __name__ == "__main__":
    asyncio.run(main())
