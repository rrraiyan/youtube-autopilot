# Sign in the Claude tool for the automatic steps

The episode pipeline uses Claude (your Claude plan, no API key, no extra cost) for the logic check and the director.
It runs the `claude` command-line tool that comes with the Claude desktop app. That tool needs signing in once on each
computer. Nobody else ever sees the sign-in: you do it in your own browser.

1. Open PowerShell.
2. Paste this and press Enter. It starts the Claude tool bundled with the desktop app:

   ```powershell
   & (Get-ChildItem "$env:LOCALAPPDATA\Claude-Data\*\claude-code\*\*\claude.exe" | Sort-Object LastWriteTime | Select-Object -Last 1).FullName
   ```

3. Type `/login` and press Enter. Choose your Claude account (the subscription), not an API key.
4. A browser page opens. Sign in and approve. Back in PowerShell you should see that you are logged in.
5. Type `/exit` and press Enter.

Check it worked: run `python -m autopilot.sitcom.prepare --episode series/bangla-comedy/episodes/ep01.json --out out/check`
from the project folder (with the project's Python). It should print "prepare: logic check" and, a few minutes later,
"prepare: ready.json written".

If the desktop app updates, the tool's folder changes but the sign-in is kept. To use a different copy of the tool,
set the environment variable `CLAUDE_BIN` to its full path.
