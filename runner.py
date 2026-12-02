"""Run an offline submission with access to its own script and input log."""

import functools
import hashlib
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
WASI_ARCHIVE = RUNTIME / "cpython-wasi-3.14.7.zip"
WASI_DIGEST = "2e064d3fb8172471d39d741348efa722349c40b96301f69968dff714999c584b"
OUTPUT_LIMIT = 32 * 1024 * 1024
DIAGNOSTIC_LIMIT = 12 * 1024
DEADLINE_SECONDS = 300

# Docker reserves 125–127 for launch failures. Keep its entrypoint separate
# from the submitted process so any exit code chosen by a submission is unambiguous.
DOCKER_SUPERVISOR = """\
import subprocess
import sys

try:
    code = subprocess.run([sys.executable, "-I", "-B", *sys.argv[1:]]).returncode
except OSError as error:
    print(f"Could not launch the Python interpreter: {error}", file=sys.stderr)
    sys.exit(125)
if code:
    print(f"Submission exited with code {code}.", file=sys.stderr)
    sys.exit(1)
"""


def _result(status, error="", output=None):
    return {"status": status, "error": error, "output": output}


def _distinct_keys(items):
    mapping = {}
    for key, value in items:
        if key in mapping:
            raise ValueError("a JSON object contains a duplicate key")
        mapping[key] = value
    return mapping


def _invalid_constant(value):
    raise ValueError(f"{value} is not a JSON number")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("a JSON number exceeds the finite numeric range")
    return number


def parse_output(raw):
    """Read exactly one JSON object; preserve the grader's field-level scoring."""
    try:
        value = json.loads(raw, object_pairs_hook=_distinct_keys, parse_constant=_invalid_constant,
                           parse_float=_finite_float)
        if not isinstance(value, dict):
            raise ValueError("the result must be a JSON object")
        return _result("ok", output=value)
    except (ValueError, TypeError, UnicodeError, RecursionError) as error:
        return _result("error", f"Invalid result JSON: {str(error)[:400]}")


def _stage_input(source, destination):
    # A read-only guest mount protects a hard-linked dataset from guest writes.
    try:
        os.link(source, destination)
    except OSError:
        shutil.copyfile(source, destination)


def execute(code_text, dataset_path):
    """Execute one hand-in. Infrastructure failures can be retried without grading."""
    source = Path(dataset_path)
    if not source.is_file():
        return _result("unavailable", "The input log is unavailable to the runner.")
    backend = os.environ.get("NEVRON_RUNNER", "wasi").strip().lower()
    if backend not in ("wasi", "docker"):
        return _result("unavailable", "NEVRON_RUNNER must be wasi or docker.")
    try:
        with tempfile.TemporaryDirectory(prefix="nevron-entry-") as folder:
            stage = Path(folder)
            (stage / "solution.py").write_text(code_text, encoding="utf-8")
            _stage_input(source.resolve(), stage / "SSH.log")
            if backend == "docker":
                return _docker(stage)
            return _wasi(stage)
    except (OSError, UnicodeError) as error:
        return _result("unavailable", f"Could not prepare the isolated input: {error}")


@functools.lru_cache(maxsize=1)
def _interpreter_dir():
    # Keep official runtime files outside the participant directory. A new
    # process compiles and executes each submission; only this extraction is reused.
    archive_digest = hashlib.sha256(WASI_ARCHIVE.read_bytes()).hexdigest()
    if archive_digest != WASI_DIGEST:
        raise ValueError("The bundled CPython archive failed its checksum.")
    temporary = tempfile.TemporaryDirectory(prefix="nevron-cpython-")
    try:
        with zipfile.ZipFile(WASI_ARCHIVE) as package:
            package.extractall(temporary.name)
    except BaseException:
        temporary.cleanup()
        raise
    return temporary


def _wasi(stage):
    try:
        runtime_dir = _interpreter_dir().name
        finished = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--wasi-worker",
             runtime_dir, str(stage)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=DEADLINE_SECONDS, check=False,
        )
        if finished.returncode:
            details = finished.stderr.decode("utf-8", "replace")[-900:]
            return _result("unavailable", f"The isolated runner stopped unexpectedly. {details}")
        return json.loads(finished.stdout)
    except subprocess.TimeoutExpired:
        return _result("error", f"The isolated submission exceeded {DEADLINE_SECONDS} seconds.")
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        return _result("unavailable", f"The bundled interpreter could not start: {error}")


class _CapturedStream:
    def __init__(self, limit):
        self.data = bytearray()
        self.limit = limit
        self.exceeded = False

    def write(self, data):
        room = self.limit - len(self.data)
        self.data.extend(data[:room])
        if len(data) > room:
            self.exceeded = True
        return len(data)


def _wasi_worker(runtime_dir, stage):
    if sys.platform == "win32" and platform.machine().lower() in {"amd64", "x86_64"}:
        sys.path.insert(0, str(RUNTIME / "win64"))
    try:
        import wasmtime
        from importlib.metadata import version
        if version("wasmtime") != "51.0.0":
            return _result("unavailable", "Install wasmtime==51.0.0 in this Python environment.")
        engine = wasmtime.Engine()
        module = wasmtime.Module.from_file(engine, str(runtime_dir / "python.wasm"))
        store = wasmtime.Store(engine)
        store.set_limits(memory_size=768 * 1024 * 1024, instances=2)
        wasi = wasmtime.WasiConfig()
        wasi.argv = ["python", "-B", "-s", "/input/solution.py", "/input/SSH.log"]
        wasi.env = [("PYTHONHOME", "/runtime"), ("PYTHONUTF8", "1"), ("PYTHONHASHSEED", "0")]
        wasi.preopen_dir(str(runtime_dir / "lib"), "/runtime/lib", fs_mutable=False)
        wasi.preopen_dir(str(stage), "/input", fs_mutable=False)
        stdout = _CapturedStream(OUTPUT_LIMIT)
        stderr = _CapturedStream(DIAGNOSTIC_LIMIT)
        wasi.stdout_custom = stdout.write
        wasi.stderr_custom = stderr.write
        store.set_wasi(wasi)
        linker = wasmtime.Linker(engine)
        linker.define_wasi()
        instance = linker.instantiate(store, module)
    except Exception as error:
        return _result("unavailable", f"Could not initialize the Python sandbox: {error}")

    try:
        instance.exports(store)["_start"](store)
    except wasmtime.ExitTrap as error:
        if error.code:
            details = stderr.data.decode("utf-8", "replace").strip()
            optional_packages = ("pandas", "numpy", "matplotlib")
            if any(f"ModuleNotFoundError: No module named '{name}'" in details
                   for name in optional_packages):
                return _result("unavailable",
                               "This submission uses a scientific package provided by the Docker "
                               "runner. Select that environment and retry.\n" + details)
            return _result("error", details or f"Python exited with code {error.code}.")
    except wasmtime.WasmtimeError as error:
        return _result("error", f"The isolated submission stopped: {str(error)[:1000]}")
    except wasmtime.Trap as error:
        return _result("error", f"The isolated submission stopped: {str(error)[:1000]}")
    if stdout.exceeded:
        return _result("error", "The result exceeded the 32 MiB output limit.")
    return parse_output(stdout.data)


def _docker(stage):
    executable = shutil.which("docker")
    if not executable:
        return _result("unavailable", "Docker was selected but its executable is unavailable.")
    image = os.environ.get("NEVRON_DOCKER_IMAGE", "elementary-nevron-python:1")
    container = "nevron-" + uuid.uuid4().hex
    if "," in str(stage):
        return _result("unavailable", "Docker needs a temporary directory without commas in its path.")
    command = [
        executable, "run", "--pull=never", "--rm", "--name", container,
        "--network", "none", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--user", "65534:65534",
        "--memory", "1g", "--memory-swap", "1g", "--cpus", "1",
        "--pids-limit", "64", "--log-driver", "none",
        "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=32m",
        "--mount", f"type=bind,source={stage},target=/input,readonly",
        "--workdir", "/input", "--env", "OPENBLAS_NUM_THREADS=1",
        "--entrypoint", "python", image, "-I", "-B", "-S", "-c", DOCKER_SUPERVISOR,
        "/input/solution.py", "/input/SSH.log",
    ]
    stdout = _CapturedStream(OUTPUT_LIMIT)
    stderr = _CapturedStream(DIAGNOSTIC_LIMIT)
    # The non-root container user must be able to traverse this one temporary
    # folder. The Windows backend uses Docker Desktop's bind-mount permissions.
    if os.name != "nt":
        stage.chmod(0o755)
        # Copy, rather than chmod, a privately permissioned hard-linked source.
        log = stage / "SSH.log"
        if not log.stat().st_mode & 0o004:
            replacement = stage / "readable.log"
            shutil.copyfile(log, replacement)
            replacement.chmod(0o444)
            replacement.replace(log)
        (stage / "solution.py").chmod(0o444)

    def drain(pipe, capture):
        with pipe:
            while True:
                data = pipe.read(65536)
                if not data:
                    break
                capture.write(data)

    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as process:
        readers = [threading.Thread(target=drain, args=pair, daemon=True) for pair in
                   ((process.stdout, stdout), (process.stderr, stderr))]
        for reader in readers:
            reader.start()
        try:
            process.wait(timeout=DEADLINE_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            try:
                subprocess.run([executable, "rm", "--force", container], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
            except (OSError, subprocess.TimeoutExpired):
                pass
            return _result("error", f"The isolated submission exceeded {DEADLINE_SECONDS} seconds.")
        finally:
            for reader in readers:
                reader.join(timeout=2)
    if process.returncode:
        message = stderr.data.decode("utf-8", "replace").strip()
        status = "unavailable" if process.returncode in (125, 126, 127) else "error"
        return _result(status, message or f"Container exited with code {process.returncode}.")
    if stdout.exceeded:
        return _result("error", "The result exceeded the 32 MiB output limit.")
    return parse_output(stdout.data)


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--wasi-worker":
    response = _wasi_worker(Path(sys.argv[2]), Path(sys.argv[3]))
    sys.stdout.buffer.write(json.dumps(response, ensure_ascii=True, allow_nan=False).encode("utf-8"))
