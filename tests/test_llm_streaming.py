"""Streamed (SSE) responses and token-usage capture (mocked HTTP)."""

import json

import pytest
from httpx import Response

from graphlm.llm import CodebaseGraph, call_llm

MOCK_SUCCESS_BODY = {
    "choices": [
        {
            "message": {
                "content": '{"directory_tree": "root/", "import_edges": []}'
            },
            "index": 0,
            "finish_reason": "stop",
        }
    ],
    "model": "test-model",
}


def _sse_body(content: str, *, finish_reason: str = "stop", chunk_size: int = 7) -> bytes:
    """Build an OpenAI-style SSE stream body that yields ``content`` split into
    delta chunks, ending with the finish_reason and a [DONE] sentinel."""
    lines: list[bytes] = []
    for i in range(0, len(content), chunk_size):
        piece = content[i : i + chunk_size]
        evt = {"choices": [{"delta": {"content": piece}, "index": 0}]}
        lines.append(b"data: " + json.dumps(evt).encode() + b"\n\n")
    final = {"choices": [{"delta": {}, "index": 0, "finish_reason": finish_reason}]}
    lines.append(b"data: " + json.dumps(final).encode() + b"\n\n")
    lines.append(b"data: [DONE]\n\n")
    return b"".join(lines)


class TestStreaming:
    """The client streams responses (#18); it must reassemble SSE deltas and
    still handle a non-SSE body (existing mocks) transparently."""

    def test_sse_response_reassembled(self, httpx_mock):
        content = '{"directory_tree": "root/", "import_edges": []}'
        httpx_mock.add_response(
            status_code=200,
            content=_sse_body(content, chunk_size=5),
            headers={"content-type": "text/event-stream"},
        )
        result = call_llm(
            base_url="http://test.local/v1",
            api_key="test-key",
            model="test-model",
            system_prompt="Analyze.",
            user_prompt="root/",
            response_format=CodebaseGraph,
        )
        assert isinstance(result, CodebaseGraph)
        assert result.directory_tree == "root/"
        assert result.import_edges == []

    def test_sse_equals_non_streamed_parse(self, httpx_mock):
        # The reassembled SSE content must parse to the SAME object as the
        # equivalent buffered body — streaming is transport-only.
        content = json.dumps(
            {
                "directory_tree": "root/\n  a.py\n",
                "import_edges": [{"from_path": "a.py", "to_path": "b.py", "kind": "import"}],
                "modules": [{"path": "a.py", "name": "A", "description": "d"}],
            }
        )
        httpx_mock.add_response(status_code=200, content=_sse_body(content))
        streamed = call_llm(
            base_url="http://test.local/v1",
            api_key="k",
            model="m",
            system_prompt="s",
            user_prompt="u",
            response_format=CodebaseGraph,
        )
        httpx_mock.add_response(
            status_code=200,
            json={"choices": [{"message": {"content": content}, "index": 0}]},
        )
        buffered = call_llm(
            base_url="http://test.local/v1",
            api_key="k",
            model="m",
            system_prompt="s",
            user_prompt="u",
            response_format=CodebaseGraph,
        )
        assert streamed.model_dump() == buffered.model_dump()

    def test_finish_reason_length_raises_truncated(self, httpx_mock):
        from graphlm.llm import GraphLLErrorTruncated

        # A truncated (length-capped) stream must raise a distinct, clear error
        # rather than a confusing parse failure.
        partial = '{"directory_tree": "root/", "import_edges": [{"from_pa'
        httpx_mock.add_response(
            status_code=200, content=_sse_body(partial, finish_reason="length")
        )
        with pytest.raises(GraphLLErrorTruncated):
            call_llm(
                base_url="http://test.local/v1",
                api_key="k",
                model="m",
                system_prompt="s",
                user_prompt="u",
                response_format=CodebaseGraph,
            )

    def test_stream_flag_sent(self, httpx_mock):
        httpx_mock.add_response(json=MOCK_SUCCESS_BODY)
        call_llm(
            base_url="http://test.local/v1",
            api_key="k",
            model="m",
            system_prompt="s",
            user_prompt="u",
        )
        body = json.loads(httpx_mock.get_requests()[-1].content)
        assert body["stream"] is True

    def test_max_output_tokens_sent_as_max_tokens(self, httpx_mock):
        httpx_mock.add_response(json=MOCK_SUCCESS_BODY)
        call_llm(
            base_url="http://test.local/v1",
            api_key="k",
            model="m",
            system_prompt="s",
            user_prompt="u",
            max_output_tokens=48000,
        )
        body = json.loads(httpx_mock.get_requests()[-1].content)
        assert body["max_tokens"] == 48000


def _sse_body_with_usage(
    content: str, usage: object, *, chunk_size: int = 7
) -> bytes:
    """Like ``_sse_body`` but appends the ``stream_options.include_usage`` chunk
    (``choices: []`` + ``usage``) after the finish chunk, before [DONE] — the
    OpenAI shape."""
    body = _sse_body(content, chunk_size=chunk_size)
    head, _done = body.rsplit(b"data: [DONE]\n\n", 1)
    usage_evt = {"choices": [], "usage": usage}
    return head + b"data: " + json.dumps(usage_evt).encode() + b"\n\ndata: [DONE]\n\n"


class TestUsageCapture:
    """Real token usage from the streamed response (innovation #6): the request
    asks for it via stream_options, the final empty-choices SSE chunk carries
    it, and it reaches the caller through ``on_usage`` — never by changing the
    return type."""

    CONTENT = '{"directory_tree": "root/", "import_edges": []}'

    def _call(self, on_usage=None):
        return call_llm(
            base_url="http://test.local/v1",
            api_key="k",
            model="m",
            system_prompt="s",
            user_prompt="u",
            response_format=CodebaseGraph,
            on_usage=on_usage,
        )

    def test_stream_options_include_usage_sent(self, httpx_mock):
        httpx_mock.add_response(json=MOCK_SUCCESS_BODY)
        self._call()
        body = json.loads(httpx_mock.get_requests()[-1].content)
        assert body["stream_options"] == {"include_usage": True}

    def test_sse_usage_chunk_reaches_callback(self, httpx_mock):
        usage = {"prompt_tokens": 1234, "completion_tokens": 56, "total_tokens": 1290}
        httpx_mock.add_response(
            status_code=200, content=_sse_body_with_usage(self.CONTENT, usage)
        )
        seen: list[dict] = []
        result = self._call(on_usage=seen.append)
        # The usage chunk has empty choices — it must not break content reassembly.
        assert isinstance(result, CodebaseGraph)
        assert result.directory_tree == "root/"
        assert seen == [usage]

    def test_sse_without_usage_chunk_never_calls_back(self, httpx_mock):
        httpx_mock.add_response(status_code=200, content=_sse_body(self.CONTENT))
        seen: list[dict] = []
        self._call(on_usage=seen.append)
        assert seen == []

    def test_non_sse_body_usage_captured(self, httpx_mock):
        usage = {"prompt_tokens": 10, "completion_tokens": 20}
        httpx_mock.add_response(json={**MOCK_SUCCESS_BODY, "usage": usage})
        seen: list[dict] = []
        self._call(on_usage=seen.append)
        assert seen == [usage]

    def test_non_sse_body_without_usage_never_calls_back(self, httpx_mock):
        httpx_mock.add_response(json=MOCK_SUCCESS_BODY)
        seen: list[dict] = []
        self._call(on_usage=seen.append)
        assert seen == []

    @pytest.mark.parametrize("bad", ["not-a-dict", 42, ["prompt_tokens", 1], None])
    def test_malformed_usage_ignored_not_raised(self, httpx_mock, bad):
        httpx_mock.add_response(
            status_code=200, content=_sse_body_with_usage(self.CONTENT, bad)
        )
        seen: list[dict] = []
        result = self._call(on_usage=seen.append)
        assert isinstance(result, CodebaseGraph)
        assert seen == []

    def test_no_callback_is_fine_with_usage_present(self, httpx_mock):
        # Existing callers pass no on_usage; a usage chunk must be a no-op.
        httpx_mock.add_response(
            status_code=200,
            content=_sse_body_with_usage(self.CONTENT, {"prompt_tokens": 1}),
        )
        result = self._call()
        assert isinstance(result, CodebaseGraph)

    def test_non_object_sse_chunks_are_skipped(self, httpx_mock):
        # A `data:` line that decodes to a list/string/number is not a chunk;
        # it must neither crash usage capture nor content reassembly.
        body = (
            b"data: [1, 2]\n\n"
            b'data: "just a string"\n\n'
            b"data: 42\n\n"
            + _sse_body_with_usage(self.CONTENT, {"prompt_tokens": 3})
        )
        httpx_mock.add_response(status_code=200, content=body)
        seen: list[dict] = []
        result = self._call(on_usage=seen.append)
        assert isinstance(result, CodebaseGraph)
        assert seen == [{"prompt_tokens": 3}]

    def test_usage_from_chunk_rejects_non_dict_input(self):
        from graphlm.llm import _usage_from_chunk

        assert _usage_from_chunk(["usage"]) is None
        assert _usage_from_chunk({"usage": "x"}) is None
        assert _usage_from_chunk({"usage": {"prompt_tokens": 1}}) == {"prompt_tokens": 1}

    def test_read_streamed_completion_returns_stream_result(self):
        from httpx import Request

        from graphlm.llm import StreamResult, _read_streamed_completion

        usage = {"prompt_tokens": 7, "completion_tokens": 3}
        resp = Response(
            200,
            content=_sse_body_with_usage("hello", usage, chunk_size=2),
            request=Request("POST", "http://test.local/v1/chat/completions"),
        )
        out = _read_streamed_completion(resp)
        assert isinstance(out, StreamResult)
        assert out.content == "hello"
        assert out.usage == usage
