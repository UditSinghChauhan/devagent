"""Run mini-swe-agent's ``swebench-single`` with every model attempt logged.

Runs inside mini-swe-agent's own venv (never imported by DevAgent):

    <mini-venv>/bin/python scripts/_mini_bootstrap.py EVENTS.jsonl -- <swebench-single args>

Each call to ``LitellmModel._query`` is one API attempt (mini-swe-agent's
retries call it again), so wrapping it records every attempt: start time,
latency, success or the error and its HTTP status, the reported model and
token usage. Error text is scrubbed of the API key before it is written.

Only the development model is allowed: anything other than
``gemini/gemini-3.1-flash-lite`` is refused before a request is made.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time

ALLOWED_MODEL = "gemini/gemini-3.1-flash-lite"


def main() -> None:
    events_path, rest = sys.argv[1], sys.argv[2:]
    if rest[:1] == ["--"]:
        rest = rest[1:]
    if "-m" not in rest or rest[rest.index("-m") + 1] != ALLOWED_MODEL:
        sys.exit(f"refusing to run: the model must be {ALLOWED_MODEL}")

    secrets = [v for k, v in os.environ.items() if k.endswith("API_KEY") and v]

    def scrub(text: str) -> str:
        for secret in secrets:
            text = text.replace(secret, "<redacted>")
        return re.sub(r"key=[^&\s\"']+", "key=<redacted>", text)

    from minisweagent.models.litellm_model import LitellmModel

    original = LitellmModel._query

    def logged(self, messages, **kwargs):
        if self.config.model_name != ALLOWED_MODEL:
            raise RuntimeError(f"refusing model {self.config.model_name}")
        started = time.time()
        event = {"started": started, "model_requested": self.config.model_name}
        try:
            response = original(self, messages, **kwargs)
        except Exception as exc:
            event.update(
                ok=False,
                seconds=round(time.time() - started, 3),
                error=type(exc).__name__,
                status=getattr(exc, "status_code", None),
                message=scrub(str(exc))[:500],
            )
            _write(events_path, event)
            raise
        usage = getattr(response, "usage", None)
        event.update(
            ok=True,
            seconds=round(time.time() - started, 3),
            model_reported=getattr(response, "model", None),
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
            total_tokens=getattr(usage, "total_tokens", None),
        )
        _write(events_path, event)
        return response

    LitellmModel._query = logged

    from minisweagent.run.benchmarks.swebench_single import app

    sys.argv = ["mini-extra-swebench-single", *rest]
    app()


def _write(path: str, event: dict) -> None:
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(event) + "\n")


if __name__ == "__main__":
    main()
