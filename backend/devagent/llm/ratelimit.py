"""Client-side, per-model rate limiting with a persistent daily ledger.

Free-tier Gemini quotas are per model: requests per minute (RPM), tokens per
minute (TPM) and requests per day (RPD). Hitting them server-side costs a 429
and, for RPD, the rest of the day. This module keeps DevAgent under them:

* **Windows.** RPM and TPM are enforced over a sliding 60-second window. A call
  that would exceed either waits (the clock is injectable, so tests never
  sleep). Tokens are *estimated* before the call and *corrected* from the
  provider's reported usage afterwards.
* **Daily ledger.** Requests and tokens per model per day are persisted as JSON
  under ``state_dir`` (``state/devagent/ratelimit/``), never under the cache:
  deleting ``.cache/`` must not reset a quota. A ledger left at the old
  location (``cache_dir/ratelimit/``) is adopted once, then renamed so it is
  never read again. The day is the calendar date in ``America/Los_Angeles``,
  because that is when Google resets daily quotas: the count resets at Pacific
  midnight. A request is counted when it is *sent* -- before the answer, and
  whether or not it succeeds -- so a crash can never under-count.
* **Budgets.** A model may also carry fixed request budgets over a date window
  (e.g. "at most 10 evaluation-model requests this week"). Usage is summed from
  the same daily ledger, so a budget survives the daily reset and process
  restarts, and is enforced by code rather than by hand.
* **Daily overrides.** A model's daily limit may differ on named Pacific dates
  (e.g. a pre-registered probe day); every other date keeps ``requests_per_day``.

When a daily limit or budget is spent, :class:`~devagent.llm.errors.QuotaExhausted`
is raised *before* anything is sent. It is an ``InfrastructureError``: a
campaign pauses and resumes, it does not score a failed task.

Thread-safe within a process; the ledger read-check-write is additionally
guarded by an ``fcntl`` file lock, so separate processes sharing a ledger cannot
over-spend it. The RPM/TPM windows are per process.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Optional, Protocol
from zoneinfo import ZoneInfo

from devagent.llm.errors import QuotaExhausted
from devagent.schemas import LLMRequest, LLMResponse

try:  # POSIX only; on other platforms the in-process lock still applies.
    import fcntl
except ImportError:  # pragma: no cover - not reachable on Linux
    fcntl = None  # type: ignore[assignment]

__all__ = [
    "DEFAULT_LIMITS",
    "DailyOverride",
    "QUOTA_TIMEZONE",
    "LEDGER_VERSION",
    "ModelLimits",
    "QuotaExhausted",
    "RateLimitConfig",
    "RateLimiter",
    "RequestBudget",
    "Reservation",
    "SystemClock",
    "estimate_request_tokens",
    "quota_day",
    "reported_tokens",
]

#: Google resets per-day quotas at midnight Pacific time.
QUOTA_TIMEZONE = ZoneInfo("America/Los_Angeles")
WINDOW_SECONDS = 60.0
LEDGER_VERSION = 1


def quota_day(moment: datetime) -> date:
    """The quota day an instant belongs to (its date in Pacific time)."""
    if moment.tzinfo is None:
        raise ValueError("quota_day needs a timezone-aware datetime")
    return moment.astimezone(QUOTA_TIMEZONE).date()


def _next_reset(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=QUOTA_TIMEZONE) + timedelta(days=1)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RequestBudget:
    """At most ``max_requests`` requests between two Pacific dates, inclusive."""

    name: str
    max_requests: int
    start: date
    end: date

    def __post_init__(self) -> None:
        if self.max_requests < 0:
            raise ValueError(f"budget {self.name!r}: max_requests must not be negative")
        if self.end < self.start:
            raise ValueError(f"budget {self.name!r}: end is before start")

    def covers(self, day: date) -> bool:
        return self.start <= day <= self.end


@dataclass(frozen=True)
class DailyOverride:
    """A different daily request limit on one Pacific date (e.g. a pre-registered probe)."""

    name: str
    day: date
    requests_per_day: int

    def __post_init__(self) -> None:
        if self.requests_per_day <= 0:
            raise ValueError(f"daily override {self.name!r}: requests_per_day must be positive")


@dataclass(frozen=True)
class ModelLimits:
    requests_per_minute: int = 15
    tokens_per_minute: int = 250_000
    requests_per_day: int = 500
    budgets: tuple[RequestBudget, ...] = ()
    daily_overrides: tuple[DailyOverride, ...] = ()

    def __post_init__(self) -> None:
        for name in ("requests_per_minute", "tokens_per_minute", "requests_per_day"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        days = [o.day for o in self.daily_overrides]
        if len(days) != len(set(days)):
            raise ValueError("two daily overrides for the same date")

    def daily_limit(self, day: date) -> int:
        """The daily request limit on ``day``: its override if it has one."""
        for override in self.daily_overrides:
            if override.day == day:
                return override.requests_per_day
        return self.requests_per_day


#: The free-tier limits measured on the DevAgent project (11 Dec 2026).
DEFAULT_LIMITS = ModelLimits()

_LIMIT_FIELDS = ("requests_per_minute", "tokens_per_minute", "requests_per_day")


def _normalise_model(name: str) -> str:
    name = name.strip()
    return name[len("models/") :] if name.startswith("models/") else name


@dataclass(frozen=True)
class RateLimitConfig:
    default: ModelLimits = DEFAULT_LIMITS
    models: Mapping[str, ModelLimits] = field(default_factory=dict)

    def for_model(self, model_name: str) -> ModelLimits:
        return self.models.get(_normalise_model(model_name), self.default)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "RateLimitConfig":
        default = _limits_from(data.get("default") or {}, DEFAULT_LIMITS)
        models = {
            _normalise_model(name): _limits_from(spec or {}, default)
            for name, spec in (data.get("models") or {}).items()
        }
        return cls(default=default, models=models)

    @classmethod
    def load(cls, path: Optional[Path]) -> "RateLimitConfig":
        """Read the config file; a missing file means the measured defaults."""
        if path is None or not Path(path).is_file():
            return cls()
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def _limits_from(spec: Mapping[str, Any], base: ModelLimits) -> ModelLimits:
    values = {name: int(spec.get(name, getattr(base, name))) for name in _LIMIT_FIELDS}
    budgets = tuple(
        RequestBudget(
            name=str(item["name"]),
            max_requests=int(item["max_requests"]),
            start=date.fromisoformat(item["start"]),
            end=date.fromisoformat(item["end"]),
        )
        for item in spec.get("budgets") or ()
    )
    overrides = tuple(
        DailyOverride(
            name=str(item["name"]),
            day=date.fromisoformat(item["date"]),
            requests_per_day=int(item["requests_per_day"]),
        )
        for item in spec.get("daily_overrides") or ()
    )
    return ModelLimits(**values, budgets=budgets, daily_overrides=overrides)


# ---------------------------------------------------------------------------
# Clock
# ---------------------------------------------------------------------------


class Clock(Protocol):
    def monotonic(self) -> float: ...
    def now(self) -> datetime: ...
    def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


# ---------------------------------------------------------------------------
# Token accounting helpers
# ---------------------------------------------------------------------------


def estimate_request_tokens(request: LLMRequest) -> int:
    """A deliberately generous pre-call input-token estimate (~4 chars/token).

    It only has to keep the TPM window honest until the provider reports the
    real count, which then replaces it.
    """
    chars = len(request.prompt) + len(request.system)
    if request.tools:
        chars += len(json.dumps([tool.model_dump(mode="json") for tool in request.tools]))
    if request.history:
        chars += len(json.dumps([turn.model_dump(mode="json") for turn in request.history]))
    return max(1, math.ceil(chars / 4))


def reported_tokens(response: LLMResponse) -> Optional[int]:
    """The provider's own total for a call, or None when it reported nothing."""
    total = response.metadata.get("provider_total_tokens")
    if isinstance(total, int):
        return total
    if response.usage.total_tokens is not None:
        return response.usage.total_tokens
    return response.usage.input_tokens


# ---------------------------------------------------------------------------
# The limiter
# ---------------------------------------------------------------------------


@dataclass
class Reservation:
    """One admitted request. Settle it with the provider's reported usage."""

    model: str
    day: date
    estimated_tokens: int
    _entry: list = field(repr=False)
    settled: bool = False


class RateLimiter:
    """Admit calls per model under RPM, TPM, RPD and any budgets.

    Args:
        config: Per-model limits.
        ledger_path: Where the daily ledger is persisted. ``None`` keeps it in
            memory (tests, or a deliberately unmetered run).
        clock: Injected time source; tests pass a fake.
    """

    def __init__(
        self,
        config: Optional[RateLimitConfig] = None,
        *,
        ledger_path: Optional[Path] = None,
        clock: Optional[Clock] = None,
    ) -> None:
        self.config = config or RateLimitConfig()
        self.ledger_path = Path(ledger_path) if ledger_path is not None else None
        self.clock: Clock = clock or SystemClock()
        self._lock = threading.Lock()
        self._windows: dict[str, deque[list]] = defaultdict(deque)
        self._memory_ledger: dict[str, Any] = _empty_ledger()
        #: Seconds spent waiting for a window, per model (for reports).
        self.waited_seconds: dict[str, float] = defaultdict(float)

    @classmethod
    def from_settings(cls, settings: Any, **kwargs: Any) -> "RateLimiter":
        limiter = cls(
            RateLimitConfig.load(settings.rate_limits_file),
            ledger_path=settings.state_dir / "ratelimit" / "ledger.json",
            **kwargs,
        )
        limiter.adopt_legacy_ledger(settings.cache_dir / "ratelimit" / "ledger.json")
        return limiter

    def adopt_legacy_ledger(self, legacy: Path) -> bool:
        """Move a ledger from its pre-W2-review place under the cache to ``ledger_path``.

        Only when ``ledger_path`` does not exist yet: an existing ledger is never
        overwritten. The legacy file is renamed to ``*.adopted`` afterwards, so a
        later run cannot adopt it a second time. Returns whether it was adopted.

        Raises:
            ValueError: the legacy file is not a ledger this version can read.
        """
        if self.ledger_path is None or not legacy.exists():
            return False
        with self._file_lock():
            if self.ledger_path.exists():
                return False
            data = json.loads(legacy.read_text(encoding="utf-8"))
            if data.get("version") != LEDGER_VERSION or not isinstance(data.get("models"), dict):
                raise ValueError(f"unrecognised rate-limit ledger format in {legacy}")
            _atomic_write(self.ledger_path, data)
        legacy.replace(legacy.with_name(legacy.name + ".adopted"))
        return True

    # ---- public API --------------------------------------------------------
    def acquire(self, model_name: str, estimated_tokens: int) -> Reservation:
        """Block until a request may be sent, then count it.

        Raises:
            QuotaExhausted: The daily limit or a budget is spent. Raised before
                waiting and before anything is counted.
        """
        model = _normalise_model(model_name)
        limits = self.config.for_model(model)
        estimate = max(0, int(estimated_tokens))
        while True:
            with self._lock:
                day = quota_day(self.clock.now())
                self._ledger_transaction(
                    partial(self._check_quota, model=model, limits=limits, day=day)
                )
                now = self.clock.monotonic()
                window = self._windows[model]
                _prune(window, now)
                wait = _window_wait(window, limits, estimate, now)
                if wait <= 0:
                    self._ledger_transaction(
                        partial(self._count, model=model, limits=limits, day=day, tokens=estimate)
                    )
                    entry = [now, estimate]
                    window.append(entry)
                    return Reservation(
                        model=model, day=day, estimated_tokens=estimate, _entry=entry
                    )
            self.waited_seconds[model] += wait
            self.clock.sleep(wait)

    def settle(self, reservation: Reservation, actual_tokens: Optional[int]) -> None:
        """Replace the estimate with the reported count. Idempotent.

        ``None`` (nothing reported, or the call failed) keeps the estimate,
        which errs towards over-counting.
        """
        with self._lock:
            if reservation.settled:
                return
            reservation.settled = True
            if actual_tokens is None:
                return
            delta = int(actual_tokens) - reservation.estimated_tokens
            reservation._entry[1] = int(actual_tokens)

            def correct(data: dict[str, Any]) -> None:
                record = _day_record(data, reservation.model, reservation.day)
                record["tokens"] = max(0, record["tokens"] + delta)

            self._ledger_transaction(correct)

    def usage(self, model_name: str, day: Optional[date] = None) -> dict[str, int]:
        """Requests and tokens counted for ``model_name`` on ``day`` (default: today)."""
        model = _normalise_model(model_name)
        day = day or quota_day(self.clock.now())
        with self._lock:
            data = self._read_ledger()
        record = data["models"].get(model, {}).get("days", {}).get(day.isoformat(), {})
        return {"requests": record.get("requests", 0), "tokens": record.get("tokens", 0)}

    def waited(self, model_name: str) -> float:
        """Total seconds this limiter has spent waiting for ``model_name``'s windows."""
        return self.waited_seconds.get(_normalise_model(model_name), 0.0)

    def remaining_today(self, model_name: str) -> Optional[int]:
        """Requests ``model_name`` may still make today (daily limit and budgets).

        ``None`` means no daily limit or budget applies.
        """
        model = _normalise_model(model_name)
        limits = self.config.for_model(model)
        day = quota_day(self.clock.now())
        with self._lock:
            data = self._read_ledger()
        room: list[int] = []
        if limits.requests_per_day is not None:
            used = _day_record(data, model, day, create=False).get("requests", 0)
            room.append(limits.daily_limit(day) - used)
        for budget in limits.budgets:
            if budget.covers(day):
                room.append(budget.max_requests - _sum_requests(data, model, budget))
        return max(0, min(room)) if room else None

    def budget_used(self, model_name: str, budget: RequestBudget) -> int:
        model = _normalise_model(model_name)
        with self._lock:
            data = self._read_ledger()
        return _sum_requests(data, model, budget)

    # ---- quota checks (inside a ledger transaction) ------------------------
    def _check_quota(
        self, data: dict[str, Any], model: str, limits: ModelLimits, day: date
    ) -> None:
        used_today = _day_record(data, model, day, create=False).get("requests", 0)
        allowed_today = limits.daily_limit(day)
        if used_today >= allowed_today:
            raise QuotaExhausted(
                f"{model}: daily request limit reached ({used_today}/{allowed_today} "
                f"on {day.isoformat()} Pacific)",
                model_name=model,
                limit="requests_per_day",
                used=used_today,
                allowed=allowed_today,
                resets_at=_next_reset(day),
            )
        for budget in limits.budgets:
            if not budget.covers(day):
                continue
            used = _sum_requests(data, model, budget)
            if used >= budget.max_requests:
                raise QuotaExhausted(
                    f"{model}: request budget {budget.name!r} is spent "
                    f"({used}/{budget.max_requests}, {budget.start}..{budget.end} Pacific)",
                    model_name=model,
                    limit=f"budget:{budget.name}",
                    used=used,
                    allowed=budget.max_requests,
                    resets_at=_next_reset(budget.end),
                )

    def _count(
        self, data: dict[str, Any], model: str, limits: ModelLimits, day: date, tokens: int
    ) -> None:
        # Re-check under the same file lock as the write, so two processes
        # that both passed the first check cannot both spend the last request.
        self._check_quota(data, model, limits, day)
        record = _day_record(data, model, day)
        record["requests"] += 1
        record["tokens"] += tokens

    # ---- persistence --------------------------------------------------------
    def _ledger_transaction(self, mutate: Callable[[dict[str, Any]], None]) -> None:
        """Run ``mutate`` on the ledger under a file lock; persist if it returns."""
        if self.ledger_path is None:
            snapshot = json.loads(json.dumps(self._memory_ledger))
            mutate(snapshot)
            self._memory_ledger = snapshot
            return
        with self._file_lock():
            data = self._read_ledger()
            before = json.dumps(data, sort_keys=True)
            mutate(data)
            if json.dumps(data, sort_keys=True) != before:
                _atomic_write(self.ledger_path, data)

    def _read_ledger(self) -> dict[str, Any]:
        if self.ledger_path is None:
            return json.loads(json.dumps(self._memory_ledger))
        try:
            data = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return _empty_ledger()
        if data.get("version") != LEDGER_VERSION or not isinstance(data.get("models"), dict):
            # Refuse to guess: a ledger we cannot read must not silently
            # restart from zero and re-spend a quota.
            raise ValueError(f"unrecognised rate-limit ledger format in {self.ledger_path}")
        return data

    @contextmanager
    def _file_lock(self) -> Iterator[None]:
        assert self.ledger_path is not None
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        if fcntl is None:  # pragma: no cover - non-POSIX
            yield
            return
        with open(self.ledger_path.with_suffix(".lock"), "a+") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _empty_ledger() -> dict[str, Any]:
    return {"version": LEDGER_VERSION, "timezone": str(QUOTA_TIMEZONE), "models": {}}


def _day_record(
    data: dict[str, Any], model: str, day: date, *, create: bool = True
) -> dict[str, int]:
    if not create:
        return data["models"].get(model, {}).get("days", {}).get(day.isoformat(), {})
    days = data["models"].setdefault(model, {"days": {}})["days"]
    return days.setdefault(day.isoformat(), {"requests": 0, "tokens": 0})


def _sum_requests(data: dict[str, Any], model: str, budget: RequestBudget) -> int:
    days = data["models"].get(model, {}).get("days", {})
    return sum(
        record.get("requests", 0)
        for key, record in days.items()
        if budget.covers(date.fromisoformat(key))
    )


def _prune(window: deque[list], now: float) -> None:
    while window and window[0][0] <= now - WINDOW_SECONDS:
        window.popleft()


def _window_wait(window: deque[list], limits: ModelLimits, estimate: int, now: float) -> float:
    """Seconds until a request of ``estimate`` tokens fits both windows."""
    wait = 0.0
    if len(window) >= limits.requests_per_minute:
        blocking = window[len(window) - limits.requests_per_minute]
        wait = max(wait, blocking[0] + WINDOW_SECONDS - now)

    used = sum(entry[1] for entry in window)
    if window and used + estimate > limits.tokens_per_minute:
        # Wait until enough of the oldest entries have aged out. A single
        # request larger than the whole budget is admitted into an empty
        # window rather than deadlocking; the provider is the judge of it.
        freed = 0
        for entry in window:
            freed += entry[1]
            if used - freed + estimate <= limits.tokens_per_minute:
                wait = max(wait, entry[0] + WINDOW_SECONDS - now)
                break
        else:
            wait = max(wait, window[-1][0] + WINDOW_SECONDS - now)
    return wait


def _atomic_write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
