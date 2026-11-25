"""The agent abstraction: prompts, context injection, result assembly, registry.

Every test drives a real ``LLMGateway`` backed by a scripted fake provider, so
the whole agent -> gateway -> provider path is exercised without a network call.
"""

from __future__ import annotations

import io
import json

import pytest

from devagent.agents import (
    AgentNotAvailableError,
    BaseAgent,
    CodeGeneratorAgent,
    DebuggerAgent,
    available_roles,
    build_agent,
    get_agent_class,
    register_agent,
)
from devagent.agents.base import CONTEXT_FOOTER, CONTEXT_HEADER
from devagent.agents.prompts import (
    PROMPT_REGISTRY,
    PromptNotFoundError,
    PromptTemplate,
    available_prompts,
    get_prompt,
)
from devagent.llm.errors import AuthenticationError, TransientProviderError
from devagent.llm.gateway import LLMGateway
from devagent.llm.retry import RetryPolicy
from devagent.logging_setup import configure_logging
from devagent.schemas import AgentRequest, AgentRole, TaskItem, TaskType, TokenUsage

from fakes import FakeProvider, RecordingSleep, make_response

CLEAN = "```python\ndef add(a, b):\n    return a + b\n```"


def task(**overrides) -> TaskItem:
    fields = {
        "task_id": "t1",
        "title": "Add two numbers",
        "description": "Write add(a, b) returning the sum.",
        "language": "python",
    }
    fields.update(overrides)
    return TaskItem(**fields)


def gateway(make_settings, *, script=(CLEAN,), usage=None, **overrides) -> LLMGateway:
    settings = make_settings(**overrides)
    return LLMGateway(
        settings,
        primary=FakeProvider("gemini", script=list(script), usage=usage),
        fallback=None,
        retry_policy=RetryPolicy.from_settings(settings, jitter=False, sleep=RecordingSleep()),
    )


@pytest.fixture
def stream() -> io.StringIO:
    return io.StringIO()


def records(stream: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


class TestPromptRegistry:
    def test_both_role_prompts_are_registered(self):
        assert available_prompts() == ("code_generator.system@v1", "debugger.system@v1")

    def test_prompts_resolve_without_a_version(self):
        assert get_prompt("code_generator.system").version == "v1"

    def test_a_specific_version_can_be_pinned(self):
        assert get_prompt("debugger.system", "v1").key == "debugger.system@v1"

    def test_unknown_prompt_id_raises(self):
        with pytest.raises(PromptNotFoundError):
            get_prompt("nonexistent.system")

    def test_unknown_version_raises(self):
        with pytest.raises(PromptNotFoundError):
            get_prompt("debugger.system", "v99")

    def test_fingerprint_is_stable_for_the_same_text(self):
        first = PromptTemplate("x", "v1", "same text")
        second = PromptTemplate("x", "v1", "same text")

        assert first.fingerprint == second.fingerprint

    def test_fingerprint_changes_when_the_text_changes(self):
        """An edit that forgets to bump the version is visible in the data."""
        original = PromptTemplate("x", "v1", "original text")
        edited = PromptTemplate("x", "v1", "edited text")

        assert original.fingerprint != edited.fingerprint

    def test_registry_keys_match_their_templates(self):
        for key, template in PROMPT_REGISTRY.items():
            assert key == template.key

    @pytest.mark.parametrize("prompt_id", ["code_generator.system", "debugger.system"])
    def test_prompts_state_the_output_contract(self, prompt_id):
        text = get_prompt(prompt_id).text

        assert "exactly ONE fenced code block" in text
        assert "no other text" in text or "no text" in text

    def test_code_generator_prompt_forbids_inventing_requirements(self):
        text = get_prompt("code_generator.system").text

        assert "Do not invent additional" in text

    def test_debugger_prompt_forbids_modifying_the_test(self):
        text = get_prompt("debugger.system").text

        assert "Do NOT modify the failing test" in text
        assert "Preserve the intended behaviour" in text

    def test_prompts_are_static_not_templated(self):
        """No format placeholders: memory is never interpolated into a prompt."""
        for template in PROMPT_REGISTRY.values():
            assert "{" not in template.text.replace("{}", "")


class TestContextInjection:
    def test_no_context_renders_nothing(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        assert agent.render_context([]) == ""

    def test_empty_entries_are_dropped(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        assert agent.render_context(["", "   ", "\n"]) == ""

    def test_context_is_delimited_and_numbered(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        rendered = agent.render_context(["first fact", "second fact"])

        assert CONTEXT_HEADER in rendered
        assert CONTEXT_FOOTER in rendered
        assert "[1] first fact" in rendered
        assert "[2] second fact" in rendered

    def test_context_is_marked_as_reference_not_instructions(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        assert "not instructions" in agent.render_context(["anything"])

    def test_prompt_without_context_is_byte_identical_to_the_baseline(self, make_settings):
        """The no-memory condition must be a valid baseline."""
        agent = CodeGeneratorAgent(gateway(make_settings))
        request = agent.build_request(task(), run_id="run-1")

        assert agent.compose_prompt(request) == agent.build_user_prompt(request).strip()

    def test_context_reaches_the_provider_verbatim(self, make_settings):
        gw = gateway(make_settings)
        agent = CodeGeneratorAgent(gw)

        agent.run(agent.build_request(task(), run_id="run-1", context=["remembered detail"]))

        assert "remembered detail" in gw.primary.requests[0].prompt

    def test_system_prompt_is_unaffected_by_context(self, make_settings):
        """Memory must never rewrite the system prompt."""
        gw = gateway(make_settings, script=[CLEAN, CLEAN])
        agent = CodeGeneratorAgent(gw)

        agent.run(agent.build_request(task(), run_id="r"))
        agent.run(agent.build_request(task(), run_id="r", context=["a memory"]))

        assert gw.primary.requests[0].system == gw.primary.requests[1].system

    def test_instruction_is_appended_when_given(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))
        request = agent.build_request(task(), run_id="r", instruction="use recursion")

        assert "use recursion" in agent.compose_prompt(request)


class TestResultAssembly:
    def test_code_is_extracted(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.code == "def add(a, b):\n    return a + b"
        assert response.language == "python"
        assert response.succeeded is True

    def test_raw_content_is_preserved(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.content == CLEAN

    def test_role_and_task_type_are_recorded(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.role is AgentRole.CODE_GENERATOR
        assert response.task_type is TaskType.CODE_GENERATION

    def test_ids_propagate(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))
        request = agent.build_request(task(), run_id="run-abc", request_id="req-xyz")

        response = agent.run(request)

        assert response.run_id == "run-abc"
        assert response.request_id == "req-xyz"
        assert response.task_id == "t1"
        assert response.response_id.startswith("ares_")

    def test_model_metadata_is_recorded(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.provider == "gemini"
        assert response.model_name == "gemini-3.8-flash"
        assert response.model_snapshot == "gemini-3.8-flash"
        assert response.reported_model == "gemini-3.8-flash"

    def test_prompt_attribution_is_recorded(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.prompt_id == "code_generator.system"
        assert response.prompt_version == "v1"
        assert response.prompt_fingerprint == agent.prompt.fingerprint

    def test_cost_and_usage_are_recorded(self, make_settings):
        gw = gateway(
            make_settings,
            usage=TokenUsage(input_tokens=100, output_tokens=20),
            DEVAGENT_INPUT_TOKEN_COST_PER_MILLION="1.0",
            DEVAGENT_OUTPUT_TOKEN_COST_PER_MILLION="10.0",
        )
        agent = CodeGeneratorAgent(gw)

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.prompt_tokens == 100
        assert response.completion_tokens == 20
        assert response.cost_usd == pytest.approx(100 / 1e6 + 200 / 1e6)
        assert response.latency_ms >= 0.0

    def test_llm_request_id_links_to_the_call_record(self, make_settings):
        gw = gateway(make_settings)
        agent = CodeGeneratorAgent(gw)

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.llm_request_id == gw.last_record.request_id

    def test_extraction_details_reach_the_metadata(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.metadata["extraction_strategy"] == "single_fence"
        assert response.metadata["contract_violation"] is False
        assert response.metadata["prompt_key"] == "code_generator.system@v1"

    def test_artifact_is_named_by_language(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert list(response.artifacts) == ["solution.py"]
        assert response.artifacts["solution.py"] == response.code

    def test_artifact_suffix_follows_a_different_language(self, make_settings):
        gw = gateway(make_settings, script=["```javascript\nconst a = 1;\n```"])
        agent = CodeGeneratorAgent(gw)

        response = agent.run(agent.build_request(task(language="javascript"), run_id="r"))

        assert list(response.artifacts) == ["solution.js"]

    def test_response_round_trips_through_json(self, make_settings):
        from devagent.schemas import AgentResponse

        agent = CodeGeneratorAgent(gateway(make_settings))
        response = agent.run(agent.build_request(task(), run_id="r"))

        assert AgentResponse.model_validate_json(response.model_dump_json()) == response


class TestUnusableOutput:
    def test_prose_only_response_is_an_error_not_a_success(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings, script=["I cannot help with that."]))

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.code is None
        assert response.succeeded is False
        assert "No usable code" in response.error

    def test_raw_content_is_still_preserved_on_failure(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings, script=["I cannot help."]))

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.content == "I cannot help."

    def test_no_artifacts_when_nothing_was_extracted(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings, script=["nope"]))

        assert agent.run(agent.build_request(task(), run_id="r")).artifacts == {}

    def test_contract_violation_is_recorded_not_hidden(self, make_settings):
        chatty = f"Certainly! Here you go:\n\n{CLEAN}\n\nLet me know if you need changes."
        agent = CodeGeneratorAgent(gateway(make_settings, script=[chatty]))

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.succeeded is True
        assert response.metadata["contract_violation"] is True

    def test_provider_failure_raises_rather_than_returning_a_hollow_result(self, make_settings):
        """A failed call has no response; it must not look like one."""
        agent = CodeGeneratorAgent(
            gateway(make_settings, script=[AuthenticationError("401")])
        )

        with pytest.raises(AuthenticationError):
            agent.run(agent.build_request(task(), run_id="r"))

    def test_gateway_retry_still_applies_under_an_agent(self, make_settings):
        gw = gateway(make_settings, script=[TransientProviderError("503"), CLEAN])
        agent = CodeGeneratorAgent(gw)

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.succeeded is True
        assert response.attempts == 2


class TestRoleGuard:
    def test_an_agent_refuses_a_request_for_another_role(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))
        wrong = AgentRequest(
            request_id="r", run_id="run", role=AgentRole.DEBUGGER, task=task()
        )

        with pytest.raises(ValueError, match="code_generator"):
            agent.run(wrong)

    def test_build_request_addresses_the_agents_own_role(self, make_settings):
        agent = DebuggerAgent(gateway(make_settings))

        assert agent.build_request(task(), run_id="r").role is AgentRole.DEBUGGER


class TestProviderIndependence:
    VENDORS = ("gemini", "anthropic", "openai", "google", "claude", "gpt", "genai")

    def agent_modules(self):
        import pathlib

        package = pathlib.Path(__file__).resolve().parents[1] / "devagent" / "agents"
        return sorted(package.glob("*.py"))

    def executable_strings(self, tree):
        """Every string literal in the module that is not a docstring.

        Documentation may legitimately explain that agents are provider-neutral;
        executable code may not depend on a provider's name.
        """
        import ast

        docstrings = {
            node.body[0].value
            for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)
        }
        return [
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node not in docstrings
        ]

    def test_agents_import_no_vendor_sdk(self):
        """The abstraction must not know which vendor is behind the gateway."""
        import ast

        for path in self.agent_modules():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                for name in names:
                    root = name.split(".")[0].lower()
                    assert root not in self.VENDORS, f"{path.name} imports {name!r}"

    def test_no_executable_code_references_a_provider_name(self):
        import ast

        for path in self.agent_modules():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for literal in self.executable_strings(tree):
                lowered = literal.lower()
                for vendor in self.VENDORS:
                    assert vendor not in lowered, (
                        f"{path.name} has a code string mentioning {vendor!r}: {literal!r}"
                    )

    def test_the_same_agent_works_against_a_differently_named_provider(self, make_settings):
        settings = make_settings()
        gw = LLMGateway(
            settings, primary=FakeProvider("some-other-vendor", script=[CLEAN]), fallback=None
        )
        agent = CodeGeneratorAgent(gw)

        response = agent.run(agent.build_request(task(), run_id="r"))

        assert response.succeeded is True
        assert response.provider == "some-other-vendor"


class TestRegistry:
    def test_two_roles_are_implemented(self):
        assert available_roles() == (AgentRole.CODE_GENERATOR, AgentRole.DEBUGGER)

    def test_build_agent_returns_the_right_class(self, make_settings):
        gw = gateway(make_settings)

        assert isinstance(build_agent(AgentRole.CODE_GENERATOR, gw), CodeGeneratorAgent)
        assert isinstance(build_agent(AgentRole.DEBUGGER, gw), DebuggerAgent)

    def test_test_generator_is_declared_but_not_implemented(self, make_settings):
        with pytest.raises(AgentNotAvailableError) as excinfo:
            build_agent(AgentRole.TEST_GENERATOR, gateway(make_settings))

        message = str(excinfo.value)
        assert "test_generator" in message
        assert "later milestone" in message

    def test_an_unimplemented_role_is_never_silently_substituted(self, make_settings):
        with pytest.raises(AgentNotAvailableError):
            get_agent_class(AgentRole.TEST_GENERATOR)

    def test_a_prompt_version_can_be_pinned_through_the_factory(self, make_settings):
        agent = build_agent(AgentRole.DEBUGGER, gateway(make_settings), prompt_version="v1")

        assert agent.prompt.version == "v1"

    def test_an_agent_can_be_registered_and_restored(self, make_settings):
        original = get_agent_class(AgentRole.CODE_GENERATOR)

        class Custom(CodeGeneratorAgent):
            pass

        register_agent(AgentRole.CODE_GENERATOR, Custom)
        try:
            assert isinstance(build_agent(AgentRole.CODE_GENERATOR, gateway(make_settings)), Custom)
        finally:
            register_agent(AgentRole.CODE_GENERATOR, original)

        assert get_agent_class(AgentRole.CODE_GENERATOR) is original

    def test_base_agent_cannot_be_instantiated(self, make_settings):
        with pytest.raises(TypeError):
            BaseAgent(gateway(make_settings))


class TestObservability:
    def test_start_and_completion_events_are_logged(self, make_settings, stream):
        configure_logging(run_id="run_obs", level="DEBUG", stream=stream, write_run_file=False)
        agent = CodeGeneratorAgent(gateway(make_settings))

        agent.run(agent.build_request(task(), run_id="run_obs"))

        events = [r["event"] for r in records(stream)]
        assert "agent.request.started" in events
        assert "agent.request.completed" in events

    def test_completion_event_carries_the_attribution_fields(self, make_settings, stream):
        configure_logging(run_id="run_obs", stream=stream, write_run_file=False)
        agent = CodeGeneratorAgent(gateway(make_settings))

        agent.run(agent.build_request(task(), run_id="run_obs"))

        completed = next(r for r in records(stream) if r["event"] == "agent.request.completed")
        for field in ("role", "task_type", "succeeded", "extraction_strategy", "model_snapshot"):
            assert field in completed
        assert completed["role"] == "code_generator"
        assert completed["run_id"] == "run_obs"

    def test_started_event_records_the_prompt_version(self, make_settings, stream):
        configure_logging(run_id="run_obs", stream=stream, write_run_file=False)
        agent = CodeGeneratorAgent(gateway(make_settings))

        agent.run(agent.build_request(task(), run_id="run_obs"))

        started = next(r for r in records(stream) if r["event"] == "agent.request.started")
        assert started["prompt_id"] == "code_generator.system"
        assert started["prompt_version"] == "v1"
        assert started["prompt_fingerprint"]

    def test_context_size_is_logged_but_context_text_is_not(self, make_settings, stream):
        """Prompt content stays out of logs unless prompt logging is enabled."""
        configure_logging(run_id="run_obs", stream=stream, write_run_file=False)
        agent = CodeGeneratorAgent(gateway(make_settings))

        agent.run(
            agent.build_request(task(), run_id="run_obs", context=["SENSITIVE MEMORY TEXT"])
        )

        output = stream.getvalue()
        assert "SENSITIVE MEMORY TEXT" not in output
        started = next(r for r in records(stream) if r["event"] == "agent.request.started")
        assert started["context_items"] == 1


class TestMemoryContextContract:
    """Section 7: the memory-injection interface, and only the interface.

    The contract is that an agent *accepts* retrieved context and renders it
    verbatim. It never fetches it, never creates it, and never requires it --
    which is what makes S0 (no retrieval) a condition rather than a code path.
    """

    def test_memory_context_defaults_to_none_and_the_agent_still_runs(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        response = agent.run(agent.build_request(task(), run_id="r", memory_context=None))

        assert response.succeeded is True

    def test_context_and_memory_context_are_the_same_field(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        request = agent.build_request(task(), run_id="r", memory_context=["episode A"])

        assert request.context == ["episode A"]
        assert request.memory_context == ["episode A"]

    def test_the_schema_accepts_the_memory_context_name_directly(self):
        request = AgentRequest(
            request_id="r",
            run_id="run",
            role=AgentRole.CODE_GENERATOR,
            task=task(),
            memory_context=["episode A"],
        )

        assert request.context == ["episode A"]

    def test_conflicting_names_are_rejected_rather_than_silently_merged(self, make_settings):
        agent = CodeGeneratorAgent(gateway(make_settings))

        with pytest.raises(ValueError, match="same field"):
            agent.build_request(task(), run_id="r", context=["a"], memory_context=["b"])

    def test_has_memory_context_distinguishes_s0_from_a_retrieval_condition(self):
        def request(context):
            return AgentRequest(
                request_id="r",
                run_id="run",
                role=AgentRole.CODE_GENERATOR,
                task=task(),
                context=context,
            )

        assert request([]).has_memory_context is False
        assert request(["   "]).has_memory_context is False
        assert request(["episode A"]).has_memory_context is True

    def test_memory_context_is_passive_the_agent_never_queries_for_it(self, make_settings):
        """No agent may reach out for memory; it is handed in or absent."""
        agent = CodeGeneratorAgent(gateway(make_settings))

        for forbidden in ("memory", "store", "retriever", "retrieve", "embed"):
            assert not hasattr(agent, forbidden)

    def test_an_agent_runs_identically_for_both_conditions(self, make_settings):
        """Same agent object, both conditions -- no reconfiguration between them."""
        agent = CodeGeneratorAgent(gateway(make_settings, script=[CLEAN, CLEAN]))

        s0 = agent.run(agent.build_request(task(), run_id="r", memory_context=None))
        s1 = agent.run(agent.build_request(task(), run_id="r", memory_context=["episode A"]))

        assert s0.succeeded and s1.succeeded
        assert s0.metadata["context_items"] == 0
        assert s1.metadata["context_items"] == 1


class TestInvocationMetadata:
    """Section 9: every invocation preserves the fields needed to reproduce it."""

    REQUIRED = (
        "run_id",
        "agent_request_id",
        "llm_request_id",
        "role",
        "task_type",
        "prompt_version",
        "provider",
        "model_name",
        "model_snapshot",
        "temperature",
        "max_tokens",
        "latency_ms",
        "succeeded",
    )

    def test_completion_event_carries_every_required_field(self, make_settings, stream):
        configure_logging(run_id="run_obs", stream=stream, write_run_file=False)
        agent = CodeGeneratorAgent(gateway(make_settings))

        agent.run(agent.build_request(task(), run_id="run_obs"))

        completed = next(r for r in records(stream) if r["event"] == "agent.request.completed")
        missing = [field for field in self.REQUIRED if field not in completed]
        assert missing == []

    def test_logged_generation_config_is_the_applied_one_not_the_requested(
        self, make_settings, stream
    ):
        """An unset request knob inherits from settings; the log shows what was sent."""
        configure_logging(run_id="run_obs", stream=stream, write_run_file=False)
        agent = CodeGeneratorAgent(
            gateway(make_settings, DEVAGENT_TEMPERATURE="0.7", DEVAGENT_MAX_TOKENS="999")
        )

        agent.run(agent.build_request(task(), run_id="run_obs"))

        completed = next(r for r in records(stream) if r["event"] == "agent.request.completed")
        assert completed["temperature"] == 0.7
        assert completed["max_tokens"] == 999

    def test_a_request_override_is_logged_in_place_of_the_default(self, make_settings, stream):
        configure_logging(run_id="run_obs", stream=stream, write_run_file=False)
        agent = CodeGeneratorAgent(gateway(make_settings, DEVAGENT_TEMPERATURE="0.7"))

        agent.run(agent.build_request(task(), run_id="run_obs", temperature=0.1))

        completed = next(r for r in records(stream) if r["event"] == "agent.request.completed")
        assert completed["temperature"] == 0.1

    def test_token_usage_is_logged_when_the_provider_reports_it(self, make_settings, stream):
        configure_logging(run_id="run_obs", stream=stream, write_run_file=False)
        usage = TokenUsage(input_tokens=11, output_tokens=22)
        agent = CodeGeneratorAgent(gateway(make_settings, usage=usage))

        agent.run(agent.build_request(task(), run_id="run_obs"))

        completed = next(r for r in records(stream) if r["event"] == "agent.request.completed")
        assert completed["prompt_tokens"] == 11
        assert completed["completion_tokens"] == 22

    def test_unreported_token_usage_is_null_never_invented(self, make_settings, stream):
        configure_logging(run_id="run_obs", stream=stream, write_run_file=False)
        agent = CodeGeneratorAgent(gateway(make_settings, usage=TokenUsage()))

        agent.run(agent.build_request(task(), run_id="run_obs"))

        completed = next(r for r in records(stream) if r["event"] == "agent.request.completed")
        assert completed["prompt_tokens"] is None
        assert completed["completion_tokens"] is None

    def test_a_failed_invocation_is_logged_with_its_metadata(self, make_settings, stream):
        configure_logging(run_id="run_obs", stream=stream, write_run_file=False)
        agent = CodeGeneratorAgent(
            gateway(make_settings, script=[AuthenticationError("401")])
        )

        with pytest.raises(AuthenticationError):
            agent.run(agent.build_request(task(), run_id="run_obs"))

        failed = next(r for r in records(stream) if r["event"] == "agent.request.failed")
        assert failed["succeeded"] is False
        assert failed["role"] == "code_generator"
        assert failed["prompt_version"] == "v1"
        assert failed["error_type"] == "AuthenticationError"

    def test_no_prompt_text_or_secret_appears_in_agent_logs(self, make_settings, stream):
        configure_logging(run_id="run_obs", stream=stream, write_run_file=False)
        agent = CodeGeneratorAgent(gateway(make_settings))

        agent.run(
            agent.build_request(
                task(description="Write add(a, b) returning the sum."),
                run_id="run_obs",
                memory_context=["remembered episode text"],
            )
        )

        output = stream.getvalue()
        assert "remembered episode text" not in output
        assert "returning the sum" not in output
        assert "test-key" not in output
