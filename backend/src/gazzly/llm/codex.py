import asyncio
import fcntl
import json
import logging
import os
import signal
import tempfile
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ValidationError

from gazzly.exceptions import CodexError, CodexTimeoutError

TIMEOUT = 420
ATTEMPTS = 2
PASSED_VARIABLES = ("PATH", "HOME", "CODEX_HOME")

logger = logging.getLogger(__name__)


class LanguageModel(Protocol):
    async def ask[T: BaseModel](self, prompt: str, answer: type[T]) -> T: ...


def strict_schema(model: type[BaseModel]) -> dict[str, object]:
    schema = model.model_json_schema()
    for part in [schema, *schema.get("$defs", {}).values()]:
        if part.get("type") == "object":
            part["additionalProperties"] = False
            part["required"] = list(part.get("properties", {}))
    return schema


def read_events(output: bytes) -> tuple[dict[str, int], str]:
    usage: dict[str, int] = {}
    problem = ""
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "turn.completed":
            usage = event.get("usage", {})
        elif event.get("type") in {"turn.failed", "error"}:
            problem = str(event.get("message") or event.get("error"))[:300]
    return usage, problem


class CodexClient:
    def __init__(self, model: str, effort: str, binary: str = "codex", limit: float = TIMEOUT) -> None:
        self._model = model
        self._effort = effort
        self._binary = binary
        self._limit = limit
        self._turn = asyncio.Lock()
        self.calls = 0

    async def ask[T: BaseModel](self, prompt: str, answer: type[T]) -> T:
        problem: Exception | None = None
        for _ in range(ATTEMPTS):
            try:
                return answer.model_validate_json(await self._run(prompt, answer))
            except CodexTimeoutError as err:
                problem = err
                break
            except (CodexError, OSError, ValidationError) as err:
                logger.warning("Codex call failed: %s", str(err)[:300])
                problem = err
        raise CodexError(f"Codex gave no usable answer for {answer.__name__}") from problem

    @asynccontextmanager
    async def _exclusive(self) -> AsyncGenerator[None]:
        path = Path(os.environ.get("CODEX_HOME", tempfile.gettempdir())) / "gazzly.lock"
        async with self._turn:
            with path.open("w") as lock:
                await asyncio.to_thread(fcntl.flock, lock, fcntl.LOCK_EX)
                yield

    async def _run(self, prompt: str, answer: type[BaseModel]) -> str:
        async with self._exclusive():
            with tempfile.TemporaryDirectory() as folder:
                started = time.monotonic()
                files = Path(folder)
                workspace = files / "workspace"
                workspace.mkdir()
                schema, result = files / "schema.json", files / "answer.json"
                schema.write_text(json.dumps(strict_schema(answer)))
                self.calls += 1
                output = await self._execute(prompt, workspace, schema, result)
                usage, problem = read_events(output)
                logger.info(
                    "Codex %s: %.0fs, %s input and %s output tokens",
                    answer.__name__,
                    time.monotonic() - started,
                    usage.get("input_tokens"),
                    usage.get("output_tokens"),
                )
                if not result.exists() or not (text := result.read_text()).strip():
                    raise CodexError(problem or "Codex returned nothing")
                return text

    async def _execute(self, prompt: str, workspace: Path, schema: Path, result: Path) -> bytes:
        process = await asyncio.create_subprocess_exec(
            self._binary,
            "exec",
            "--model",
            self._model,
            "--effort",
            self._effort,
            "--ephemeral",
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "--ignore-user-config",
            "--web-search",
            "disabled",
            "--disable",
            "shell_tool",
            "--output-schema",
            str(schema),
            "--output-last-message",
            str(result),
            "--json",
            "-",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=workspace,
            env={name: os.environ[name] for name in PASSED_VARIABLES if name in os.environ},
            start_new_session=True,
        )
        try:
            async with asyncio.timeout(self._limit):
                output, errors = await process.communicate(prompt.encode())
        except TimeoutError as err:
            raise CodexTimeoutError(f"Codex did not answer in {self._limit:.0f} seconds") from err
        finally:
            if process.returncode is None:
                os.killpg(process.pid, signal.SIGKILL)
                await process.wait()
        if process.returncode:
            _, problem = read_events(output)
            raise CodexError(problem or errors.decode(errors="replace")[-300:] or "Codex failed")
        return output
