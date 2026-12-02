import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import runner


class OutputTests(unittest.TestCase):
    def test_valid_object(self):
        value = {"n": 2}
        self.assertEqual(runner.parse_output(json.dumps(value))["output"], value)

    def test_invalid_json(self):
        for sample in ['{} trailing', '[]', '{"x": 1, "x": 2}', '{"x": NaN}', '{"x":1e999}']:
            with self.subTest(sample=sample):
                self.assertEqual(runner.parse_output(sample)["status"], "error")

    def test_missing_dataset_can_be_retried(self):
        self.assertEqual(runner.execute("print(1)", Path("missing-input-4827"))["status"],
                         "unavailable")


class IsolatedSubmissionTests(unittest.TestCase):
    def test_input_and_environment(self):
        code = """import json, os, pathlib, sys
p = pathlib.Path(sys.argv[1])
print(json.dumps({"text": p.read_text(), "siblings": sorted(i.name for i in p.parent.iterdir()),
                  "env": os.environ.get("NEVRON_TEST_PRIVATE"), "path": str(p)}))
"""
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "public.log"
            source.write_text("public test line", encoding="utf-8")
            (Path(folder) / "private-key.txt").write_text("unused test fixture", encoding="utf-8")
            with patch.dict(os.environ, {"NEVRON_RUNNER": "wasi", "NEVRON_TEST_PRIVATE": "private"}):
                result = runner.execute(code, source)
        self.assertEqual(result, {"status": "ok", "error": "", "output": {
            "text": "public test line", "siblings": ["SSH.log", "solution.py"],
            "env": None, "path": "/input/SSH.log",
        }})

    def test_crash_has_no_result(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "sample"
            source.touch()
            with patch.dict(os.environ, {"NEVRON_RUNNER": "wasi"}):
                result = runner.execute('raise ValueError("test failure")', source)
        self.assertEqual(result["status"], "error")
        self.assertIn("test failure", result["error"])
        self.assertIsNone(result["output"])


class DockerExitTests(unittest.TestCase):
    def test_guest_and_engine_exit_codes_are_distinct(self):
        # Emulate only the Docker CLI. Its actual entrypoint arguments, supervisor
        # and submitted test script run in separate local Python processes.
        popen = subprocess.Popen
        with tempfile.TemporaryDirectory() as folder:
            stage = Path(folder)
            (stage / "SSH.log").write_text("sample", encoding="utf-8")
            script = stage / "solution.py"

            def local_docker(command, **kwargs):
                if engine_exit is not None:
                    return popen([sys.executable, "-c", f"raise SystemExit({engine_exit})"], **kwargs)
                entry = command.index("--entrypoint")
                self.assertEqual(command[entry + 1], "python")
                args = [str(stage / arg[7:]) if arg.startswith("/input/") else arg
                        for arg in command[entry + 3:]]
                return popen([sys.executable, *args], **kwargs)

            with patch.object(runner.shutil, "which", return_value="docker"), \
                 patch.object(runner.subprocess, "Popen", side_effect=local_docker):
                engine_exit = None
                for number in (125, 126, 127):
                    with self.subTest(guest=number):
                        script.write_text(f"import os\nos._exit({number})", encoding="utf-8")
                        result = runner._docker(stage)
                        self.assertEqual(result["status"], "error")
                        self.assertIn(f"code {number}", result["error"])
                        self.assertIsNone(result["output"])
                        script.chmod(0o644)
                script.write_text("import json, pathlib, sys\nprint(json.dumps({'log': pathlib.Path(sys.argv[1]).read_text()}))",
                                  encoding="utf-8")
                self.assertEqual(runner._docker(stage), {"status": "ok", "output": {"log": "sample"}, "error": ""})
                for engine_exit in (125, 126, 127):
                    with self.subTest(engine=engine_exit):
                        self.assertEqual(runner._docker(stage)["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
