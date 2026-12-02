# Hosting Elementary Nevron on AWS

[Open the live website](https://j2sjw2ajtyqd324jdfukj2fw6y0mkddt.lambda-url.us-east-2.on.aws/). Visitors can register with an email and password. An AWS account is needed only to manage the deployment.

## How the hosted app works

| Component | Responsibility |
| --- | --- |
| Amazon Cognito | Handles registration, email verification, sign-in, sign-out, and forgotten passwords. The trial app verifies the signed session and uses the account's permanent ID to find its history. |
| AWS Lambda | Serves the frontend and Python backend over HTTPS. The app uses a streaming function URL so a signed-in user can download the full 73 MB log. |
| Amazon S3 | Stores one private SQLite snapshot per account. Conditional writes detect when another request has updated the same profile. |
| CodeBuild, ECR, and CloudFormation | Build the Linux image, store it, and configure the function, identity service, and storage. |
| CloudWatch Logs | Keeps service logs for seven days. |

The website and desktop launcher use the same grader. A hosted trial advances one submission at a time while **Current trial** is open. Reopening the trial resumes grading. Desktop runs stay in the local project folder.

## Accounts and recovery

Passwords must be at least 15 characters. Cognito receives them on its own HTTPS pages and stores a password hash with a unique salt for each user. Email addresses are case-insensitive. Users enter the code emailed during registration to verify their address. Under **Forgot your password?**, they can request a recovery code and set a new password. The app never needs the original password. [Cognito password and recovery documentation](https://docs.aws.amazon.com/cognito/latest/developerguide/managing-users-passwords.html)

The deployment uses Cognito's default email sender. Signup, resend, and password-recovery messages share an account-level daily quota of 50 messages. This matters if a class registers at the same time. [Cognito quotas](https://docs.aws.amazon.com/cognito/latest/developerguide/quotas.html)

## Deploy or update

1. From a computer with Python 3 and AWS CLI v2, open a terminal in the project root. Sign in with an AWS identity authorized to manage the stack and pass its build and runtime roles. The live deployment is in **US East (Ohio), `us-east-2`**. Check which account you selected with `aws sts get-caller-identity`. [AWS CLI sign-in](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html)
2. Check the deployment package locally. This checks the files without creating cloud resources.

   ```sh
   python aws/deploy.py --check
   ```

3. To deploy to an active AWS Free plan, run the command below. Use `python3` on macOS if needed. A named CLI profile can be selected with `--profile PROFILE_NAME`. Use `--region REGION` if your account is assigned a different supported region.

   ```sh
   python aws/deploy.py --require-free-plan
   ```

4. Open the website URL printed at the end. On a new installation the script first obtains the Lambda URL, then configures Cognito's callback and sign-out addresses. Updating the existing stack reuses its URL and profile storage. Publishing a commit to GitHub and deploying a new website build are separate operations.

## Verify a deployment

Open the homepage while signed out. The **Sign in**, **Create an account**, and **Forgot your password?** links should lead to Cognito. A signed-out request to `/api/history` should return HTTP 401. With a verified account, finish a trial, sign out, and reopen it from **My profile**. A second account should have its own history.

## Costs and retained data

The `--require-free-plan` option checks the account plan before creating resources. Track the plan expiration, remaining credits, and service usage in AWS Billing. Lambda requests and execution time, S3 storage, image storage in ECR, builds, and email quotas can affect the demo as it grows. [AWS Free Tier](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier.html)

The website stack is named `elementary-nevron`. The build stack is `elementary-nevron-build`. Deleting the website stack retains the private profile bucket and user pool. Deleting the build stack retains its ECR repository. Record these resource IDs before retiring the deployment. Retained resources can continue to consume credits or incur storage charges.
