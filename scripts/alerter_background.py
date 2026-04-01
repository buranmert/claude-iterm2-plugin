#!/usr/bin/env python
"""Run alerter and activate the iTerm2 session if the user clicks "View".

Usage:
    alerter_background.py <alerter_arg> [<alerter_arg> ...]

ITERM_SESSION_ID must be set in the environment.
"""

import subprocess
import sys
import asyncio
import iterm2
from iterm_shared import get_session_id, get_session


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
    if len(sys.argv) < 2:
        sys.stderr.write("Usage: alerter_background.py <alerter_arg> ...\n")
        sys.exit(1)

    alerter_args = sys.argv[1:]

    result = await asyncio.to_thread(subprocess.run, alerter_args, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"Failed to notify: {result.stderr}", file=sys.stderr)
    elif result.stdout.strip() == "View":
        session_id = get_session_id()
        print(f"Activating session {session_id}")
        await activate_session(session_id)

if __name__ == "__main__":
    asyncio.run(main())
