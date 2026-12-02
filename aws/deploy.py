"""Build and deploy the AWS website with private per-account histories."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
SITE = "elementary-nevron"
BUILDER = SITE + "-build"
FILES = [
    "Dockerfile.aws", "requirements-aws.txt", "aws_app.py", "analysis_core.py", "app.py",
    "comparison.py", "dependencies.py", "experiment.py", "runner.py", "trial_api.py",
    "Human Participant Instructions.txt", "Master AI Instructions.txt",
    "data/SSH.tar.gz", "data/Loghub License.txt", "data/Source.txt",
    "runtime/cpython-wasi-3.14.7.zip", "runtime/README.txt", "test_run/results.json",
    "frontend/index.html", "frontend/login.html", "frontend/app.js", "frontend/results.js",
    "frontend/styles.css", "backend/__init__.py", "backend/aws_login.py", "backend/aws_profiles.py",
    "backend/profiles.py", "backend/web.py", "vendor/Source.txt",
    "vendor/plotly-6.5.0-py3-none-any.whl", "vendor/packaging-25.0-py3-none-any.whl",
    "vendor/narwhals-2.12.0-py3-none-any.whl",
]


def build_archive(target):
    with ZipFile(target, "w") as archive:
        for name in sorted(FILES):
            file = ZipInfo(name)
            # CodeBuild extracts this archive on Linux. Lambda reads the files as a separate user.
            file.create_system = 3
            file.external_attr = 0o100644 << 16
            file.compress_type = ZIP_DEFLATED
            archive.writestr(file, (ROOT / name).read_bytes())
    return hashlib.sha256(target.read_bytes()).hexdigest()


class Aws:
    def __init__(self, options):
        binary = shutil.which(options.aws_cli)
        if not binary:
            raise ValueError("Install the AWS CLI or supply its full path with --aws-cli.")
        self.command = [binary, "--region", options.region, "--output", "json", "--no-cli-pager"]
        if options.profile:
            self.command.extend(["--profile", options.profile])

    def read(self, *parameters, missing=None):
        result = subprocess.run(self.command + list(parameters), capture_output=True, text=True)
        if result.returncode:
            if missing and missing in result.stderr:
                return None
            raise RuntimeError(result.stderr.strip() or "The AWS command failed.")
        return json.loads(result.stdout)

    def run(self, *parameters):
        subprocess.run(self.command + list(parameters), check=True)

    def outputs(self, name, *, optional=False):
        info = self.read("cloudformation", "describe-stacks", "--stack-name", name,
                         missing="does not exist" if optional else None)
        if info is None:
            return {}
        return {item["OutputKey"]: item["OutputValue"] for item in info["Stacks"][0].get("Outputs", [])}

    def deploy(self, template, name, **parameters):
        self.run("cloudformation", "deploy", "--template-file", str(ROOT / "aws" / template),
                 "--stack-name", name, "--capabilities", "CAPABILITY_IAM",
                 "--no-fail-on-empty-changeset", "--parameter-overrides",
                 *(f"{key}={value}" for key, value in parameters.items()))


def get_image(aws, builder, archive, source_digest):
    def lookup():
        record = aws.read("ecr", "describe-images", "--repository-name", builder["RepositoryName"],
                          "--image-ids", f"imageTag={source_digest}", missing="ImageNotFoundException")
        return record["imageDetails"][0]["imageDigest"] if record else None

    digest = lookup()
    if not digest:
        aws.run("s3", "cp", str(archive), f"s3://{builder['InputBucket']}/builds/{source_digest}.zip",
                "--only-show-errors")
        build = aws.read("codebuild", "start-build", "--project-name", builder["BuildProjectName"],
                         "--environment-variables-override", f"name=SOURCE_DIGEST,value={source_digest}")
        build_id = build["build"]["id"]
        print(f"Building the website image in AWS ({build_id}).", flush=True)
        while True:
            job = aws.read("codebuild", "batch-get-builds", "--ids", build_id)["builds"][0]
            if job["buildStatus"] != "IN_PROGRESS":
                break
            time.sleep(10)
        if job["buildStatus"] != "SUCCEEDED":
            logs = job.get("logs", {}).get("deepLink", "Open the build in AWS CodeBuild.")
            raise RuntimeError(f"CodeBuild returned {job['buildStatus']}. {logs}")
        digest = lookup()
    if not digest:
        raise RuntimeError("The image was not found in ECR after building.")
    return f"{builder['RepositoryUri']}@{digest}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default="us-east-2", help="Assigned commercial AWS region (default: Ohio, us-east-2)")
    parser.add_argument("--profile", help="AWS CLI profile; defaults to the current CLI identity")
    parser.add_argument("--aws-cli", default="aws", help="Path to the AWS CLI")
    parser.add_argument("--require-free-plan", action="store_true", help="Verify an active AWS Free plan before creating resources")
    parser.add_argument("--check", action="store_true", help="Verify the upload package locally and exit")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / "site.zip"
        source_digest = build_archive(archive)
        print(f"Verified {len(FILES)} project files, {archive.stat().st_size:,} bytes. SHA-256 {source_digest}.", flush=True)
        if options.check:
            return
        aws = Aws(options)
        account = aws.read("sts", "get-caller-identity")["Account"]
        print(f"Deploying to AWS account {account} in {options.region}.", flush=True)
        if options.require_free_plan:
            plan = aws.read("freetier", "get-account-plan-state", "--region", "us-east-1")
            if (plan.get("accountPlanType"), plan.get("accountPlanStatus")) != ("FREE", "ACTIVE"):
                raise RuntimeError("AWS did not report an active Free account plan. Deployment stopped before creating resources.")
        aws.deploy("registry.yml", BUILDER, SiteStack=SITE)
        image = get_image(aws, aws.outputs(BUILDER), archive, source_digest)
        params = {"ImageUri": image}
        previous = aws.outputs(SITE, optional=True)
        if "WebsiteUrl" not in previous:
            # AWS assigns the HTTPS hostname. The first stack pass keeps URL invocation disabled.
            aws.deploy("site.yml", SITE, **params)
        url = aws.outputs(SITE)["WebsiteUrl"].rstrip("/")
        aws.deploy("site.yml", SITE, SiteOrigin=url, **params)
        current = aws.outputs(SITE)
        print(f"Website: {current['WebsiteUrl']}")
        print(f"Amazon Cognito user pool: {current['UserPoolId']}")



if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
