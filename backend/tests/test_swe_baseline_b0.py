"""B0, mini-swe-agent through our gateway and sandbox (W2 T5), offline."""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from fakes import FakeProvider, RecordingSleep, make_response
from jinja2 import Template
from swe_local import LocalShellSandbox, git, make_repo

from devagent.llm.cache import ResponseCache
from devagent.llm.errors import AuthenticationError, QuotaExhausted, TransientProviderError
from devagent.llm.gateway import LLMGateway
from devagent.llm.retry import RetryPolicy
from devagent.schemas import LLMRequest, LLMResponse, TokenUsage, ToolCall
from devagent.swe.baseline import Caps
from devagent.swe.baseline_b0 import (
    CONFIG_FILE,
    MINI_SWE_AGENT_VERSION,
    B0State,
    SandboxEnvironment,
    b0_config,
    run_b0,
)
from devagent.swe.tasks import normalise_row, read_rows_jsonl

BACKEND = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).parent / "fixtures" / "swe_rebench_rows.jsonl"
MODEL = "gemini-3.1-flash-lite"
FILES = {"pkg/mod.py": "def f():\n    return 1\n"}

EDIT = "sed -i 's/return 1/return 2/' pkg/mod.py"
MAKE_PATCH = "git diff -- pkg/mod.py > patch.txt"
SUBMIT = "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && cat patch.txt"


@pytest.fixture(scope="module")
def whole_task():
    rows = read_rows_jsonl(FIXTURE)
    split, items = next(iter(rows.items()))
    return normalise_row(items[0], split=split)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    return root, make_repo(root, FILES)


def bash(*commands: str, input_tokens: int = 100, output_tokens: int = 10, stop="stop"):
    def respond(request: LLMRequest) -> LLMResponse:
        response = make_response(
            request,
            text="THOUGHT: next step",
            provider="gemini",
            usage=TokenUsage(input_tokens=input_tokens, output_tokens=output_tokens),
            stop_reason=stop,
            temperature_applied=False,
        )
        calls = [
            ToolCall(name="bash", arguments={"command": c}, call_id=f"id{i}")
            for i, c in enumerate(commands)
        ]
        parts = [{"text": "THOUGHT: next step"}] + [
            {"functionCall": {"name": "bash", "args": {"command": c}}} for c in commands
        ]
        return response.model_copy(update={"tool_calls": calls, "parts": parts})

    return respond


def gateway_for(make_settings, script, provider=None) -> LLMGateway:
    settings = make_settings()
    return LLMGateway(
        settings,
        primary=provider or FakeProvider("gemini", script=script),
        fallback=None,
        cache=ResponseCache(),
        rate_limiter=None,
        retry_policy=RetryPolicy.from_settings(settings, jitter=False, sleep=RecordingSleep()),
    )


def attempt(task, repo, gateway, **kwargs) -> tuple[B0State, list[B0State]]:
    root, commit = repo
    saved: list[B0State] = []
    state = run_b0(
        task.public.model_copy(update={"base_commit": commit}),
        gateway=gateway,
        sandbox=LocalShellSandbox(root),
        model_name=MODEL,
        root=str(root),
        checkpoint=lambda s: saved.append(s.model_copy(deep=True)),
        **kwargs,
    )
    return state, saved


# ---- the config


def test_the_config_is_swebench_yaml_with_only_the_three_cap_changes():
    shipped = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8"))
    used = b0_config()

    assert MINI_SWE_AGENT_VERSION == "2.4.6"
    changed = {k for k in shipped["agent"] if shipped["agent"][k] != used["agent"].get(k)}
    added = set(used["agent"]) - set(shipped["agent"])
    assert changed | added == {"step_limit", "cost_limit", "wall_time_limit_seconds"}
    assert (used["agent"]["step_limit"], used["agent"]["cost_limit"]) == (60, 0)
    assert used["agent"]["wall_time_limit_seconds"] == 3600
    for section in ("environment", "model"):
        assert used[section] == shipped[section]
    assert used["agent"]["instance_template"] == shipped["agent"]["instance_template"]


# ---- a full attempt


def test_a_submitted_attempt_records_both_patches(make_settings, whole_task, repo):
    gateway = gateway_for(make_settings, [bash(EDIT), bash(MAKE_PATCH), bash(SUBMIT)])

    state, saved = attempt(whole_task, repo, gateway)

    assert state.status == "submitted"
    assert state.native_exit_status == "Submitted"
    assert "+    return 2" in state.native_submission
    # The uniform (T2) patch collects the agent's change and the patch.txt it left.
    assert state.patch_info["files"] == ["patch.txt", "pkg/mod.py"]
    assert len(state.calls) == 3
    assert saved[-1].status == "submitted"
    assert state.messages[-1]["role"] == "exit"


def test_the_agent_sees_mini_swe_agents_prompts_and_tool(make_settings, whole_task, repo):
    provider = FakeProvider("gemini", script=[bash("ls"), bash(MAKE_PATCH), bash(SUBMIT)])
    gateway = gateway_for(make_settings, [], provider=provider)

    attempt(whole_task, repo, gateway)

    first, second = provider.requests[:2]
    shipped = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8"))
    # Rendered by mini-swe-agent's own Jinja call, which drops the final newline.
    assert first.system == Template(shipped["agent"]["system_template"]).render()
    assert first.prompt.startswith("<pr_description>\nConsider the following PR description:\n")
    assert whole_task.public.problem_statement in first.prompt
    assert [t.name for t in first.tools] == ["bash"]
    assert first.temperature is None and first.model_name == MODEL
    observation = second.history[1].tool_results[0]
    assert observation.call_id == "id0"
    assert observation.response["output"].startswith("<returncode>0</returncode>\n<output>\n")
    assert "pkg" in observation.response["output"]


def test_parallel_bash_calls_return_one_result_each(make_settings, whole_task, repo):
    provider = FakeProvider(
        "gemini", script=[bash("echo a", "echo b"), bash(MAKE_PATCH), bash(SUBMIT)]
    )
    attempt(whole_task, repo, gateway_for(make_settings, [], provider=provider))

    results = provider.requests[1].history[1].tool_results
    assert [r.call_id for r in results] == ["id0", "id1"]


# ---- caps


def test_the_step_cap_ends_the_attempt_and_the_diff_is_graded(make_settings, whole_task, repo):
    gateway = gateway_for(make_settings, [bash(EDIT)] + [bash("ls")] * 10)

    state, _ = attempt(whole_task, repo, gateway, caps=Caps(calls=3))

    assert state.status == "budget_exhausted"
    assert state.cap_hit == "calls"
    assert state.native_exit_status == "LimitsExceeded"
    assert len(state.calls) == 3
    assert state.patch_info["files"] == ["pkg/mod.py"]


def test_the_token_cap_is_enforced_by_the_model(make_settings, whole_task, repo):
    gateway = gateway_for(make_settings, [bash("ls", input_tokens=900, output_tokens=100)] * 5)

    state, _ = attempt(whole_task, repo, gateway, caps=Caps(tokens=2000))

    assert state.status == "budget_exhausted"
    assert state.cap_hit == "tokens"
    assert len(state.calls) == 2


def test_the_wall_time_cap(make_settings, whole_task, repo):
    gateway = gateway_for(make_settings, [bash("sleep 1.2")] * 5)

    state, _ = attempt(whole_task, repo, gateway, caps=Caps(wall_time_s=1))

    assert state.status == "budget_exhausted"
    assert state.cap_hit == "wall_time"
    assert state.native_exit_status == "TimeExceeded"


class SleepingLimiter:
    """A rate limiter that really waits ``wait`` seconds before every call."""

    def __init__(self, wait: float) -> None:
        self.wait, self.total = wait, 0.0

    def acquire(self, model_name: str, estimated_tokens: int) -> object:
        import time

        time.sleep(self.wait)
        self.total += self.wait
        return object()

    def settle(self, reservation: object, actual_tokens: object) -> None:
        return None

    def waited(self, model_name: str) -> float:
        return self.total


def test_a_long_limiter_wait_does_not_end_the_attempt(make_settings, whole_task, repo):
    gateway = gateway_for(make_settings, [bash(EDIT), bash(MAKE_PATCH), bash(SUBMIT)])
    gateway.rate_limiter = SleepingLimiter(1.2)

    # 3.6 s of limiter waiting against a 1 s time cap: only active time counts.
    state, _ = attempt(whole_task, repo, gateway, caps=Caps(wall_time_s=1))

    assert state.status == "submitted", state.native_exit_status
    assert state.limiter_wait_s == pytest.approx(3.6)
    assert state.elapsed_s < 1
    assert [c.limiter_wait_s for c in state.calls] == [1.2, 1.2, 1.2]


def test_neither_temperature_is_sent_and_the_record_says_provider_default(
    make_settings, whole_task, repo
):
    provider = FakeProvider("gemini", script=[bash(MAKE_PATCH), bash(SUBMIT)])
    state, _ = attempt(whole_task, repo, gateway_for(make_settings, [], provider=provider))

    assert all(r.temperature is None for r in provider.requests)
    assert state.temperature == "provider default"


def test_a_server_quota_429_ends_the_attempt_as_infrastructure(make_settings, whole_task, repo):
    from devagent.llm.errors import ServerQuotaExhausted

    daily = ServerQuotaExhausted("per day", status_code=429)
    state, _ = attempt(whole_task, repo, gateway_for(make_settings, [bash("ls"), daily]))

    assert state.status == "infrastructure"
    assert state.infrastructure_reason == "server_quota"


def test_three_responses_without_a_tool_call_end_as_mini_swe_agent_does(
    make_settings, whole_task, repo
):
    gateway = gateway_for(make_settings, [bash(), bash(), bash()])

    state, _ = attempt(whole_task, repo, gateway)

    assert state.status == "format_error_exit"
    assert state.native_exit_status == "RepeatedFormatError"
    assert state.format_errors == 3
    assert state.patch == ""


def test_a_format_error_gets_mini_swe_agents_error_message(make_settings, whole_task, repo):
    provider = FakeProvider("gemini", script=[bash(), bash(MAKE_PATCH), bash(SUBMIT)])
    attempt(whole_task, repo, gateway_for(make_settings, [], provider=provider))

    nudge = provider.requests[1].history[-1]
    assert nudge.role == "user"
    assert "No tool calls found in the response" in nudge.text


def test_a_truncated_response_gets_the_length_message(make_settings, whole_task, repo):
    provider = FakeProvider(
        "gemini", script=[bash(stop="max_tokens"), bash(MAKE_PATCH), bash(SUBMIT)]
    )
    attempt(whole_task, repo, gateway_for(make_settings, [], provider=provider))

    assert "finish_reason=length" in provider.requests[1].history[-1].text


# ---- errors and resume


def test_quota_pauses_and_the_attempt_resumes_in_a_fresh_container(
    make_settings, whole_task, repo, tmp_path
):
    quota = QuotaExhausted(
        "daily limit", model_name=MODEL, limit="requests_per_day", used=450, allowed=450
    )
    paused, saved = attempt(whole_task, repo, gateway_for(make_settings, [bash(EDIT), quota]))

    assert paused.status == "quota_paused"
    assert paused.quota_limit == "requests_per_day"
    assert len(paused.calls) == 1
    assert "+    return 2" in paused.snapshot

    root, commit = repo
    fresh = tmp_path / "fresh"
    shutil.copytree(root, fresh)
    git(fresh, "checkout", "-q", "--", ".")
    provider = FakeProvider("gemini", script=[bash(MAKE_PATCH), bash(SUBMIT)])
    resumed, _ = attempt(
        whole_task,
        (fresh, commit),
        gateway_for(make_settings, [], provider=provider),
        state=B0State.model_validate_json(paused.model_dump_json()),
    )

    assert resumed.status == "submitted"
    assert resumed.resumes == 1
    assert "+    return 2" in resumed.native_submission
    assert len(resumed.calls) == 3
    # The conversation continued from the last completed step: no exit message replayed.
    assert [t.role for t in provider.requests[0].history] == ["model", "tool"]


class _Interrupted(BaseException):
    """Ctrl-C or a kill: not an ``Exception``, so mini-swe-agent's loop does not handle it."""


class _InterruptOn(LocalShellSandbox):
    def __init__(self, root, marker):
        super().__init__(root)
        self.marker = marker

    def exec(self, command, **kwargs):
        result = super().exec(command, **kwargs)
        if self.marker and self.marker in command:
            self.marker = None
            raise _Interrupted()
        return result


def test_an_interrupt_while_actions_run_is_not_checkpointed(make_settings, whole_task, repo):
    root, commit = repo
    saved: list[B0State] = []
    with pytest.raises(_Interrupted):
        run_b0(
            whole_task.public.model_copy(update={"base_commit": commit}),
            gateway=gateway_for(make_settings, [bash("ls"), bash(EDIT)]),
            sandbox=_InterruptOn(root, "return 2"),
            model_name=MODEL,
            root=str(root),
            checkpoint=lambda s: saved.append(s.model_copy(deep=True)),
        )

    # The last checkpoint is the end of the first step: the reply whose actions
    # were interrupted, and the half-changed tree, are not in it.
    last = saved[-1]
    assert len(last.calls) == 1  # on resume the lost call is asked again (from the cache)
    assert last.messages[-1]["role"] != "assistant"
    assert sum(1 for m in last.messages if m["role"] == "assistant") == 1
    assert "return 2" not in last.snapshot


def test_the_step_cap_counts_calls_made_before_a_pause(make_settings, whole_task, repo):
    quota = QuotaExhausted("x", model_name=MODEL, limit="requests_per_day", used=1, allowed=1)
    paused, _ = attempt(
        whole_task,
        repo,
        gateway_for(make_settings, [bash("ls"), bash("ls"), quota]),
        caps=Caps(calls=3),
    )
    assert len(paused.calls) == 2

    provider = FakeProvider("gemini", script=[bash("ls")] * 5)
    resumed, _ = attempt(
        whole_task,
        repo,
        gateway_for(make_settings, [], provider=provider),
        state=paused,
        caps=Caps(calls=3),
    )

    assert resumed.status == "budget_exhausted" and resumed.cap_hit == "calls"
    assert provider.call_count == 1
    assert len(resumed.calls) == 3


def test_provider_failures_after_retries_are_infrastructure(make_settings, whole_task, repo):
    failures = [TransientProviderError("503", status_code=503)] * 10
    gateway = gateway_for(make_settings, [bash("ls")] + failures)

    state, _ = attempt(whole_task, repo, gateway)

    assert state.status == "infrastructure"
    assert len(state.provider_events) == gateway.retry_policy.max_attempts


def test_other_model_errors_end_the_attempt_as_error(make_settings, whole_task, repo):
    state, _ = attempt(whole_task, repo, gateway_for(make_settings, [AuthenticationError("401")]))

    assert state.status == "error"
    assert state.error.startswith("AuthenticationError")


def test_only_the_public_task_is_accepted(make_settings, whole_task, repo):
    root, _ = repo
    with pytest.raises(TypeError):
        run_b0(
            whole_task,
            gateway=gateway_for(make_settings, []),
            sandbox=LocalShellSandbox(root),
            model_name=MODEL,
        )


def test_a_changed_config_refuses_to_resume(make_settings, whole_task, repo):
    quota = QuotaExhausted("x", model_name=MODEL, limit="requests_per_day", used=1, allowed=1)
    paused, _ = attempt(whole_task, repo, gateway_for(make_settings, [quota]))
    other = paused.model_copy(update={"config_fingerprint": "0" * 16})

    with pytest.raises(ValueError, match="config changed"):
        attempt(whole_task, repo, gateway_for(make_settings, []), state=other)


# ---- the environment


def test_the_environment_merges_stderr_and_exports_the_config_env(tmp_path):
    env = SandboxEnvironment(
        LocalShellSandbox(tmp_path), cwd=str(tmp_path), timeout=10, env={"PAGER": "cat"}
    )

    out = env.execute({"command": "echo out; echo err >&2; echo $PAGER; exit 3"})

    assert out["output"] == "out\nerr\ncat\n"
    assert out["returncode"] == 3
    assert out["exception_info"] == ""


def test_a_timed_out_command_is_reported_as_mini_swe_agent_reports_it(tmp_path):
    env = SandboxEnvironment(LocalShellSandbox(tmp_path), cwd=str(tmp_path), timeout=1, env={})

    out = env.execute({"command": "sleep 3"})

    assert out["returncode"] == -1
    assert "timed out after 1 seconds" in out["exception_info"]


# ---- import boundaries


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_only_baseline_b0_imports_minisweagent_and_nothing_imports_litellm():
    importers = []
    for path in (BACKEND / "devagent").rglob("*.py"):
        roots = {name.split(".")[0] for name in _imports(path)}
        assert "litellm" not in roots, path
        if "minisweagent" in roots:
            importers.append(path.relative_to(BACKEND).as_posix())
    assert importers == ["devagent/swe/baseline_b0.py"]


def test_importing_b0_loads_no_litellm_and_no_global_env_file():
    code = (
        "import sys, os\n"
        "import devagent.swe.baseline_b0 as b0\n"
        "assert 'litellm' not in sys.modules, 'litellm was imported'\n"
        "d = os.environ['MSWEA_GLOBAL_CONFIG_DIR']\n"
        "assert os.listdir(d) == [], os.listdir(d)\n"
        "print('ok')\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, cwd=BACKEND, check=False
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == "ok\n"  # mini-swe-agent's startup banner is silenced
