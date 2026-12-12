import io
import logging

from uvicorn.logging import AccessFormatter

from app.core.logging import RedactingLogFilter, install_log_redaction, redact_secrets


def test_redact_secrets_scrubs_headers_provider_prefixes_and_extra_values() -> None:
    raw_custom = "custom-provider-token-99887766"
    sample = (
        "Authorization: Bearer gsk_abcdef1234567890xyz | "
        "x-goog-api-key: AIzaSyD1234567890abcdefghijklmnop | "
        '{"api_key": "sk-or-v1-11223344556677889900aabbccddeeff"} | '
        f"url=https://example.test/v1?key=AIzaSyD1234567890abcdefghijklmnop&raw={raw_custom}"
    )

    cleaned = redact_secrets(sample, extra_secrets=[raw_custom])
    assert "gsk_abcdef" not in cleaned
    assert "AIzaSyD1234567890" not in cleaned
    assert "sk-or-v1-" not in cleaned
    assert raw_custom not in cleaned
    assert "[REDACTED]" in cleaned


def test_redacting_log_filter_scrubs_message_and_percent_args() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(RedactingLogFilter())
    logger = logging.getLogger("tql.test.redaction")
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False

    secret = "gsk_999988887777666655554444"
    logger.error("Provider call failed with header Bearer %s", secret)

    output = stream.getvalue()
    assert secret not in output
    assert "[REDACTED]" in output


def test_child_logger_propagation_and_exc_info_traceback_are_redacted() -> None:
    stream = io.StringIO()
    parent = logging.getLogger("tql.parent")
    parent.handlers = [logging.StreamHandler(stream)]
    parent.setLevel(logging.INFO)
    parent.propagate = False
    install_log_redaction("tql.parent")

    child = logging.getLogger("tql.parent.child.http")
    secret = "AIzaSyChildLoggerSecretKey1234567890"
    try:
        raise RuntimeError(f"Socket failed with header x-goog-api-key: {secret}")
    except RuntimeError:
        child.exception("Unhandled transport exception for Bearer gsk_abcdef1234567890")

    rendered = stream.getvalue()
    assert secret not in rendered
    assert "gsk_abcdef1234567890" not in rendered
    assert "[REDACTED]" in rendered


def _access_logger(name: str, stream: io.StringIO) -> logging.Logger:
    handler = logging.StreamHandler(stream)
    handler.setFormatter(
        AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False)
    )
    handler.addFilter(RedactingLogFilter())
    logger = logging.getLogger(name)
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


def _log_access(logger: logging.Logger, full_path: str) -> None:
    # Same call shape as uvicorn.protocols.http.*: positional args unpacked by AccessFormatter.
    logger.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:50000", "GET", full_path, "1.1", 200)


def test_uvicorn_access_log_record_formats_without_logging_error(capsys) -> None:
    stream = io.StringIO()
    logger = _access_logger("tql.test.access", stream)

    _log_access(logger, "/api/v1/health")

    assert stream.getvalue().strip() == '127.0.0.1:50000 - "GET /api/v1/health HTTP/1.1" 200 OK'
    assert "Logging error" not in capsys.readouterr().err


def test_uvicorn_access_log_redacts_secret_query_param(capsys) -> None:
    stream = io.StringIO()
    logger = _access_logger("tql.test.access.secret", stream)
    secret = "AIzaSyAccessLogSecret1234567890"

    _log_access(logger, f"/api/v1/x?key={secret}&page=2")

    output = stream.getvalue()
    assert secret not in output
    assert '"GET /api/v1/x?key=[REDACTED]&page=2 HTTP/1.1" 200' in output
    assert "Logging error" not in capsys.readouterr().err


def test_record_factory_keeps_args_for_access_formatter() -> None:
    install_log_redaction()
    args = ("127.0.0.1:1", "GET", "/p?token=abc12345", "1.1", 204)
    record = logging.getLogRecordFactory()(
        "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d', args, None
    )

    assert record.args == ("127.0.0.1:1", "GET", "/p?token=[REDACTED]", "1.1", 204)
    assert record.getMessage() == '127.0.0.1:1 - "GET /p?token=[REDACTED] HTTP/1.1" 204'


def test_secret_split_between_template_and_arg_is_still_redacted() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(RedactingLogFilter())
    logger = logging.getLogger("tql.test.redaction.split")
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False

    logger.warning("upstream header x-goog-api-key: %s", "plainvalue123456")

    output = stream.getvalue()
    assert "plainvalue123456" not in output
    assert "[REDACTED]" in output


def test_mapping_args_are_redacted() -> None:
    record = logging.LogRecord(
        "tql.test", logging.INFO, __file__, 1, "call %(url)s", ({"url": "/v1?key=abcdef123"},), None
    )

    RedactingLogFilter().filter(record)

    assert record.getMessage() == "call /v1?key=[REDACTED]"
