"""The engine adapter: the pinned `st run` in a subprocess, its reports parsed (ADR 0017).

Spike on 4.35.0 (2026-12-08): the `json` report holds counts only, no request per failure, so
the failures come from the `ndjson` report's ScenarioFinished events, which carry each case,
its checks and the request and response; `json` gives the version and the stop reason. Under
`--generation-deterministic` Schemathesis ignores `--seed`: the seed is recorded, not used.

Replay (spike, same day): each failure's crash file, written to the run's temporary cache, is
what `st replay` sends again; it re-extracts linked values from the live responses and runs the
check again. Schemathesis's own sanitization is off, since it masks any field whose name holds
`auth` (`author_id` too), which replay then cannot send; this adapter filters credential
headers and the secret value itself from the reports and the crash files.
"""

import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

import requests
from requests.hooks import default_hooks
from requests.structures import CaseInsensitiveDict

from contract_breaker.application.ports import (
    EngineReport,
    ReplayResult,
    ReportFormat,
    RunSettings,
)
from contract_breaker.domain.violation import (
    CREDENTIAL_HEADERS,
    FILTERED,
    SAFE_METHODS,
    JournalEntry,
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
REPLAY_TIMEOUT_S = 120
RESEND_TIMEOUT_S = 30
HOOKS_ENV = "SCHEMATHESIS_HOOKS"
# Imported by Schemathesis in its own process, never here: it imports Schemathesis.
OWN_CHECKS = "contract_breaker.infrastructure.own_checks"
INVARIANT_ENV = "CONTRACTBREAKER_INVARIANT"
# The file the own checks log their extra requests to during a run.
REQUEST_LOG_ENV = "CONTRACTBREAKER_REQUEST_LOG"
# The journal stops at the first request past either limit. A sample run sends about 3,000
# requests with under 1 MiB of bodies and headers.
MAX_JOURNAL_REQUESTS = 20_000
MAX_JOURNAL_BYTES = 16 * 1024 * 1024
# All that Schemathesis gets of the shell's environment besides the run's credential. Windows
# opens no socket without SYSTEMROOT; requests reads a private certificate authority's file
# from REQUESTS_CA_BUNDLE.
PASSED_ENV = (
    "SYSTEMROOT",
    "PATH",
    "HOME",
    "USERPROFILE",
    "TEMP",
    "TMP",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "REQUESTS_CA_BUNDLE",
)
# The names 4.35.0 gives its junit report and pytest file in the report folder.
REPORT_FILES: dict[ReportFormat, str] = {"junit": "junit-*.xml", "pytest": "test_*.py"}


class EngineError(RuntimeError):
    """Schemathesis could not run, or left no report."""


class SchemathesisCli:
    """Runs `python -m schemathesis.cli run` with this interpreter, so the pinned version."""

    def run(self, document: str, base_url: str, settings: RunSettings) -> EngineReport:
        secrets = _secrets(settings)
        with tempfile.TemporaryDirectory(prefix="contractbreaker-") as tmp:
            work = Path(tmp)
            spec, config = _prepare(work, document, settings)
            reports = work / "reports"
            command = _command(str(spec), base_url, settings, config, reports)
            timeout = None if settings.max_time_s is None else settings.max_time_s + 120
            own_requests = work / "own_requests.ndjson"
            done = _call(command, work, timeout, settings, {REQUEST_LOG_ENV: str(own_requests)})
            json_reports = sorted(reports.glob("*.json"))
            ndjson_reports = sorted(reports.glob("*.ndjson"))
            if done.returncode not in (0, 1) or not json_reports or not ndjson_reports:
                tail = blank(done.stdout[-STDOUT_TAIL:] + done.stderr[-STDOUT_TAIL:], secrets)
                raise EngineError(f"Schemathesis exited with {done.returncode}:\n{tail}")
            summary = json.loads(json_reports[0].read_text(encoding="utf-8"))
            crashes = [
                json.loads(path.read_text(encoding="utf-8"))
                for path in (work / "cache").rglob("*.json")
                if path.name != "manifest.json"
            ]
            with ndjson_reports[0].open(encoding="utf-8") as lines:
                report = parse_reports(
                    summary,
                    lines,
                    settings.filtered_headers,
                    secrets,
                    crashes,
                    _lines(own_requests),
                )
            return report.model_copy(update={"reports": kept_reports(reports, secrets)})

    def replay(
        self,
        document: str,
        base_url: str,
        settings: RunSettings,
        engine_replay: str,
        history: Sequence[JournalEntry] = (),
        *,
        exact: bool = True,
    ) -> ReplayResult:
        """`st replay` on the one crash file: it exits 0 when every check passes, 1 when one
        fails again (on any of its up to three attempts), 2 when it could not decide. `history`
        only rebuilds the state; the check that decides is still Schemathesis's."""
        secrets = _secrets(settings)
        crash = json.loads(engine_replay)
        methods = [step["method"] for step in crash["sequence"]]
        methods += [entry.request.method for entry in history]
        if not settings.destructive and any(method not in SAFE_METHODS for method in methods):
            raise EngineError("Only GET, HEAD and OPTIONS are replayed to a user's service.")
        if not _resent(base_url, history) and exact:
            return "inconclusive"
        with tempfile.TemporaryDirectory(prefix="contractbreaker-") as tmp:
            work = Path(tmp)
            spec, config = _prepare(work, document, settings)
            crash_file = work / "crashes" / "violation.json"
            crash_file.parent.mkdir()
            crash_file.write_text(engine_replay, encoding="utf-8")
            command = [
                *_cli(config),
                "replay",
                str(crash_file),
                "--url",
                base_url,
                "--schema-location",
                str(spec),
                "--keep",  # else it deletes a fixed crash file
            ]
            done = _call(command, work, REPLAY_TIMEOUT_S, settings)
        if done.returncode == 2 and done.stderr.lstrip().startswith("Error:"):
            raise EngineError(f"Schemathesis could not replay: {blank(done.stderr, secrets)}")
        if done.returncode == 0:
            return "not_reproduced"
        return "reproduced" if done.returncode == 1 else "inconclusive"


def _resent(base_url: str, history: Sequence[JournalEntry]) -> bool:
    """Send all of `history` to `base_url` in order; whether every answer was the recorded
    one."""
    same = True
    with requests.Session() as session:
        session.trust_env = False  # no proxy and no .netrc credential
        for entry in history:
            sent = urlsplit(entry.request.url)
            # As recorded: `Request` would re-encode the URL and add headers of its own.
            again = requests.PreparedRequest()
            again.method = entry.request.method
            again.url = base_url + sent.path + (f"?{sent.query}" if sent.query else "")
            again.headers = CaseInsensitiveDict(entry.request.headers)
            again.headers.pop("Host", None)  # the fresh service has another port
            again.body = entry.request.body
            again.hooks = default_hooks()
            response = session.send(again, allow_redirects=False, timeout=RESEND_TIMEOUT_S)
            if (
                response.status_code != entry.status_code
                or hashlib.sha256(response.content).hexdigest() != entry.response_sha256
            ):
                same = False
    return same


def parse_reports(
    summary: Mapping[str, Any],
    ndjson_lines: Iterable[str],
    filtered_headers: Sequence[str],
    secrets: Sequence[str],
    crashes: Iterable[Mapping[str, Any]] = (),
    own_requests: Iterable[str] = (),
) -> EngineReport:
    """The reports of one `st run` as an EngineReport, every credential removed. A failure
    keeps the crash file Schemathesis wrote for its case and check, if any, to replay it, and
    the position of its request in the journal."""
    replays = {
        (crash["case_id"], check["name"]): _replay_file(crash, filtered_headers, secrets)
        for crash in crashes
        for check in crash["sequence"][-1]["checks"]
    }
    violations: list[tuple[str, Violation]] = []
    # Each request with the case that sent it; None for an own check's.
    sent: list[tuple[str | None, Mapping[str, Any]]] = []
    dropped = 0
    requests = 0
    first_error = ""
    for line in ndjson_lines:
        event = json.loads(line)
        if "NonFatalError" in event and not first_error:
            first_error = str(event["NonFatalError"].get("value", {}).get("message", ""))
        finished = event.get("ScenarioFinished")
        if finished is None:
            continue
        recorder = finished["recorder"]
        interactions = recorder.get("interactions", {})
        requests += len(interactions)
        sent.extend(interactions.items())
        for case_id, checks in recorder.get("checks", {}).items():
            for check in checks:
                if check["status"] != "failure":
                    continue
                violation = _violation(recorder, case_id, check, filtered_headers, secrets)
                if violation is None:
                    dropped += 1
                    continue
                replay = replays.get((case_id, check["name"]))
                violations.append((case_id, violation.model_copy(update={"engine_replay": replay})))
    if summary.get("errors"):
        titles = "; ".join(str(error.get("title", "")) for error in summary["errors"])
        titles += f" (first: {headline(first_error)})" if first_error else ""
        raise EngineError(
            f"Schemathesis reported {len(summary['errors'])} errors: {blank(titles, secrets)}"
        )
    sent.extend((None, json.loads(line)) for line in own_requests)
    # An interaction is stamped when its response is in, before its checks run, so an own
    # check's requests come after the one it checked. One worker: no two are in flight.
    sent.sort(key=lambda item: item[1]["timestamp"])
    journal = _journal([one for _, one in sent], filtered_headers, secrets)
    positions = {case_id: at for at, (case_id, _) in enumerate(sent[: len(journal)], 1)}
    return EngineReport(
        engine_version=summary["schemathesis_version"],
        stop_reason=summary["stop_reason"],
        requests=requests,
        elapsed_s=summary["running_time"],
        violations=tuple(
            found.model_copy(update={"failed_at": positions.get(case_id)})
            for case_id, found in violations
        ),
        journal=journal,
        journal_truncated=len(journal) < len(sent),
        dropped=dropped,
    )


def _journal(
    interactions: Sequence[Mapping[str, Any]],
    filtered_headers: Sequence[str],
    secrets: Sequence[str],
) -> tuple[JournalEntry, ...]:
    entries: list[JournalEntry] = []
    size = 0
    for one in interactions:
        response = one.get("response")
        content = (response or {}).get("content") or {}
        entry = JournalEntry(
            sent_by=one.get("sent_by", "engine"),
            request=scrub(_request(one["request"]), filtered_headers, secrets),
            status_code=None if response is None else response["status_code"],
            response_sha256=None
            if response is None
            else hashlib.sha256(base64.b64decode(content.get("$base64", ""))).hexdigest(),
        )
        size += len(entry.request.url) + len(entry.request.body or b"")
        size += sum(len(name) + len(value) for name, value in entry.request.headers.items())
        if len(entries) == MAX_JOURNAL_REQUESTS or size > MAX_JOURNAL_BYTES:
            break
        entries.append(entry)
    return tuple(entries)


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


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
    # A failure without its requests, or whose request got no response (Schemathesis records
    # none when the request itself failed), cannot be replayed; the caller counts it.
    if any(step not in interactions for step in chain) or "response" not in interactions[case_id]:
        return None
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


def kept_reports(directory: Path, secrets: Sequence[str]) -> dict[ReportFormat, str]:
    """Ticket 303's junit report and pytest file, the secret blanked however it was quoted:
    raw in a curl line, XML-escaped in junit, a Python literal in pytest. Response bodies stay
    (ticket 309): the pytest tests assert on them."""
    quoted = {
        form
        for secret in secrets
        for form in (secret, escape(secret, {"'": "&apos;", '"': "&quot;"}), repr(secret)[1:-1])
    }
    ordered = sorted(quoted, key=len, reverse=True)
    return {
        report_format: blank(path.read_text(encoding="utf-8"), ordered)
        for report_format, pattern in REPORT_FILES.items()
        for path in sorted(directory.glob(pattern))[:1]
    }


def _replay_file(
    crash: Mapping[str, Any], filtered_headers: Sequence[str], secrets: Sequence[str]
) -> str:
    """The crash file as stored: no response body or header, no curl sample, each check's
    message cut to its headline, credential headers filtered and the secret blanked."""
    names = CREDENTIAL_HEADERS | {name.lower() for name in filtered_headers}

    def masked(headers: Mapping[str, Any]) -> dict[str, Any]:
        return {key: FILTERED if key.lower() in names else value for key, value in headers.items()}

    steps = [
        {
            **step,
            "headers": masked(step.get("headers", {})),
            "case_headers": masked(step.get("case_headers", {})),
            "response": {"status_code": step["response"]["status_code"], "headers": {}, "body": ""},
            "checks": [{**c, "message": headline(c.get("message", ""))} for c in step["checks"]],
        }
        for step in crash["sequence"]
    ]
    text = json.dumps({**crash, "sequence": steps, "code_sample": ""})
    # Blanked inside the JSON text, so a secret is found however it was quoted.
    return blank(text, [json.dumps(secret)[1:-1] for secret in secrets])


def _prepare(work: Path, document: str, settings: RunSettings) -> tuple[Path, Path]:
    # shortcut: a $ref to another file is not found beside this copy; pass the original path
    # to Schemathesis if a multi-file spec is needed.
    spec = work / ("openapi.json" if document.lstrip().startswith("{") else "openapi.yaml")
    spec.write_text(document, encoding="utf-8")
    config = work / "schemathesis.toml"
    config.write_text(_config(settings, work / "cache"), encoding="utf-8")
    return spec, config


def _call(
    command: list[str],
    work: Path,
    timeout: float | None,
    settings: RunSettings,
    extra_env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    credential = settings.auth_header_env
    passed = PASSED_ENV if credential is None else (*PASSED_ENV, credential)
    try:
        return subprocess.run(  # noqa: S603 - a fixed command; spec and URL are checked
            command,
            cwd=work,  # its cache and Hypothesis's folder stay in the temporary folder
            env={
                **{name: os.environ[name] for name in passed if name in os.environ},
                # A proxy from the system's settings would carry the requests off this machine.
                "NO_PROXY": "*",
                "no_proxy": "*",
                # ContractBreaker's own checks, for st run and st replay alike (ticket 305).
                **_own_checks(settings),
                **(extra_env or {}),
            },
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise EngineError(f"Schemathesis did not stop within {timeout} s.") from error


def _own_checks(settings: RunSettings) -> dict[str, str]:
    """The environment that loads the own checks; none for ticket 308's baseline."""
    if not settings.own_checks:
        return {}
    return {
        HOOKS_ENV: OWN_CHECKS,
        **({INVARIANT_ENV: settings.invariant} if settings.invariant else {}),
    }


def _cli(config: Path) -> list[str]:
    return [sys.executable, "-m", "schemathesis.cli", "--config-file", str(config)]


def _command(
    spec: str, base_url: str, settings: RunSettings, config: Path, reports: Path
) -> list[str]:
    command = [
        *_cli(config),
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
        "json,ndjson,junit,pytest",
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


def _config(settings: RunSettings, cache: Path) -> str:
    """The run's and the replay's own config. The credential is named, never written:
    Schemathesis reads it from the environment, so it is in no file, command line or process
    list. The cache, which holds the crash files, is in the temporary folder."""
    lines = ["max-redirects = 0"]  # ticket 310: a redirect could lead off this machine
    if settings.rate_per_s is not None:
        lines.append(f'rate-limit = "{max(1, round(settings.rate_per_s * 60))}/m"')
    lines += [
        "[cache]",
        f"directory = {json.dumps(cache.as_posix())}",
        # Off: it masks fields such as `author_id`, which replay must send; credentials are
        # filtered by this adapter instead.
        "[output.sanitization]",
        "enabled = false",
    ]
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
