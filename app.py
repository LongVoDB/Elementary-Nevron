"""Launch the local Elementary Nevron trial desk with python app.py."""

import argparse
import hashlib
import json
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import webbrowser
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import dependencies
from comparison import plotly_javascript, prepare_dashboard
from experiment import Experiment, TrialError

ROOT = Path(__file__).resolve().parent
DATA_SHA = "89eee9e36c182722f9fadc6e5617a4818ffc66109e7e222b8f9e8b78fc3aa2f3"
STATIC = {"/": ("index.html","text/html"), "/app.js": ("app.js","application/javascript"),
          "/styles.css": ("styles.css","text/css"), "/results.js": ("results.js","application/javascript")}
INSTRUCTION_FILES = {
    "/instructions.txt": "Master AI Instructions.txt",
    "/human-instructions.txt": "Human Participant Instructions.txt",
}


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as src:
        for block in iter(lambda: src.read(1024*1024), b""):
            h.update(block)
    return h.hexdigest()


def get_dataset(folder, supplied=None):
    target = Path(supplied).resolve() if supplied else folder / "SSH.log"
    if target.is_file() and digest(target) == DATA_SHA:
        return target
    if supplied:
        raise ValueError("Select the original full SSH.log. The chosen file did not match its checksum.")
    archive = ROOT / "data" / "SSH.tar.gz"
    with tarfile.open(archive, "r:gz") as package:
        entries = [m for m in package if m.isfile() and Path(m.name).name == "SSH.log"]
        if len(entries) != 1 or entries[0].size != 73417506:
            raise ValueError("The data archive does not contain the expected full SSH.log.")
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as out:
            temp = Path(out.name)
            with package.extractfile(entries[0]) as reader:
                shutil.copyfileobj(reader, out)
        try:
            if digest(temp) != DATA_SHA:
                raise ValueError("The bundled SSH log failed verification.")
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
    return target


class TrialServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, port, experiment):
        self.experiment = experiment
        super().__init__(("127.0.0.1",port), Handler)
        self.authorities = {f"127.0.0.1:{self.server_port}", f"localhost:{self.server_port}"}
        self.grade_thread = None


@lru_cache(maxsize=1)
def chart_library():
    return plotly_javascript().encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def reply(self, data, mime="application/json", status=200, filename=None):
        if mime == "application/json":
            data = json.dumps(data, allow_nan=False, separators=(",",":")).encode()
        elif isinstance(data,str):
            data = data.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        if filename:
            self.send_header("Content-Disposition", 'attachment; filename="' + filename + '"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.handle_action(False)

    def do_POST(self):
        self.handle_action(True)

    def handle_action(self, writing):
        try:
            if self.headers.get("Host") not in self.server.authorities:
                raise TrialError("Use the local address printed by this program.",403)
            url = urlsplit(self.path).path
            if writing:
                origin = self.headers.get("Origin")
                if origin and origin != "http://" + self.headers["Host"]:
                    raise TrialError("Open the local trial desk to make changes.",403)
                if self.headers.get_content_type() != "application/json":
                    raise TrialError("Send JSON from the trial desk.",415)
                length = int(self.headers.get("Content-Length","0"))
                if not 0 < length <= 12000000:
                    raise TrialError("Invalid request size.",413)
                values = json.loads(self.rfile.read(length))
                if not isinstance(values,dict):
                    raise TrialError("Expected a JSON object.")
                self.write_action(url,values)
            else:
                self.read_action(url)
        except TrialError as err:
            self.reply({"error":str(err)},status=err.status)
        except (ValueError, TypeError, KeyError) as err:
            self.reply({"error":f"Invalid input: {err}"},status=400)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as err:
            print(f"Trial desk error: {err}", file=sys.stderr)
            self.reply({"error":"The operation could not finish. See the program window for details."},status=500)

    def read_action(self, url):
        exp = self.server.experiment
        if url in STATIC:
            file, mime = STATIC[url]
            self.reply((ROOT / file).read_bytes(), mime)
        elif url in INSTRUCTION_FILES:
            filename = INSTRUCTION_FILES[url]
            self.reply((ROOT / filename).read_bytes(), "text/plain", filename=filename)
        elif url == "/plotly.js":
            self.reply(chart_library(),"application/javascript")
        elif url == "/dataset":
            self.reply(exp.dataset.read_bytes(),"application/octet-stream",filename="SSH.log")
        elif url == "/api/state":
            self.reply(exp.state())
        elif url == "/api/results":
            self.reply(prepare_dashboard(exp.results()))
        elif url == "/trial_times.csv":
            self.reply(exp.csv(), "text/csv",filename="trial_times.csv")
        elif url == "/api/demo":
            if exp.state()["phase"] not in ("empty","graded"):
                raise TrialError("Test-run results are hidden while a trial is in progress.", 403)
            demo = ROOT / "test_run" / "results.json"
            if not demo.is_file():
                raise TrialError("No recorded test run is included in this copy.",404)
            self.reply(prepare_dashboard(json.loads(demo.read_text(encoding="utf-8"))))
        else:
            raise TrialError("Page not found.",404)

    def write_action(self,url,p):
        exp = self.server.experiment
        if url == "/api/new":
            exp.new(p.get("ai_count"),p.get("human"))
        elif url == "/api/submit":
            exp.submit(p.get("id"),p.get("label"),p.get("methodology"),p.get("code"),p.get("work_seconds"))
        elif url == "/api/clear":
            exp.clear()
        elif url == "/api/reset":
            exp.archive()
        elif url in ("/api/grade","/api/replay"):
            if url == "/api/replay":
                demo = ROOT / "test_run" / "results.json"
                if not demo.is_file():
                    raise TrialError("No recorded submissions are available.",404)
                entries = json.loads(demo.read_text(encoding="utf-8"))["participants"]
                tid = exp.new(len(entries),"none",recorded=entries)
            else:
                tid = exp.lock()
            worker = threading.Thread(target=exp.run,args=(tid,),daemon=False)
            self.server.grade_thread = worker
            worker.start()
        elif url == "/api/audit":
            self.reply(prepare_dashboard(exp.results(audit=True)))
            return
        elif url == "/api/exit":
            if exp.state()["phase"] == "grading":
                raise TrialError("Wait until the current grading run finishes.",409)
            self.reply({"message":"Program closed. Your trial is saved."})
            threading.Thread(target=self.server.shutdown,daemon=True).start()
            return
        else:
            raise TrialError("Action not found.",404)
        self.reply(exp.state())


def lock_workspace(folder):
    lock = (folder / "app.lock").open("a+b")
    lock.seek(0)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise SystemExit("This trial folder is already open. Use its existing window or choose another --state-dir.")
    return lock


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--state-dir",type=Path,default=ROOT/".local",help="private trial storage")
    cli.add_argument("--dataset",type=Path,help="use an existing unmodified full SSH.log")
    cli.add_argument("--port",type=int,default=0)
    cli.add_argument("--no-browser",action="store_true")
    args = cli.parse_args()
    args.state_dir.mkdir(parents=True,exist_ok=True)
    with lock_workspace(args.state_dir):
        exp = Experiment(args.state_dir,get_dataset(args.state_dir,args.dataset))
        exp.recover()
        with TrialServer(args.port,exp) as server:
            url = f"http://127.0.0.1:{server.server_port}/"
            print("Elementary Nevron is open at " + url, flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            if server.grade_thread:
                server.grade_thread.join()


if __name__ == "__main__":
    main()
