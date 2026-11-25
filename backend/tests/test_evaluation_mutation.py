"""Tests for deterministic mutation.

The properties that make a mutant usable as an experimental stimulus are the
ones asserted here: the same input always produces the same mutants, in the
same order, with the same identifiers; each mutant differs from the original in
exactly one place; and every mutant still parses.
"""

from __future__ import annotations

import ast

import pytest

from devagent.evaluation.mutation import (
    OPERATORS,
    ArithmeticOperatorReplacement,
    BooleanOperatorReplacement,
    ComparisonOperatorReplacement,
    ConstantPerturbation,
    MutationError,
    apply_mutation,
    build_mutation_id,
    generate_mutants,
    get_operator,
    mutation_sites,
)
from devagent.schemas import GeneratedArtifact

SOURCE = (
    "def classify(items, threshold=10):\n"
    "    total = 0\n"
    "    for item in items:\n"
    "        if item > threshold and item < 100:\n"
    "            total = total + item\n"
    "    return total\n"
)


@pytest.fixture
def artifact() -> GeneratedArtifact:
    return GeneratedArtifact(
        artifact_id="art-1", task_id="task-1", filename="solution.py", source=SOURCE
    )


class TestOperators:
    def test_four_operators_are_registered(self):
        assert len(OPERATORS) == 4

    def test_every_operator_has_a_stable_id(self):
        ids = [operator.operator_id for operator in OPERATORS]

        assert len(set(ids)) == len(ids)
        assert all(identifier.islower() for identifier in ids)

    def test_operators_are_looked_up_by_id(self):
        assert get_operator("constant_perturbation").operator_id == "constant_perturbation"

    def test_an_unknown_operator_is_a_typed_error(self):
        with pytest.raises(MutationError, match="unknown mutation operator"):
            get_operator("delete_everything")

    def test_arithmetic_operator_replacement(self, artifact):
        mutant = apply_mutation(artifact, "arithmetic_operator_replacement", 0)

        assert "total - item" in mutant.artifact.source
        assert mutant.record.description.endswith("+ -> -")

    def test_comparison_operator_replacement(self, artifact):
        mutant = apply_mutation(artifact, "comparison_operator_replacement", 0)

        assert "item >= threshold" in mutant.artifact.source

    def test_boolean_operator_replacement(self, artifact):
        mutant = apply_mutation(artifact, "boolean_operator_replacement", 0)

        assert " or " in mutant.artifact.source
        assert " and " not in mutant.artifact.source

    def test_constant_perturbation(self, artifact):
        mutant = apply_mutation(artifact, "constant_perturbation", 0)

        assert "threshold=11" in mutant.artifact.source

    def test_string_concatenation_is_left_alone(self):
        source = "def greet(name):\n    return 'hello ' + name\n"
        sites = mutation_sites(source, operators=[ArithmeticOperatorReplacement()])

        assert sites == []

    def test_booleans_are_not_perturbed_as_numbers(self):
        source = "flag = True\ncount = 2\n"
        sites = mutation_sites(source, operators=[ConstantPerturbation()])

        assert len(sites) == 1
        assert sites[0].original_snippet == "2"

    def test_strings_are_not_perturbed(self):
        sites = mutation_sites("name = 'value'\n", operators=[ConstantPerturbation()])

        assert sites == []

    def test_a_multi_operator_comparison_offers_every_position(self):
        sites = mutation_sites(
            "def f(x):\n    return 0 < x < 10\n",
            operators=[ComparisonOperatorReplacement()],
        )

        assert len(sites) == 2

    def test_boolean_operator_has_no_site_without_one(self):
        assert mutation_sites("x = 1\n", operators=[BooleanOperatorReplacement()]) == []


class TestDeterminism:
    def test_the_same_source_yields_the_same_mutants(self, artifact):
        first = generate_mutants(artifact)
        second = generate_mutants(artifact)

        assert [m.mutation_id for m in first] == [m.mutation_id for m in second]
        assert [m.artifact.source for m in first] == [m.artifact.source for m in second]

    def test_ids_are_derived_from_content_not_from_time(self, artifact):
        expected = build_mutation_id(
            artifact.source_hash, "constant_perturbation", 2
        )
        mutant = apply_mutation(artifact, "constant_perturbation", 2)

        assert mutant.mutation_id == expected

    def test_ids_encode_the_operator_and_the_site(self, artifact):
        mutant = apply_mutation(artifact, "comparison_operator_replacement", 1)

        assert "comparison_operator_replacement" in mutant.mutation_id
        assert "001" in mutant.mutation_id

    def test_ids_are_unique_within_an_artifact(self, artifact):
        ids = [mutant.mutation_id for mutant in generate_mutants(artifact)]

        assert len(set(ids)) == len(ids)

    def test_a_different_source_gives_different_ids(self, artifact):
        other = GeneratedArtifact(
            artifact_id="art-2", task_id="task-1", source=SOURCE.replace("100", "200")
        )

        first = apply_mutation(artifact, "comparison_operator_replacement", 0)
        second = apply_mutation(other, "comparison_operator_replacement", 0)

        assert first.mutation_id != second.mutation_id

    def test_the_limit_takes_a_stable_prefix(self, artifact):
        everything = generate_mutants(artifact)
        limited = generate_mutants(artifact, limit=3)

        assert [m.mutation_id for m in limited] == [
            m.mutation_id for m in everything[:3]
        ]


class TestMutantArtifacts:
    def test_a_mutant_is_a_concrete_artifact(self, artifact):
        mutant = generate_mutants(artifact, limit=1)[0]

        assert mutant.artifact.source != artifact.source
        assert mutant.artifact.source_hash != artifact.source_hash
        assert mutant.artifact.filename == artifact.filename

    def test_every_mutant_still_parses(self, artifact):
        for mutant in generate_mutants(artifact):
            ast.parse(mutant.artifact.source)

    def test_a_mutant_maps_back_to_its_origin(self, artifact):
        mutant = generate_mutants(artifact, limit=1)[0]

        assert mutant.artifact.parent_artifact_id == artifact.artifact_id
        assert mutant.artifact.task_id == artifact.task_id
        assert mutant.record.original_artifact_id == artifact.artifact_id
        assert mutant.record.original_source_hash == artifact.source_hash

    def test_the_record_locates_the_change(self, artifact):
        mutant = apply_mutation(artifact, "arithmetic_operator_replacement", 0)

        assert mutant.record.lineno == 5
        assert mutant.record.original_snippet == "total + item"
        assert mutant.record.mutant_snippet == "total - item"

    def test_the_mutation_id_is_carried_on_the_artifact(self, artifact):
        mutant = generate_mutants(artifact, limit=1)[0]

        assert mutant.artifact.mutation_id == mutant.record.mutation_id

    def test_exactly_one_place_changes(self, artifact):
        """Two faults in one mutant would make a repair unattributable."""
        original_lines = ast.unparse(ast.parse(artifact.source)).splitlines()

        for mutant in generate_mutants(artifact):
            mutant_lines = ast.unparse(ast.parse(mutant.artifact.source)).splitlines()
            differing = [
                index
                for index, (before, after) in enumerate(zip(original_lines, mutant_lines))
                if before != after
            ]
            assert len(differing) == 1, mutant.mutation_id

    def test_the_record_round_trips(self, artifact):
        from devagent.schemas import Mutant

        mutant = generate_mutants(artifact, limit=1)[0]

        assert Mutant.model_validate_json(mutant.model_dump_json()) == mutant


class TestFailureModes:
    def test_unparseable_source_is_a_typed_error(self):
        broken = GeneratedArtifact(artifact_id="a", task_id="t", source="def f(\n")

        with pytest.raises(MutationError, match="does not parse"):
            generate_mutants(broken)

    def test_a_missing_site_is_a_typed_error(self, artifact):
        with pytest.raises(MutationError, match="does not exist"):
            apply_mutation(artifact, "boolean_operator_replacement", 99)

    def test_a_source_with_nothing_to_mutate_yields_nothing(self):
        artifact = GeneratedArtifact(
            artifact_id="a", task_id="t", source="def noop():\n    return None\n"
        )

        assert generate_mutants(artifact) == []


class TestSiteEnumeration:
    def test_sites_describe_the_change_before_it_is_applied(self):
        sites = mutation_sites(SOURCE)

        assert all(site.original_snippet != site.mutant_snippet for site in sites)
        assert all(site.description for site in sites)

    def test_site_enumeration_matches_mutant_generation(self, artifact):
        sites = mutation_sites(artifact.source)
        mutants = generate_mutants(artifact)

        assert [(s.operator_id, s.site_index) for s in sites] == [
            (m.record.operator_id, m.record.site_index) for m in mutants
        ]
