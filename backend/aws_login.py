"""Email registration and sign-in through the site's Amazon Cognito user pool."""

import base64
import hashlib
import os
import re
import secrets
import time
from urllib.parse import urlencode, urlsplit

import jwt
import requests
from flask import Response, redirect, request
from werkzeug.http import parse_cookie

from backend.profiles import Identity, ProfileError


LOGIN_ENDPOINTS = frozenset({"aws_login_start", "aws_signup", "aws_forgot", "aws_login_callback", "aws_logout"})
SESSION = "__Host-nevron-session"
TRANSACTION = "__Host-nevron-login"
COOKIE_SETTINGS = {"secure": True, "httponly": True, "samesite": "Lax", "path": "/"}
SESSION_SECONDS = 3600
TRANSACTION_SECONDS = 1200
VERIFIER = re.compile(r"[0-9]{10,11}\.[A-Za-z0-9_-]{64}")


def _https_url(value, *, allow_path=False):
    value = value.rstrip("/")
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment
            or (parts.path and not allow_path)):
        raise ValueError("Configure a valid HTTPS address for Cognito and the website.")
    return value


def _digest(text):
    raw = hashlib.sha256(text.encode("ascii")).digest()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _error():
    return ProfileError("Your sign-in could not be verified. Please sign in again.", 401)


class CognitoLogin:
    def __init__(self, domain, client_id, issuer, public_url):
        self.domain = _https_url(domain)
        if not client_id:
            raise ValueError("Configure the Cognito app client ID.")
        self.client_id = client_id
        self.issuer = _https_url(issuer, allow_path=True)
        self.public_url = _https_url(public_url)
        self.callback = self.public_url + "/auth/callback"
        self.keys = jwt.PyJWKClient(self.issuer + "/.well-known/jwks.json", timeout=5)
        self.next_key_refresh = 0

    @classmethod
    def from_env(cls):
        return cls(os.environ["NEVRON_COGNITO_DOMAIN"], os.environ["NEVRON_COGNITO_CLIENT_ID"],
                   os.environ["NEVRON_COGNITO_ISSUER"], os.environ["NEVRON_PUBLIC_URL"])

    def _key(self, kid):
        match = jwt.PyJWKClient.match_kid(self.keys.get_signing_keys(), kid)
        now = time.monotonic()
        if match is None and now >= self.next_key_refresh:
            # Pick up a new signing key promptly, while limiting refreshes for unknown key IDs.
            self.next_key_refresh = now + 60
            match = jwt.PyJWKClient.match_kid(self.keys.get_signing_keys(refresh=True), kid)
        if match is None:
            raise _error()
        return match.key

    def _claims(self, token, *, nonce):
        if not isinstance(token, str) or not token or len(token) > 3800:
            raise _error()
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if header.get("alg") != "RS256" or not isinstance(kid, str) or not 0 < len(kid) <= 128:
                raise _error()
            key = self._key(kid)
            claims = jwt.decode(token, key, algorithms=["RS256"], issuer=self.issuer,
                                audience=self.client_id, options={"strict_aud": True,
                                "require": ["exp", "iat", "sub", "email", "email_verified", "token_use"]})
        except jwt.PyJWKClientConnectionError as exc:
            raise ProfileError("Amazon sign-in is temporarily unavailable. Try again.", 503) from exc
        except (jwt.PyJWTError, ValueError, TypeError, UnicodeError) as exc:
            raise _error() from exc

        if (claims["token_use"] != "id" or claims["email_verified"] is not True
                or not isinstance(claims["sub"], str) or not claims["sub"].strip()
                or not isinstance(claims["email"], str) or not claims["email"].strip()
                or type(claims["iat"]) is not int or type(claims["exp"]) is not int
                or time.time() >= claims["iat"] + SESSION_SECONDS):
            raise _error()
        actual_nonce = claims.get("nonce")
        if (not isinstance(actual_nonce, str) or not actual_nonce.isascii()
                or not secrets.compare_digest(nonce, actual_nonce)):
            raise _error()
        return claims

    def verify(self, headers):
        cookie = parse_cookie(headers.get("Cookie", "")).get(SESSION, "")
        verifier, separator, token = cookie.partition("~")
        if not separator or not VERIFIER.fullmatch(verifier):
            raise _error()
        claims = self._claims(token, nonce=_digest("nonce:" + verifier))
        return Identity(claims["sub"], claims["email"])

    def _start(self, endpoint):
        # Only this browser receives the verifier. State, nonce and PKCE each use a distinct digest.
        verifier = f"{int(time.time())}.{secrets.token_urlsafe(48)}"
        params = {"response_type": "code", "client_id": self.client_id,
                  "redirect_uri": self.callback, "scope": "openid email",
                  "state": _digest("state:" + verifier), "nonce": _digest("nonce:" + verifier),
                  "code_challenge_method": "S256", "code_challenge": _digest(verifier)}
        response = redirect(self.domain + endpoint + "?" + urlencode(params))
        response.set_cookie(TRANSACTION, verifier, max_age=TRANSACTION_SECONDS, **COOKIE_SETTINGS)
        return response

    def _complete(self):
        verifier = request.cookies.get(TRANSACTION, "")
        state = request.args.get("state", "")
        code = request.args.get("code", "")
        if (not VERIFIER.fullmatch(verifier) or not state.isascii()
                or not 0 <= int(time.time()) - int(verifier.split(".", 1)[0]) < TRANSACTION_SECONDS
                or len(request.args.getlist("code")) != 1 or len(request.args.getlist("state")) != 1
                or not secrets.compare_digest(_digest("state:" + verifier), state)
                or not re.fullmatch(r"[\x21-\x7E]{1,4096}", code) or "error" in request.args):
            raise _error()
        try:
            token_response = requests.post(self.domain + "/oauth2/token", data={
                "grant_type": "authorization_code", "client_id": self.client_id,
                "code": code, "code_verifier": verifier, "redirect_uri": self.callback,
            }, timeout=8, allow_redirects=False)
            if token_response.status_code >= 500:
                raise ProfileError("Amazon sign-in is temporarily unavailable. Try again.", 503)
            if token_response.status_code != 200:
                raise _error()
            body = token_response.json()
        except requests.RequestException as exc:
            raise ProfileError("Could not complete Amazon sign-in. Try again.", 503) from exc
        if not isinstance(body, dict):
            raise _error()
        token = body.get("id_token")
        claims = self._claims(token, nonce=_digest("nonce:" + verifier))
        response = redirect(self.public_url + "/", code=303)
        lifetime = min(claims["exp"], claims["iat"] + SESSION_SECONDS) - int(time.time())
        response.set_cookie(SESSION, verifier + "~" + token, max_age=max(0, lifetime), **COOKIE_SETTINGS)
        response.delete_cookie(TRANSACTION, **COOKIE_SETTINGS)
        return response

    def _logout(self):
        if request.method != "POST":
            # A native form needs its same-origin Origin header to pass the POST check below.
            return Response('<!doctype html><html lang="en"><meta charset="utf-8">'
                            '<title>Sign out of Elementary Nevron</title><main>'
                            '<h1>Sign out of Elementary Nevron?</h1>'
                            '<form method="post" action="/auth/logout"><button>Sign out</button></form>'
                            '<p><a href="/">Return to my profile</a></p></main></html>',
                            mimetype="text/html", headers={"Referrer-Policy": "same-origin"})
        if request.headers.get("Origin") != self.public_url:
            raise ProfileError("Sign out from your own profile.", 403)
        params = {"client_id": self.client_id, "logout_uri": self.public_url + "/"}
        response = redirect(self.domain + "/logout?" + urlencode(params), code=303)
        response.delete_cookie(SESSION, **COOKIE_SETTINGS)
        response.delete_cookie(TRANSACTION, **COOKIE_SETTINGS)
        return response

    def install(self, app):
        app.add_url_rule("/auth/login", "aws_login_start", lambda: self._start("/oauth2/authorize"))
        app.add_url_rule("/auth/signup", "aws_signup", lambda: self._start("/signup"))
        app.add_url_rule("/auth/forgot", "aws_forgot", lambda: self._start("/forgotPassword"))
        app.add_url_rule("/auth/callback", "aws_login_callback", self._complete)
        app.add_url_rule("/auth/logout", "aws_logout", self._logout, methods=["GET", "POST"])
