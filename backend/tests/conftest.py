"""Shared test fixtures.

Two invariants are enforced for every test in this suite:

1. **Environment isolation.** A developer's real ``.env`` or exported API key
   must not change test outcomes, so DevAgent variables are stripped and the
   ``.env`` file is detached before each test.
2. **No network.** Every provider call in the suite goes through a test
   double, so a test that opens a socket is a bug and socket creation raises.
"""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

import pytest

# Allow `pytest backend/tests` to work without an editable install.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from devagent.config import Settings, reset_settings_cache  # noqa: E402
from devagent.logging_setup import reset_logging  # noqa: E402

#: Variables that would otherwise leak a developer's real configuration in.
_LEAKY_ENV_VARS = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Strip DevAgent configuration from the environment and from ``.env``."""
    for name in tuple(os.environ):
        if name.startswith("DEVAGENT_") or name in _LEAKY_ENV_VARS:
            monkeypatch.delenv(name, raising=False)
    # `model_config` is a plain dict; detaching env_file stops pydantic-settings
    # from reading a real .env sitting at the repository root.
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    reset_settings_cache()
    yield
    reset_settings_cache()
    reset_logging()


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if any test tries to open a network connection."""

    def _blocked(*args, **kwargs):
        raise AssertionError("Network access is not permitted in the test suite")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)


@pytest.fixture
def valid_env(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """A minimal, complete configuration environment (fake but non-placeholder)."""
    env = {
        "DEVAGENT_PROVIDER_API_KEY": "test-key-not-a-real-credential",
        "DEVAGENT_PROVIDER": "anthropic",
        "DEVAGENT_MODEL_NAME": "claude-opus-5",
        "DEVAGENT_MODEL_SNAPSHOT": "claude-opus-5",
        "DEVAGENT_TEMPERATURE": "0.3",
        "DEVAGENT_TOP_K": "7",
        "DEVAGENT_SIMILARITY_THRESHOLD": "0.8",
        "DEVAGENT_MAX_EPISODE_CHARS": "1234",
        "DEVAGENT_MAX_MEMORY_TOKENS": "555",
        "DEVAGENT_LOG_LEVEL": "debug",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return env


@pytest.fixture
def make_settings(monkeypatch: pytest.MonkeyPatch):
    """Factory building :class:`Settings` from explicit environment values.

    Keeps LLM tests free of a real ``.env`` and of the developer's own keys,
    reusing the same isolation the Milestone 1 tests rely on.
    """
    from devagent.config import load_settings

    def _build(**overrides: object):
        env = {
            "DEVAGENT_PROVIDER_API_KEY": "test-key-not-a-real-credential",
            "DEVAGENT_PROVIDER": "gemini",
            "DEVAGENT_MODEL_NAME": "gemini-3.8-flash",
            "DEVAGENT_MODEL_SNAPSHOT": "gemini-3.8-flash",
            "DEVAGENT_TEMPERATURE": "0.2",
            "DEVAGENT_MAX_TOKENS": "1024",
            "DEVAGENT_CACHE_ENABLED": "true",
            "DEVAGENT_CACHE_PERSIST": "false",
            "DEVAGENT_MAX_RETRIES": "2",
            "DEVAGENT_LOG_PROMPTS": "false",
        }
        env.update({key: str(value) for key, value in overrides.items()})
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        return load_settings()

    return _build


# ---------------------------------------------------------------------------
# Execution and evaluation fixtures (Milestone 4)
#
# Every fixture here is offline. The sandbox runs local subprocesses, which is
# not network access -- the socket block above stays in force for all of them.
# ---------------------------------------------------------------------------

#: Short limits, so an accidental infinite loop in a test fails in seconds
#: rather than stalling the suite.
FAST_TIMEOUT_SECONDS = 15.0


@pytest.fixture
def fast_limits():
    """Resource policy used by the execution tests."""
    from devagent.execution.limits import DEFAULT_LIMITS

    return DEFAULT_LIMITS.model_copy(update={"timeout_seconds": FAST_TIMEOUT_SECONDS})


@pytest.fixture
def sandbox(fast_limits):
    """A sandbox on the interpreter running the suite."""
    from devagent.execution.sandbox import LocalPythonSandbox

    return LocalPythonSandbox(limits=fast_limits)


@pytest.fixture
def runner(sandbox):
    from devagent.execution.test_runner import PytestRunner

    return PytestRunner(sandbox)


@pytest.fixture
def harness(runner):
    from devagent.evaluation.harness import EvaluationHarness

    return EvaluationHarness(runner=runner)


REFERENCE_SOLUTION = (
    "def total_above(items, threshold):\n"
    "    total = 0\n"
    "    for item in items:\n"
    "        if item > threshold:\n"
    "            total = total + item\n"
    "    return total\n"
)

VISIBLE_TEST = (
    "from solution import total_above\n"
    "\n"
    "def test_sums_values_above_the_threshold():\n"
    "    assert total_above([1, 20, 30], 10) == 50\n"
)

HIDDEN_TEST = (
    "from solution import total_above\n"
    "\n"
    "def test_boundary_is_exclusive():\n"
    "    assert total_above([10, 11], 10) == 11\n"
    "\n"
    "def test_empty_input():\n"
    "    assert total_above([], 3) == 0\n"
)


@pytest.fixture
def sample_task():
    """A task with a public half and an evaluator-only half."""
    from devagent.schemas import (
        EvaluationOnlyMaterial,
        EvaluationTask,
        PublicTaskMaterial,
        TaskType,
        TestArtifact,
        TestVisibility,
    )

    public = PublicTaskMaterial(
        task_id="task-total-above",
        title="Total the values above a threshold",
        problem_statement=(
            "Implement total_above(items, threshold) returning the sum of the "
            "items strictly greater than threshold."
        ),
        starter_code="def total_above(items, threshold):\n    ...\n",
        visible_tests=[
            TestArtifact(
                test_id="visible-1",
                task_id="task-total-above",
                filename="test_visible.py",
                visibility=TestVisibility.PUBLIC,
                source=VISIBLE_TEST,
            )
        ],
        entrypoint_filename="solution.py",
    )
    evaluation = EvaluationOnlyMaterial(
        task_id="task-total-above",
        reference_solution=REFERENCE_SOLUTION,
        hidden_tests=[
            TestArtifact(
                test_id="hidden-1",
                task_id="task-total-above",
                filename="test_hidden.py",
                visibility=TestVisibility.HIDDEN,
                source=HIDDEN_TEST,
            )
        ],
        expected_labels={"category": "aggregation"},
        notes="The boundary case is the discriminating one.",
    )
    return EvaluationTask(
        task_id="task-total-above",
        public=public,
        evaluation=evaluation,
        task_type=TaskType.CODE_GENERATION,
    )


@pytest.fixture
def correct_artifact():
    from devagent.schemas import GeneratedArtifact

    return GeneratedArtifact(
        artifact_id="candidate-correct",
        task_id="task-total-above",
        filename="solution.py",
        source=REFERENCE_SOLUTION,
    )


@pytest.fixture
def wrong_artifact():
    """Off-by-one on the boundary: passes the visible test, fails the hidden one."""
    from devagent.schemas import GeneratedArtifact

    return GeneratedArtifact(
        artifact_id="candidate-wrong",
        task_id="task-total-above",
        filename="solution.py",
        source=REFERENCE_SOLUTION.replace("item > threshold", "item >= threshold"),
    )


# ---------------------------------------------------------------------------
# Episodic memory fixtures (Milestone 5)
#
# Everything here is offline. Retrieval runs against the deterministic hashing
# embedder rather than MiniLM: the MiniLM weights have to be fetched once
# before they are on disk, and no test may require the network. The tests that
# matter -- ranking, thresholds, abstention, scope eligibility -- are about the
# retrieval policy, which is the same policy either model feeds.
# ---------------------------------------------------------------------------

WARMUP_EPISODES = (
    # (role, task_id, family, summary, success)
    (
        "code_generator",
        "task-sum",
        "fam-threshold",
        "sum the values above a threshold in a loop",
        True,
    ),
    ("code_generator", "task-sum-2", "fam-threshold", "add up numbers greater than a limit", True),
    (
        "debugger",
        "task-sum-3",
        "fam-threshold",
        "fix a boundary comparison when summing values above a threshold",
        True,
    ),
    (
        "test_generator",
        "task-sum-4",
        "fam-threshold",
        "write boundary tests for summing values above a threshold",
        False,
    ),
    (
        "code_generator",
        "task-config",
        "fam-config",
        "parse a configuration file into a dictionary",
        True,
    ),
    (
        "debugger",
        "task-config-2",
        "fam-config",
        "repair a crash when a configuration key is absent",
        False,
    ),
    (
        "test_generator",
        "task-config-3",
        "fam-config",
        "write tests for configuration parsing defaults",
        True,
    ),
)


@pytest.fixture
def memory_embedder():
    """The deterministic offline embedder, 384 dimensions like MiniLM."""
    from devagent.memory.embeddings import HashingEmbedder

    return HashingEmbedder()


@pytest.fixture
def memory_config():
    """A configuration whose only free variable is the scope.

    The threshold is low on purpose: the hashing embedder scores lexical
    overlap, and a MiniLM-calibrated 0.75 would make every fixture abstain and
    every ranking assertion vacuous.
    """
    from devagent.memory.embeddings import HASHING_MODEL_NAME
    from devagent.schemas import MemoryConfig, RetrievalScope

    return MemoryConfig(
        scope=RetrievalScope.NONE,
        embedding_model=HASHING_MODEL_NAME,
        embedding_backend="hashing",
        store_backend="memory",
        collection="test_episodes",
        store_version="test-v1",
        top_k=3,
        similarity_threshold=0.1,
        max_context_entries=3,
    )


@pytest.fixture
def warmup_tasks(sample_task):
    """One evaluation task per warm-up episode, each with its own hidden half.

    Built by re-pointing the fixture task at a new id rather than writing seven
    near-identical literals: what the corpus needs is distinct task ids and
    families, and the evaluator-only material stays attached so every episode
    is still built through the leakage-checking constructor.
    """
    from devagent.schemas import EvaluationTask

    tasks = {}
    for _role, task_id, family, summary, _success in WARMUP_EPISODES:
        public = sample_task.public.model_copy(
            update={
                "task_id": task_id,
                "title": summary,
                "task_family_id": family,
                "visible_tests": [
                    test.model_copy(update={"task_id": task_id})
                    for test in sample_task.public.visible_tests
                ],
            }
        )
        evaluation = sample_task.evaluation.model_copy(
            update={
                "task_id": task_id,
                "hidden_tests": [
                    test.model_copy(update={"task_id": task_id})
                    for test in sample_task.evaluation.hidden_tests
                ],
            }
        )
        tasks[task_id] = EvaluationTask(
            task_id=task_id,
            public=public,
            evaluation=evaluation,
            task_type=sample_task.task_type,
        )
    return tasks


@pytest.fixture
def sample_episodes(warmup_tasks):
    """A small warm-up corpus spanning all three roles and two families."""
    from devagent.evaluation.leakage import build_episode
    from devagent.schemas import AgentRole, EpisodeSplit, TaskType

    episodes = []
    for index, (role, task_id, family, summary, success) in enumerate(WARMUP_EPISODES):
        episodes.append(
            build_episode(
                warmup_tasks[task_id],
                role=AgentRole(role),
                run_id="run-warmup",
                prompt="",
                response="",
                episode_id=f"ep-{index:02d}",
                success=success,
                task_type=TaskType.CODE_GENERATION,
                task_family_id=family,
                split=EpisodeSplit.WARMUP,
                input_summary=summary,
                action_summary=f"{role} produced solution.py (12 lines)",
                outcome_summary=(
                    "tests passed: 2 passed, 0 failed, 0 errors of 2 collected"
                    if success
                    else "tests failed: 1 passed, 1 failed, 0 errors of 2 collected"
                ),
                error_class="none" if success else "assertion_error",
            )
        )
    return episodes


@pytest.fixture
def frozen_store(sample_episodes, memory_embedder, memory_config):
    """A corpus that has been built, indexed and frozen -- the protocol."""
    from devagent.memory.corpus import MemoryCorpus
    from devagent.memory.store import InMemoryEpisodeStore

    store = InMemoryEpisodeStore(
        collection=memory_config.collection, store_version=memory_config.store_version
    )
    corpus = MemoryCorpus(store=store, embedder=memory_embedder, held_out_task_ids={"task-heldout"})
    corpus.add(sample_episodes)
    corpus.freeze()
    return store


@pytest.fixture
def retriever(frozen_store, memory_embedder, memory_config):
    from devagent.memory.retrieval import MemoryRetriever

    return MemoryRetriever(frozen_store, memory_embedder, memory_config)


@pytest.fixture
def pipeline(retriever, memory_config):
    from devagent.memory.pipeline import MemoryPipeline

    return MemoryPipeline(retriever, memory_config)


@pytest.fixture
def heldout_task():
    """An evaluation item: never indexed, and lexically close to the corpus."""
    from devagent.schemas import (
        EvaluationOnlyMaterial,
        EvaluationTask,
        PublicTaskMaterial,
        TaskType,
        TestArtifact,
        TestVisibility,
    )

    public = PublicTaskMaterial(
        task_id="task-heldout",
        title="Sum the values above a limit",
        problem_statement=(
            "Implement a function that adds up the values in a list that are "
            "strictly greater than a threshold."
        ),
        task_family_id="fam-threshold",
        visible_tests=[
            TestArtifact(
                test_id="heldout-visible",
                task_id="task-heldout",
                filename="test_visible.py",
                visibility=TestVisibility.PUBLIC,
                source="def test_basic():\n    assert True\n",
            )
        ],
    )
    evaluation = EvaluationOnlyMaterial(
        task_id="task-heldout",
        reference_solution=(
            "def sum_above(values, limit):\n"
            "    return sum(value for value in values if value > limit)\n"
        ),
        hidden_tests=[
            TestArtifact(
                test_id="heldout-hidden",
                task_id="task-heldout",
                filename="test_hidden.py",
                visibility=TestVisibility.HIDDEN,
                source=(
                    "def test_exclusive_boundary_case():\n"
                    "    assert sum_above([10, 11], 10) == 11\n"
                ),
            )
        ],
        expected_labels={"answer": "sum of strictly greater values"},
    )
    return EvaluationTask(
        task_id="task-heldout",
        public=public,
        evaluation=evaluation,
        task_type=TaskType.CODE_GENERATION,
    )


# ---------------------------------------------------------------------------
# Pilot experiment fixtures (Milestone 6)
#
# Offline throughout: the model is a scripted double, the embedder is the
# deterministic one, and the store lives in memory. The manifests are built
# once per session because screening a debugging mutant runs real tests in the
# sandbox, and that cost need not be paid per test.
# ---------------------------------------------------------------------------

#: A correct implementation of the first held-out code-generation problem,
#: for the scripted provider to "produce".
PILOT_GOOD_CODE = (
    "```python\n"
    "def sum_above(values, threshold):\n"
    "    return sum(value for value in values if value > threshold)\n"
    "```"
)

#: Wrong on the boundary: passes nothing that tests the exclusive comparison.
PILOT_BAD_CODE = (
    "```python\n"
    "def sum_above(values, threshold):\n"
    "    return sum(value for value in values if value >= threshold)\n"
    "```"
)


@pytest.fixture(scope="session")
def tiny_problems():
    """One code-generation problem and one debugging problem."""
    from devagent.experiment.pilot_tasks import problems_for

    return (
        problems_for(split="evaluation", kind="code_generation")[:1]
        + problems_for(split="evaluation", kind="debugging")[:1]
    )


@pytest.fixture(scope="session")
def tiny_warmup_problems():
    from devagent.experiment.pilot_tasks import problems_for

    return (
        problems_for(split="warmup", kind="code_generation")[:1]
        + problems_for(split="warmup", kind="debugging")[:1]
    )


@pytest.fixture(scope="session")
def tiny_manifest(tiny_problems):
    """A two-item held-out manifest, with its debugging mutant screened."""
    from devagent.evaluation.harness import EvaluationHarness
    from devagent.experiment.manifest import build_manifest

    return build_manifest(split="evaluation", harness=EvaluationHarness(), problems=tiny_problems)


@pytest.fixture(scope="session")
def tiny_warmup_manifest(tiny_warmup_problems):
    from devagent.evaluation.harness import EvaluationHarness
    from devagent.experiment.manifest import build_manifest

    return build_manifest(
        split="warmup", harness=EvaluationHarness(), problems=tiny_warmup_problems
    )


@pytest.fixture
def pilot_gateway(make_settings):
    """A gateway over a scripted provider that always returns working code."""
    from devagent.llm.gateway import LLMGateway

    from fakes import FakeProvider

    return LLMGateway(
        make_settings(DEVAGENT_CACHE_ENABLED="false"),
        primary=FakeProvider("fake", default_text=PILOT_GOOD_CODE),
        fallback=None,
    )


@pytest.fixture
def pilot_agents(pilot_gateway):
    from devagent.agents.registry import build_agent
    from devagent.schemas import AgentRole

    return {
        role: build_agent(role, pilot_gateway)
        for role in (AgentRole.CODE_GENERATOR, AgentRole.DEBUGGER)
    }


@pytest.fixture
def pilot_memory_config(memory_config):
    """The pilot's memory configuration: the same one, with room to retrieve."""
    return memory_config.model_copy(update={"top_k": 3, "similarity_threshold": 0.1})


@pytest.fixture
def pilot_runner(pilot_agents, pilot_memory_config):
    from devagent.evaluation.harness import EvaluationHarness
    from devagent.experiment.runner import ExperimentRunner

    return ExperimentRunner(
        agents=pilot_agents,
        harness=EvaluationHarness(),
        pipeline=None,
        memory_config=pilot_memory_config,
        experiment_id="test-experiment",
        run_id="run-test",
    )


@pytest.fixture
def pilot_config(tiny_manifest, tiny_warmup_manifest, make_settings, memory_embedder):
    """A resolved configuration that passes every precondition except the live ones."""
    from devagent.experiment.config import build_experiment_config
    from devagent.memory.corpus import MemoryCorpus
    from devagent.memory.embeddings import MINILM_DIMENSION, MINILM_MODEL_NAME, EmbeddingInfo
    from devagent.memory.store import InMemoryEpisodeStore
    from devagent.schemas import MemoryConfig, RetrievalScope, TaskType

    store = InMemoryEpisodeStore(collection="pilot_test", store_version="test-v1")
    corpus = MemoryCorpus(store=store, embedder=memory_embedder)
    snapshot = corpus.freeze()
    # A MiniLM identity, described rather than loaded: the offline suite must
    # not download weights, and what the preconditions check is the record.
    info = EmbeddingInfo(
        model=MINILM_MODEL_NAME,
        dimension=MINILM_DIMENSION,
        backend="chroma-onnx",
        version="onnxruntime-test",
    )
    memory = MemoryConfig(
        scope=RetrievalScope.NONE,
        embedding_model=MINILM_MODEL_NAME,
        embedding_backend="minilm",
        store_backend=store.backend_name,
        collection=store.collection,
        store_version=store.store_version,
        top_k=3,
        similarity_threshold=0.3,
    )
    config = build_experiment_config(
        experiment_id="test-experiment",
        run_id="run-test",
        settings=make_settings(),
        memory=memory,
        manifest=tiny_manifest,
        warmup_manifest=tiny_warmup_manifest,
        conditions=[
            RetrievalScope.NONE,
            RetrievalScope.OWN_ROLE,
            RetrievalScope.ALL_ROLES,
        ],
        task_types=[TaskType.CODE_GENERATION, TaskType.DEBUGGING],
        embedding_info=info,
        snapshot=snapshot,
    )
    # The fixture's store is empty; a published run's would not be.
    return config.model_copy(update={"store_episode_count": 4})
