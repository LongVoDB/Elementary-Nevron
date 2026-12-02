"""Check the complete browser login contract with a locally signed Cognito-style ID token."""

import base64
import hashlib
import time
import unittest
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

HOST = "https://trial.example.test"
COGNITO = "https://pool.auth.us-east-1.amazoncognito.com"
ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_example"
EMAIL = "student@example.test"
CLIENT_ID = "exampleclient"


@unittest.skipUnless(all(find_spec(pkg) for pkg in ("jwt", "cryptography", "requests", "flask")),
                     "Install the AWS hosting dependencies to exercise Cognito sign-in.")
class CognitoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cryptography.hazmat.primitives.asymmetric import rsa
        cls.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        from flask import Flask, jsonify, request
        from backend.aws_login import CognitoLogin
        from backend.profiles import ProfileError

        self.login = CognitoLogin(COGNITO, CLIENT_ID, ISSUER, HOST)
        self.login.keys = Mock()
        self.login.keys.get_signing_keys.return_value = [SimpleNamespace(key_id="pool-key-1", key=self.private.public_key())]
        app = Flask(__name__)
        self.login.install(app)
        @app.get("/me")
        def me():
            identity = self.login.verify(request.headers)
            return jsonify(email=identity.email, sub=identity.subject)
        app.register_error_handler(ProfileError, lambda error: (str(error), error.status))
        self.client = app.test_client()

    def signed(self, nonce="initial", **changes):
        import jwt
        now = int(time.time())
        claims = {"sub": "person-1", "email": EMAIL, "email_verified": True, "aud": CLIENT_ID,
                  "iss": ISSUER, "exp": now + 3600, "iat": now, "token_use": "id", "nonce": nonce}
        claims.update(changes)
        return jwt.encode(claims, self.private, algorithm="RS256", headers={"kid": "pool-key-1"})

    def begin(self, *, signup=False, query=None):
        response = self.client.get("/auth/signup" if signup else "/auth/login", base_url=HOST,
                                   query_string=query)
        url = urlsplit(response.location)
        expected = "/signup" if signup else "/oauth2/authorize"
        self.assertEqual(url.scheme + "://" + url.netloc + url.path, COGNITO + expected)
        return {k: v[0] for k, v in parse_qs(url.query).items()}

    def complete(self, params, token):
        with patch("backend.aws_login.requests.post") as post:
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"id_token": token, "refresh_token": "not-stored"}
            res = self.client.get("/auth/callback", base_url=HOST,
                                  query_string={"code": "single-use-code", "state": params["state"]})
        return res, post

    def test_login_session_and_logout(self):
        from backend.aws_login import SESSION, TRANSACTION
        params = self.begin()
        self.assertEqual(params["scope"], "openid email")
        self.assertEqual(params["response_type"], "code")
        self.assertEqual(params["code_challenge_method"], "S256")
        self.assertEqual(params["redirect_uri"], HOST + "/auth/callback")
        self.assertNotEqual(params["state"], params["nonce"])
        result, exchange = self.complete(params, self.signed(nonce=params["nonce"]))
        self.assertEqual(result.location, HOST + "/")
        self.assertEqual(result.status_code, 303)
        self.assertEqual(exchange.call_args.args, (COGNITO + "/oauth2/token",))
        form = exchange.call_args.kwargs["data"]
        self.assertEqual(form["redirect_uri"], HOST + "/auth/callback")
        challenge = hashlib.sha256(form["code_verifier"].encode()).digest()
        self.assertEqual(base64.urlsafe_b64encode(challenge).decode().rstrip("="), params["code_challenge"])
        cookie = self.client.get_cookie(SESSION, domain="trial.example.test")
        self.assertTrue(cookie.secure and cookie.http_only and cookie.origin_only)
        self.assertEqual(cookie.same_site, "Lax")
        self.assertLessEqual(cookie.max_age, 3600)
        self.assertIsNone(self.client.get_cookie(TRANSACTION, domain="trial.example.test"))
        self.assertEqual(self.client.get("/me", base_url=HOST).json, {"email": EMAIL, "sub": "person-1"})
        repeated = self.client.get("/auth/callback", query_string={"code": "same", "state": params["state"]},
                                   base_url=HOST)
        self.assertEqual(repeated.status_code, 401)
        self.assertEqual(self.client.get("/auth/logout", base_url=HOST).status_code, 200)
        for origin in (None, "null", "https://other.example"):
            with self.subTest(origin=origin):
                headers = {} if origin is None else {"Origin": origin}
                denied = self.client.post("/auth/logout", base_url=HOST, headers=headers)
                self.assertEqual(denied.status_code, 403)
                self.assertEqual(self.client.get("/me", base_url=HOST).status_code, 200)
        out = self.client.post("/auth/logout", base_url=HOST, headers={"Origin": HOST})
        self.assertEqual(out.status_code, 303)
        parts = urlsplit(out.location)
        self.assertEqual(parts.netloc, urlsplit(COGNITO).netloc)
        self.assertEqual(parse_qs(parts.query)["logout_uri"], [HOST + "/"])
        self.assertEqual(self.client.get("/me", base_url=HOST).status_code, 401)

    def test_hosted_logout_form_preserves_its_origin_for_confirmation(self):
        from backend.aws_login import LOGIN_ENDPOINTS
        from backend.web import create_workspace

        app = create_workspace(profiles=Mock(), identity=self.login, public_url=HOST,
                               login_endpoints=LOGIN_ENDPOINTS)
        client = app.test_client()
        form = client.get("/auth/logout", base_url=HOST)
        self.assertEqual(form.status_code, 200)
        self.assertEqual(form.headers["Referrer-Policy"], "same-origin")
        redirect = client.post("/auth/logout", base_url=HOST, headers={"Origin": HOST})
        self.assertEqual(redirect.status_code, 303)
        self.assertEqual(redirect.headers["Referrer-Policy"], "no-referrer")

    def test_callback_rejects_foreign_state_wrong_nonce_and_ambiguous_or_malformed_codes(self):
        from backend.aws_login import SESSION
        first, second = self.begin(), self.begin()
        with patch("backend.aws_login.requests.post") as post:
            self.assertEqual(self.client.get("/auth/callback", base_url=HOST, query_string={
                "state": first["state"], "code": "other-browser"}).status_code, 401)
            for args in ([("state", second["state"]), ("state", "other"), ("code", "current")],
                         [("state", second["state"]), ("code", "first"), ("code", "other")],
                         [("state", second["state"]), ("code", "bad\r\nvalue")],
                         [("state", second["state"]), ("code", "valid"), ("error", "access_denied")]):
                self.assertEqual(self.client.get("/auth/callback", base_url=HOST, query_string=args).status_code, 401)
            post.assert_not_called()
        self.assertEqual(self.complete(second, self.signed(nonce=first["nonce"]))[0].status_code, 401)
        self.assertIsNone(self.client.get_cookie(SESSION, domain="trial.example.test"))

    def test_self_signup_accepts_verified_addresses_from_different_domains(self):
        for email, subject in (("student@gmail.com", "student-id"), ("faculty@college.test", "faculty-id"),
                               ("renamed@example.test", "student-id")):
            with self.subTest(email=email):
                target = "https://other.example/callback"
                params = self.begin(signup=True, query={"redirect_uri": target, "client_id": "someone-else",
                                                        "state": "foreign", "scope": "admin", "next": target})
                self.assertEqual(params["redirect_uri"], HOST + "/auth/callback")
                self.assertEqual(params["client_id"], CLIENT_ID)
                self.assertNotEqual(params["state"], "foreign")
                self.assertEqual(params["scope"], "openid email")
                self.assertEqual(params["code_challenge_method"], "S256")
                self.assertNotIn("next", params)
                result, _ = self.complete(params, self.signed(nonce=params["nonce"], email=email, sub=subject))
                self.assertEqual(result.status_code, 303)
                self.assertEqual(self.client.get("/me", base_url=HOST).json, {"email": email, "sub": subject})

    def test_expired_browser_transaction_cannot_exchange_code(self):
        from backend.aws_login import TRANSACTION
        with patch("backend.aws_login.time.time", return_value=time.time() - 1300):
            params = self.begin(signup=True)
        self.assertIsNotNone(self.client.get_cookie(TRANSACTION, domain="trial.example.test"))
        result, post = self.complete(params, self.signed(nonce=params["nonce"]))
        self.assertEqual(result.status_code, 401)
        post.assert_not_called()

    def test_recovery_opens_cognito_with_fresh_pkce_and_the_registered_callback(self):
        from backend.aws_login import TRANSACTION
        before = self.begin()
        result = self.client.get("/auth/forgot", base_url=HOST, query_string={
            "redirect_uri": "https://other.example", "email": "ignore@example.test", "state": "injected"})
        location = urlsplit(result.location)
        self.assertEqual((result.status_code, location.scheme, location.netloc, location.path),
                         (302, "https", urlsplit(COGNITO).netloc, "/forgotPassword"))
        params = {key: values[0] for key, values in parse_qs(location.query).items()}
        self.assertEqual(params["redirect_uri"], HOST + "/auth/callback")
        self.assertEqual(params["client_id"], CLIENT_ID)
        self.assertEqual(params["response_type"], "code")
        self.assertEqual(params["scope"], "openid email")
        self.assertEqual(params["code_challenge_method"], "S256")
        self.assertNotIn("email", params)
        self.assertNotIn(params["state"], [before["state"], "injected"])
        self.assertNotEqual(params["nonce"], before["nonce"])
        verifier = self.client.get_cookie(TRANSACTION, domain="trial.example.test").value
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        self.assertEqual(params["code_challenge"], challenge)
        returned, _ = self.complete(params, self.signed(nonce=params["nonce"]))
        self.assertEqual(returned.status_code, 303)
        self.assertEqual(self.client.get("/me", base_url=HOST).json["sub"], "person-1")

    def test_session_rejects_invalid_signature_and_claims(self):
        import jwt
        from backend.aws_login import SESSION, TRANSACTION
        params = self.begin()
        verifier = self.client.get_cookie(TRANSACTION, domain="trial.example.test").value
        def signed(**changes):
            return self.signed(nonce=params["nonce"], **changes)
        token = signed()
        forged = ".".join([*token.split(".")[:2], "a" + "b" * 341])
        tokens = {"changed signature": forged, "access token": signed(token_use="access"),
                  "wrong client": signed(aud="another"), "wrong pool": signed(iss=ISSUER + "z"),
                  "wrong nonce": self.signed(nonce="other"), "unverified mail": signed(email_verified=False),
                  "email asserted as text": signed(email_verified="true"), "empty subject": signed(sub=""),
                  "expired": signed(exp=int(time.time()) - 1), "stale session": signed(iat=int(time.time()) - 3601),
                  "unsigned": jwt.encode({"sub": "fake"}, key=None, algorithm="none")}
        for label, value in tokens.items():
            with self.subTest(label):
                self.client.set_cookie(SESSION, verifier + "~" + value, domain="trial.example.test")
                self.assertEqual(self.client.get("/me", base_url=HOST).status_code, 401)
        self.client.set_cookie(SESSION, verifier + "~" + token, domain="trial.example.test")
        self.assertEqual(self.client.get("/me", base_url=HOST).status_code, 200)

    def test_amazon_unavailable_is_retryable(self):
        import requests
        from backend.aws_login import SESSION
        params = self.begin()
        with patch("backend.aws_login.requests.post", side_effect=requests.Timeout()):
            res = self.client.get("/auth/callback", base_url=HOST,
                                  query_string={"code": "current", "state": params["state"]})
        self.assertEqual(res.status_code, 503)
        self.assertIsNone(self.client.get_cookie(SESSION, domain="trial.example.test"))
