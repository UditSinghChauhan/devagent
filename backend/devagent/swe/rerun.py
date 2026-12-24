"""The plan of a fault's re-runs (pre-registration, decision 9).

After a fault is fixed, the attempts it could have affected are run again. The plan is a
committed JSON file beside the main campaign's records, ``<stem>_rerun_plan.json``, and the
re-runs are a campaign of their own that writes ``<stem>_rerun.jsonl``. The names are fixed
so that ``scripts/evaluate_campaign.py`` finds a plan without being told about it::

    {
      "schema": "devagent.swe.rerun_plan/v1",
      "campaign": "<the main campaign's name>",
      "faults": [
        {
          "fix_commit": "<the full 'to' commit of the fix in the main campaign's header>",
          "fault": "what was wrong",
          "trigger_rule": "when it can trigger",
          "task_derivation": "how the task list follows from the trigger rule",
          "touches_shared_code": false,
          "confirmed_by": "<who confirmed the line above>",
          "conditions": ["P"],
          "tasks": ["<every task of the campaign where it could trigger>"]
        }
      ]
    }

There is one plan per campaign. Several faults are several entries, so that each has its
own conditions and tasks; an attempt named by two of them runs once.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from devagent.swe.campaign import KNOWN_CONDITIONS, ModeError
from devagent.utils.hashing import content_hash

__all__ = ["PLAN_SCHEMA", "Plan", "PlanError", "load_plan", "main_records", "plan_path",
           "rerun_records"]  # fmt: skip

PLAN_SCHEMA = "devagent.swe.rerun_plan/v1"
PLAN_SUFFIX = "_rerun_plan.json"
TEXTS = ("fix_commit", "fault", "trigger_rule", "task_derivation", "confirmed_by")
LISTS = ("conditions", "tasks")
FAULT_KEYS = frozenset({*TEXTS, *LISTS, "touches_shared_code"})
#: A plan never refers to scores. This catches the plain words; the review does the rest.
SCORE_WORDS = re.compile(
    r"\b(scor(e|es|ed|ing)|(un)?resolv(e|es|ed|ing)|verdicts?|wrong submissions?)\b", re.IGNORECASE
)


class PlanError(ModeError):
    """The plan is missing, malformed or not allowed."""


def plan_path(records: Path) -> Path:
    return records.with_name(f"{records.stem}{PLAN_SUFFIX}")


def rerun_records(records: Path) -> Path:
    return records.with_name(f"{records.stem}_rerun.jsonl")


def main_records(plan: Path) -> Path:
    """The main campaign's records file, from the plan's name."""
    if not plan.name.endswith(PLAN_SUFFIX):
        raise PlanError(f"a re-run plan is named <main records>{PLAN_SUFFIX}, not {plan.name}")
    return plan.with_name(f"{plan.name[: -len(PLAN_SUFFIX)]}.jsonl")


@dataclass(frozen=True)
class Plan:
    campaign: str
    faults: tuple[Mapping[str, Any], ...]
    hash: str

    @property
    def attempts(self) -> frozenset[tuple[str, str]]:
        """Every planned (task, condition)."""
        return frozenset((t, c) for f in self.faults for t in f["tasks"] for c in f["conditions"])

    @property
    def tasks(self) -> frozenset[str]:
        return frozenset(t for t, _ in self.attempts)

    @property
    def conditions(self) -> list[str]:
        named = {c for _, c in self.attempts}
        return [c for c in KNOWN_CONDITIONS if c in named]

    def check_against(self, header: Mapping[str, Any]) -> None:
        """Refuse a plan that does not fit the main campaign's header."""
        if self.campaign != header["campaign_id"]:
            raise PlanError(f"the plan is for {self.campaign!r}, not {header['campaign_id']!r}")
        fixes = {c["to"] for c in header.get("code_changes") or []}
        if not fixes:
            raise PlanError(
                f"{self.campaign} has no declared fault fix (resume it once with --fault-fix)"
            )
        for number, fault in enumerate(self.faults, 1):
            if fault["fix_commit"] not in fixes:
                raise PlanError(
                    f"fault {number}: {fault['fix_commit'][:12]!r} is not a fix declared in "
                    f"{self.campaign}'s header"
                )
        outside = self.tasks - set(header["tasks"])
        if outside:
            raise PlanError(f"{len(outside)} planned task(s) are not in {self.campaign}")


def _check_fault(fault: Any, where: str) -> None:
    if not isinstance(fault, dict) or set(fault) != FAULT_KEYS:
        raise PlanError(f"{where}: needs exactly these keys: {', '.join(sorted(FAULT_KEYS))}")
    for key in TEXTS:
        if not isinstance(fault[key], str) or not fault[key].strip():
            raise PlanError(f"{where}: {key} is empty")
        found = SCORE_WORDS.search(fault[key])
        if found:
            raise PlanError(f"{where}: {key} says {found[0]!r}; a plan never refers to scores")
    for key in LISTS:
        values = fault[key]
        if not isinstance(values, list) or not values or len(set(values)) != len(values):
            raise PlanError(f"{where}: {key} must be a list without repeats, and not empty")
    if not set(fault["conditions"]) <= set(KNOWN_CONDITIONS):
        raise PlanError(f"{where}: the conditions are {', '.join(KNOWN_CONDITIONS)}")
    if not isinstance(fault["touches_shared_code"], bool):
        raise PlanError(f"{where}: touches_shared_code is true or false")
    if fault["touches_shared_code"] and set(fault["conditions"]) != set(KNOWN_CONDITIONS):
        raise PlanError(
            f"{where}: a fix in code the conditions share needs {', '.join(KNOWN_CONDITIONS)}"
        )


def load_plan(path: Path) -> Plan:
    """The plan in ``path``, checked on its own.

    Raises:
        PlanError: it is missing, malformed or breaks a rule of decision 9.
    """
    try:
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
    except (OSError, ValueError) as error:
        raise PlanError(f"cannot read the re-run plan {path}: {error}") from error
    if not isinstance(data, dict) or set(data) != {"schema", "campaign", "faults"}:
        raise PlanError("the plan needs exactly these keys: schema, campaign, faults")
    if data["schema"] != PLAN_SCHEMA:
        raise PlanError(f"the plan's schema is not {PLAN_SCHEMA}")
    if not isinstance(data["faults"], list) or not data["faults"]:
        raise PlanError("the plan names no fault")
    for number, fault in enumerate(data["faults"], 1):
        _check_fault(fault, f"fault {number}")
    return Plan(str(data["campaign"]), tuple(data["faults"]), content_hash(text))
