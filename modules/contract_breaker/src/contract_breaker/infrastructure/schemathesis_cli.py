"""The engine adapter: the pinned `st run` in a subprocess, its reports parsed (ADR 0017).

Spike on 4.35.0 (2026-12-08): the `json` report holds counts only, no request per failure, so
the failures come from the `ndjson` report's ScenarioFinished events, which carry each case,
its checks and the request and response; `json` gives the version and the stop reason. Under
`--generation-deterministic` Schemathesis ignores `--seed`: the seed is recorded, not used.
"""

import base64
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from contract_breaker.application.ports import EngineReport, RunSettings
from contract_breaker.domain.violation import (
    RecordedRequest,
    ResponseSummary,
    Violation,
    blank,
    headline,
    scrub,
)

# Ticket 310 and the threat model: a user's service gets GET, HEAD and OPTIONS only.
EXCLUDED_METHODS = ("POST", "PUT", "PATCH", "DELETE", "TRACE")
STDOUT_TAIL = 2000


class EngineError(RuntimeError):
    """Schemathesis could not run, or left no report."""


class SchemathesisCli:
    """Runs `python -m schemathesis.cli run` with this interpreter, so the pinned version."""

    def run(self, document: str, base_url: str, settings: RunSettings) -> EngineReport:
        secrets = _secrets(settings)
        with tempfile.TemporaryDirectory(prefix="contractbreaker-") as tmp:
            work = Path(tmp)
            # shortcut: a $ref to another file is not found beside this copy; pass the
            # original path to Schemathesis if a multi-file spec is needed.
            spec = work / ("openapi.json" if document.lstrip().startswith("{") else "openapi.yaml")
            spec.write_text(document, encoding="utf-8")
            config = work / "schemathesis.toml"
            config.write_text(_config(settings), encoding="utf-8")
            reports = work / "reports"
            command = _command(str(spec), base_url, settings, config, reports)
            timeout = None if settings.max_time_s is None else settings.max_time_s + 120
            try:
                done = subprocess.run(  # noqa: S603 - a fixed command; spec and URL are checked
                    command,
                    cwd=work,  # its crash cache and Hypothesis's folder stay in the temp folder
                    # A proxy from the environment would carry the requests off this machine.
                    env={**os.environ, "NO_PROXY": "*", "no_proxy": "*"},
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired as error:
                raise EngineError(f"Schemathesis did not stop within {timeout} s.") from error
            json_reports = sorted(reports.glob("*.json"))
            ndjson_reports = sorted(reports.glob("*.ndjson"))
            if done.returncode not in (0, 1) or not json_reports or not ndjson_reports:
                tail = blank(done.stdout[-STDOUT_TAIL:] + done.stderr[-STDOUT_TAIL:], secrets)
                raise EngineError(f"Schemathesis exited with {done.returncode}:\n{tail}")
            summary = json.loads(json_reports[0].read_text(encoding="utf-8"))
            with ndjson_reports[0].open(encoding="utf-8") as lines:
                return parse_reports(summary, lines, settings.filtered_headers, secrets)


def parse_reports(
    summary: Mapping[str, Any],
    ndjson_lines: Iterable[str],
    filtered_headers: Sequence[str],
    secrets: Sequence[str],
) -> EngineReport:
    """The reports of one `st run` as an EngineReport, every credential removed."""
    violations: list[Violation] = []
    requests = 0
    for line in ndjson_lines:
        event = json.loads(line)
        finished = event.get("ScenarioFinished")
        if finished is None:
            continue
        recorder = finished["recorder"]
        interactions = recorder.get("interactions", {})
        requests += len(interactions)
        for case_id, checks in recorder.get("checks", {}).items():
            for check in checks:
                if check["status"] != "failure":
                    continue
                violation = _violation(recorder, case_id, check, filtered_headers, secrets)
                if violation is not None:
                    violations.append(violation)
    if summary.get("errors"):
        raise EngineError(f"Schemathesis reported {len(summary['errors'])} errors.")
    return EngineReport(
        engine_version=summary["schemathesis_version"],
        stop_reason=summary["stop_reason"],
        requests=requests,
        elapsed_s=summary["running_time"],
        violations=tuple(violations),
    )


def _violation(
    recorder: Mapping[str, Any],
    case_id: str,
    check: Mapping[str, Any],
    filtered_headers: Sequence[str],
    secrets: Sequence[str],
) -> Violation | None:
    cases = recorder["cases"]
    interactions = recorder.get("interactions", {})
    chain: list[str] = []
    step: str | None = case_id
    while step is not None and step not in chain:  # parents first; a stateful sequence
        chain.insert(0, step)
        step = cases.get(step, {}).get("parent_id")
    if any(step not in interactions for step in chain):
        return None  # shortcut: a failure without its requests cannot be replayed; dropped
    failure = check.get("failure_info", {}).get("failure", {})
    case = cases[case_id]["value"]
    response = interactions[case_id]["response"]
    return Violation(
        check=check["name"],
        code=failure.get("code", ""),
        method=case["method"],
        path=case["path"],
        message=blank(headline(failure.get("message") or failure.get("title", "")), secrets),
        reproduction=tuple(
            scrub(_request(interactions[step]["request"]), filtered_headers, secrets)
            for step in chain
        ),
        response=ResponseSummary(
            status_code=response["status_code"],
            content_type=next(iter(_header(response.get("headers", {}), "content-type")), None),
        ),
    )


def _request(raw: Mapping[str, Any]) -> RecordedRequest:
    body = raw.get("body")
    return RecordedRequest(
        method=raw["method"],
        url=raw["uri"],
        headers={name: ", ".join(values) for name, values in raw.get("headers", {}).items()},
        body=None if body is None else base64.b64decode(body["$base64"]),
    )


def _header(headers: Mapping[str, list[str]], name: str) -> list[str]:
    return next((values for key, values in headers.items() if key.lower() == name), [])


def _command(
    spec: str, base_url: str, settings: RunSettings, config: Path, reports: Path
) -> list[str]:
    command = [
        sys.executable,
        "-m",
        "schemathesis.cli",
        "--config-file",
        str(config),
        "run",
        spec,
        "--url",
        base_url,
        "--seed",
        str(settings.seed),
        "--generation-deterministic",
        "--workers",
        "1",
        "--max-redirects",
        "0",  # ticket 310: a redirect could lead off this machine
        "--report",
        "json,ndjson",
        "--report-dir",
        str(reports),
    ]
    if not settings.destructive:
        for method in EXCLUDED_METHODS:
            command += ["--exclude-method", method]
    if settings.rate_per_s is not None:
        command += ["--rate-limit", f"{max(1, round(settings.rate_per_s * 60))}/m"]
    if settings.max_time_s is not None:
        command += ["--max-time", str(max(1, int(settings.max_time_s)))]
    return command


def _config(settings: RunSettings) -> str:
    """The run's own config. The credential is named, never written: Schemathesis reads it
    from the environment, so it is in no file, command line or process list."""
    lines = ["[cache]", "enabled = false"]
    if settings.auth_header_env is not None:
        lines += ["[headers]", f'Authorization = "${{{settings.auth_header_env}}}"']
    if not settings.destructive:
        # The coverage phase otherwise sends undocumented methods, DELETE included, to every
        # path to check for a 405 (seen on 4.35.0).
        lines += ["[phases.coverage]", "unexpected-methods = []"]
    return "\n".join(lines) + "\n"


def _secrets(settings: RunSettings) -> list[str]:
    name = settings.auth_header_env
    if name is None:
        return []
    if not name.isidentifier():
        raise EngineError(f"Not an environment variable name: {name!r}")
    value = os.environ.get(name)
    if not value:
        raise EngineError(f"The environment variable {name} is not set.")
    # The header's value and, for `Bearer <token>`, the token on its own.
    return sorted({value, value.split(" ", 1)[-1]}, key=len, reverse=True)
