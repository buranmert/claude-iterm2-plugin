#!/usr/bin/env python
"""
Usage:
    iterm.py <state>

States:
    ready     - Session started/idle (green)
    working   - Task in progress (light blue)
    error     - Task failed (red)
    complete  - Task done (bright green)
    question  - Needs input (yellow)
    session_end  - Session ended (restores default profile)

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

# State configuration: state -> (r, g, b, badge, title, notify)
# "finished" is handled separately — it resets to default profile instead of applying a color.
STATES = {
    "ready":     (120, 240, 120, "✓ Ready",     "✓ Claude", False),
    "thinking":  (100, 150, 255, "💭 Thinking", "💭 Claude", False),
    "working":   (150, 200, 255, "⚙️ Working",  "⚙️ Claude", False),
    "error":     (255, 100, 100, "❌ Error",    "❌ Claude", True),
    "done":      (100, 255, 150, "✅ Done",     "✅ Claude", True),
    "question":  (255, 200, 100, "❓ Question", "❓ Claude", True),
}

# iTerm2

async def get_session_id() -> str:
    """Get the current session ID."""
    env = os.environ.get("ITERM_SESSION_ID", "")
    return env.split(":")[-1] if ":" in env else env

async def get_session(session_id: str = None) -> tuple[iterm2.App, iterm2.Session, iterm2.Tab, iterm2.Window]:
    """Get the current session, tab, and window."""
    session_id = session_id or await get_session_id()
    if not session_id:
        return None, None, None, None
    connection = await iterm2.Connection.async_create()
    app = await iterm2.async_get_app(connection)
    for window in app.windows:
        for tab in window.tabs:
            for s in tab.sessions:
                if s.session_id == session_id:
                    return app, s, tab, window
    return None, None, None, None

async def set_iterm_session(r: int, g: int, b: int, badge: str, subtitle: str) -> None:
    """Apply color, badge, and title to the current session via the iTerm2 API.

    Uses session-local profile properties to avoid affecting other tabs
    that share the same base profile.
    """
    _, session, _, _ = await get_session()
    if not session:
        return
    profile = await session.async_get_profile()
    uses_separate_colors = profile.use_separate_colors_for_light_and_dark_mode

    local_profile = iterm2.LocalWriteOnlyProfile()
    local_profile.set_badge_text(badge)
    local_profile.set_subtitle(subtitle)

    color = iterm2.Color(r, g, b)
    if uses_separate_colors:
        local_profile.set_tab_color_dark(color)
        local_profile.set_tab_color_light(color)
        local_profile.set_use_tab_color_dark(True)
        local_profile.set_use_tab_color_light(True)
    else:
        local_profile.set_tab_color(color)
        local_profile.set_use_tab_color(True)

    await session.async_set_profile_properties(local_profile)

async def reset_iterm_session() -> None:
    """Restore the current session to its default profile state.

    Disables the custom tab color, clears the badge, subtitle, and tab title
    so iTerm2 falls back to whatever the base profile defines.
    """
    _, session, _, _ = await get_session()

    profile = await session.async_get_profile()
    uses_separate_colors = profile.use_separate_colors_for_light_and_dark_mode

    local_profile = iterm2.LocalWriteOnlyProfile()
    local_profile.set_badge_text("")
    local_profile.set_subtitle("")

    if uses_separate_colors:
        local_profile.set_use_tab_color_dark(False)
        local_profile.set_use_tab_color_light(False)
    else:
        local_profile.set_use_tab_color(False)

    await session.async_set_profile_properties(local_profile)

def reset_after_delay(delay_seconds: int = 5) -> None:
    """Spawn a detached background process to transition to ready state after a delay.

    Called after the 'complete' state so the badge signals "ready for new input"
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

async def save_prompt_to_session() -> None:
    """Read the UserPromptSubmit hook payload from stdin and store the prompt
    as a session variable.

    The hook delivers a JSON object; we extract the 'prompt' key.
    The value is saved under 'user.claude_prompt', which can be referenced in
    iTerm2 badge/title format strings as '\\(user.claude_prompt)'.
    """
    try:
        ready, _, _ = select.select([sys.stdin], [], [], 0.1)
        if not ready:
            return
        payload = json.loads(sys.stdin.read())
        prompt = payload.get("prompt", "User Prompt")
    except (json.JSONDecodeError, ValueError):
        return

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
        if raw:
                prompt = str(raw)[:100]
                if len(str(raw)) > 100:
                    prompt += "…"
        return prompt
    except Exception:
        return "user prompt"

# Claude hook payloads

def read_notification_payload() -> tuple[str, str]:
    """Read the Notification hook payload from stdin and return it as a dictionary."""
    try:
        ready, _, _ = select.select([sys.stdin], [], [], 0.1)
        if not ready:
            return "", ""
        payload = json.loads(sys.stdin.read())
        return payload.get("title", ""), payload.get("message", "")
    except (json.JSONDecodeError, ValueError):
        return "", ""

# macOS notification

async def notify(title: str = "", message: str = "", timeout: int = 60) -> None:
    project = get_project_name()
    last_prompt = await read_prompt_from_session()
    session_id = await get_session_id()
    # print("resume claude session before notification") # this resumes Claude's session
    alerter_args = [
        "alerter",
        "--title", f"{title} {project}",
        "--message", last_prompt,
        "--subtitle", message,
        "--actions", "View",
        "--group", session_id,
        "--timeout", str(timeout),
    ]
    iterm_script = os.path.abspath(__file__)
    bg_script = os.path.join(os.path.dirname(iterm_script), "alerter_background.py")
    env = os.environ.copy()
    env["ITERM_SESSION_ID"] = session_id
    subprocess.Popen(
        [sys.executable, bg_script, iterm_script] + alerter_args,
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

    if state == "session_end":
        await reset_iterm_session()
        subprocess.run(["alerter", "--remove", await get_session_id()])
        return

    if state not in STATES:
        print(f"Unknown state: {state}", file=sys.stderr)
        print(f"Valid states: {', '.join(STATES.keys())}", file=sys.stderr)
        sys.exit(1)

    r, g, b, badge_base, title_base, should_notify = STATES[state]

    # Get project name and git info for title
    project = get_project_name()
    branch = get_git_branch()
    git_status = get_git_status_summary()

    # Build title: "✓ dfdb (branch) +1 ~2"
    emoji = title_base.split()[0]  # Extract emoji from title_base
    subtitle_parts = [f"{emoji} {project}"]
    if branch and branch != "HEAD":
        subtitle_parts.append(f"({branch})")
    if git_status:
        subtitle_parts.append(git_status)
    subtitle = " ".join(subtitle_parts)
    
    badge = f"⚙️ {project}" if state == "working" else badge_base
    # emoji = title_base.split()[0]
    # title = f"{emoji} {project}"

    await set_iterm_session(r, g, b, badge, subtitle)

    if state == "thinking":
        await save_prompt_to_session()
    elif state == "done":
        await notify("✅", "")
    elif state == "question":
        title, message = read_notification_payload()
        await notify(f'⁉️ {title}', message)
    elif state == "error":
        title, message = read_notification_payload()
        await notify(f"❌ {title}", message)

    if state == "done":
        reset_after_delay(10)


if __name__ == "__main__":
    asyncio.run(main())
