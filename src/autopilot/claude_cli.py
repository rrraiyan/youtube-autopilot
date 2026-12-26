"""Claude as a text model for the pipeline, through the Claude Code command-line tool and the owner's Claude plan.

No API key and no extra cost: it uses the sign-in of the `claude` tool. Sign it in once (see docs/claude-sign-in.md).
Same interface as GeminiLLM: complete(prompt) -> text, and a `calls` counter.
"""
import glob
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from autopilot import calllog, trace


class ClaudeError(Exception):
    @property
    def daily(self) -> bool:
        """Asking again in this run cannot help: the plan's allowance is used up, or nobody is signed in."""
        return bool(trace.GONE.search(str(self)))


def find_claude() -> str:
    """CLAUDE_BIN if set, else `claude` on the PATH, else the newest copy bundled with the Claude desktop app."""
    if os.environ.get("CLAUDE_BIN"):
        return os.environ["CLAUDE_BIN"]
    on_path = shutil.which("claude")
    if on_path:
        return on_path
    bundled = glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Claude-Data\*\claude-code\*\*\claude.exe"))
    if bundled:
        return max(bundled, key=os.path.getmtime)
    raise ClaudeError("the claude command-line tool was not found; set CLAUDE_BIN")


def strip_fences(text: str) -> str:
    """The answer without a ```json fence around it, if it has one."""
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    return m.group(1).strip() if m else text.strip()


class ClaudeCLI:
    provider = "claude"

    def __init__(self, model: str = "opus", timeout: float = 900, run=subprocess.run, binary: str | None = None, role: str = ""):
        self.role = role or "Claude"
        self.model, self.timeout, self._run, self._bin = model, timeout, run, binary
        self.calls = 0

    def complete(self, prompt: str) -> str:
        self.calls += 1
        started, since = calllog.timed()
        uid = trace.begin(self.role, "claude", self.model, started)
        try:
            answer = self._ask(prompt)
        except Exception as e:
            trace.ai(self.role, "claude", self.model, started, since(), False, prompt, error=f"{type(e).__name__}: {e}", uid=uid)
            raise
        trace.ai(self.role, "claude", self.model, started, since(), True, prompt, answer, uid=uid)
        return answer

    def _ask(self, prompt: str) -> str:
        args = [self._bin or find_claude(), "-p", "--output-format", "json", "--model", self.model,
                "--tools", "", "--no-session-persistence"]
        # the prompt goes in on stdin: Bangla text and 10,000+ characters do not survive a Windows command line
        r = self._run(args, input=prompt.encode("utf-8"), capture_output=True, timeout=self.timeout,
                      cwd=str(Path.home()))
        try:
            out = json.loads(r.stdout.decode("utf-8"))
        except ValueError:
            raise ClaudeError(f"claude gave no JSON (exit {r.returncode}): {r.stderr.decode('utf-8', 'replace')[:200]}") from None
        if out.get("is_error"):
            raise ClaudeError(f"claude: {str(out.get('result'))[:200]}")
        return strip_fences(str(out.get("result", "")))
