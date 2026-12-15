"""Invariants for the shared retry-delay parsers in ``agent/retry_utils.py``.

Cluster: every consumer of ``Retry-After`` / free-text reset grammars goes through one parser,
so an HTTP-date header or a "resets in 2 hours 5 minutes" body yields the same wait everywhere.
"""

from datetime import datetime, timedelta, timezone, UTC
from email.utils import format_datetime
from types import SimpleNamespace

import pytest

from agent.retry_utils import parse_retry_after_seconds, reset_delay_from_message


def _http_date(seconds_ahead: int) -> str:
    return format_datetime(datetime.now(UTC) + timedelta(seconds=seconds_ahead), usegmt=True)


class TestRetryAfterHeaderOneParser:
    def test_http_date_header_parsed_identically_at_formerly_divergent_sites(self):
        """The error-context extractor and nous_rate_guard used to float() the header and silently
        drop the RFC 7231 date form; both must now agree with the canonical."""
        from agent.agent_runtime_helpers import extract_api_error_context
        from agent.nous_rate_guard import _parse_reset_seconds
        import time

        header = _http_date(90)
        canonical = parse_retry_after_seconds(header)
        assert 85 <= canonical <= 90

        guard = _parse_reset_seconds({"Retry-After": header})
        assert guard is not None and abs(guard - canonical) < 2

        err = Exception("rate limited")
        err.response = SimpleNamespace(headers={"Retry-After": header})
        ctx = extract_api_error_context(err)
        assert 85 <= ctx["reset_at"] - time.time() <= 91

    def test_metrics_sender_clamps_on_top_of_the_shared_parser(self):
        from hermes_cli.observability.shared_metrics_sender import _retry_after_seconds

        assert _retry_after_seconds(_http_date(120), 7) in (119, 120)
        assert _retry_after_seconds("0", 7) == 1          # floor survives
        assert _retry_after_seconds("99999999", 7) == 86_400  # cap survives
        assert _retry_after_seconds("garbage", 7) == 7


class TestResetDelayOneTable:
    @pytest.mark.parametrize("message, seconds", [
        ("Weekly usage limit reached. Resets in 6hr 29min.", 6 * 3600 + 29 * 60),
        ("resets in 2 hours 5 minutes", 2 * 3600 + 5 * 60),
        ("Limit hit; resets in 45s", 45.0),
        ('"quotaResetDelay": "1500ms"', 1.5),
        ("please retry after 12 seconds", 12.0),
        # Both grammars in one body: the explicit retry-after wins (pool precedence), not the
        # multi-hour quota window.
        ("Rate limited. Retry after 30s; resets in 4hr", 30.0),
    ])
    def test_credential_pool_and_error_context_agree(self, message, seconds):
        """The pooled-credential cooldown and the UI's error context read the same table, so the
        long-form "hours/minutes" grammar (which the pool used to miss) resolves at both sites."""
        import time
        from agent.credential_pool import _normalize_error_context

        assert reset_delay_from_message(message) == pytest.approx(seconds)
        normalized = _normalize_error_context({"message": message})
        assert normalized["reset_at"] - time.time() == pytest.approx(seconds, abs=2)

    def test_no_grammar_means_no_reset(self):
        from agent.credential_pool import _normalize_error_context

        assert reset_delay_from_message("resets in the future, maybe") is None
        assert "reset_at" not in _normalize_error_context({"message": "resets in the future, maybe"})


class TestZaiResetInstant:
    """Z.AI's 1308/1310 refusals name the reopening instant in UTC+8 with no zone (#46891)."""

    @staticmethod
    def _zai_message(seconds_ahead: int, code: str = "1308") -> str:
        china = datetime.now(UTC).astimezone(timezone(timedelta(hours=8))) + timedelta(seconds=seconds_ahead)
        stamp = china.strftime("%Y-%m-%d %H:%M:%S")
        return f"Error code: 429 - {{'error': {{'code': '{code}', 'message': 'Usage limit reached for 5 hour. Your limit will reset at {stamp}'}}}}"

    def test_reset_instant_is_read_as_china_standard_time(self):
        import time
        from agent.credential_pool import _normalize_error_context

        message = self._zai_message(2 * 3600)
        assert reset_delay_from_message(message) == pytest.approx(2 * 3600, abs=2)
        normalized = _normalize_error_context({"message": message})
        assert normalized["reset_at"] - time.time() == pytest.approx(2 * 3600, abs=3)

    def test_weekly_refusal_reads_the_same_grammar(self):
        message = "[1310][Weekly/Monthly Limit Exhausted. Your limit will reset at {}]".format(
            (datetime.now(UTC).astimezone(timezone(timedelta(hours=8))) + timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S"))
        assert reset_delay_from_message(message) == pytest.approx(3 * 86_400, abs=2)

    def test_passed_instant_means_the_window_is_open(self):
        assert reset_delay_from_message(self._zai_message(-600)) == 0.0

    def test_instant_with_a_zone_is_not_this_grammar(self):
        stamp = (datetime.now(UTC) + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
        assert reset_delay_from_message(f"Your limit will reset at {stamp} UTC") is None
        assert reset_delay_from_message(f"Your limit will reset at {stamp}+00:00") is None

