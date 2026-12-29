"""Retry, backoff and error wrapping for transport failures (mocked HTTP)."""

import traceback

import httpx
import pytest

from graphlm.llm import CodebaseGraph, GraphLLErrorResponse, GraphLLErrorTransport, call_llm

SUCCESS = {"choices": [{"message": {"content": '{"directory_tree": "root/"}'}}]}


@pytest.fixture
def sleeps(monkeypatch) -> list[float]:
    """Record the retry backoff instead of waiting for it."""
    delays: list[float] = []
    monkeypatch.setattr("graphlm.llm.time.sleep", delays.append)
    return delays


# Every transport exception call_llm retries. Literal, not read from
# llm.py, so dropping one there fails here.
RETRIED = [
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.ReadTimeout,
    httpx.WriteTimeout,
    httpx.PoolTimeout,
    httpx.ReadError,
    httpx.RemoteProtocolError,
    httpx.WriteError,
    httpx.CloseError,
    httpx.ProxyError,
    httpx.DecodingError,
    ConnectionRefusedError,  # an OSError httpx did not wrap
]


class _DropsMidStream(httpx.SyncByteStream):
    """A response body whose connection dies after the first delta."""

    def __iter__(self):
        yield b'data: {"choices": [{"delta": {"content": "{\\"directory_tree\\": \\"PARTIAL"}}]}\n\n'
        raise httpx.ReadError("connection dropped")


class TestRetry:
    def _call(self, base_url="http://test.local/v1"):
        return call_llm(
            base_url=base_url,
            api_key="k",
            model="m",
            system_prompt="s",
            user_prompt="u",
            response_format=CodebaseGraph,
        )

    @pytest.mark.parametrize("exc", RETRIED)
    def test_succeeds_on_the_third_attempt_with_doubling_backoff(self, httpx_mock, sleeps, exc):
        httpx_mock.add_exception(exc("boom"))
        httpx_mock.add_exception(exc("boom"))
        httpx_mock.add_response(json=SUCCESS)
        assert self._call().directory_tree == "root/"
        assert sleeps == [2.0, 4.0]

    @pytest.mark.parametrize("exc", RETRIED)
    def test_gives_up_after_three_attempts(self, httpx_mock, sleeps, exc):
        error = exc("boom")
        httpx_mock.add_exception(error, is_reusable=True)
        with pytest.raises(GraphLLErrorTransport, match="after 3 attempts") as exc_info:
            self._call()
        assert exc_info.value.__cause__ is error
        assert len(httpx_mock.get_requests()) == 3
        assert sleeps == [2.0, 4.0]  # no wait after the last attempt

    @pytest.mark.parametrize(
        "exc", [httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout]
    )
    def test_timeout_is_reported_as_a_timeout(self, httpx_mock, sleeps, exc):
        httpx_mock.add_exception(exc("boom"), is_reusable=True)
        with pytest.raises(GraphLLErrorTransport, match="timed out after 3 attempts"):
            self._call()

    def test_a_silent_server_times_out_after_300_seconds_by_default(self, httpx_mock):
        httpx_mock.add_response(json=SUCCESS)
        self._call()
        timeout = httpx_mock.get_requests()[0].extensions["timeout"]
        assert timeout == {"connect": 300.0, "read": 300.0, "write": 300.0, "pool": 300.0}

    @pytest.mark.parametrize("status", [401, 403, 422, 429, 500, 503, 524])
    def test_http_error_status_is_not_retried(self, httpx_mock, sleeps, status):
        httpx_mock.add_response(status_code=status, json=SUCCESS)
        with pytest.raises(GraphLLErrorResponse, match=f"HTTP {status}"):
            self._call()
        assert len(httpx_mock.get_requests()) == 1
        assert sleeps == []

    def test_partial_stream_is_discarded_on_retry(self, httpx_mock, sleeps):
        httpx_mock.add_response(stream=_DropsMidStream())
        httpx_mock.add_response(json=SUCCESS)
        assert self._call().directory_tree == "root/"
        assert sleeps == [2.0]

    @pytest.mark.parametrize("base_url", [
        "localhost:8000/v1", "test.local/v1", "http:///v1", "http://test.local:port/v1", "http://test.local:99999/v1",
        "http://a..b/v1", f"http://{'a' * 70}.test/v1", "http://[::1/v1",
    ])
    def test_bad_base_url_fails_at_once_and_names_the_setting(self, sleeps, base_url):
        with pytest.raises(GraphLLErrorTransport, match="GRAPHLM_BASE_URL"):
            self._call(base_url)
        assert sleeps == []

    @pytest.mark.parametrize("base_url", [
        "http://[::1]:8000/v1", "https://b\N{LATIN SMALL LETTER U WITH DIAERESIS}cher.test/v1", "http://test.local./v1"])
    def test_unusual_but_valid_base_url_is_accepted(self, httpx_mock, base_url):
        httpx_mock.add_response(json=SUCCESS)
        assert self._call(base_url).directory_tree == "root/"

    def test_bad_proxy_url_is_named(self, monkeypatch, sleeps):
        monkeypatch.setenv("ALL_PROXY", "http://proxy.test:port")
        with pytest.raises(GraphLLErrorTransport, match="ALL_PROXY"):
            self._call()
        assert sleeps == []

    def test_malformed_request_error_does_not_leak_the_api_key(self, httpx_mock, sleeps):
        # The text httpx raises for a key with a trailing newline.
        httpx_mock.add_exception(httpx.LocalProtocolError("Illegal header value b'Bearer FAKEKEY'"))
        with pytest.raises(GraphLLErrorTransport, match="API key") as exc_info:
            self._call()
        assert "FAKEKEY" not in "".join(traceback.format_exception(exc_info.value))
        assert sleeps == []
