"""The LLM gateway: the single entry point for every model call in DevAgent.

Responsibilities, in the order they apply to a call:

1. **Request construction** -- fill provider, model name and model snapshot
   from configuration, and mint a request id.
2. **Cache** -- return a stored completion when every output-affecting
   parameter matches.
3. **Retry** -- bounded exponential backoff for transient failures only.
4. **Fallback** -- try the secondary provider when the failure is one that a
   different provider could plausibly survive.
5. **Observability** -- emit exactly one structured record per invocation,
   success or failure, with secrets scrubbed.

What the gateway deliberately does *not* do: interpret the completion. It has
no notion of an agent, a role, or a task. Those arrive in a later milestone and
build on this interface.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Iterator, Optional, Sequence

from devagent.config import Settings, get_settings
from devagent.llm.base import LLMProvider
from devagent.llm.cache import CacheScope, ResponseCache, compute_cache_key
from devagent.llm.errors import (
    AllProvidersFailedError,
    LLMError,
    ProviderNotRegisteredError,
    QuotaExhausted,
)
from devagent.llm.pricing import Pricing, estimate_cost_usd
from devagent.llm.providers import create_provider
from devagent.llm.ratelimit import RateLimiter, estimate_request_tokens, reported_tokens
from devagent.llm.redaction import SecretRedactor
from devagent.llm.retry import RetryPolicy
from devagent.logging_setup import StructuredLogger, current_run_id, get_logger
from devagent.schemas import (
    ConversationTurn,
    LLMCallRecord,
    LLMRequest,
    LLMResponse,
    ThinkingLevel,
    ToolSpec,
)
from devagent.utils.ids import new_run_id

__all__ = ["AttemptSink", "LLMGateway", "RecordSink"]

#: Called with every completed call record. Milestone 3+ will use this to
#: persist records alongside run artifacts.
RecordSink = Callable[[LLMCallRecord], None]
#: Called with the error of every failed provider attempt, including attempts a
#: later retry absorbed -- the per-attempt view (429s, 503s) that the one call
#: record per invocation does not give.
AttemptSink = Callable[[LLMError], None]

_UNSET = object()

#: Response-metadata keys that already have a typed field on the call record.
#: Excluded from the record's free-form metadata so a value is not duplicated.
_PROMOTED_METADATA_KEYS = frozenset({"temperature_applied", "temperature_requested"})


class LLMGateway:
    """Provider-agnostic façade over one or two configured LLM providers.

    Args:
        settings: Resolved configuration. Defaults to :func:`get_settings`.
        primary: Primary provider adapter. Built from ``settings`` when omitted.
        fallback: Secondary adapter. ``None`` means no fallback, which is a
            fully supported configuration.
        cache: Response cache. Built from ``settings`` when omitted.
        retry_policy: Retry behaviour. Built from ``settings`` when omitted.
        logger: Structured logger. Defaults to ``devagent.llm.gateway``.
        record_sink: Optional callback receiving every :class:`LLMCallRecord`.
        rate_limiter: Client-side per-model limiter. When omitted, one is built
            from ``settings`` whenever the gateway builds its own (real)
            primary provider and ``rate_limit_enabled`` is set; an injected
            primary (a test double) is not metered unless a limiter is passed.
            Pass ``None`` to disable explicitly.
        attempt_sink: Optional callback receiving the error of every failed
            provider attempt. It may also be set later as ``attempt_sink``.
    """

    def __init__(
        self,
        settings: Optional[Settings] = None,
        *,
        primary: Optional[LLMProvider] = None,
        fallback: Optional[LLMProvider] = _UNSET,  # type: ignore[assignment]
        cache: Optional[ResponseCache] = None,
        retry_policy: Optional[RetryPolicy] = None,
        logger: Optional[StructuredLogger] = None,
        record_sink: Optional[RecordSink] = None,
        rate_limiter: Optional[RateLimiter] = _UNSET,  # type: ignore[assignment]
        attempt_sink: Optional[AttemptSink] = None,
    ) -> None:
        self.settings = settings if settings is not None else get_settings()
        self.log = logger or get_logger("devagent.llm.gateway")
        self.retry_policy = retry_policy or RetryPolicy.from_settings(self.settings)
        self.pricing = Pricing.from_settings(self.settings)
        self.redact = SecretRedactor(self.settings.secret_values())
        self.record_sink = record_sink
        self.attempt_sink = attempt_sink
        self.last_record: Optional[LLMCallRecord] = None
        #: Set by the campaign runner around each attempt; ``None`` keeps the
        #: request-hash keying every other caller uses.
        self.cache_scope: Optional[CacheScope] = None
        #: Wall-clock seconds spent so far on failed provider attempts and on the
        #: backoff after them. Limiter waits and successful attempts are not in it.
        self.failed_s = 0.0
        #: Seconds the calls answered from the cache took when they were first made.
        #: A re-run gets those answers at once; its active time adds this.
        self.cached_call_s = 0.0

        self.cache = cache if cache is not None else self._build_cache()
        builds_real_primary = primary is None
        self.primary = primary if primary is not None else self._build_primary()
        self.fallback = self._build_fallback() if fallback is _UNSET else fallback
        if rate_limiter is _UNSET:
            rate_limiter = (
                RateLimiter.from_settings(self.settings)
                if builds_real_primary and self.settings.rate_limit_enabled
                else None
            )
        self.rate_limiter: Optional[RateLimiter] = rate_limiter

    # ---- construction ----------------------------------------------------
    @classmethod
    def from_settings(cls, settings: Optional[Settings] = None, **kwargs) -> "LLMGateway":
        """Build a gateway from configuration."""
        return cls(settings if settings is not None else get_settings(), **kwargs)

    def _build_cache(self) -> ResponseCache:
        directory = (
            self.settings.cache_dir / "llm"
            if self.settings.cache_enabled and self.settings.cache_persist
            else None
        )
        return ResponseCache(directory, enabled=self.settings.cache_enabled)

    def _build_primary(self) -> LLMProvider:
        return create_provider(
            self.settings.provider,
            api_key=self.settings.provider_api_key.get_secret_value(),
            base_url=self.settings.provider_base_url,
            timeout_seconds=self.settings.request_timeout_seconds,
        )

    def _build_fallback(self) -> Optional[LLMProvider]:
        """Build the secondary provider, or None when none is configured.

        A missing fallback is normal and must never prevent startup. A fallback
        that is named but unusable (no credential, unknown provider) is a
        configuration mistake and is reported rather than silently dropped.
        """
        settings = self.settings
        if not settings.has_fallback():
            return None
        if settings.fallback_provider_api_key is None:
            self.log.warning(
                "llm.fallback.disabled",
                reason="no_api_key",
                fallback_provider=settings.fallback_provider,
                detail=(
                    "$DEVAGENT_FALLBACK_PROVIDER is set but "
                    "$DEVAGENT_FALLBACK_PROVIDER_API_KEY is not; "
                    "continuing without a fallback"
                ),
            )
            return None
        try:
            return create_provider(
                settings.fallback_provider,
                api_key=settings.fallback_provider_api_key.get_secret_value(),
                base_url=None,
                timeout_seconds=settings.request_timeout_seconds,
            )
        except ProviderNotRegisteredError:
            raise

    @property
    def has_fallback(self) -> bool:
        return self.fallback is not None

    # ---- request construction -------------------------------------------
    def build_request(
        self,
        prompt: str,
        *,
        system: str = "",
        run_id: Optional[str] = None,
        request_id: Optional[str] = None,
        temperature: Any = _UNSET,
        max_tokens: Optional[int] = None,
        thinking_level: Optional[ThinkingLevel] = None,
        stop_sequences: Sequence[str] = (),
        model_name: Optional[str] = None,
        model_snapshot: Optional[str] = None,
        provider: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
        tools: Sequence[ToolSpec] = (),
        history: Sequence[ConversationTurn] = (),
    ) -> LLMRequest:
        """Build a fully-identified request, defaulting from configuration.

        Model identity is resolved here and travels with the request, so a
        stored record always names the model that produced it. ``tools`` and
        ``history`` make it a function-calling / multi-turn request; see
        :class:`~devagent.schemas.LLMRequest`.
        """
        settings = self.settings
        return LLMRequest(
            request_id=request_id or new_run_id(prefix="req"),
            run_id=run_id or current_run_id() or "unbound",
            provider=provider or settings.provider,
            model_name=model_name or settings.model_name,
            model_snapshot=model_snapshot or settings.model_snapshot,
            prompt=prompt,
            system=system,
            temperature=settings.temperature if temperature is _UNSET else temperature,
            max_tokens=max_tokens or settings.max_tokens,
            thinking_level=thinking_level,
            stop_sequences=list(stop_sequences),
            tools=list(tools),
            history=list(history),
            metadata=dict(metadata or {}),
        )

    # ---- public API ------------------------------------------------------
    def complete(self, prompt: str, **kwargs) -> LLMResponse:
        """Build a request from ``prompt`` and execute it."""
        use_cache = kwargs.pop("use_cache", True)
        return self.complete_request(self.build_request(prompt, **kwargs), use_cache=use_cache)

    def complete_request(self, request: LLMRequest, *, use_cache: bool = True) -> LLMResponse:
        """Execute ``request`` with cache, retry, fallback and logging.

        Returns:
            The completion. A returned response is always a real provider
            result or a cached one -- never a synthesised placeholder.

        Raises:
            LLMError: The call failed. When more than one provider was tried,
                the error is an :class:`AllProvidersFailedError` carrying each
                individual failure; when only the primary was tried, the
                specific error is raised so callers keep the precise cause.
        """
        started = time.perf_counter()
        cache_key = compute_cache_key(request) if use_cache else None
        scope, request_key, occurrence = self.cache_scope, cache_key, 0
        if cache_key is not None and scope is not None:
            cache_key, occurrence = scope.key_for(request_key)

        if cache_key is not None:
            hit = self.cache.get(cache_key)
            if hit is not None:
                if scope is not None:
                    scope.answered(request_key, occurrence)
                return self._finish_cache_hit(request, hit, cache_key, started)
            self.log.debug(
                "llm.cache.miss",
                request_id=request.request_id,
                run_id=request.run_id,
                cache_key=cache_key,
            )

        failures: list[LLMError] = []
        attempts_used = 0

        for provider, attempt_request, is_fallback in self._provider_chain(request):
            try:
                response, attempts = self._call_with_retry(provider, attempt_request)
            except LLMError as error:
                attempts_used += getattr(error, "attempts_used", 1)
                failures.append(error)
                if not error.allows_fallback:
                    break
                continue

            attempts_used += attempts
            if is_fallback and cache_key is not None:
                cache_key = compute_cache_key(attempt_request)
                if scope is not None:
                    request_key = cache_key
                    cache_key, occurrence = scope.key_for(request_key)
            if scope is not None and cache_key is not None:
                scope.answered(request_key, occurrence)
            return self._finish_success(
                request=attempt_request,
                response=response,
                attempts=attempts,
                total_attempts=attempts_used,
                used_fallback=is_fallback,
                cache_key=cache_key,
                started=started,
            )

        raise self._finish_failure(request, failures, attempts_used, cache_key, started)

    # ---- internals -------------------------------------------------------
    def _provider_chain(
        self, request: LLMRequest
    ) -> Iterator[tuple[LLMProvider, LLMRequest, bool]]:
        """Yield ``(provider, request, is_fallback)`` in attempt order."""
        yield self.primary, request, False
        if self.fallback is not None:
            yield self.fallback, self._as_fallback_request(request), True

    def _as_fallback_request(self, request: LLMRequest) -> LLMRequest:
        """Rewrite a request for the fallback provider's own model identity.

        The fallback usually runs a different model, and the record must say so
        rather than reporting the primary's model for a result it did not
        produce.
        """
        settings = self.settings
        return request.model_copy(
            update={
                "provider": settings.fallback_provider or request.provider,
                "model_name": settings.fallback_model_name or request.model_name,
                "model_snapshot": (
                    settings.fallback_model_snapshot
                    or settings.fallback_model_name
                    or request.model_snapshot
                ),
            }
        )

    def _call_with_retry(
        self, provider: LLMProvider, request: LLMRequest
    ) -> tuple[LLMResponse, int]:
        """Call ``provider`` up to the policy's attempt limit.

        Raises the last error with an ``attempts_used`` attribute attached so
        the caller can report an accurate retry count.
        """
        last_error: Optional[LLMError] = None
        for attempt in range(1, self.retry_policy.max_attempts + 1):
            reservation = None
            if self.rate_limiter is not None:
                try:
                    # Every attempt is a request the provider counts, so every
                    # attempt is admitted (and possibly delayed) here.
                    reservation = self.rate_limiter.acquire(
                        request.model_name, estimate_request_tokens(request)
                    )
                except QuotaExhausted as error:
                    error.provider = provider.name
                    error.attempts_used = attempt - 1  # nothing was sent
                    raise
            sent = time.time()  # the clock of the conditions' active time
            try:
                response = provider.complete(request)
            except LLMError as error:
                if reservation is not None:
                    self.rate_limiter.settle(reservation, None)
                if self.attempt_sink is not None:
                    self.attempt_sink(error)
                last_error = error
                if not self.retry_policy.should_retry(error, attempt):
                    if error.retryable:
                        error.retries_exhausted = True
                    self.failed_s += max(0.0, time.time() - sent)
                    break
                delay = self.retry_policy.wait(attempt, error)
                self.failed_s += max(0.0, time.time() - sent)
                self.log.warning(
                    "llm.request.retry",
                    request_id=request.request_id,
                    run_id=request.run_id,
                    provider=provider.name,
                    model_name=request.model_name,
                    attempt=attempt,
                    next_attempt=attempt + 1,
                    backoff_seconds=round(delay, 4),
                    error_type=error.error_type,
                    error_message=self.redact(error.message),
                )
            else:
                if reservation is not None:
                    self.rate_limiter.settle(reservation, reported_tokens(response))
                return response, attempt

        assert last_error is not None  # loop cannot exit without an error
        last_error.attempts_used = attempt
        raise last_error

    # ---- outcome handling ------------------------------------------------
    def _finish_cache_hit(
        self,
        request: LLMRequest,
        response: LLMResponse,
        cache_key: str,
        started: float,
    ) -> LLMResponse:
        latency_ms = (time.perf_counter() - started) * 1000.0
        original_ms = response.metadata.get("provider_latency_ms")
        if isinstance(original_ms, (int, float)):
            self.cached_call_s += max(0.0, original_ms / 1000.0)
        hit = response.model_copy(
            update={
                "request_id": request.request_id,
                "run_id": request.run_id,
                "latency_ms": latency_ms,
                "cached": True,
            }
        )
        self._emit(
            self._build_record(
                request=request,
                response=hit,
                success=True,
                attempts=0,
                cache_key=cache_key,
                cached=True,
            ),
            event="llm.cache.hit",
        )
        return hit

    def _finish_success(
        self,
        *,
        request: LLMRequest,
        response: LLMResponse,
        attempts: int,
        total_attempts: int,
        used_fallback: bool,
        cache_key: Optional[str],
        started: float,
    ) -> LLMResponse:
        """Finalise a successful call.

        ``attempts`` is what the winning provider needed; ``total_attempts``
        spans the whole invocation, so a success reached only after the primary
        exhausted its retries still reports the work that was actually done.
        """
        latency_ms = (time.perf_counter() - started) * 1000.0
        enriched = response.model_copy(
            update={
                "latency_ms": latency_ms,
                "attempts": attempts,
                "used_fallback": used_fallback,
                "cost_usd": estimate_cost_usd(response.usage, self.pricing),
                "metadata": {
                    **response.metadata,
                    "provider_latency_ms": response.latency_ms,
                },
            }
        )
        advisory = enriched.metadata.get("provider_advisory")
        if advisory:
            # Generic channel: any adapter may attach a non-fatal note about
            # the call. The gateway reports it without interpreting it.
            self.log.warning(
                "llm.provider.advisory",
                request_id=request.request_id,
                run_id=request.run_id,
                provider=enriched.provider,
                model_name=enriched.model_name,
                detail=self.redact(str(advisory)),
            )
        if cache_key is not None:
            self.cache.set(cache_key, enriched)
        self._emit(
            self._build_record(
                request=request,
                response=enriched,
                success=True,
                attempts=total_attempts,
                cache_key=cache_key,
                cached=False,
            ),
            event="llm.request.succeeded",
        )
        return enriched

    def _finish_failure(
        self,
        request: LLMRequest,
        failures: list[LLMError],
        attempts: int,
        cache_key: Optional[str],
        started: float,
    ) -> LLMError:
        latency_ms = (time.perf_counter() - started) * 1000.0
        error: LLMError
        if len(failures) > 1:
            error = AllProvidersFailedError(
                "Every configured LLM provider failed: "
                + "; ".join(f"{f.provider or '?'}={f.error_type}" for f in failures),
                failures,
            )
        elif failures:
            # A single provider was tried: preserve the precise cause.
            error = failures[0]
        else:  # pragma: no cover - the chain always yields the primary
            error = LLMError("No provider was attempted")

        record = LLMCallRecord(
            run_id=request.run_id,
            request_id=request.request_id,
            provider=request.provider,
            model_name=request.model_name,
            model_snapshot=request.model_snapshot,
            latency_ms=latency_ms,
            success=False,
            retry_count=max(0, attempts - 1),
            cached=False,
            used_fallback=len(failures) > 1,
            temperature=request.temperature,
            thinking_level=request.thinking_level,
            max_tokens=request.max_tokens,
            cache_key=cache_key,
            error_type=error.error_type,
            error_message=self.redact(str(error)),
            metadata={
                "failures": [
                    {
                        "provider": f.provider,
                        "error_type": f.error_type,
                        "status_code": f.status_code,
                        "retryable": f.retryable,
                        "allows_fallback": f.allows_fallback,
                    }
                    for f in failures
                ]
            },
            **self._prompt_fields(request),
        )
        self._emit(record, event="llm.request.failed", level="error")
        return error

    # ---- records and logging --------------------------------------------
    def _prompt_fields(self, request: LLMRequest) -> dict[str, Optional[str]]:
        """Prompt text for the record -- only when prompt logging is enabled.

        Prompts carry the user's source code, so this is off unless explicitly
        turned on, and truncated and scrubbed even then.
        """
        if not self.settings.log_prompts:
            return {"system_prompt": None, "user_prompt": None}
        limit = self.settings.log_prompt_max_chars
        return {
            "system_prompt": self.redact(_truncate(request.system, limit)),
            "user_prompt": self.redact(_truncate(request.prompt, limit)),
        }

    def _build_record(
        self,
        *,
        request: LLMRequest,
        response: LLMResponse,
        success: bool,
        attempts: int,
        cache_key: Optional[str],
        cached: bool,
    ) -> LLMCallRecord:
        # Provider-specific extras (interaction ids, thought-token counts,
        # advisories) travel in metadata rather than as typed fields, so a new
        # provider never forces a schema change. Keys already promoted to typed
        # fields are dropped to avoid stating the same value twice.
        provider_metadata = {
            key: value
            for key, value in response.metadata.items()
            if key not in _PROMOTED_METADATA_KEYS and value is not None
        }
        return LLMCallRecord(
            run_id=request.run_id,
            request_id=request.request_id,
            provider=response.provider,
            model_name=response.model_name,
            model_snapshot=response.model_snapshot,
            latency_ms=response.latency_ms,
            success=success,
            usage=response.usage,
            cost_usd=response.cost_usd,
            retry_count=max(0, attempts - 1),
            cached=cached,
            used_fallback=response.used_fallback,
            temperature=request.temperature,
            temperature_applied=bool(response.metadata.get("temperature_applied", False)),
            thinking_level=request.thinking_level,
            max_tokens=request.max_tokens,
            stop_reason=response.stop_reason,
            cache_key=cache_key,
            reported_model=response.reported_model,
            metadata=provider_metadata,
            **self._prompt_fields(request),
        )

    def _emit(self, record: LLMCallRecord, *, event: str, level: str = "info") -> None:
        """Log the record and hand it to the sink.

        The payload is built from the record itself, so the logged fields and
        the stored fields cannot drift apart. Secrets never reach here: the
        record's only free-text fields were scrubbed on the way in.
        """
        self.last_record = record
        fields = record.model_dump(mode="json", exclude_none=True)
        fields.pop("timestamp", None)  # the log formatter supplies its own
        getattr(self.log, level)(event, **fields)
        if self.record_sink is not None:
            self.record_sink(record)


def _truncate(text: str, limit: int) -> str:
    if limit <= 0 or len(text) <= limit:
        return text
    return f"{text[:limit]}...[truncated {len(text) - limit} chars]"
