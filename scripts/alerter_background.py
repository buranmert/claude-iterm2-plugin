#!/usr/bin/env python
"""Run alerter and activate the iTerm2 session if the user clicks "View".

Usage:
    alerter_background.py <iterm_script_path> <alerter_arg> [<alerter_arg> ...]

ITERM_SESSION_ID must be set in the environment.
"""

import subprocess
import sys
import os
import asyncio
import iterm2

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

async def activate_session(session_id: str) -> None:
    """Focus the current iTerm2 session and window."""
    app, session, _, window = await get_session(session_id)
    if session:
        await session.async_activate()
    if window:
        await window.async_activate()
    if app:
        await app.async_activate(raise_all_windows=False)

async def main() -> None:
    if len(sys.argv) < 3:
        sys.stderr.write(
            "Usage: alerter_background.py <iterm_script_path> <alerter_arg> ...\n"
        )
        sys.exit(1)

    iterm_script = sys.argv[1]
    alerter_args = sys.argv[2:]

    result = await asyncio.to_thread(subprocess.run, alerter_args, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"Failed to notify: {result.stderr}", file=sys.stderr)
    elif result.stdout.strip() == "View":
        session_id = await get_session_id()
        print(f"Activating session {session_id}")
        await activate_session(session_id)

if __name__ == "__main__":
    asyncio.run(main())
