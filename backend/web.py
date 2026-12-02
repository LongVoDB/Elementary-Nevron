"""Serve the signed-in trial workspace and isolate each user's saved runs."""

from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from flask import Flask, Response, g, jsonify, request, send_file
from werkzeug.exceptions import HTTPException

from app import FRONTEND, INSTRUCTION_FILES, ROOT, STATIC, chart_library, get_dataset
from backend.profiles import ProfileError
from experiment import Experiment, TrialError
from trial_api import HISTORY_ROUTE, read_trial, write_trial


@lru_cache(maxsize=1)
def shared_dataset():
    # Keep one verified, read-only source log per worker, outside all user databases.
    folder = TemporaryDirectory(prefix="nev-host-log-")
    return folder, get_dataset(Path(folder.name))


def create_workspace(*, profiles, identity, public_url, login_endpoints, dataset=None):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 5_500_000
    identity.install(app)

    @app.before_request
    def authenticate():
        if request.endpoint in login_endpoints:
            return None
        if request.method in ("GET", "HEAD") and request.path == "/styles.css":
            return send_file(FRONTEND / "styles.css", mimetype="text/css")
        try:
            user = identity.verify(request.headers)
        except ProfileError as error:
            if error.status == 401 and request.method in ("GET", "HEAD") and request.path == "/":
                return send_file(FRONTEND / "login.html", mimetype="text/html")
            raise
        g.user = user
        if request.method == "POST":
            if request.headers.get("Origin") != public_url:
                raise TrialError("Open the hosted workspace to make changes.", 403)
            if not request.is_json:
                raise TrialError("Send JSON from the trial workspace.", 415)

    @app.after_request
    def protect_response(response):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
        response.headers["Content-Security-Policy"] = "base-uri 'none'; object-src 'none'; frame-ancestors 'none'"
        return response

    @app.errorhandler(TrialError)
    @app.errorhandler(ProfileError)
    def trial_error(error):
        return jsonify(error=str(error)), error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    @app.route("/", methods=["GET"])
    @app.route("/<path:resource>", methods=["GET", "POST"])
    def workspace(resource=""):
        path = "/" + resource
        posting = request.method == "POST"
        if not posting:
            if path in STATIC:
                filename, mime = STATIC[path]
                return send_file(FRONTEND / filename, mimetype=mime)
            if path in INSTRUCTION_FILES:
                return send_file(ROOT / INSTRUCTION_FILES[path], mimetype="text/plain", as_attachment=True)
            if path == "/plotly.js":
                return Response(chart_library(), mimetype="application/javascript")
            if path == "/dataset":
                def chunks():
                    with Path(dataset or shared_dataset()[1]).open("rb") as source:
                        yield from iter(lambda: source.read(256 * 1024), b"")
                # Stream the full 73 MB log instead of building a buffered HTTP/1 response.
                return Response(chunks(), mimetype="application/octet-stream",
                                headers={"Content-Disposition": 'attachment; filename="SSH.log"'})

        if not (path.startswith("/api/") or path == "/trial_times.csv") or path == "/api/exit":
            raise TrialError("Page not found.", 404)
        data = request.get_json() if posting else None
        if posting and not isinstance(data, dict):
            raise TrialError("Expected a JSON object.", 400)

        history = HISTORY_ROUTE.fullmatch(path)
        audit = path == "/api/audit" or (history and history[2] == "audit")
        with profiles.workspace(g.user.subject, write=bool(posting and not audit)) as folder:
            exp = Experiment(folder, dataset or shared_dataset()[1])
            if path == "/api/grade-step" and posting:
                tid = data.get("trial_id")
                if type(tid) is not int or tid < 1:
                    raise TrialError("Choose a valid trial.", 400)
                # Complete and checkpoint one submission during the active HTTP request.
                exp.grade_step(tid)
                result = exp.state()
            elif posting:
                result = write_trial(exp, path, data)
            else:
                result = read_trial(exp, path)
        if isinstance(result, str):
            return Response(result, mimetype="text/csv",
                            headers={"Content-Disposition": 'attachment; filename="trial_times.csv"'})
        if "phase" in result:
            result["profile"] = {"email": g.user.email}
        return jsonify(result)

    return app
