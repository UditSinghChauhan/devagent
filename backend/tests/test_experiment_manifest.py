"""The pilot task set and the manifest built from it."""

from __future__ import annotations

import pytest

from devagent.evaluation.leakage import LeakageError, build_agent_request, find_leaks
from devagent.evaluation.harness import EvaluationHarness, build_specification
from devagent.experiment.errors import ManifestError
from devagent.experiment.manifest import ENTRYPOINT, build_manifest, build_task
from devagent.experiment.pilot_tasks import (
    MANIFEST_VERSION,
    PROBLEMS,
    Problem,
    problems_for,
    render_test,
)
from devagent.schemas import AgentRole, GeneratedArtifact, TaskType, TestVisibility


class TestProblemSet:
    def test_the_pilot_has_thirty_held_out_items(self):
        assert len(problems_for(split="evaluation")) == 30

    def test_both_task_types_are_represented(self):
        assert len(problems_for(split="evaluation", kind="code_generation")) == 15
        assert len(problems_for(split="evaluation", kind="debugging")) == 15

    def test_warm_up_material_is_separate(self):
        evaluation = {p.problem_id for p in problems_for(split="evaluation")}
        warmup = {p.problem_id for p in problems_for(split="warmup")}

        assert evaluation & warmup == set()
        assert warmup

    def test_problem_ids_are_unique(self):
        ids = [problem.problem_id for problem in PROBLEMS]

        assert len(set(ids)) == len(ids)

    def test_every_problem_declares_a_family(self):
        assert all(problem.family for problem in PROBLEMS)

    def test_warm_up_and_evaluation_share_families(self):
        # Shared families are what make a warm-up episode plausibly relevant
        # to a held-out item without ever being about the same task.
        evaluation = {p.family for p in problems_for(split="evaluation")}
        warmup = {p.family for p in problems_for(split="warmup")}

        assert evaluation & warmup

    def test_the_manifest_is_versioned(self):
        assert MANIFEST_VERSION

    def test_every_problem_has_visible_and_hidden_cases(self):
        for problem in PROBLEMS:
            assert problem.visible_cases, problem.problem_id
            assert problem.hidden_cases, problem.problem_id

    def test_hidden_cases_are_not_copies_of_the_visible_one(self):
        for problem in PROBLEMS:
            assert set(problem.hidden_cases) != set(problem.visible_cases)


class TestRenderedTests:
    def test_a_test_file_imports_from_the_entrypoint_module(self):
        source = render_test("f", [("f(1)", "1")], prefix="visible")

        assert source.startswith("from solution import f")

    def test_each_case_becomes_its_own_test(self):
        source = render_test("f", [("f(1)", "1"), ("f(2)", "2")], prefix="hidden")

        assert source.count("def test_") == 2

    def test_rendering_is_deterministic(self):
        cases = [("f(1)", "1")]

        assert render_test("f", cases, prefix="visible") == render_test(
            "f", cases, prefix="visible"
        )


class TestTaskConstruction:
    @pytest.fixture
    def code_problem(self):
        return problems_for(split="evaluation", kind="code_generation")[0]

    @pytest.fixture
    def debug_problem(self):
        return problems_for(split="evaluation", kind="debugging")[0]

    def test_a_code_task_keeps_the_reference_evaluator_only(self, code_problem):
        task = build_task(code_problem)

        assert task.evaluation.reference_solution == code_problem.reference
        assert task.public.starter_code
        assert code_problem.reference not in task.public.model_dump_json()

    def test_a_debugging_task_attaches_no_reference_solution(self, debug_problem):
        task = build_task(debug_problem)

        # The buggy source is one operator from the seed, so a scan against the
        # seed would fire on every well-formed item. The hash records
        # provenance instead.
        assert task.evaluation.reference_solution is None
        assert task.evaluation.hidden_tests

    def test_hidden_tests_are_marked_hidden(self, code_problem):
        task = build_task(code_problem)

        assert all(
            test.visibility is TestVisibility.HIDDEN
            for test in task.evaluation.hidden_tests
        )
        assert all(
            test.visibility is TestVisibility.PUBLIC
            for test in task.public.visible_tests
        )

    def test_the_entrypoint_is_fixed(self, code_problem):
        assert build_task(code_problem).public.entrypoint_filename == ENTRYPOINT

    def test_the_family_reaches_the_public_material(self, code_problem):
        task = build_task(code_problem)

        assert task.task_family_id == code_problem.family


class TestManifest:
    def test_it_builds_every_item(self, tiny_manifest):
        assert len(tiny_manifest.items) == 2

    def test_it_reports_its_distribution(self, tiny_manifest):
        assert tiny_manifest.distribution() == {"code_generation": 1, "debugging": 1}

    def test_it_has_a_content_hash(self, tiny_manifest):
        assert tiny_manifest.manifest_hash.startswith("sha256:")

    def test_the_hash_is_stable_across_rebuilds(self, tiny_problems):
        first = build_manifest(
            split="evaluation", harness=EvaluationHarness(), problems=tiny_problems
        )
        second = build_manifest(
            split="evaluation", harness=EvaluationHarness(), problems=tiny_problems
        )

        assert first.manifest_hash == second.manifest_hash

    def test_a_changed_task_set_changes_the_hash(self, tiny_problems):
        full = build_manifest(
            split="evaluation", harness=EvaluationHarness(), problems=tiny_problems
        )
        partial = build_manifest(
            split="evaluation",
            harness=EvaluationHarness(),
            problems=tiny_problems[:1],
        )

        assert full.manifest_hash != partial.manifest_hash

    def test_it_describes_itself_for_the_distribution_table(self, tiny_manifest):
        described = tiny_manifest.describe()

        assert described["item_count"] == 2
        assert described["manifest_version"] == MANIFEST_VERSION
        assert set(described["by_task_type"]) == {"code_generation", "debugging"}

    def test_an_empty_selection_is_refused(self):
        with pytest.raises(ManifestError):
            build_manifest(split="nonexistent-split")

    def test_debugging_needs_a_harness(self):
        with pytest.raises(ManifestError):
            build_manifest(
                split="evaluation",
                problems=problems_for(split="evaluation", kind="debugging")[:1],
            )

    def test_selecting_by_task_type(self, tiny_manifest):
        assert len(tiny_manifest.of_type(TaskType.DEBUGGING)) == 1


class TestScreenedMutants:
    @pytest.fixture
    def debug_item(self, tiny_manifest):
        return tiny_manifest.of_type(TaskType.DEBUGGING)[0]

    def test_a_debugging_item_carries_a_buggy_source(self, debug_item):
        assert debug_item.buggy_source
        assert debug_item.mutation_id
        assert debug_item.operator_id
        assert debug_item.seed_hash.startswith("sha256:")

    def test_the_buggy_source_is_not_the_seed(self, debug_item):
        from devagent.utils.hashing import content_hash

        assert content_hash(debug_item.buggy_source) != debug_item.seed_hash

    def test_the_visible_suite_actually_fails_on_it(self, debug_item):
        harness = EvaluationHarness()
        artifact = GeneratedArtifact(
            artifact_id="buggy",
            task_id=debug_item.task.task_id,
            filename=ENTRYPOINT,
            source=debug_item.buggy_source,
        )

        run = harness.run_tests(
            debug_item.task,
            artifact,
            specification=build_specification(debug_item.task, include_hidden=False),
        )

        # Screening promises this: the failure evidence handed to the agent
        # comes from a test the agent is allowed to see.
        assert not run.all_passed

    def test_the_failure_evidence_is_public(self, debug_item):
        assert debug_item.failure_output
        hidden = debug_item.task.evaluation.hidden_tests[0].source

        assert hidden not in debug_item.failure_output

    def test_the_repair_target_is_recoverable(self, debug_item):
        # The seed passes the full suite, so the item is solvable.
        problem = next(
            p for p in PROBLEMS if p.problem_id == debug_item.problem_id
        )
        harness = EvaluationHarness()
        artifact = GeneratedArtifact(
            artifact_id="seed",
            task_id=debug_item.task.task_id,
            filename=ENTRYPOINT,
            source=problem.reference,
        )

        assert harness.run_tests(debug_item.task, artifact).all_passed


class TestNoLeakage:
    def test_no_hidden_test_reaches_a_request(self, tiny_manifest):
        for item in tiny_manifest.items:
            request = build_agent_request(
                item.task,
                role=item.role,
                run_id="r",
                source_code=item.buggy_source,
                failing_test=item.failing_test,
                failure_output=item.failure_output,
            )

            rendered = request.model_dump_json()
            for test in item.task.evaluation.hidden_tests:
                assert test.source not in rendered

    def test_a_reference_solution_would_be_caught(self, tiny_manifest):
        item = tiny_manifest.of_type(TaskType.CODE_GENERATION)[0]

        with pytest.raises(LeakageError):
            build_agent_request(
                item.task,
                role=item.role,
                run_id="r",
                context=[item.task.evaluation.reference_solution],
            )

    def test_hidden_cases_are_absent_from_public_material(self, tiny_manifest):
        for item in tiny_manifest.items:
            public = item.task.public.model_dump_json()
            problem = next(
                p for p in PROBLEMS if p.problem_id == item.problem_id
            )

            for test in item.task.evaluation.hidden_tests:
                assert test.source not in public
            for call, expected in problem.hidden_cases:
                # The scoring cases themselves, not just the file they live in.
                assert call not in public

    def test_the_public_half_passes_its_own_leakage_scan(self, tiny_manifest):
        from devagent.evaluation.leakage import public_texts

        for item in tiny_manifest.items:
            leaks = find_leaks(
                [item.task.public.model_dump_json()],
                item.task.evaluation,
                allowed=public_texts(item.task),
            )

            # Shared boilerplate between a visible and a hidden test is not a
            # leak; a hidden assertion would be.
            assert leaks == []
