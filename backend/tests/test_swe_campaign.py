"""T7 campaign runner, offline: B0 and B1 for real, a scripted model, a local repository."""

from __future__ import annotations

import json
import shutil
import subprocess
from contextlib import contextmanager
from functools import partial
from pathlib import Path

import pytest
from fakes import RecordingSleep, make_response
from swe_local import LocalShellSandbox, make_repo

from devagent.llm.cache import ResponseCache
from devagent.llm.errors import (
    AuthenticationError,
    QuotaExhausted,
    ServerQuotaExhausted,
)
from devagent.llm.gateway import LLMGateway
from devagent.llm.retry import RetryPolicy
from devagent.schemas import LLMRequest, LLMResponse, TokenUsage, ToolCall
from devagent.swe.baseline import run_b1
from devagent.swe.baseline_b0 import run_b0
from devagent.swe.campaign import (
    Campaign,
    CampaignStop,
    ExecLog,
    ModeError,
    RecordStore,
    ReplayDivergence,
    ReplaySandbox,
    condition_order,
    dev_task_ids,
    eval_task_ids,
    normalise,
    replay_record,
    select_dev_tasks,
    tree_problem,
)
from devagent.swe.metrics import condition_summary
from devagent.swe.patch import PATCH_RULE_VERSION
from devagent.swe.sandbox import ExecResult
from devagent.swe.tasks import SweTask, normalise_row, read_rows_jsonl

FIXTURE = Path(__file__).parent / "fixtures" / "swe_rebench_rows.jsonl"
MODEL = "gemini-3.1-flash-lite"
FILES = {"pkg/mod.py": "def f():\n    return 1\n"}

B0_EDIT = "sed -i 's/return 1/return 2/' pkg/mod.py"
B0_PATCH = "git diff -- pkg/mod.py > patch.txt"
B0_SUBMIT = "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && cat patch.txt"
B1_STEPS = [
    [("view", {"path": "pkg/mod.py"})],
    [("edit", {"path": "pkg/mod.py", "old": "return 1", "new": "return 2"})],
    [("submit", {})],
]
B0_STEPS = [[("bash", {"command": c})] for c in (B0_EDIT, B0_PATCH, B0_SUBMIT)]


def respond(request: LLMRequest, calls) -> LLMResponse:
    response = make_response(
        request,
        text="THOUGHT: next",
        provider="gemini",
        usage=TokenUsage(input_tokens=100, output_tokens=10),
        stop_reason="stop",
        temperature_applied=False,
    )
    tool_calls = [ToolCall(name=n, arguments=a, call_id=f"c{i}") for i, (n, a) in enumerate(calls)]
    parts = [{"text": "THOUGHT: next"}] + [
        {"functionCall": {"name": n, "args": a}} for n, a in calls
    ]
    return response.model_copy(
        update={"tool_calls": tool_calls, "parts": parts, "reported_model": "gemini-3.1-x"}
    )


class ScriptedModel:
    """Answers B0 (it has only ``bash``) and B1 from separate scripts.

    A script entry is a list of tool calls, or an exception to raise.
    """

    name = "gemini"

    def __init__(self, b0=None, b1=None):
        self.scripts = {"B0": list(b0 or B0_STEPS), "B1": list(b1 or B1_STEPS)}
        self.requests: list[LLMRequest] = []

    def capabilities(self, model_name):
        from devagent.llm import ProviderCapabilities

        return ProviderCapabilities()

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        condition = "B0" if [t.name for t in request.tools] == ["bash"] else "B1"
        step = self.scripts[condition].pop(0)
        if isinstance(step, BaseException):
            raise step
        return respond(request, step)


class Offline:
    """A provider that fails on any call: the replay must be answered from the cache."""

    name = "gemini"

    def capabilities(self, model_name):
        from devagent.llm import ProviderCapabilities

        return ProviderCapabilities()

    def complete(self, request):
        raise AssertionError("the replay called the provider")


def fixed_grader(resolved=True):
    calls = []

    def grade(task, patch, label):
        calls.append(label)
        return {"resolved": resolved and bool(patch.strip()), "patch_applied": True}

    grade.calls = calls
    return grade


@pytest.fixture(scope="module")
def base_task():
    rows = read_rows_jsonl(FIXTURE)
    split, items = next(iter(rows.items()))
    return normalise_row(items[0], split=split)


class Killed(BaseException):
    """The process dies (not an exception the runner handles)."""


class KillingSandbox(LocalShellSandbox):
    """Dies once, right after running the first command that mentions ``world.kill_on``."""

    def __init__(self, root, world):
        super().__init__(root)
        self.world = world

    def exec(self, command, **kwargs):
        result = super().exec(command, **kwargs)
        stdin = (kwargs.get("stdin") or b"").decode("utf-8", "replace")
        target = self.world.kill_on
        if target and (target in command or target in stdin):
            self.world.kill_on = None
            raise Killed()
        return result


class World:
    def __init__(self, tmp_path: Path, make_settings, base_task: SweTask):
        self.tmp = tmp_path
        self.kill_on = None
        self.settings = make_settings()
        template = tmp_path / "template"
        commit = make_repo(template, FILES)
        self.root = tmp_path / "repo"
        self.task = SweTask(
            base_task.public.model_copy(update={"base_commit": commit}),
            base_task.evaluation,
            base_task.split,
        )
        self.template = template
        self.cache = ResponseCache()
        self.containers = 0
        self.pulled: list[str] = []
        self.pruned: list[str] = []
        self.remaining = 450
        self.ours, self.official = fixed_grader(), fixed_grader()
        self.runners = {
            "B0": partial(run_b0, root=str(self.root)),
            "B1": partial(run_b1, root=str(self.root)),
        }

    @contextmanager
    def sandbox(self, image):
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.copytree(self.template, self.root)
        self.containers += 1
        yield KillingSandbox(self.root, self)

    def gateway(self, provider) -> LLMGateway:
        return LLMGateway(
            self.settings,
            primary=provider,
            fallback=None,
            cache=self.cache,
            rate_limiter=None,
            retry_policy=RetryPolicy.from_settings(
                self.settings, jitter=False, sleep=RecordingSleep(), max_retries=0
            ),
        )

    def campaign(self, provider, **kwargs) -> Campaign:
        defaults = dict(
            campaign_id="w2-test",
            mode="dev",
            seed=0,
            model_name=MODEL,
            task_ids=[self.task.instance_id],
            load_task=lambda i: self.task,
            gateway=self.gateway(provider),
            sandbox_factory=self.sandbox,
            ours=self.ours,
            official=self.official,
            records=RecordStore(self.tmp / "records.jsonl"),
            work_dir=self.tmp / "work",
            git={"commit": "abc", "dirty": False},
            remaining_today=lambda: self.remaining,
            pull=self.pulled.append,
            prune=self.pruned.append,
            runners=self.runners,
            log=lambda line: None,
            root=str(self.root),
        )
        defaults.update(kwargs)
        return Campaign(**defaults)

    def records_path(self):
        return self.tmp / "records.jsonl"

    def records(self):
        return RecordStore(self.tmp / "records.jsonl").load()


@pytest.fixture
def world(tmp_path, make_settings, base_task):
    return World(tmp_path, make_settings, base_task)


# ---- a whole campaign


T7_FIELDS = {
    "task_id", "condition", "mode", "seed", "condition_order", "model", "prompts",
    "interface_shown", "usage", "calls", "tool_calls", "patch", "cap_hit", "status",
    "grading", "reliability", "git_revision", "started_at", "finished_at",
}  # fmt: skip


def test_a_campaign_runs_both_conditions_grades_them_and_prunes(world):
    world.campaign(ScriptedModel()).run()

    records = world.records()
    assert [r["condition"] for r in records] == condition_order(0, world.task.instance_id)
    for record in records:
        assert T7_FIELDS <= set(record)
        assert record["status"] == "submitted" and record["outcome"] == "submitted"
        assert record["usage"]["calls"] == 3
        assert record["model"] == {
            "id": MODEL,
            "model_versions": ["gemini-3.1-x"],
            "temperature": "provider default",
            "thinking_level": "high",
            "max_output_tokens": 65_536,
        }
        assert all(c["thinking_level"] == "high" for c in record["calls"])
        assert record["usage"]["thought_tokens"] == 0
        assert record["grading"]["official"]["resolved"] is True
        assert record["patch"]["sha256"].startswith("sha256:")
        assert record["superseded"] is False
    b0 = next(r for r in records if r["condition"] == "B0")
    assert "+    return 2" in b0["native"]["submission"]
    assert "native" in b0["grading"]
    b1 = next(r for r in records if r["condition"] == "B1")
    assert [t["tool"] for t in b1["tool_calls"]] == ["view", "edit", "submit"]
    assert b1["tools_version"] == "v2" and b0["tools_version"] == "mini-swe-agent-bash"
    # W3: computed at grading time, for every condition.
    for record in records:
        metrics = record["grading"]["harness_metrics"]
        assert metrics["calls"] >= 1 and metrics["gold_files"]
        assert set(metrics) >= {"calls_before_first_gold_edit", "edit_share"}
    assert world.pulled == world.pruned == [world.task.public.docker_image]
    # The conversation is kept beside the records, not in them.
    for record in records:
        final = json.loads(
            (world.tmp / "work" / "final" / f"{record['attempt_id']}.json").read_text()
        )
        assert final["state"]["status"] == "submitted"
    assert not list((world.tmp / "work" / "state").iterdir())


def test_the_condition_order_is_seeded_per_task():
    orders = {tuple(condition_order(seed, "t")) for seed in range(20)}
    assert orders == {("B0", "B1"), ("B1", "B0")}
    assert condition_order(3, "t") == condition_order(3, "t")


def test_a_rerun_skips_completed_attempts(world):
    world.campaign(ScriptedModel()).run()
    provider = ScriptedModel(b0=[], b1=[])

    result = world.campaign(provider).run()

    assert result["attempts_run"] == 0 and provider.requests == []
    assert len(world.records()) == 2


def test_no_attempt_starts_below_the_daily_call_floor(world):
    world.remaining = 59
    provider = ScriptedModel()

    with pytest.raises(CampaignStop) as stop:
        world.campaign(provider).run()

    assert stop.value.reason == "daily call floor"
    assert provider.requests == [] and world.containers == 0


def test_a_failing_preflight_stops_before_any_pull_container_or_call(world):
    provider = ScriptedModel()

    with pytest.raises(CampaignStop) as stop:
        world.campaign(provider, preflight=lambda: "DNS cannot resolve x").run()

    assert stop.value.reason == "preflight" and "DNS" in stop.value.detail
    assert provider.requests == [] and world.containers == 0 and world.pulled == []


def test_the_preflight_runs_again_before_every_attempt(world):
    checks = iter([None, None, "docker is not answering"])  # task, attempt 1, attempt 2
    provider = ScriptedModel()

    with pytest.raises(CampaignStop) as stop:
        world.campaign(provider, preflight=lambda: next(checks)).run()

    assert stop.value.reason == "preflight"
    assert len(world.records()) == 1  # the first attempt finished and was recorded


SHORT_READ = "pull failed for img: short read: expected 9 bytes but got 4: unexpected EOF"


def dropping(world, message: str, times: int):
    """A ``pull`` that fails ``times`` times, then works."""
    from devagent.swe.sandbox import SandboxError

    tries = []

    def pull(image):
        tries.append(image)
        if len(tries) <= times:
            raise SandboxError(message)
        world.pulled.append(image)

    return pull, tries


def test_a_dropped_download_is_retried_and_the_campaign_goes_on(world):
    # 2026-12-23: a short read ended the B0 control with a traceback.
    pull, tries = dropping(world, SHORT_READ, times=2)
    waits: list[float] = []

    result = world.campaign(ScriptedModel(), pull=pull, sleep=waits.append).run()

    assert result["complete"] and len(world.records()) == 2
    assert len(tries) == 3 and waits == [30.0, 60.0]


def test_a_download_that_keeps_failing_pauses_the_campaign_and_the_next_run_resumes(world):
    pull, tries = dropping(world, SHORT_READ, times=99)
    provider = ScriptedModel()

    with pytest.raises(CampaignStop) as stop:
        world.campaign(provider, pull=pull, sleep=lambda s: None).run()

    assert stop.value.reason == "image download" and "short read" in stop.value.detail
    assert len(tries) == 4
    assert provider.requests == [] and world.containers == 0 and world.records() == []

    assert world.campaign(ScriptedModel()).run()["attempts_run"] == 2


def test_an_image_the_registry_does_not_have_halts_at_once(world):
    pull, tries = dropping(world, "manifest unknown: manifest unknown", times=99)

    with pytest.raises(CampaignStop) as stop:
        world.campaign(ScriptedModel(), pull=pull, sleep=lambda s: None).run()

    assert stop.value.reason == "image" and len(tries) == 1 and world.records() == []


def test_a_changed_tree_stops_the_campaign_before_the_record_and_keeps_the_attempt(world):
    # Checks: the task, attempt 1, then attempt 1's record: the tree changed meanwhile.
    checks = iter([None, None, "uncommitted changes: notes.md"])
    seed = seed_with_first(world.task.instance_id, "B1")

    with pytest.raises(CampaignStop) as stop:
        world.campaign(ScriptedModel(), seed=seed, tree_check=lambda: next(checks)).run()

    assert stop.value.reason == "dirty tree" and "notes.md" in stop.value.detail
    assert world.records() == []  # no record from a changed tree
    assert list((world.tmp / "work" / "state").glob("*__B1.json"))  # the attempt is kept

    # Once the tree is clean again, the finished attempt is recorded without a new call.
    provider = ScriptedModel(b1=[])
    world.campaign(provider, seed=seed).run()
    assert [r["condition"] for r in world.records()] == ["B1", "B0"]
    assert all(not r.get("superseded") for r in world.records())
    assert [r for r in provider.requests if [t.name for t in r.tools] != ["bash"]] == []


def test_the_tree_check_runs_before_every_task_and_attempt(world):
    provider = ScriptedModel()

    with pytest.raises(CampaignStop) as stop:
        world.campaign(provider, tree_check=lambda: "HEAD moved from abc to def").run()

    assert stop.value.reason == "dirty tree"
    assert provider.requests == [] and world.containers == 0 and world.pulled == []


def test_tree_problem_ignores_only_the_campaigns_own_outputs(tmp_path):
    root = tmp_path / "r"
    commit = make_repo(root, {"a.py": "x = 1\n"})
    own = ["exp/r.jsonl", "exp/r_campaign.json", "exp/r_official_reports/"]

    assert tree_problem(root, commit) is None
    (root / "exp" / "r_official_reports").mkdir(parents=True)
    (root / "exp" / "r.jsonl").write_text("{}\n")
    (root / "exp" / "r_official_reports" / "one.json").write_text("{}")
    assert tree_problem(root, commit, own) is None
    assert "exp/r.jsonl" in tree_problem(root, commit)  # not exempt without ``own``
    (root / "notes.md").write_text("draft")
    assert tree_problem(root, commit, own) == "uncommitted changes: notes.md"
    (root / "notes.md").unlink()
    (root / "a.py").write_text("x = 2\n")
    assert tree_problem(root, commit, own) == "uncommitted changes: a.py"
    subprocess.run(["git", "commit", "-qam", "edit"], cwd=root, check=True)
    assert tree_problem(root, commit, own).startswith(f"HEAD moved from {commit[:7]}")


def seed_with_first(task_id: str, first: str) -> int:
    """A seed whose condition order for ``task_id`` starts with ``first``."""
    return next(s for s in range(100) if condition_order(s, task_id)[0] == first)


def script_for(first: str, steps) -> dict:
    """Scripts for ScriptedModel: ``steps`` for ``first``, the default for the other."""
    return {"b0": steps, "b1": None} if first == "B0" else {"b0": None, "b1": steps}


def steps_of(first: str) -> list:
    return list(B0_STEPS if first == "B0" else B1_STEPS)


def quota() -> QuotaExhausted:
    return QuotaExhausted("daily cap", model_name=MODEL, limit="rpd", used=450, allowed=450)


def replay(world, original):
    entries = ExecLog(world.tmp / "work" / "exec" / f"{original['attempt_id']}.jsonl").entries()
    return replay_record(
        original,
        task=world.task,
        gateway=world.gateway(Offline()),
        exec_entries=entries,
        runners=world.runners,
    )


BOTH = pytest.mark.parametrize("first", ["B0", "B1"])


@BOTH
def test_a_ledger_pause_stops_the_campaign_and_the_next_run_resumes(world, first):
    seed = seed_with_first(world.task.instance_id, first)
    steps = steps_of(first)

    with pytest.raises(CampaignStop) as stop:
        world.campaign(ScriptedModel(**script_for(first, steps[:1] + [quota()])), seed=seed).run()
    assert stop.value.reason == "ledger quota"
    assert world.records() == [] and world.pruned == []

    world.campaign(ScriptedModel(**script_for(first, steps[1:])), seed=seed).run()

    records = world.records()
    assert [r["condition"] for r in records] == condition_order(seed, world.task.instance_id)
    assert records[0]["resumes"] == 1 and records[0]["usage"]["calls"] == 3
    assert records[0]["status"] == "submitted"
    assert normalise(replay(world, records[0])) == normalise(records[0])


@BOTH
def test_a_kill_mid_turn_loses_only_that_turn_and_the_attempt_replays(world, first):
    seed = seed_with_first(world.task.instance_id, first)
    steps = steps_of(first)
    # The container dies right after the second turn's command ran, before
    # that turn's checkpoint.
    world.kill_on = "patch.txt" if first == "B0" else "return 2"

    with pytest.raises(Killed):
        world.campaign(ScriptedModel(**script_for(first, steps)), seed=seed).run()
    assert world.records() == []

    # The lost turn's model call is answered from the cache; the rest is new.
    world.campaign(ScriptedModel(**script_for(first, steps[2:])), seed=seed).run()

    record = world.records()[0]
    assert record["condition"] == first
    assert record["status"] == "submitted" and record["resumes"] == 1
    assert record["usage"]["calls"] == 3
    assert record["calls"][1]["cached"] is True
    assert "+    return 2" in record["patch"]["text"]
    assert normalise(replay(world, record)) == normalise(record)


def test_a_kill_before_the_first_checkpoint_restarts_the_attempt_cleanly(world):
    seed = seed_with_first(world.task.instance_id, "B0")
    world.kill_on = "return 2"  # B0's first command

    with pytest.raises(Killed):
        world.campaign(ScriptedModel(), seed=seed).run()
    world.campaign(ScriptedModel(b0=B0_STEPS[1:]), seed=seed).run()

    record = world.records()[0]
    assert record["condition"] == "B0" and record["status"] == "submitted"
    assert record["resumes"] == 0 and record["attempt_id"].endswith("__1")
    assert normalise(replay(world, record)) == normalise(record)


@BOTH
def test_an_infrastructure_ending_is_kept_superseded_and_rerun_from_the_cache(world, first):
    from devagent.llm.errors import TransientProviderError

    seed = seed_with_first(world.task.instance_id, first)
    steps = steps_of(first)
    failing = steps[:1] + [TransientProviderError("503", status_code=503)] + steps[1:]

    world.campaign(ScriptedModel(**script_for(first, failing)), seed=seed).run()

    records = [r for r in world.records() if r["condition"] == first]
    assert [r["status"] for r in records] == ["infrastructure", "submitted"]
    assert records[0]["superseded"] is True and records[0]["outcome"] is None
    assert records[0]["reliability"]["http_503"] == 1
    assert records[1]["supersedes"] == records[0]["attempt_id"]
    assert records[1]["attempt_id"].endswith("__2")
    # The re-run's first call was answered from the cache.
    assert records[1]["calls"][0]["cached"] is True
    summary = condition_summary([r for r in world.records() if r["condition"] == first])
    assert summary["attempts"] == 1
    assert summary["reliability"]["infrastructure_endings"] == 1
    assert normalise(replay(world, records[1])) == normalise(records[1])


def outage(status=503):
    from devagent.llm.errors import ProviderOverloadedError, ProviderTimeoutError

    if status is None:
        return ProviderTimeoutError("timed out")
    return ProviderOverloadedError("high demand", status_code=status)


@BOTH
def test_reruns_used_up_on_503s_and_timeouts_stop_as_a_resumable_outage(world, first):
    seed = seed_with_first(world.task.instance_id, first)
    script = script_for(first, [outage(), outage(None), outage()])
    with pytest.raises(CampaignStop) as stop:
        world.campaign(ScriptedModel(**script), seed=seed).run()
    assert stop.value.reason == "provider outage"
    assert [r["superseded"] for r in world.records()] == [True] * 3

    # The next run starts a fresh attempt and scores it.
    script = script_for(first, steps_of(first))
    world.campaign(ScriptedModel(**script), seed=seed, conditions=[first]).run()
    record = world.records()[-1]
    assert record["status"] == "submitted" and record["attempt_id"].endswith("__4")
    assert record["supersedes"] == world.records()[-2]["attempt_id"]


def transient(kind):
    from devagent.llm import errors

    return {
        "503": lambda: errors.ProviderOverloadedError("high demand", status_code=503),
        "504": lambda: errors.TransientProviderError("gateway timeout", status_code=504),
        "500": lambda: errors.TransientProviderError("internal", status_code=500),
        "502": lambda: errors.TransientProviderError("bad gateway", status_code=502),
        "timeout": lambda: errors.ProviderTimeoutError("timed out"),
        "connection": lambda: errors.ProviderConnectionError("reset"),
    }[kind]()


@pytest.mark.parametrize(
    "kinds",
    [
        ("connection", "connection", "connection"),
        ("500", "502", "500"),
        ("503", "connection", "500"),
        ("timeout", "502", "504"),
    ],
)
def test_any_mix_of_transient_provider_errors_is_an_outage(world, kinds):
    model = ScriptedModel(b1=[transient(k) for k in kinds])
    with pytest.raises(CampaignStop) as stop:
        world.campaign(model, conditions=["B1"]).run()
    assert stop.value.reason == "provider outage"
    assert [r["superseded"] for r in world.records()] == [True] * 3


def test_any_other_infrastructure_ending_among_the_reruns_still_halts(world):
    from devagent.llm.errors import ProviderError, RateLimitError

    for other in (
        RateLimitError("per minute", status_code=429),
        ProviderError("unclassified"),
    ):
        world.records_path().unlink(missing_ok=True)
        model = ScriptedModel(b1=[transient("500"), other, transient("connection")])
        with pytest.raises(CampaignStop) as stop:
            world.campaign(model, conditions=["B1"]).run()
        assert stop.value.reason == "repeated infrastructure endings"


def test_a_harness_error_among_the_reruns_still_halts(world, monkeypatch):
    from devagent.swe import baseline
    from devagent.swe.patch import PatchExtractionError

    def broken(*args, **kwargs):
        raise PatchExtractionError("git failed")

    monkeypatch.setattr(baseline, "snapshot_tree", broken)
    model = ScriptedModel(b1=[B1_STEPS[1], transient("503"), transient("503")])
    with pytest.raises(CampaignStop) as stop:
        world.campaign(model, conditions=["B1"]).run()
    assert world.records()[0]["infrastructure_reason"] == "harness"
    assert stop.value.reason == "repeated infrastructure endings"


def test_a_host_suspend_among_the_reruns_still_halts(world):
    clock = SuspendingClock(at=2)
    model = ScriptedModel(b1=[B1_STEPS[0], outage(), outage(), outage()])
    with pytest.raises(CampaignStop) as stop:
        world.campaign(model, conditions=["B1"], suspend_watch=clock.watch).run()
    assert world.records()[0]["infrastructure_reason"] == "host_suspend"
    assert stop.value.reason == "repeated infrastructure endings"


def test_an_outage_with_nothing_scored_for_24_hours_halts(world):
    from datetime import datetime, timedelta, timezone

    def stop_after(hours):
        now = datetime.now(timezone.utc) + timedelta(hours=hours)
        model = ScriptedModel(b1=[outage(), outage(), outage()])
        with pytest.raises(CampaignStop) as stop:
            world.campaign(model, conditions=["B1"], now=lambda: now).run()
        return stop.value.reason

    assert stop_after(0) == "provider outage"
    assert stop_after(23.9) == "provider outage"
    assert stop_after(24.1) == "provider outage over 24 hours"


def test_a_scored_attempt_restarts_the_24_hour_clock(world):
    from datetime import datetime, timedelta, timezone

    order = condition_order(0, world.task.instance_id)
    old = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat(timespec="seconds")
    failed = {"task_id": "x", "condition": "B1", "superseded": True, "finished_at": old,
              "status": "infrastructure", "infrastructure_reason": "provider",
              "reliability": {"provider_events": [
                  {"error_type": "ProviderOverloadedError", "status_code": 503}]}}  # fmt: skip
    RecordStore(world.records_path()).append(failed)
    second = "b1" if order[1] == "B1" else "b0"
    model = ScriptedModel(**{second: [outage(), outage(), outage()]})
    with pytest.raises(CampaignStop) as stop:
        world.campaign(model).run()
    assert [r.get("status") for r in world.records()][1] == "submitted"
    assert stop.value.reason == "provider outage"


@BOTH
def test_a_new_campaign_never_reads_another_campaigns_cache_entries(world, first):
    seed = seed_with_first(world.task.instance_id, first)
    world.campaign(ScriptedModel(**script_for(first, steps_of(first))), seed=seed,
                   conditions=[first]).run()  # fmt: skip

    model = ScriptedModel(**script_for(first, steps_of(first)))
    world.campaign(
        model, campaign_id="w2-test-other", seed=seed, conditions=[first],
        records=RecordStore(world.tmp / "other.jsonl"), work_dir=world.tmp / "work-other",
    ).run()  # fmt: skip

    [record] = RecordStore(world.tmp / "other.jsonl").load()
    assert record["status"] == "submitted" and record["cache_keying"] == "campaign-occurrence-v1"
    assert [c["cached"] for c in record["calls"]] == [False, False, False]
    assert len(model.requests) == 3  # every call went to the provider again


@BOTH
def test_a_record_under_request_hash_keys_still_replays(world, first):
    # Records made before campaign-scoped keys (W2, W3 to 2026-12-18) carry no
    # ``cache_keying`` and replay under request-hash keys.
    seed = seed_with_first(world.task.instance_id, first)
    world.campaign(
        ScriptedModel(**script_for(first, steps_of(first))), seed=seed, conditions=[first],
        cache_scoped=False,
    ).run()  # fmt: skip

    [record] = world.records()
    assert "cache_keying" not in record and record["status"] == "submitted"
    assert normalise(replay(world, record)) == normalise(record)


def test_a_replay_refuses_an_unknown_cache_keying(world):
    world.campaign(ScriptedModel(), conditions=["B1"]).run()
    [record] = world.records()

    with pytest.raises(ReplayDivergence, match="unknown cache keying"):
        replay(world, {**record, "cache_keying": "something-else"})


class SuspendingClock:
    """A wall clock that jumps ``jump_s`` ahead of the monotonic clock at its ``at``-th reading.

    :class:`SuspendWatch` reads it once when built and once per checkpoint, so
    ``at=3`` puts a host suspend between an attempt's first and second
    checkpoints. The jump stays (as after a real resume); later attempts see
    no new jump.
    """

    def __init__(self, at: int, jump_s: float = 7200.0):
        import time

        self.monotonic = time.monotonic
        self.at, self.jump_s, self.reads = at, jump_s, 0

    def wall(self) -> float:
        self.reads += 1
        return self.monotonic() + (self.jump_s if self.reads >= self.at else 0.0)

    def watch(self):
        from devagent.swe.suspend import SuspendWatch

        return SuspendWatch(wall=self.wall, monotonic=self.monotonic)


@BOTH
def test_a_host_suspend_ends_the_attempt_as_infrastructure_and_it_is_rerun(world, first):
    seed = seed_with_first(world.task.instance_id, first)
    clock = SuspendingClock(at=3)

    world.campaign(
        ScriptedModel(**script_for(first, steps_of(first))),
        seed=seed,
        conditions=[first],
        suspend_watch=clock.watch,
    ).run()

    records = world.records()
    assert [r["status"] for r in records] == ["infrastructure", "submitted"]
    suspended, rerun = records
    assert suspended["infrastructure_reason"] == "host_suspend"
    assert suspended["superseded"] is True and suspended["outcome"] is None
    assert suspended["grading"] is None
    assert "+7200 s" in suspended["error"]
    # It stopped at the second checkpoint: two calls, then the re-run from the cache.
    assert suspended["usage"]["calls"] == 2
    assert rerun["supersedes"] == suspended["attempt_id"]
    assert [c["cached"] for c in rerun["calls"]] == [True, True, False]
    assert condition_summary(records)["attempts"] == 1
    assert normalise(replay(world, rerun)) == normalise(rerun)


@BOTH
def test_clock_drift_under_the_threshold_does_not_end_an_attempt(world, first):
    seed = seed_with_first(world.task.instance_id, first)
    clock = SuspendingClock(at=3, jump_s=100.0)  # under SUSPEND_JUMP_S

    world.campaign(
        ScriptedModel(**script_for(first, steps_of(first))),
        seed=seed,
        conditions=[first],
        suspend_watch=clock.watch,
    ).run()

    assert [r["status"] for r in world.records()] == ["submitted"]


@BOTH
def test_a_server_quota_ending_stops_the_campaign(world, first):
    seed = seed_with_first(world.task.instance_id, first)
    script = script_for(first, [ServerQuotaExhausted("per day", status_code=429)])

    with pytest.raises(CampaignStop) as stop:
        world.campaign(ScriptedModel(**script), seed=seed).run()

    assert stop.value.reason == "server quota"
    [record] = world.records()
    assert record["infrastructure_reason"] == "server_quota" and record["superseded"]


@BOTH
def test_an_error_ending_is_recorded_and_stops_the_campaign(world, first):
    seed = seed_with_first(world.task.instance_id, first)
    script = script_for(first, [AuthenticationError("bad key")])

    with pytest.raises(CampaignStop) as stop:
        world.campaign(ScriptedModel(**script), seed=seed).run()

    assert stop.value.reason == "error"
    assert [(r["condition"], r["status"]) for r in world.records()] == [(first, "error")]


@BOTH
def test_in_eval_mode_an_error_ending_is_superseded_and_run_again(world, first):
    seed = seed_with_first(world.task.instance_id, first)
    script = script_for(first, steps_of(first)[:1] + [AuthenticationError("bad key")])
    with pytest.raises(CampaignStop) as stop:
        world.campaign(ScriptedModel(**script), seed=seed, mode="eval").run()
    assert stop.value.reason == "error"
    [failed] = world.records()
    assert (failed["status"], failed["superseded"], failed["outcome"]) == ("error", True, None)
    assert "bad key" in failed["error"] and failed["grading"] is None

    script = script_for(first, steps_of(first)[1:])  # the first answer is in the cache
    world.campaign(ScriptedModel(**script), seed=seed, mode="eval").run()
    _, again, other = world.records()
    assert again["condition"] == first and again["status"] == "submitted"
    assert again["attempt_id"].endswith("__2") and again["supersedes"] == failed["attempt_id"]
    assert not again["superseded"] and other["condition"] != first
    assert normalise(replay(world, again)) == normalise(again)


def test_a_grader_disagreement_stops_the_campaign_and_keeps_the_attempt(world):
    with pytest.raises(CampaignStop) as stop:
        world.campaign(ScriptedModel(), official=fixed_grader(resolved=False)).run()

    assert stop.value.reason == "grader disagreement"
    assert world.records() == []
    assert list((world.tmp / "work" / "disagreements").iterdir())
    # The finished attempt is kept: the next run re-grades it without the model.
    order = condition_order(0, world.task.instance_id)
    world.campaign(ScriptedModel(**script_for(order[0], []))).run()
    assert [r["condition"] for r in world.records()] == order


@BOTH
def test_a_container_failure_stops_the_campaign_and_the_attempt_resumes(world, first):
    from devagent.swe.sandbox import SandboxError

    seed = seed_with_first(world.task.instance_id, first)
    steps = steps_of(first)
    marker = "patch.txt" if first == "B0" else "return 2"  # the second turn's command
    real = world.sandbox
    starts = {"n": 0}

    @contextmanager
    def flaky(image):
        starts["n"] += 1
        with real(image) as box:
            if starts["n"] == 1:
                original = box.exec

                def exec_then_die(command, **kwargs):
                    result = original(command, **kwargs)
                    stdin = (kwargs.get("stdin") or b"").decode()
                    if marker in command or marker in stdin:
                        raise SandboxError("the container died")
                    return result

                box.exec = exec_then_die
            yield box

    campaign = world.campaign(
        ScriptedModel(**script_for(first, steps)), sandbox_factory=flaky, seed=seed
    )
    with pytest.raises(CampaignStop) as stop:
        campaign.run()
    assert stop.value.reason == "sandbox"
    assert world.records() == []

    world.campaign(ScriptedModel(**script_for(first, steps[2:])), seed=seed).run()
    record = world.records()[0]
    assert record["condition"] == first
    assert record["status"] == "submitted" and record["usage"]["calls"] == 3
    assert record["resumes"] == 1


def test_a_resume_cuts_the_exec_log_back_to_the_last_checkpoint(tmp_path):
    log = ExecLog(tmp_path / "a.jsonl")
    done = ExecResult(0, "", "", False, False, 0.1)
    log.exec("turn 1", {}, done)
    log.checkpoint()
    log.exec("lost turn", {}, done)

    log.resume(1)

    assert [e.get("command") or next(iter(e)) for e in log.entries()] == [
        "turn 1",
        "checkpoint",
        "resume",
    ]


def test_records_are_appended_whole_and_a_torn_line_is_dropped(tmp_path):
    store = RecordStore(tmp_path / "r.jsonl")
    store.append({"a": 1})
    with (tmp_path / "r.jsonl").open("a") as handle:
        handle.write('{"b": ')

    assert store.load() == [{"a": 1}]
    store.append({"c": 3})
    assert store.load() == [{"a": 1}, {"c": 3}]


# ---- replay


def test_replaying_a_finished_campaign_from_the_cache_reproduces_every_record(world):
    world.campaign(ScriptedModel()).run()

    for original in world.records():
        replayed = replay(world, original)
        assert normalise(replayed) == normalise(original)
        assert replayed["grading"] == original["grading"]


def test_a_record_made_under_an_earlier_patch_rule_replays_under_that_rule(world):
    # A W2 record carries "w2-v2"; replaying it under the current rule would
    # extract a different file list and diverge from its exec log.
    world.runners = {c: partial(run, patch_rule="w2-v2") for c, run in world.runners.items()}
    world.campaign(ScriptedModel()).run()
    records = world.records()
    assert {r["patch_rule"] for r in records} == {"w2-v2"}
    assert {r["patch"]["info"]["rule_version"] for r in records} == {"w2-v2"}
    b1 = [r for r in records if r["condition"] == "B1"]
    assert b1 and {r["prompts"]["task"]["patch_rule_version"] for r in b1} == {"w2-v2"}

    world.runners = {
        "B0": partial(run_b0, root=str(world.root)),
        "B1": partial(run_b1, root=str(world.root)),
    }
    for original in records:
        replayed = replay(world, original)
        assert replayed["patch_rule"] == "w2-v2"
        assert normalise(replayed) == normalise(original)


def test_new_attempts_use_the_current_patch_rule(world):
    world.campaign(ScriptedModel()).run()
    assert {r["patch_rule"] for r in world.records()} == {PATCH_RULE_VERSION} == {"w2-v3"}


def test_a_replay_that_asks_for_a_different_command_diverges():
    result = {"exit_code": 0, "stdout": "", "stderr": "", "truncated": False,
              "timed_out": False, "seconds": 0.1}  # fmt: skip
    box = ReplaySandbox([{"command": "ls", "kwargs": {}, "result": result}])
    with pytest.raises(ReplayDivergence):
        box.exec("rm -rf /")
    box = ReplaySandbox([{"command": "ls", "kwargs": {}, "result": result}])
    assert box.exec("ls") == ExecResult(**result)
    with pytest.raises(ReplayDivergence):
        box.exec("ls")


# ---- modes


@pytest.fixture(scope="module")
def fixture_tasks():
    from devagent.swe.tasks import tasks_from_splits

    return {t.instance_id: t for t in tasks_from_splits(read_rows_jsonl(FIXTURE))}


@pytest.fixture
def manifest(fixture_tasks):
    from devagent.swe.manifest import build_pools
    from devagent.swe.tasks import parse_cutoff

    pools = build_pools(
        list(fixture_tasks.values()), parse_cutoff("2000-01"), seed=0, allow_shortfall=True
    )
    return json.loads(json.dumps(pools.describe()))


def test_dev_mode_refuses_any_evaluation_pool_task(manifest):
    evaluation = manifest["evaluation"][0]["instance_id"]

    with pytest.raises(ModeError, match="refuses evaluation-pool"):
        dev_task_ids(manifest, [evaluation])
    with pytest.raises(ModeError, match="not in the development pool"):
        dev_task_ids(manifest, ["somebody__else-1"])


def test_dev_mode_accepts_development_tasks():
    pools = {"evaluation": [{"instance_id": "e1"}], "development": [{"instance_id": "d1"}]}
    assert dev_task_ids(pools, ["d1"]) == ["d1"]
    with pytest.raises(ModeError, match="twice"):
        dev_task_ids(pools, ["d1", "d1"])


def test_eval_mode_runs_a_frozen_manifest_with_a_matching_hash_on_a_clean_tree(
    manifest, fixture_tasks
):
    manifest["status"] = "frozen"
    clean = {"commit": "abc", "dirty": False}

    ids = eval_task_ids(manifest, fixture_tasks, clean)

    assert ids == [e["instance_id"] for e in manifest["evaluation"]]
    assert eval_task_ids(manifest, fixture_tasks, clean, batch="A") == [
        e["instance_id"] for e in manifest["evaluation"] if e["batch"] == "A"
    ]


def test_eval_mode_refuses_a_draft_a_changed_task_and_a_dirty_tree(manifest, fixture_tasks):
    clean = {"commit": "abc", "dirty": False}
    with pytest.raises(ModeError, match="frozen"):
        eval_task_ids(manifest, fixture_tasks, clean)

    manifest["status"] = "frozen"
    with pytest.raises(ModeError, match="clean git tree"):
        eval_task_ids(manifest, fixture_tasks, {"commit": "abc", "dirty": True})

    first = manifest["evaluation"][0]["instance_id"]
    task = fixture_tasks[first]
    changed = dict(fixture_tasks)
    changed[first] = SweTask(
        task.public.model_copy(update={"problem_statement": "edited"}), task.evaluation, task.split
    )
    with pytest.raises(ModeError, match="hash does not match"):
        eval_task_ids(manifest, changed, clean)


def test_eval_mode_refuses_a_dataset_copy_of_another_revision(manifest, fixture_tasks):
    manifest["status"] = "frozen"
    clean = {"commit": "abc", "dirty": False}
    pinned = manifest["revision"]

    assert eval_task_ids(manifest, fixture_tasks, clean, dataset_revision=pinned)
    with pytest.raises(ModeError, match="pins dataset revision"):
        eval_task_ids(manifest, fixture_tasks, clean, dataset_revision="f" * 40)

    manifest["revision"] = "main"  # a hand-edited manifest
    with pytest.raises(ModeError, match="not pinned"):
        eval_task_ids(manifest, fixture_tasks, clean)


def test_t9_holds_back_one_task_by_seed_and_drops_the_smoke_task():
    validated = [f"t{i}" for i in range(10)]

    tasks, held = select_dev_tasks(validated, exclude=["t3"], hold_back=1, seed=0)

    assert len(tasks) == 8 and len(held) == 1
    assert "t3" not in tasks + held and set(tasks + held) == set(validated) - {"t3"}
    assert select_dev_tasks(validated, exclude=["t3"], hold_back=1, seed=0) == (tasks, held)


def test_normalise_drops_only_volatile_fields():
    record = {"status": "submitted", "started_at": "t", "calls": [{"latency_ms": 3, "index": 0}]}
    assert normalise(record) == {"status": "submitted", "calls": [{"index": 0}]}


def test_every_record_has_the_time_lost_to_failed_requests(world):
    world.campaign(ScriptedModel()).run()
    for record in world.records():
        assert record["reliability"]["provider_failure_s"] == 0


def test_records_from_the_campaign_are_json(world):
    world.campaign(ScriptedModel()).run()
    for line in (world.tmp / "records.jsonl").read_text().splitlines():
        json.loads(line)


# ---- the thinking level (DECISIONS, 2026-12-23)


def test_every_condition_defaults_to_the_same_thinking_level_and_output_cap():
    import inspect

    from devagent.swe.baseline import OUTPUT_TOKEN_CAP, THINKING_LEVEL
    from devagent.swe.campaign import RUNNERS

    assert set(RUNNERS) == {"B0", "B1", "P"}
    for run in RUNNERS.values():
        parameters = inspect.signature(run).parameters
        assert parameters["thinking_level"].default == THINKING_LEVEL
        assert parameters["max_output_tokens"].default == OUTPUT_TOKEN_CAP == 65_536


def test_a_call_records_its_level_and_its_thought_tokens():
    from fakes import make_response

    from devagent.schemas import LLMRequest
    from devagent.swe.baseline import call_record

    request = LLMRequest(
        request_id="r", run_id="r", provider="gemini", model_name="m", model_snapshot="m",
        prompt="p", thinking_level="high",
    )  # fmt: skip
    response = make_response(request)
    response.metadata.update(thinking_level_applied=True, provider_thought_tokens=321)

    call = call_record(0, response, request, 0.0)

    assert (call.thinking_level, call.thinking_level_applied) == ("high", True)
    assert call.thought_tokens == 321


@BOTH
def test_a_record_from_before_the_thinking_level_replays_without_one(world, first):
    seed = seed_with_first(world.task.instance_id, first)
    runners = world.runners
    world.runners = {
        name: (
            lambda *a, _run=run, **kw: _run(
                *a, **{"thinking_level": None, "max_output_tokens": None, **kw}
            )
        )
        for name, run in runners.items()
    }
    world.campaign(
        ScriptedModel(**script_for(first, steps_of(first))), seed=seed, conditions=[first]
    ).run()
    world.runners = runners

    [record] = world.records()
    assert not {"thinking_level", "max_output_tokens"} & set(record["model"])
    assert "thought_tokens" not in record["usage"]
    assert not {"thinking_level", "thinking_level_applied", "thought_tokens"} & set(
        record["calls"][0]
    )
    assert normalise(replay(world, record)) == normalise(record)


@BOTH
def test_a_new_attempt_sends_the_output_cap_and_an_older_one_the_configured_default(
    world, first, monkeypatch
):
    from devagent.llm.gateway import LLMGateway

    sent = []
    build = LLMGateway.build_request

    def spy(self, *args, **kwargs):
        request = build(self, *args, **kwargs)
        sent.append((request.max_tokens, self.settings.max_tokens))
        return request

    monkeypatch.setattr(LLMGateway, "build_request", spy)
    seed = seed_with_first(world.task.instance_id, first)
    world.campaign(
        ScriptedModel(**script_for(first, steps_of(first))), seed=seed, conditions=[first]
    ).run()
    assert sent and {cap for cap, _ in sent} == {65_536}

    [record] = world.records()
    sent.clear()
    assert normalise(replay(world, record)) == normalise(record)
    assert {cap for cap, _ in sent} == {65_536}

    # A record without the field asks for the configured default, so its keys hold.
    sent.clear()
    old = {
        **record,
        "model": {k: v for k, v in record["model"].items() if k != "max_output_tokens"},
    }
    # Another request, so a cache miss: B1 reaches the refusing provider, B0 diverges.
    with pytest.raises((ReplayDivergence, AssertionError)):
        replay(world, old)
    assert sent[0][0] == sent[0][1] != 65_536
