"""B0: mini-swe-agent, through DevAgent's gateway and sandbox (W2 T5).

mini-swe-agent's agent loop (:class:`DefaultAgent`), its SWE-bench prompts and
its ``swebench.yaml`` config run **unchanged**, except:

- ``agent.step_limit`` is 60, B1's call cap; ``agent.cost_limit`` is 0
  (disabled: calls are capped instead); and
  ``agent.wall_time_limit_seconds`` is 3600, B1's time cap. B1's token safety
  ceiling is enforced by the model class, which ends the run with
  mini-swe-agent's own ``LimitsExceeded``.

Two classes replace mini-swe-agent's I/O, and nothing else:

- :class:`GatewayModel` sends every call through
  :class:`~devagent.llm.gateway.LLMGateway` (rate limiter, ledger, cache,
  call records), with mini-swe-agent's ``bash`` tool, and parses the reply
  with mini-swe-agent's own ``parse_toolcall_actions`` and templates.
- :class:`SandboxEnvironment` runs each command through
  :class:`~devagent.swe.sandbox.DockerSandbox` (no network, the ``testbed``
  environment activated), with the config's environment variables and
  timeout, stderr merged into stdout as ``docker exec`` does for
  mini-swe-agent, and mini-swe-agent's own submission check.

The patch is extracted by the T2 rule like every condition. mini-swe-agent's
own submission (the ``patch.txt`` its agent cats) is recorded beside it.

This is the only DevAgent module that imports ``minisweagent``. Before the
import it sets ``MSWEA_SILENT_STARTUP`` and points ``MSWEA_GLOBAL_CONFIG_DIR``
at a new empty directory, so mini-swe-agent prints nothing and loads no
``.env`` of its own. litellm is never imported.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shlex
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Literal, Optional

os.environ["MSWEA_SILENT_STARTUP"] = "1"
os.environ["MSWEA_GLOBAL_CONFIG_DIR"] = tempfile.mkdtemp(prefix="devagent-mswea-")

import yaml  # noqa: E402
from minisweagent import __version__ as MINI_SWE_AGENT_VERSION  # noqa: E402
from minisweagent.agents.default import DefaultAgent  # noqa: E402
from minisweagent.config import builtin_config_dir  # noqa: E402
from minisweagent.environments.docker import DockerEnvironment  # noqa: E402
from minisweagent.exceptions import FormatError, LimitsExceeded  # noqa: E402
from minisweagent.models.utils.actions_toolcall import (  # noqa: E402
    BASH_TOOL,
    format_toolcall_observation_messages,
    parse_toolcall_actions,
)
from pydantic import BaseModel, Field  # noqa: E402

from devagent.llm.errors import InfrastructureError, LLMError, QuotaExhausted  # noqa: E402
from devagent.llm.gateway import LLMGateway  # noqa: E402
from devagent.schemas import (  # noqa: E402
    ConversationTurn,
    LLMResponse,
    ThinkingLevel,
    ToolResult,
    ToolSpec,
)
from devagent.swe.baseline import (  # noqa: E402
    OUTPUT_TOKEN_CAP,
    TEMPERATURE_SETTING,
    THINKING_LEVEL,
    Caps,
    ModelCall,
    ProviderEvent,
    call_record,
    clock_corrections,
    infrastructure_reason,
)
from devagent.swe.patch import (  # noqa: E402
    PATCH_RULE_VERSION,
    PatchExtractionError,
    extract_patch,
    restore_tree,
    snapshot_tree,
    untracked_files,
)
from devagent.swe.sandbox import WORKDIR  # noqa: E402
from devagent.swe.tasks import SweTaskPublic  # noqa: E402

__all__ = [
    "B0_CONDITION",
    "B0State",
    "GatewayModel",
    "MINI_SWE_AGENT_VERSION",
    "SandboxEnvironment",
    "b0_config",
    "run_b0",
]

B0_CONDITION = "B0"
CONFIG_FILE = builtin_config_dir / "benchmarks" / "swebench.yaml"

Status = Literal[
    "running",
    "submitted",
    "budget_exhausted",
    "format_error_exit",
    "quota_paused",
    "infrastructure",
    "error",
]


def b0_config(caps: Optional[Caps] = None) -> dict[str, Any]:
    """``swebench.yaml`` as shipped, with only the brief's three changes."""
    caps = caps or Caps()
    config = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8"))
    config["agent"]["step_limit"] = caps.calls
    config["agent"]["cost_limit"] = 0
    config["agent"]["wall_time_limit_seconds"] = int(caps.wall_time_s)
    return config


def config_fingerprint(config: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode("utf-8")).hexdigest()[:16]


class B0State(BaseModel):
    """Everything about one B0 attempt; the checkpoint and the run record's source."""

    condition: str = B0_CONDITION
    instance_id: str
    base_commit: str
    model_name: str
    mini_swe_agent_version: str = MINI_SWE_AGENT_VERSION
    config_fingerprint: str
    caps: Caps
    #: The T2 rule version the attempt's patch is extracted under.
    patch_rule: str = PATCH_RULE_VERSION
    temperature: str = TEMPERATURE_SETTING
    thinking_level: Optional[ThinkingLevel] = None
    max_output_tokens: Optional[int] = None
    status: Status = "running"
    cap_hit: Optional[Literal["calls", "tokens", "wall_time"]] = None
    #: As B1's: ``server_quota``, ``provider`` or ``harness``.
    infrastructure_reason: Optional[str] = None
    #: Rate-limiter waits, excluded from ``elapsed_s`` and from mini-swe-agent's
    #: wall-time check (the shared active-time clock).
    limiter_wait_s: float = 0.0
    #: Failed requests and the retry waits after them, excluded in the same way.
    provider_failure_s: float = 0.0
    #: The original durations of calls the cache answered, included in ``elapsed_s``.
    cached_call_s: float = 0.0
    messages: list[dict[str, Any]] = Field(default_factory=list)
    calls: list[ModelCall] = Field(default_factory=list)
    provider_events: list[ProviderEvent] = Field(default_factory=list)
    format_errors: int = 0
    elapsed_s: float = 0.0
    preexisting: list[str] = Field(default_factory=list)
    snapshot: str = ""
    resumes: int = 0
    native_exit_status: Optional[str] = None
    native_submission: Optional[str] = None
    patch: Optional[str] = None
    patch_info: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    quota_limit: Optional[str] = None
    quota_resets_at: Optional[str] = None

    @property
    def tokens_used(self) -> int:
        return sum((c.input_tokens or 0) + (c.output_tokens or 0) for c in self.calls)

    @property
    def finished(self) -> bool:
        return self.status in ("submitted", "budget_exhausted", "format_error_exit")


# ---------------------------------------------------------------------------
# The model: mini-swe-agent's Model protocol over LLMGateway
# ---------------------------------------------------------------------------

_BASH = ToolSpec(
    name=BASH_TOOL["function"]["name"],
    description=BASH_TOOL["function"]["description"],
    parameters=BASH_TOOL["function"]["parameters"],
)


class _ModelConfig(BaseModel):
    model_name: str
    observation_template: str
    format_error_template: str


def _finish_reason(response: LLMResponse) -> str:
    """The OpenAI-style finish reason mini-swe-agent's templates expect."""
    if response.stop_reason == "max_tokens":
        return "length"
    if response.tool_calls:
        return "tool_calls"
    return "stop"


def to_conversation(messages: list[dict[str, Any]]) -> tuple[str, str, list[ConversationTurn]]:
    """mini-swe-agent's message list as (system, opening prompt, history)."""
    if len(messages) < 2 or messages[0]["role"] != "system" or messages[1]["role"] != "user":
        raise ValueError("mini-swe-agent's conversation starts with a system and a user message")
    history: list[ConversationTurn] = []
    for message in messages[2:]:
        role = message["role"]
        if role == "assistant":
            extra = message.get("extra", {})
            history.append(
                ConversationTurn(role="model", raw_parts=extra["parts"], provider=extra["provider"])
            )
        elif role == "tool":
            result = ToolResult(
                name=_BASH.name,
                response={"output": message["content"]},
                call_id=message.get("tool_call_id"),
            )
            if history and history[-1].role == "tool":
                history[-1].tool_results.append(result)
            else:
                history.append(ConversationTurn(role="tool", tool_results=[result]))
        elif role == "user":
            history.append(ConversationTurn(role="user", text=message["content"]))
        else:
            raise ValueError(f"unexpected message role {role!r} in a running conversation")
    return messages[0]["content"], messages[1]["content"], history


class GatewayModel:
    """mini-swe-agent's ``Model`` protocol, answered through DevAgent's gateway."""

    def __init__(
        self,
        gateway: LLMGateway,
        state: B0State,
        *,
        model_name: str,
        observation_template: str,
        format_error_template: str,
        on_correction: Callable[[float], None] = lambda seconds: None,
    ):
        self.gateway = gateway
        self.state = state
        self.on_correction = on_correction
        self.config = _ModelConfig(
            model_name=model_name,
            observation_template=observation_template,
            format_error_template=format_error_template,
        )

    def query(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict:
        if self.state.tokens_used >= self.state.caps.tokens:
            self.state.cap_hit = "tokens"
            raise LimitsExceeded(
                {
                    "role": "exit",
                    "content": "LimitsExceeded",
                    "extra": {"exit_status": "LimitsExceeded", "submission": ""},
                }
            )
        system, prompt, history = to_conversation(messages)
        request = self.gateway.build_request(
            prompt,
            system=system,
            temperature=None,
            thinking_level=self.state.thinking_level,
            max_tokens=self.state.max_output_tokens,
            tools=[_BASH],
            history=history,
            model_name=self.config.model_name,
            metadata={"condition": B0_CONDITION, "instance_id": self.state.instance_id},
        )
        before = clock_corrections(self.gateway, self.config.model_name)
        try:
            response = self.gateway.complete_request(request)
        finally:
            after = clock_corrections(self.gateway, self.config.model_name)
            waited, failed, cached = (now - then for now, then in zip(after, before))
            self.state.limiter_wait_s += waited
            self.state.provider_failure_s += failed
            self.state.cached_call_s += cached
            self.on_correction(waited + failed - cached)
        record = call_record(len(self.state.calls), response, request, waited)
        self.state.calls.append(record)
        finish_reason = _finish_reason(response)
        shim = [
            SimpleNamespace(
                id=call.call_id,
                function=SimpleNamespace(name=call.name, arguments=json.dumps(call.arguments)),
            )
            for call in response.tool_calls
        ]
        extra = {
            "parts": response.parts,
            "provider": response.provider,
            "cost": 0.0,
            "call": record.model_dump(),
            "finish_reason": finish_reason,
            "timestamp": time.time(),
        }
        try:
            actions = parse_toolcall_actions(
                shim,
                format_error_template=self.config.format_error_template,
                template_kwargs={"finish_reason": finish_reason},
            )
        except FormatError as error:  # the response is kept, as mini-swe-agent's models do
            self.state.format_errors += 1
            error.messages[0]["extra"].update(extra)
            raise
        if response.parts is None:
            raise ValueError("the response carried no provider parts to continue the conversation")
        return {
            "role": "assistant",
            "content": response.text,
            "tool_calls": [
                {
                    "id": call.call_id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                }
                for call in response.tool_calls
            ],
            "extra": {"actions": actions, **extra},
        }

    def format_message(self, **kwargs: Any) -> dict:
        return dict(kwargs)

    def format_observation_messages(
        self, message: dict, outputs: list[dict], template_vars: Optional[dict] = None
    ) -> list[dict]:
        return format_toolcall_observation_messages(
            actions=message.get("extra", {}).get("actions", []),
            outputs=outputs,
            observation_template=self.config.observation_template,
            template_vars=template_vars,
        )

    def get_template_vars(self, **kwargs: Any) -> dict[str, Any]:
        return self.config.model_dump()

    def serialize(self) -> dict:
        return {
            "info": {
                "config": {
                    "model": self.config.model_dump(mode="json"),
                    "model_type": f"{type(self).__module__}.{type(self).__name__}",
                }
            }
        }


# ---------------------------------------------------------------------------
# The environment: mini-swe-agent's Environment protocol over the sandbox
# ---------------------------------------------------------------------------


class _EnvConfig(BaseModel):
    cwd: str = WORKDIR
    timeout: int = 60
    env: dict[str, str] = Field(default_factory=dict)


class SandboxEnvironment:
    """Runs mini-swe-agent's commands in the task container through the sandbox."""

    #: Captured per command; far above what mini-swe-agent's template shows
    #: (the first and last 5,000 characters of anything over 10,000).
    MAX_OUTPUT_BYTES = 10_000_000

    def __init__(self, sandbox: Any, *, cwd: str, timeout: int, env: dict[str, str]):
        self.sandbox = sandbox
        self.config = _EnvConfig(cwd=cwd, timeout=timeout, env=dict(env))

    def execute(self, action: dict, cwd: str = "", *, timeout: Optional[int] = None) -> dict:
        command = action.get("command", "")
        seconds = timeout or self.config.timeout
        exports = "".join(
            f"export {key}={shlex.quote(value)}\n" for key, value in self.config.env.items()
        )
        script = f"exec 2>&1\n{exports}cd {shlex.quote(cwd or self.config.cwd)}\n{command}"
        result = self.sandbox.exec(
            script, timeout=seconds, max_output_bytes=self.MAX_OUTPUT_BYTES, activate=True
        )
        output_text = result.stdout + result.stderr
        if result.timed_out:
            output: dict[str, Any] = {
                "output": output_text,
                "returncode": -1,
                "exception_info": (
                    "An error occurred while executing the command: "
                    f"Command timed out after {seconds} seconds"
                ),
                "extra": {"exception_type": "TimeoutExpired"},
            }
        else:
            output = {"output": output_text, "returncode": result.exit_code, "exception_info": ""}
        DockerEnvironment._check_finished(self, output)  # type: ignore[arg-type]
        return output

    def get_template_vars(self, **kwargs: Any) -> dict[str, Any]:
        return {**self.config.model_dump(), **platform.uname()._asdict(), **kwargs}

    def serialize(self) -> dict:
        return {
            "info": {
                "config": {
                    "environment": self.config.model_dump(mode="json"),
                    "environment_type": f"{type(self).__module__}.{type(self).__name__}",
                }
            }
        }


# ---------------------------------------------------------------------------
# The agent: DefaultAgent, made resumable and checkpointed
# ---------------------------------------------------------------------------


class _CheckpointingAgent(DefaultAgent):
    """``DefaultAgent`` unchanged, plus resume and a checkpoint after every step.

    Resuming replaces the two opening messages ``run()`` adds with the stored
    conversation (after checking they render identically), so the loop
    itself is mini-swe-agent's own.
    """

    def __init__(
        self,
        *args: Any,
        resume_messages: Optional[list[dict]] = None,
        on_save: Callable[["_CheckpointingAgent"], None] = lambda agent: None,
        **kwargs: Any,
    ):
        super().__init__(*args, **kwargs)
        self._resume_messages = resume_messages
        self._on_save = on_save

    def add_messages(self, *messages: dict) -> list[dict]:
        if self._resume_messages is not None and not self.messages:
            stored = self._resume_messages
            self._resume_messages = None
            if [m["content"] for m in messages] != [m["content"] for m in stored[:2]]:
                raise ValueError("the rendered prompts differ from the checkpoint's")
            self.messages = list(stored)
            return []
        return super().add_messages(*messages)

    def save(self, path: Optional[Path], *extra_dicts: Any) -> dict:
        data = super().save(path, *extra_dicts)
        self._on_save(self)
        return data


def run_b0(
    task: SweTaskPublic,
    *,
    gateway: LLMGateway,
    sandbox: Any,
    model_name: str,
    state: Optional[B0State] = None,
    caps: Optional[Caps] = None,
    checkpoint: Callable[[B0State], None] = lambda state: None,
    root: str = WORKDIR,
    patch_rule: str = PATCH_RULE_VERSION,
    thinking_level: Optional[ThinkingLevel] = THINKING_LEVEL,
    max_output_tokens: Optional[int] = OUTPUT_TOKEN_CAP,
) -> B0State:
    """Run (or resume) one B0 attempt in ``sandbox``, a freshly started container.

    ``task`` is the public half only: mini-swe-agent sees ``problem_statement``,
    as its SWE-bench runner gives it. ``patch_rule``, ``thinking_level`` and
    ``max_output_tokens`` apply to a new attempt; a resumed one keeps its own.
    """
    if type(task) is not SweTaskPublic:
        raise TypeError(f"run_b0 takes SweTaskPublic only, not {type(task).__name__}")
    if gateway.has_fallback:
        raise ValueError("B0 runs on one model; build the gateway with fallback=None")
    config = b0_config(caps)
    fingerprint = config_fingerprint(config)
    if state is None:
        state = B0State(
            instance_id=task.instance_id,
            base_commit=task.base_commit,
            model_name=model_name,
            config_fingerprint=fingerprint,
            caps=caps or Caps(),
            patch_rule=patch_rule,
            thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
        )
        state.preexisting = sorted(untracked_files(sandbox, root=root))
        resume_messages = None
        prior_elapsed = 0.0
    else:
        if state.instance_id != task.instance_id or state.model_name != model_name:
            raise ValueError("the checkpoint belongs to a different task or model")
        if state.config_fingerprint != fingerprint:
            raise ValueError("the B0 config changed since the checkpoint; start a new attempt")
        if state.finished:
            return state
        restore_tree(sandbox, state.snapshot, root=root)
        state.resumes += 1
        state.status = "running"
        state.error = state.quota_limit = state.quota_resets_at = None
        state.cap_hit = None
        state.infrastructure_reason = None
        # A failed call leaves mini-swe-agent's exit message last; the resumed
        # loop continues from the last completed step instead.
        resume_messages = [m for m in state.messages if m.get("role") != "exit"]
        prior_elapsed = state.elapsed_s

    env_config = config["environment"]
    if env_config["cwd"] != WORKDIR:
        raise ValueError(f"swebench.yaml's cwd is {env_config['cwd']!r}, not {WORKDIR!r}")
    environment = SandboxEnvironment(
        sandbox, cwd=root, timeout=env_config["timeout"], env=env_config["env"]
    )
    holder: dict[str, _CheckpointingAgent] = {}

    def on_correction(seconds: float) -> None:
        # Neither a limiter wait nor a failed request is active time: move
        # mini-swe-agent's clock past them, and back by a cached call's original time.
        if "agent" in holder:
            holder["agent"]._start_time += seconds

    model = GatewayModel(
        gateway,
        state,
        on_correction=on_correction,
        model_name=model_name,
        observation_template=config["model"]["observation_template"],
        format_error_template=config["model"]["format_error_template"],
    )
    preexisting = frozenset(state.preexisting)

    def on_save(agent: _CheckpointingAgent) -> None:
        last = agent.messages[-1] if agent.messages else {}
        if last.get("role") == "assistant" and (last.get("extra") or {}).get("actions"):
            # mini-swe-agent saves in a ``finally``, so an interrupt (Ctrl-C, a
            # kill) while the actions run lands here mid-step: the model's reply
            # is in, its observations are not, and the tree is half-changed.
            # That is not a checkpoint; the turn is lost and asked again.
            return
        state.messages = agent.messages
        state.elapsed_s = time.time() - agent._start_time
        try:
            state.snapshot = snapshot_tree(
                sandbox, task.base_commit, root=root, preexisting=preexisting
            )
        except PatchExtractionError as error:
            state.error = f"working-tree snapshot failed: {error}"
        checkpoint(state)

    agent = _CheckpointingAgent(
        model, environment, resume_messages=resume_messages, on_save=on_save, **config["agent"]
    )
    holder["agent"] = agent
    agent.n_calls = len(state.calls)
    agent._start_time = time.time() - prior_elapsed

    def on_attempt_error(error: LLMError) -> None:
        state.provider_events.append(
            ProviderEvent(
                call_index=len(state.calls),
                error_type=error.error_type,
                status_code=error.status_code,
            )
        )
        if previous_sink is not None:
            previous_sink(error)

    previous_sink = gateway.attempt_sink
    gateway.attempt_sink = on_attempt_error
    try:
        info = agent.run(task.problem_statement)
    except QuotaExhausted as error:
        state.status = "quota_paused"
        state.quota_limit = error.limit
        state.quota_resets_at = error.resets_at.isoformat() if error.resets_at else None
        checkpoint(state)
        return state
    except InfrastructureError as error:
        state.infrastructure_reason = infrastructure_reason(error)
        return _stop(state, "infrastructure", f"{error.error_type}: {error.message}", checkpoint)
    except LLMError as error:
        return _stop(state, "error", f"{error.error_type}: {error.message}", checkpoint)
    except PatchExtractionError as error:
        state.infrastructure_reason = "harness"
        return _stop(state, "infrastructure", f"working-tree snapshot failed: {error}", checkpoint)
    finally:
        gateway.attempt_sink = previous_sink

    state.native_exit_status = info.get("exit_status")
    state.native_submission = info.get("submission")
    exit_status = state.native_exit_status
    if exit_status == "Submitted":
        status: Status = "submitted"
    elif exit_status == "TimeExceeded":
        status, state.cap_hit = "budget_exhausted", "wall_time"
    elif exit_status == "LimitsExceeded":
        status = "budget_exhausted"
        state.cap_hit = state.cap_hit or "calls"
    elif exit_status == "RepeatedFormatError":
        status = "format_error_exit"
    else:
        return _stop(state, "error", f"unexpected mini-swe-agent exit {exit_status!r}", checkpoint)
    try:
        patch = extract_patch(
            sandbox, task.base_commit, root=root, preexisting=preexisting, rule=state.patch_rule
        )
    except PatchExtractionError as error:
        state.infrastructure_reason = "harness"
        return _stop(state, "infrastructure", f"patch extraction failed: {error}", checkpoint)
    state.patch = patch.patch
    state.patch_info = patch.describe()
    state.status = status
    checkpoint(state)
    return state


def _stop(
    state: B0State, status: Status, message: str, checkpoint: Callable[[B0State], None]
) -> B0State:
    state.status = status
    state.error = message[:500]
    checkpoint(state)
    return state
