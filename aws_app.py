"""AWS Lambda Web Adapter entry point for the trial website."""

import os

from backend.aws_login import LOGIN_ENDPOINTS, CognitoLogin
from backend.aws_profiles import S3ProfileStore
from backend.web import create_workspace


def create_app():
    login = CognitoLogin.from_env()
    profiles = S3ProfileStore.from_bucket_name(os.environ["NEVRON_PROFILE_BUCKET"])
    return create_workspace(
        profiles=profiles,
        identity=login,
        public_url=login.public_url,
        login_endpoints=LOGIN_ENDPOINTS,
    )
