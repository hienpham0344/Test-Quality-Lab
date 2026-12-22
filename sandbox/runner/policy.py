"""Validate launcher input without leaving the signing key in forked Python frames."""

import hashlib
import json
import math
import mmap
import os
import pathlib
import re
import stat


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def _read_ticket(buffer):
    # Read directly into a private mapping. Never decode the key into a Python
    # string or leave a buffered copy on stdin before forking.
    size = 0
    try:
        while size < len(buffer):
            count = os.readv(0, [memoryview(buffer)[size:]])
            if not count:
                break
            size += count
        if size == len(buffer):
            raise ValueError("oversized ticket")
    finally:
        with open(os.devnull, "rb") as devnull:
            os.dup2(devnull.fileno(), 0)

    secret = re.search(rb'"hmac_secret"\s*:\s*"([a-fA-F0-9]{64})"', buffer)
    if secret is None:
        raise ValueError("invalid key")
    start, end = secret.span(1)
    masked = buffer[:start] + buffer[end:size]
    ticket = json.loads(masked.decode("utf-8"), object_pairs_hook=_unique_fields)
    if not isinstance(ticket, dict) or ticket.pop("hmac_secret", None) != "":
        raise ValueError("invalid ticket")
    if type(ticket.get("ticket_version")) is not int or ticket["ticket_version"] != 1:
        raise ValueError("unsupported version")
    identifier = ticket.get("execution_id")
    if not isinstance(identifier, str) or not identifier.strip() or not identifier.isprintable():
        raise ValueError("invalid execution id")
    if not re.fullmatch(r"[0-9a-fA-F]{32,128}", ticket.get("nonce", "")):
        raise ValueError("invalid nonce")
    for name in ("source_sha256", "artifact_sha256"):
        if not re.fullmatch(r"[0-9a-fA-F]{64}", ticket.get(name, "")):
            raise ValueError("invalid digest")
        ticket[name] = ticket[name].lower()
    for field, default in (("tmp_dir", "/tmp"), ("workspace_dir", "/workspace")):
        path = ticket.setdefault(field, default)
        if not isinstance(path, str) or "\0" in path or not os.path.isabs(path):
            raise ValueError("invalid directory")
        if ".." in pathlib.Path(path).parts:
            raise ValueError("invalid directory")
    limit = ticket.setdefault("max_mutants", 24)
    timeout = ticket.setdefault("per_mutant_timeout_seconds", 3.0)
    if type(limit) is not int or limit < 0:
        raise ValueError("invalid mutant limit")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("invalid mutant timeout")
    return ticket, slice(start, end)


def _ticket_buffer():
    # Close this mapping in *every* child before returning from os.fork().
    buffer = mmap.mmap(-1, 16385, flags=mmap.MAP_PRIVATE)
    os.register_at_fork(after_in_child=buffer.close)
    return buffer


def _read_input(workspace, name, digest):
    # Validate and stage the same bytes, even if the directory entry changes.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(name, flags, dir_fd=workspace)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("not a regular file")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(16 * 1024 * 1024 + 1)
    finally:
        os.close(fd)
    if len(data) > 16 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("input digest mismatch")
    return data


def _workspace_inputs(ticket):
    fd = os.open(ticket["workspace_dir"], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        return (
            _read_input(fd, "target.py", ticket["source_sha256"]),
            _read_input(fd, "test_generated.py", ticket["artifact_sha256"]),
        )
    finally:
        os.close(fd)
