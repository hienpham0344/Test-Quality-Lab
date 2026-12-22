"""Deterministic OpenAI-compatible mock LLM HTTP server for E2E tests."""

from __future__ import annotations

import json
import os
import re
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def _extract_target_function(prompt_text: str) -> str:
    patterns = (
        r"Target:[ \t]*`?([A-Za-z_][A-Za-z0-9_]*)`?",
        r"target[ \t]+`([A-Za-z_][A-Za-z0-9_]*)`",
        r"function_name['\"]?[ \t]*[:=][ \t]*['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]",
        r"\bdef[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]*\(",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, prompt_text):
            candidate = match.group(1)
            if not candidate.startswith("test_"):
                return candidate
    return "add"


def _build_test_code(prompt_text: str) -> str:
    if "[MOCK:SYNTAX_ERROR]" in prompt_text:
        return "def test_broken(:\n    pass\n"
    if "[MOCK:NO_CALL]" in prompt_text or "[MOCK:MISSING_TARGET]" in prompt_text:
        return "def test_noop():\n    assert 1 == 1\n"

    fn = _extract_target_function(prompt_text)
    if fn == "add":
        return (
            "def test_add_positive():\n"
            "    assert add(2, 3) == 5\n\n\n"
            "def test_add_zero():\n"
            "    assert add(0, 0) == 0\n"
        )
    return (
        f"def test_{fn}_invocation():\n"
        "    try:\n"
        f"        result = {fn}(1, 2)\n"
        "        assert result is not None or result is None\n"
        "    except TypeError:\n"
        f"        assert {fn} is not None\n\n\n"
        f"def test_{fn}_callable():\n"
        f"    assert callable({fn})\n"
    )


class MockLLMHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self._send_json(200, {"status": "ok"})
            return
        if path in ("/openai/v1/models", "/v1/models"):
            self._send_json(
                200,
                {
                    "object": "list",
                    "data": [
                        {"id": "llama-3.3-70b-versatile", "object": "model"},
                        {"id": "llama-3.1-8b-instant", "object": "model"},
                    ],
                },
            )
            return
        self._send_json(404, {"error": {"message": f"Not found: {path}"}})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path not in ("/openai/v1/chat/completions", "/v1/chat/completions"):
            self._send_json(404, {"error": {"message": f"Not found: {path}"}})
            return

        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": {"message": "Invalid JSON body"}})
            return

        if not isinstance(payload, dict):
            self._send_json(400, {"error": {"message": "JSON body must be an object"}})
            return

        messages = payload.get("messages") or []
        prompt_parts = [
            str(m.get("content", ""))
            for m in messages
            if isinstance(m, dict) and m.get("content") is not None
        ]
        prompt_text = "\n".join(prompt_parts)

        if "[MOCK:HTTP_400]" in prompt_text:
            self._send_json(
                400,
                {
                    "error": {
                        "message": "Invalid upstream request (mock)",
                        "type": "invalid_request_error",
                    }
                },
            )
            return

        if "[MOCK:TIMEOUT]" in prompt_text:
            time.sleep(2.5)

        if "[MOCK:HTTP_429]" in prompt_text:
            self._send_json(
                429,
                {
                    "error": {
                        "message": "Rate limit exceeded (mock)",
                        "type": "rate_limit_error",
                    }
                },
                extra_headers={"Retry-After": "1"},
            )
            return

        model = str(payload.get("model") or "llama-3.3-70b-versatile")
        if "[MOCK:MALFORMED_JSON]" in prompt_text or "[MOCK:INVALID_JSON]" in prompt_text:
            content = '{"test_module":'
        else:
            content = json.dumps({"test_module": _build_test_code(prompt_text)})
        prompt_tokens = max(1, len(prompt_text.split()))
        completion_tokens = max(1, len(content.split()))
        self._send_json(
            200,
            {
                "id": f"chatcmpl-mock-{int(time.time() * 1000)}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": content,
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_tokens + completion_tokens,
                },
            },
        )


def main() -> None:
    host = os.environ.get("MOCK_LLM_HOST", "0.0.0.0")
    port = int(os.environ.get("MOCK_LLM_PORT", "8080"))
    server = ThreadingHTTPServer((host, port), MockLLMHandler)

    def _shutdown_handler(_signum: int, _frame: Any) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown_handler)
    signal.signal(signal.SIGINT, _shutdown_handler)
    try:
        server.serve_forever()
    finally:
        server.server_close()
    sys.exit(0)


if __name__ == "__main__":
    main()
