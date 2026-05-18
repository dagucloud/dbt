#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


DEFAULT_COMMAND = "build"
DEFAULT_REQUIREMENTS = ["dbt-core"]
DEFAULT_PYTHON_VERSION = "3.13.9"
DEFAULT_TIMEOUT_SECONDS = 3600
MAX_TIMEOUT_SECONDS = 86400

ALLOWED_COMMANDS = {
    ("build",),
    ("clean",),
    ("compile",),
    ("debug",),
    ("deps",),
    ("docs", "generate"),
    ("list",),
    ("ls",),
    ("parse",),
    ("run",),
    ("run-operation",),
    ("seed",),
    ("show",),
    ("snapshot",),
    ("source", "freshness"),
    ("test",),
}


class InputError(ValueError):
    pass


def parse_params() -> dict[str, Any]:
    raw = os.environ.get("DAG_PARAMS_JSON")
    if not raw:
        raise InputError("DAG_PARAMS_JSON is required")

    try:
        params = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InputError(f"DAG_PARAMS_JSON must be valid JSON: {exc}") from exc

    if not isinstance(params, dict):
        raise InputError("DAG_PARAMS_JSON must be a JSON object")
    return params


def string_value(params: dict[str, Any], name: str, default: str | None = None) -> str | None:
    value = params.get(name, default)
    if value is None or value == "":
        return default
    if not isinstance(value, str):
        raise InputError(f"{name} must be a string")
    return value


def required_string(params: dict[str, Any], name: str) -> str:
    value = string_value(params, name)
    if not value:
        raise InputError(f"{name} is required")
    return value


def bool_value(params: dict[str, Any], name: str) -> bool:
    value = params.get(name, False)
    if not isinstance(value, bool):
        raise InputError(f"{name} must be a boolean")
    return value


def int_value(params: dict[str, Any], name: str, default: int, minimum: int, maximum: int) -> int:
    value = params.get(name, default)
    if not isinstance(value, int) or isinstance(value, bool):
        raise InputError(f"{name} must be an integer")
    if value < minimum or value > maximum:
        raise InputError(f"{name} must be between {minimum} and {maximum}")
    return value


def string_list(params: dict[str, Any], name: str, default: list[str] | None = None) -> list[str]:
    value = params.get(name, default or [])
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list):
        raise InputError(f"{name} must be a list of strings")

    result: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise InputError(f"{name}[{index}] must be a string")
        if item:
            result.append(item)
    return result


def object_env(params: dict[str, Any]) -> dict[str, str]:
    value = params.get("env")
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise InputError("env must be an object of string values")

    result: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or key == "":
            raise InputError("env contains an empty key")
        if not isinstance(item, str):
            raise InputError(f"env.{key} must be a string")
        result[key] = item
    return result


def resolve_command(params: dict[str, Any]) -> list[str]:
    command = string_value(params, "command", DEFAULT_COMMAND) or DEFAULT_COMMAND
    try:
        tokens = shlex.split(command)
    except ValueError as exc:
        raise InputError(f"command is invalid: {exc}") from exc

    if tuple(tokens) not in ALLOWED_COMMANDS:
        allowed = ", ".join(" ".join(item) for item in sorted(ALLOWED_COMMANDS))
        raise InputError(f"unsupported command {command!r}; allowed commands: {allowed}")
    return tokens


def default_run_path(kind: str) -> str:
    work_dir = os.environ.get("DAG_RUN_WORK_DIR")
    if work_dir:
        return str(Path(work_dir) / f"dbt-{kind}")
    return f"dbt-{kind}"


def append_option(args: list[str], flag: str, value: str | None) -> None:
    if value:
        args.extend([flag, value])


def build_dbt_command(params: dict[str, Any]) -> tuple[list[str], str, str]:
    requirements = string_list(params, "requirements", DEFAULT_REQUIREMENTS)
    python_version = string_value(params, "pythonVersion", DEFAULT_PYTHON_VERSION) or DEFAULT_PYTHON_VERSION
    project_dir = required_string(params, "projectDir")
    target_path = string_value(params, "targetPath") or default_run_path("target")
    log_path = string_value(params, "logPath") or default_run_path("logs")

    command = [
        "uv",
        "run",
        "--isolated",
        "--python",
        python_version,
    ]
    for requirement in requirements:
        command.extend(["--with", requirement])

    dbt_args = ["dbt", *resolve_command(params)]
    append_option(dbt_args, "--project-dir", project_dir)
    append_option(dbt_args, "--profiles-dir", string_value(params, "profilesDir"))
    append_option(dbt_args, "--profile", string_value(params, "profile"))
    append_option(dbt_args, "--target", string_value(params, "target"))
    append_option(dbt_args, "--selector", string_value(params, "selector"))
    append_option(dbt_args, "--state", string_value(params, "state"))
    append_option(dbt_args, "--target-path", target_path)
    append_option(dbt_args, "--log-path", log_path)

    for item in string_list(params, "select"):
        append_option(dbt_args, "--select", item)
    for item in string_list(params, "exclude"):
        append_option(dbt_args, "--exclude", item)

    if "vars" in params and params["vars"] is not None:
        vars_value = params["vars"]
        if isinstance(vars_value, str):
            encoded_vars = vars_value
        else:
            encoded_vars = json.dumps(vars_value, separators=(",", ":"))
        append_option(dbt_args, "--vars", encoded_vars)

    if "threads" in params and params["threads"] is not None:
        threads = int_value(params, "threads", 1, 1, 1024)
        append_option(dbt_args, "--threads", str(threads))

    if bool_value(params, "fullRefresh"):
        dbt_args.append("--full-refresh")
    if bool_value(params, "failFast"):
        dbt_args.append("--fail-fast")
    if bool_value(params, "warnError"):
        dbt_args.append("--warn-error")
    if bool_value(params, "defer"):
        dbt_args.append("--defer")
    if bool_value(params, "quiet"):
        dbt_args.append("--quiet")

    dbt_args.extend(string_list(params, "args"))
    return [*command, *dbt_args], target_path, log_path


def artifact_path(target_path: str, filename: str) -> str | None:
    path = Path(target_path) / filename
    if path.exists():
        return str(path)
    return None


def run_command(command: list[str], params: dict[str, Any]) -> tuple[int, str, str, int]:
    env = os.environ.copy()
    env.update(object_env(params))
    timeout_seconds = int_value(
        params,
        "timeoutSeconds",
        DEFAULT_TIMEOUT_SECONDS,
        1,
        MAX_TIMEOUT_SECONDS,
    )

    started = time.monotonic_ns()
    try:
        completed = subprocess.run(
            command,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_seconds,
            check=False,
        )
        stdout = completed.stdout or ""
        stderr = completed.stderr or ""
        if stdout:
            sys.stderr.write(stdout)
        if stderr:
            sys.stderr.write(stderr)
        duration_ms = (time.monotonic_ns() - started) // 1_000_000
        return completed.returncode, stdout, stderr, duration_ms
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode(errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode(errors="replace")
        message = f"dbt command timed out after {timeout_seconds}s"
        sys.stderr.write(f"{stdout}{stderr}{message}\n")
        duration_ms = (time.monotonic_ns() - started) // 1_000_000
        return 124, stdout, f"{stderr}{message}\n", duration_ms


def write_output(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def failure_payload(message: str) -> dict[str, Any]:
    return {
        "ok": False,
        "exitCode": 2,
        "command": [],
        "stdout": "",
        "stderr": message,
        "durationMs": 0,
        "targetPath": "",
        "logPath": "",
        "error": {"message": message},
    }


def main() -> int:
    try:
        params = parse_params()
        command, target_path, log_path = build_dbt_command(params)
        exit_code, stdout, stderr, duration_ms = run_command(command, params)
        payload: dict[str, Any] = {
            "ok": exit_code == 0,
            "exitCode": exit_code,
            "command": command,
            "stdout": stdout,
            "stderr": stderr,
            "durationMs": duration_ms,
            "targetPath": target_path,
            "logPath": log_path,
        }
        for field, filename in (
            ("manifestPath", "manifest.json"),
            ("runResultsPath", "run_results.json"),
            ("catalogPath", "catalog.json"),
            ("sourcesPath", "sources.json"),
        ):
            path = artifact_path(target_path, filename)
            if path:
                payload[field] = path
        write_output(payload)
        return exit_code
    except Exception as exc:
        message = str(exc)
        sys.stderr.write(f"{message}\n")
        write_output(failure_payload(message))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
