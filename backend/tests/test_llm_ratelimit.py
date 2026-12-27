"""Client-side rate limiting: windows, the Pacific-day ledger and budgets.

A fake clock drives every test, so nothing sleeps and midnight is a parameter.
"""

from __future__ import annotations

import json
import threading
from datetime import date, datetime, timedelta, timezone

import pytest
from fakes import FakeProvider, RecordingSleep

from devagent.config import PROJECT_ROOT
from devagent.llm.errors import InfrastructureError, QuotaExhausted, RateLimitError
from devagent.llm.gateway import LLMGateway
from devagent.llm.ratelimit import (
    QUOTA_TIMEZONE,
    ModelLimits,
    RateLimitConfig,
    RateLimiter,
    RequestBudget,
    estimate_request_tokens,
    quota_day,
    reported_tokens,
)
from devagent.llm.retry import RetryPolicy
from devagent.schemas import ConversationTurn, LLMRequest, LLMResponse, TokenUsage, ToolSpec

EVAL_MODEL = "gemini-3.5-flash-lite"
DEV_MODEL = "gemini-3.1-flash-lite"


def pacific(*args) -> datetime:
    """An aware instant given as Pacific wall-clock time."""
    return datetime(*args, tzinfo=QUOTA_TIMEZONE)


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self._now = start.astimezone(timezone.utc)
        self._mono = 1_000.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self._mono

    def now(self) -> datetime:
        return self._now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.advance(seconds)

    def advance(self, seconds: float) -> None:
        self._mono += seconds
        self._now += timedelta(seconds=seconds)


def limiter(clock, ledger_path=None, **limits) -> RateLimiter:
    budgets = limits.pop("budgets", ())
    spec = ModelLimits(
        **{
            "requests_per_minute": 1000,
            "tokens_per_minute": 10_000_000,
            "requests_per_day": 10_000,
            **limits,
        },
        budgets=tuple(budgets),
    )
    return RateLimiter(
        RateLimitConfig(default=spec, models={}), ledger_path=ledger_path, clock=clock
    )


DAY = pacific(2026, 12, 11, 12, 0, 0)


# ---------------------------------------------------------------------------


class TestQuotaDay:
    def test_the_day_is_the_pacific_date(self):
        assert quota_day(datetime(2026, 12, 12, 7, 59, 59, tzinfo=timezone.utc)) == date(
            2026, 12, 11
        )
        assert quota_day(datetime(2026, 12, 12, 8, 0, 0, tzinfo=timezone.utc)) == date(2026, 12, 12)

    def test_daylight_saving_is_handled_by_zoneinfo(self):
        # US DST starts 14 Mar 2027: Pacific midnight is 08:00Z before, 07:00Z after.
        assert quota_day(datetime(2027, 3, 14, 7, 30, tzinfo=timezone.utc)) == date(2027, 3, 13)
        assert quota_day(datetime(2027, 3, 15, 6, 59, tzinfo=timezone.utc)) == date(2027, 3, 14)
        assert quota_day(datetime(2027, 3, 15, 7, 0, tzinfo=timezone.utc)) == date(2027, 3, 15)

    def test_a_naive_datetime_is_refused(self):
        with pytest.raises(ValueError):
            quota_day(datetime(2026, 12, 11, 12, 0))


class TestWindows:
    def test_requests_per_minute_is_enforced(self):
        clock = FakeClock(DAY)
        rl = limiter(clock, requests_per_minute=3)

        for _ in range(3):
            rl.acquire(DEV_MODEL, 1)
            clock.advance(10)
        assert clock.sleeps == []

        rl.acquire(DEV_MODEL, 1)  # 30 s after the first; it ages out at 60 s

        assert clock.sleeps == [pytest.approx(30.0)]

    def test_tokens_per_minute_is_enforced(self):
        clock = FakeClock(DAY)
        rl = limiter(clock, tokens_per_minute=100)

        rl.acquire(DEV_MODEL, 60)
        clock.advance(5)
        rl.acquire(DEV_MODEL, 30)
        assert clock.sleeps == []
        clock.advance(5)

        rl.acquire(DEV_MODEL, 30)  # 120 > 100: waits for the 60-token call to age out

        assert clock.sleeps == [pytest.approx(50.0)]

    def test_settling_replaces_the_estimate(self):
        clock = FakeClock(DAY)
        rl = limiter(clock, tokens_per_minute=100)

        reservation = rl.acquire(DEV_MODEL, 10)
        rl.settle(reservation, 90)  # the provider reported far more
        clock.advance(1)
        rl.acquire(DEV_MODEL, 20)

        assert clock.sleeps == [pytest.approx(59.0)]
        assert rl.usage(DEV_MODEL)["tokens"] == 110

    def test_waited_reports_the_seconds_spent_waiting_per_model(self):
        clock = FakeClock(DAY)
        rl = limiter(clock, requests_per_minute=1)

        rl.acquire(DEV_MODEL, 1)
        rl.acquire(DEV_MODEL, 1)

        assert rl.waited(DEV_MODEL) == pytest.approx(60.0)
        assert rl.waited(f"models/{DEV_MODEL}") == pytest.approx(60.0)
        assert rl.waited(EVAL_MODEL) == 0.0

    def test_remaining_today_is_the_tightest_of_the_daily_limit_and_budgets(self):
        clock = FakeClock(DAY)
        budget = RequestBudget("b", 5, date(2026, 12, 1), date(2026, 12, 31))
        rl = limiter(clock, requests_per_day=100, budgets=[budget])

        assert rl.remaining_today(DEV_MODEL) == 5
        for _ in range(3):
            rl.acquire(DEV_MODEL, 1)
        assert rl.remaining_today(DEV_MODEL) == 2

        daily = limiter(FakeClock(DAY), requests_per_day=4)
        daily.acquire(DEV_MODEL, 1)
        assert daily.remaining_today(DEV_MODEL) == 3

    def test_settling_without_a_count_keeps_the_estimate_and_is_idempotent(self):
        rl = limiter(FakeClock(DAY))

        reservation = rl.acquire(DEV_MODEL, 40)
        rl.settle(reservation, None)
        rl.settle(reservation, 1)  # already settled: ignored

        assert rl.usage(DEV_MODEL)["tokens"] == 40

    def test_an_oversized_request_is_admitted_into_an_empty_window(self):
        clock = FakeClock(DAY)
        rl = limiter(clock, tokens_per_minute=100)

        rl.acquire(DEV_MODEL, 500)
        assert clock.sleeps == []
        rl.acquire(DEV_MODEL, 1)

        assert clock.sleeps == [pytest.approx(60.0)]

    def test_models_have_independent_windows(self):
        clock = FakeClock(DAY)
        rl = limiter(clock, requests_per_minute=1)

        rl.acquire(DEV_MODEL, 1)
        rl.acquire(EVAL_MODEL, 1)

        assert clock.sleeps == []

    def test_waiting_is_reported(self):
        clock = FakeClock(DAY)
        rl = limiter(clock, requests_per_minute=1)

        rl.acquire(DEV_MODEL, 1)
        rl.acquire(DEV_MODEL, 1)

        assert rl.waited_seconds[DEV_MODEL] == pytest.approx(60.0)


class TestDailyLedger:
    def test_the_daily_limit_raises_before_sending_and_counts_nothing(self):
        clock = FakeClock(DAY)
        rl = limiter(clock, requests_per_day=2)
        rl.acquire(DEV_MODEL, 1)
        rl.acquire(DEV_MODEL, 1)

        with pytest.raises(QuotaExhausted) as excinfo:
            rl.acquire(DEV_MODEL, 1)

        error = excinfo.value
        assert error.limit == "requests_per_day"
        assert (error.used, error.allowed) == (2, 2)
        assert error.resets_at == pacific(2026, 12, 12, 0, 0, 0)
        assert error.retryable is False and error.allows_fallback is False
        assert isinstance(error, InfrastructureError)
        assert rl.usage(DEV_MODEL)["requests"] == 2
        assert clock.sleeps == []

    def test_the_ledger_resets_at_pacific_midnight(self):
        clock = FakeClock(pacific(2026, 12, 11, 23, 59, 0))
        rl = limiter(clock, requests_per_day=2)
        rl.acquire(DEV_MODEL, 1)
        rl.acquire(DEV_MODEL, 1)
        with pytest.raises(QuotaExhausted):
            rl.acquire(DEV_MODEL, 1)

        clock.advance(61)  # 00:00:01 Pacific on 12 Dec
        rl.acquire(DEV_MODEL, 1)

        assert rl.usage(DEV_MODEL, date(2026, 12, 11))["requests"] == 2
        assert rl.usage(DEV_MODEL, date(2026, 12, 12))["requests"] == 1

    def test_utc_midnight_does_not_reset_the_ledger(self):
        # 15:59 PST is 23:59 UTC: crossing UTC midnight is not a new quota day.
        clock = FakeClock(pacific(2026, 12, 11, 15, 59, 0))
        rl = limiter(clock, requests_per_day=1)
        rl.acquire(DEV_MODEL, 1)

        clock.advance(120)

        with pytest.raises(QuotaExhausted):
            rl.acquire(DEV_MODEL, 1)

    def test_the_ledger_persists_across_restarts(self, tmp_path):
        path = tmp_path / "ratelimit" / "ledger.json"
        clock = FakeClock(DAY)
        limiter(clock, path, requests_per_day=2).acquire(DEV_MODEL, 7)
        limiter(clock, path, requests_per_day=2).acquire(DEV_MODEL, 3)

        with pytest.raises(QuotaExhausted):
            limiter(clock, path, requests_per_day=2).acquire(DEV_MODEL, 1)

        data = json.loads(path.read_text())
        assert data["version"] == 1
        assert data["timezone"] == "America/Los_Angeles"
        assert data["models"][DEV_MODEL]["days"]["2026-12-11"] == {"requests": 2, "tokens": 10}

    def test_two_limiters_sharing_a_ledger_never_lose_a_count(self, tmp_path):
        path = tmp_path / "ledger.json"
        clock = FakeClock(DAY)
        a, b = limiter(clock, path), limiter(clock, path)

        for _ in range(10):
            a.acquire(DEV_MODEL, 1)
            b.acquire(DEV_MODEL, 1)

        assert a.usage(DEV_MODEL)["requests"] == 20

    def test_concurrent_threads_are_counted_exactly(self, tmp_path):
        rl = limiter(FakeClock(DAY), tmp_path / "ledger.json")

        def worker():
            for _ in range(25):
                rl.acquire(DEV_MODEL, 2)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert rl.usage(DEV_MODEL) == {"requests": 200, "tokens": 400}

    def test_an_unrecognised_ledger_is_refused_not_reset(self, tmp_path):
        path = tmp_path / "ledger.json"
        path.write_text(json.dumps({"version": 99, "models": {}}))

        with pytest.raises(ValueError):
            limiter(FakeClock(DAY), path).acquire(DEV_MODEL, 1)


class TestLedgerLocation:
    """The ledger lives in state_dir: deleting the cache must not reset a quota."""

    def settings(self, make_settings, tmp_path):
        return make_settings(
            DEVAGENT_CACHE_DIR=str(tmp_path / "cache"), DEVAGENT_STATE_DIR=str(tmp_path / "state")
        )

    def test_deleting_the_cache_keeps_the_ledger(self, make_settings, tmp_path):
        import shutil

        settings = self.settings(make_settings, tmp_path)
        RateLimiter.from_settings(settings, clock=FakeClock(DAY)).acquire(DEV_MODEL, 5)
        (settings.cache_dir / "llm").mkdir(parents=True)

        shutil.rmtree(settings.cache_dir)

        again = RateLimiter.from_settings(settings, clock=FakeClock(DAY))
        assert again.usage(DEV_MODEL) == {"requests": 1, "tokens": 5}
        assert again.ledger_path == settings.state_dir / "ratelimit" / "ledger.json"

    def test_a_ledger_under_the_cache_is_adopted_once(self, make_settings, tmp_path):
        settings = self.settings(make_settings, tmp_path)
        legacy = settings.cache_dir / "ratelimit" / "ledger.json"
        limiter(FakeClock(DAY), legacy).acquire(DEV_MODEL, 9)

        rl = RateLimiter.from_settings(settings, clock=FakeClock(DAY))

        assert rl.usage(DEV_MODEL) == {"requests": 1, "tokens": 9}
        assert not legacy.exists()
        assert legacy.with_name("ledger.json.adopted").exists()
        # Nothing left to adopt: a second start reads the same counts.
        assert RateLimiter.from_settings(settings, clock=FakeClock(DAY)).usage(DEV_MODEL) == {
            "requests": 1,
            "tokens": 9,
        }

    def test_an_existing_ledger_is_never_overwritten_by_a_legacy_one(self, make_settings, tmp_path):
        settings = self.settings(make_settings, tmp_path)
        RateLimiter.from_settings(settings, clock=FakeClock(DAY)).acquire(DEV_MODEL, 4)
        legacy = settings.cache_dir / "ratelimit" / "ledger.json"
        limiter(FakeClock(DAY), legacy).acquire(DEV_MODEL, 100)

        rl = RateLimiter.from_settings(settings, clock=FakeClock(DAY))

        assert rl.usage(DEV_MODEL) == {"requests": 1, "tokens": 4}
        assert legacy.exists()

    def test_an_unreadable_legacy_ledger_is_refused(self, make_settings, tmp_path):
        settings = self.settings(make_settings, tmp_path)
        legacy = settings.cache_dir / "ratelimit" / "ledger.json"
        legacy.parent.mkdir(parents=True)
        legacy.write_text(json.dumps({"version": 99, "models": {}}))

        with pytest.raises(ValueError):
            RateLimiter.from_settings(settings, clock=FakeClock(DAY))
        assert legacy.exists()

    @pytest.mark.parametrize("inside", ["", "state"])
    def test_a_state_dir_inside_the_cache_is_refused(self, make_settings, tmp_path, inside):
        from devagent.config import ConfigurationError

        with pytest.raises((ConfigurationError, ValueError), match="must not be inside"):
            make_settings(
                DEVAGENT_CACHE_DIR=str(tmp_path / "cache"),
                DEVAGENT_STATE_DIR=str(tmp_path / "cache" / inside),
            )


class TestBudgets:
    BUDGET = RequestBudget("probe", 3, date(2026, 12, 11), date(2026, 12, 13))

    def test_a_budget_spans_daily_resets(self):
        clock = FakeClock(pacific(2026, 12, 11, 22, 0, 0))
        rl = limiter(clock, budgets=[self.BUDGET])
        rl.acquire(EVAL_MODEL, 1)
        rl.acquire(EVAL_MODEL, 1)
        clock.advance(3 * 3600)  # 01:00 on 12 Dec: a new quota day
        rl.acquire(EVAL_MODEL, 1)

        with pytest.raises(QuotaExhausted) as excinfo:
            rl.acquire(EVAL_MODEL, 1)

        assert excinfo.value.limit == "budget:probe"
        assert (excinfo.value.used, excinfo.value.allowed) == (3, 3)
        assert excinfo.value.resets_at == pacific(2026, 12, 14, 0, 0, 0)
        assert rl.budget_used(EVAL_MODEL, self.BUDGET) == 3

    def test_a_budget_still_holds_on_its_last_day(self):
        clock = FakeClock(pacific(2026, 12, 11, 9, 0, 0))
        rl = limiter(clock, budgets=[self.BUDGET])
        for _ in range(3):
            rl.acquire(EVAL_MODEL, 1)
        clock.advance(2 * 86400)  # 13 Dec

        with pytest.raises(QuotaExhausted):
            rl.acquire(EVAL_MODEL, 1)

    def test_a_budget_does_not_apply_outside_its_window(self):
        clock = FakeClock(pacific(2026, 12, 11, 9, 0, 0))
        rl = limiter(clock, budgets=[self.BUDGET])
        for _ in range(3):
            rl.acquire(EVAL_MODEL, 1)
        clock.advance(3 * 86400)  # 14 Dec

        rl.acquire(EVAL_MODEL, 1)

    def test_requests_before_the_window_do_not_count_against_it(self):
        clock = FakeClock(pacific(2026, 12, 10, 9, 0, 0))
        rl = limiter(clock, budgets=[self.BUDGET])
        for _ in range(5):
            rl.acquire(EVAL_MODEL, 1)
        clock.advance(86400)

        for _ in range(3):
            rl.acquire(EVAL_MODEL, 1)
        with pytest.raises(QuotaExhausted):
            rl.acquire(EVAL_MODEL, 1)

    def test_a_spent_budget_survives_a_restart(self, tmp_path):
        path = tmp_path / "ledger.json"
        clock = FakeClock(DAY)
        first = limiter(clock, path, budgets=[self.BUDGET])
        for _ in range(3):
            first.acquire(EVAL_MODEL, 1)

        with pytest.raises(QuotaExhausted):
            limiter(clock, path, budgets=[self.BUDGET]).acquire(EVAL_MODEL, 1)

    @pytest.mark.parametrize(
        ("max_requests", "start", "end"),
        [(-1, date(2026, 12, 11), date(2026, 12, 12)), (1, date(2026, 12, 12), date(2026, 12, 11))],
    )
    def test_an_invalid_budget_is_refused(self, max_requests, start, end):
        with pytest.raises(ValueError):
            RequestBudget("b", max_requests, start, end)


class TestRepositoryConfig:
    """The committed config enforces the W2 quota rule (brief, working agreement 6)."""

    CONFIG = RateLimitConfig.load(PROJECT_ROOT / "config" / "rate_limits.json")

    def test_measured_per_minute_limits_are_configured_for_both_models(self):
        for model in (EVAL_MODEL, DEV_MODEL):
            limits = self.CONFIG.for_model(model)
            assert (limits.requests_per_minute, limits.tokens_per_minute) == (15, 250_000)
        assert self.CONFIG.for_model(EVAL_MODEL).requests_per_day == 500

    def test_the_development_model_stops_at_450_a_day(self):
        assert self.CONFIG.for_model(DEV_MODEL).requests_per_day == 450
        clock = FakeClock(pacific(2026, 12, 13, 0, 30, 0))
        rl = RateLimiter(self.CONFIG, clock=clock)
        for _ in range(450):
            rl.acquire(DEV_MODEL, 1)
            clock.advance(5)  # stay under 15 requests a minute
        with pytest.raises(QuotaExhausted) as raised:
            rl.acquire(DEV_MODEL, 1)
        assert raised.value.limit == "requests_per_day" and raised.value.allowed == 450

    #: The W3 probe dates and their allowances: B1 (DECISIONS.md, 2026-12-17
    #: pre-registration) and P (2026-12-18 pre-registration).
    PROBE_DATE = date(2026, 12, 17)
    P_PROBE_DATE = date(2026, 12, 18)
    #: The P model-selection probe (2026-12-19 pre-registration, moved to
    #: 2026-12-22 because the 2026-12-19 run made no model call): both models.
    P_SELECT_DATE = date(2026, 12, 22)
    #: The B0 control (2026-12-23 pre-registration): both models.
    CONTROL_DATE = date(2026, 12, 23)
    #: P v3's development check (2026-12-24 pre-registration): 3.1 only.
    P_V3_CHECK_DATE = date(2026, 12, 24)
    PROBE_ALLOWANCE = 480

    def test_the_evaluation_model_allowance_is_480_on_each_probe_date_and_0_on_every_other(self):
        day, last = date(2026, 12, 12), date(2027, 12, 31)
        wrong = []
        while day <= last:
            for hour, minute in ((0, 0), (12, 0), (23, 59)):
                clock = FakeClock(pacific(day.year, day.month, day.day, hour, minute, 0))
                room = RateLimiter(self.CONFIG, clock=clock).remaining_today(EVAL_MODEL)
                probe_dates = (
                    self.PROBE_DATE, self.P_PROBE_DATE, self.P_SELECT_DATE, self.CONTROL_DATE,
                )  # fmt: skip
                expected = self.PROBE_ALLOWANCE if day in probe_dates else 0
                if room != expected:
                    wrong.append((day.isoformat(), hour, minute, room))
            day += timedelta(days=1)
        assert wrong == []

    def test_the_development_model_allows_480_on_three_dates_and_450_on_every_other(self):
        day, last = date(2026, 12, 12), date(2027, 12, 31)
        wrong = []
        while day <= last:
            for hour, minute in ((0, 0), (12, 0), (23, 59)):
                clock = FakeClock(pacific(day.year, day.month, day.day, hour, minute, 0))
                room = RateLimiter(self.CONFIG, clock=clock).remaining_today(DEV_MODEL)
                raised = (self.P_SELECT_DATE, self.CONTROL_DATE, self.P_V3_CHECK_DATE)
                expected = 480 if day in raised else 450
                if room != expected:
                    wrong.append((day.isoformat(), hour, minute, room))
            day += timedelta(days=1)
        assert wrong == []

    @pytest.mark.parametrize(
        ("day", "budget", "next_day"),
        [
            # The day after the selection probe is the control's, with its own 480.
            (22, "w3-p-select-3.5-2026-12-22", (480, 480)),
            # The day after the control is P v3's check: 480 on 3.1, still 0 on 3.5.
            (23, "w3-b0-control-3.5-2026-12-23", (0, 480)),
        ],
    )
    def test_the_two_model_allowances_stop_at_480_and_lapse_at_the_next_pacific_midnight(
        self, day, budget, next_day
    ):
        for model, limit in ((EVAL_MODEL, f"budget:{budget}"), (DEV_MODEL, "requests_per_day")):
            clock = FakeClock(pacific(2026, 12, day, 0, 0, 30))
            rl = RateLimiter(self.CONFIG, clock=clock)
            for _ in range(self.PROBE_ALLOWANCE):
                rl.acquire(model, 1)
                clock.advance(5)  # stay under 15 requests a minute
            with pytest.raises(QuotaExhausted) as raised:
                rl.acquire(model, 1)
            assert (raised.value.limit, raised.value.allowed) == (limit, self.PROBE_ALLOWANCE)
            clock.advance((pacific(2026, 12, day + 1, 0, 0, 1) - clock.now()).total_seconds())
            assert rl.remaining_today(model) == next_day[model == DEV_MODEL]

    def test_the_probe_allowance_stops_at_480_and_lapses_at_the_next_pacific_midnight(self):
        clock = FakeClock(pacific(2026, 12, 17, 0, 0, 30))
        rl = RateLimiter(self.CONFIG, clock=clock)
        for _ in range(self.PROBE_ALLOWANCE):
            rl.acquire(EVAL_MODEL, 1)
            clock.advance(5)  # stay under 15 requests a minute
        with pytest.raises(QuotaExhausted) as raised:
            rl.acquire(EVAL_MODEL, 1)
        assert raised.value.allowed == self.PROBE_ALLOWANCE
        assert raised.value.limit.startswith("budget:w3-probe")

        # The next Pacific day is the P probe's own date, with its own 480.
        clock.advance((pacific(2026, 12, 18, 0, 0, 1) - clock.now()).total_seconds())
        assert rl.remaining_today(EVAL_MODEL) == self.PROBE_ALLOWANCE

    def test_the_p_probe_allowance_stops_at_480_and_lapses_at_the_next_pacific_midnight(self):
        clock = FakeClock(pacific(2026, 12, 18, 0, 0, 30))
        rl = RateLimiter(self.CONFIG, clock=clock)
        for _ in range(self.PROBE_ALLOWANCE):
            rl.acquire(EVAL_MODEL, 1)
            clock.advance(5)  # stay under 15 requests a minute
        with pytest.raises(QuotaExhausted) as raised:
            rl.acquire(EVAL_MODEL, 1)
        assert raised.value.allowed == self.PROBE_ALLOWANCE
        assert raised.value.limit == "budget:w3-p-probe-2026-12-18"

        # The next Pacific day was the selection probe's first date; it moved to
        # 2026-12-22, so 2026-12-19 is back at 0.
        clock.advance((pacific(2026, 12, 19, 0, 0, 1) - clock.now()).total_seconds())
        assert rl.remaining_today(EVAL_MODEL) == 0

    @pytest.mark.parametrize(
        ("moment", "budget"),
        [
            (pacific(2026, 12, 12, 9, 0, 0), "w2-to-w4-no-evaluation-model"),
            (pacific(2026, 12, 16, 23, 59, 59), "w2-to-w4-no-evaluation-model"),
            (pacific(2026, 12, 19, 0, 0, 0), "w3-p-select-postponed-no-evaluation-model"),
            (pacific(2026, 12, 21, 23, 59, 59), "w3-p-select-postponed-no-evaluation-model"),
            (pacific(2026, 12, 24, 0, 0, 0), "w3-after-probe-no-evaluation-model"),
            (pacific(2026, 12, 25, 23, 59, 0), "w3-after-probe-no-evaluation-model"),
        ],
    )
    def test_any_evaluation_model_request_off_the_probe_date_is_refused(self, moment, budget):
        rl = RateLimiter(self.CONFIG, clock=FakeClock(moment))
        with pytest.raises(QuotaExhausted) as raised:
            rl.acquire(EVAL_MODEL, 1)
        assert raised.value.limit == f"budget:{budget}"
        assert raised.value.allowed == 0
        rl.acquire(DEV_MODEL, 1)  # the development model is unaffected

    def test_the_development_model_has_no_budget(self):
        assert self.CONFIG.for_model(DEV_MODEL).budgets == ()

    def test_a_daily_override_applies_on_its_date_only_and_must_be_unique(self):
        config = RateLimitConfig.from_dict(
            {"models": {"m": {"requests_per_day": 3, "daily_overrides": [
                {"name": "o", "date": "2026-12-19", "requests_per_day": 5}]}}}
        )  # fmt: skip
        limits = config.for_model("m")
        assert limits.daily_limit(date(2026, 12, 19)) == 5
        assert limits.daily_limit(date(2026, 12, 18)) == 3
        with pytest.raises(ValueError, match="same date"):
            RateLimitConfig.from_dict(
                {"models": {"m": {"daily_overrides": [
                    {"name": "a", "date": "2026-12-19", "requests_per_day": 5},
                    {"name": "b", "date": "2026-12-19", "requests_per_day": 6}]}}}
            )  # fmt: skip
        with pytest.raises(ValueError, match="positive"):
            RateLimitConfig.from_dict(
                {"models": {"m": {"daily_overrides": [
                    {"name": "a", "date": "2026-12-19", "requests_per_day": 0}]}}}
            )  # fmt: skip


class TestConfigLoading:
    def test_model_entries_inherit_the_default(self):
        config = RateLimitConfig.from_dict(
            {"default": {"requests_per_day": 50}, "models": {"m": {"requests_per_minute": 2}}}
        )

        limits = config.for_model("m")
        assert (limits.requests_per_minute, limits.requests_per_day) == (2, 50)
        assert config.for_model("unknown").requests_per_day == 50

    def test_a_models_prefix_is_ignored(self):
        config = RateLimitConfig.from_dict({"models": {"m": {"requests_per_minute": 2}}})

        assert config.for_model("models/m").requests_per_minute == 2

    def test_a_missing_file_means_the_measured_defaults(self, tmp_path):
        limits = RateLimitConfig.load(tmp_path / "absent.json").for_model("x")

        assert (
            limits.requests_per_minute,
            limits.tokens_per_minute,
            limits.requests_per_day,
        ) == (15, 250_000, 500)

    def test_non_positive_limits_are_refused(self):
        with pytest.raises(ValueError):
            RateLimitConfig.from_dict({"default": {"requests_per_minute": 0}})


def llm_request(**overrides) -> LLMRequest:
    fields = {
        "request_id": "r",
        "run_id": "u",
        "provider": "gemini",
        "model_name": DEV_MODEL,
        "model_snapshot": DEV_MODEL,
        "prompt": "x" * 400,
    }
    fields.update(overrides)
    return LLMRequest(**fields)


class TestTokenHelpers:
    def test_the_estimate_grows_with_tools_and_history(self):
        plain = estimate_request_tokens(llm_request())
        turn = ConversationTurn(role="model", raw_parts=[{"text": "y" * 400}])

        assert plain == 100
        assert estimate_request_tokens(llm_request(tools=[ToolSpec(name="t")])) > plain
        assert estimate_request_tokens(llm_request(history=[turn])) > plain

    def test_the_estimate_is_at_least_one(self):
        assert estimate_request_tokens(llm_request(prompt="")) == 1

    def test_reported_tokens_prefers_the_provider_total(self):
        def response(**kw):
            return LLMResponse(
                request_id="r", run_id="u", provider="p", model_name="m", model_snapshot="m", **kw
            )

        assert reported_tokens(response(metadata={"provider_total_tokens": 9})) == 9
        assert reported_tokens(response(usage=TokenUsage(input_tokens=3, output_tokens=4))) == 7
        assert reported_tokens(response(usage=TokenUsage(input_tokens=3))) == 3
        assert reported_tokens(response()) is None


class TestGatewayIntegration:
    def gateway(self, make_settings, provider, rate_limiter, **overrides):
        settings = make_settings(**overrides)
        return LLMGateway(
            settings,
            primary=provider,
            fallback=None,
            retry_policy=RetryPolicy.from_settings(settings, jitter=False, sleep=RecordingSleep()),
            rate_limiter=rate_limiter,
        )

    def test_every_attempt_is_metered_including_retries(self, make_settings):
        rl = limiter(FakeClock(DAY))
        provider = FakeProvider(script=[RateLimitError("slow down"), RateLimitError("again")])
        gateway = self.gateway(make_settings, provider, rl, DEVAGENT_MAX_RETRIES=3)

        gateway.complete("x", use_cache=False)

        assert provider.call_count == 3
        assert rl.usage("gemini-3.8-flash")["requests"] == 3

    def test_usage_is_settled_from_the_reported_tokens(self, make_settings):
        rl = limiter(FakeClock(DAY))
        provider = FakeProvider(usage=TokenUsage(input_tokens=11, output_tokens=7))
        gateway = self.gateway(make_settings, provider, rl)

        gateway.complete("x" * 4000, use_cache=False)  # estimated at ~1000 tokens

        assert rl.usage("gemini-3.8-flash")["tokens"] == 18

    def test_a_spent_quota_stops_the_call_before_it_is_sent(self, make_settings):
        rl = limiter(FakeClock(DAY), requests_per_day=1)
        provider = FakeProvider()
        gateway = self.gateway(make_settings, provider, rl)
        gateway.complete("first", use_cache=False)

        with pytest.raises(QuotaExhausted) as excinfo:
            gateway.complete("second", use_cache=False)

        assert provider.call_count == 1
        assert isinstance(excinfo.value, InfrastructureError)
        record = gateway.last_record
        assert record.success is False
        assert record.error_type == "QuotaExhausted"
        assert record.retry_count == 0

    def test_a_cache_hit_spends_no_quota(self, make_settings):
        rl = limiter(FakeClock(DAY))
        gateway = self.gateway(make_settings, FakeProvider(), rl)

        gateway.complete("same")
        gateway.complete("same")

        assert rl.usage("gemini-3.8-flash")["requests"] == 1

    def test_a_gateway_that_builds_a_real_provider_is_metered(self, make_settings, tmp_path):
        settings = make_settings(
            DEVAGENT_CACHE_DIR=str(tmp_path / "cache"), DEVAGENT_STATE_DIR=str(tmp_path / "state")
        )

        gateway = LLMGateway(settings)

        assert isinstance(gateway.rate_limiter, RateLimiter)
        assert gateway.rate_limiter.ledger_path == tmp_path / "state" / "ratelimit" / "ledger.json"

    def test_rate_limiting_can_be_disabled(self, make_settings):
        gateway = LLMGateway(make_settings(DEVAGENT_RATE_LIMIT_ENABLED="false"))

        assert gateway.rate_limiter is None

    def test_an_injected_test_double_is_not_metered_by_default(self, make_settings):
        gateway = LLMGateway(make_settings(), primary=FakeProvider(), fallback=None)

        assert gateway.rate_limiter is None
