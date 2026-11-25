"""Resolving and writing the experiment manifest.

The configuration is resolved **before** the first item runs and written to
disk unchanged. Nothing in the pilot edits it afterwards: a configuration file
amended after execution cannot describe what executed, and a results directory
whose config and rows disagree is worth less than one with no config at all.

"Resolved" is the operative word. Every value is the one that will actually be
used -- the model snapshot the gateway will send, the prompt fingerprints the
agents will render, the embedding model the retriever holds, the identity of
the frozen corpus, the exact item order. Nothing is left as "whatever the
settings say at the time".
"""

from __future__ import annotations

import platform
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

from devagent import __version__ as devagent_version
from devagent.agents.prompts import get_prompt
from devagent.agents.registry import available_roles, get_agent_class
from devagent.experiment.manifest import PilotManifest
from devagent.schemas import (
    AgentRole,
    ExperimentConfig,
    MemoryConfig,
    PromptIdentity,
    RetrievalScope,
    TaskType,
)

__all__ = [
    "git_revision",
    "prompt_identities",
    "build_experiment_config",
    "write_config",
    "CONFIG_FILENAME",
]

CONFIG_FILENAME = "config.json"


def git_revision(repo: Optional[Path] = None) -> tuple[Optional[str], Optional[bool]]:
    """The current commit and whether the tree is dirty, or ``(None, None)``.

    Best effort and never fatal: a pilot run from a tarball has no repository,
    and refusing to run for that reason would be theatre. Recorded honestly as
    unknown instead of guessed.

    Runs git with an argument list and no shell, like everything else that
    launches a process in this project.
    """
    directory = str(repo or Path(__file__).resolve().parents[3])

    def _run(args: list[str]) -> Optional[str]:
        try:
            completed = subprocess.run(
                args,
                cwd=directory,
                shell=False,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if completed.returncode != 0:
            return None
        return completed.stdout.strip()

    revision = _run(["git", "rev-parse", "HEAD"])
    if revision is None:
        return None, None
    status = _run(["git", "status", "--porcelain"])
    return revision, (bool(status) if status is not None else None)


def prompt_identities(
    roles: Sequence[AgentRole] = (),
) -> list[PromptIdentity]:
    """The prompt each role will actually use, with its fingerprint.

    Resolved from the registry rather than typed in: a fingerprint copied by
    hand is a fingerprint that can be wrong.
    """
    selected = tuple(roles) or available_roles()
    identities = []
    for role in selected:
        template = get_prompt(get_agent_class(role).prompt_id)
        identities.append(
            PromptIdentity(
                role=role,
                prompt_id=template.prompt_id,
                version=template.version,
                fingerprint=template.fingerprint,
            )
        )
    return identities


def build_experiment_config(
    *,
    experiment_id: str,
    run_id: str,
    settings: Any,
    memory: MemoryConfig,
    manifest: PilotManifest,
    conditions: Sequence[RetrievalScope],
    task_types: Sequence[TaskType],
    embedding_info: Any,
    snapshot: Any,
    sandbox: Any = None,
    warmup_manifest: Optional[PilotManifest] = None,
    roles: Sequence[AgentRole] = (),
    seed: int = 0,
    description: str = "",
    difficulty_protocol: Optional[str] = None,
    estimated_calls: int = 0,
    call_budget: Optional[int] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> ExperimentConfig:
    """Resolve every value the pilot will run under into one record."""
    revision, dirty = git_revision()
    interpreter = getattr(sandbox, "interpreter", None)
    return ExperimentConfig(
        experiment_id=experiment_id,
        run_id=run_id,
        description=description,
        conditions=list(conditions),
        task_types=list(task_types),
        manifest_version=manifest.version,
        manifest_hash=manifest.manifest_hash,
        manifest_item_count=len(manifest.items),
        warmup_manifest_version=warmup_manifest.version if warmup_manifest else "",
        warmup_manifest_hash=warmup_manifest.manifest_hash if warmup_manifest else "",
        warmup_item_count=len(warmup_manifest.items) if warmup_manifest else 0,
        families=list(manifest.families),
        difficulty_protocol=difficulty_protocol,
        estimated_calls=estimated_calls,
        call_budget=call_budget,
        provider=settings.provider,
        model_name=settings.model_name,
        model_snapshot=settings.model_snapshot,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens,
        fallback_provider=getattr(settings, "fallback_provider", None),
        prompts=prompt_identities(roles),
        memory=memory,
        # The pin is what the experiment required; the implementation is what
        # provided it. Recording only one of them loses a fact worth having.
        embedding_backend=memory.embedding_backend,
        embedding_implementation=embedding_info.backend,
        embedding_model=embedding_info.model,
        embedding_dim=embedding_info.dimension,
        embedding_version=embedding_info.version,
        store_backend=snapshot.store_backend,
        store_collection=snapshot.collection,
        store_version=snapshot.store_version,
        store_identity=snapshot.identity,
        store_episode_count=snapshot.episode_count,
        store_episode_ids_hash=snapshot.episode_ids_hash,
        store_frozen=snapshot.frozen,
        sandbox_backend=getattr(sandbox, "backend_name", "") if sandbox else "",
        sandbox_isolation=getattr(sandbox, "isolation_level", "") if sandbox else "",
        interpreter_version=getattr(interpreter, "version", "") or "",
        pytest_version=getattr(interpreter, "pytest_version", "") or "",
        limits=getattr(sandbox, "limits", None),
        seed=seed,
        order_strategy="manifest",
        item_order=[item.item_id for item in manifest.items],
        git_revision=revision,
        git_dirty=dirty,
        devagent_version=devagent_version,
        python_version=sys.version.split()[0],
        platform=platform.platform(terse=True),
        metadata=dict(metadata or {}),
    )


def write_config(config: ExperimentConfig, directory: Path) -> Path:
    """Write the resolved configuration, refusing to overwrite an existing one.

    Overwriting would erase the record of what a previous run in this directory
    executed under. A new run gets a new directory, or an explicit new
    experiment id.
    """
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / CONFIG_FILENAME
    if path.exists():
        raise FileExistsError(
            f"{path} already exists; a resolved configuration is never rewritten"
        )
    path.write_text(config.model_dump_json(indent=2), encoding="utf-8")
    return path
