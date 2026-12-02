# Elementary Nevron

**[Open the live website](https://j2sjw2ajtyqd324jdfukj2fw6y0mkddt.lambda-url.us-east-2.on.aws/)** · [Windows and macOS setup](START%20HERE.txt) · [AWS deployment guide](AWS.md)

Elementary Nevron asks whether a human and independent AI agents can use Python to reach the same answer from the same OpenSSH server log. Each participant submits a script and a written methodology. The app runs the scripts offline, grades their outputs against a reference computed from the log, and shows where the results agree or differ.

## Try the website

1. Select **Create an account**, enter an email address and a password of at least 15 characters, then enter the verification code sent to that address. Return with **Sign in**. **Forgot your password?** sends a recovery code to the verified address.
2. For a quick look at the project, open **Test-run results** before starting a trial. The recorded example includes three independent AI submissions, their scores, and their methodologies.
3. To run your own experiment, go to **My profile** and choose **Set up a trial**. Choose the number of AI runs and whether a human will participate. Give each participant the full log and their instructions in a separate session.
4. Upload each participant's `methodology.txt` and `solution.py` and select **Save submission**. Enter time spent solving in seconds if the participant reported it. A blank time means it is unknown.
5. Choose **Lock and grade** and keep **Current trial** open while grading. If you close the tab, reopen the trial to continue. When it finishes, compare individual submissions and the AI average, then select **Open audit** to inspect the reference.
6. Use **Archive trial** to make room for another experiment. You can reopen completed runs in **My profile**, including their code, methodologies, charts, and scores. Earlier results stay hidden while a new trial is underway.

The website uses an Elementary Nevron account. Amazon Cognito handles passwords and recovery. The app stores each account's trial history in a private S3 bucket. The desktop version runs on your computer and keeps its own history in `.local/trials.sqlite3` under **Past trials**.

## What the percentage measures

The input is the full Loghub OpenSSH log with 655,147 lines. Participants identify failed-password events, count them by hour and source IP, and return the original line numbers for every source tied for the most failures. The grader awards up to 25 points for each of four checks. [Dataset and citation](data/Source.txt) · [Participant instructions](Master%20AI%20Instructions.txt)

| Check | How it earns its 25 points |
| --- | --- |
| Total failed passwords | The total must match exactly. |
| Counts by hour | Divide the number of hours with matching counts by all distinct hours in either result, then multiply by 25. |
| Counts by source IP | Apply the same calculation to distinct source addresses. |
| Evidence for the leading sources | Divide the number of matching eligible (IP, line number) pairs by all distinct pairs in either result, then multiply by 25. A source's declared count must agree with its IP count and its number of unique, positive line numbers. |

For example, if the reference has four hours and a script omits one but gets everything else right, it earns 18.75 points for the hourly check and **93.75% overall**. A missing section earns zero. Two explicitly empty collections earn full credit for that section. The score measures agreement with the reference on this dataset. Methodology and reported solving time are available for comparison and carry no points.

The dashboard compares a human, any individual AI, and the AI average. It shows when failures occurred, which sources contributed most, and how scores and solving times compare. Each average uses the AI entries with an available value for that measure.

## Recorded experiment

Duck.ai, Qwen, and an independent Codex session each earned **100%** on the bundled trial. Only Codex reported a solving time, 113.2 seconds. With one submission per participant and no human entry, this trial cannot establish which was fastest or how humans compare. [Recorded results](test_run/Results.txt)

## Project files

| Location | Purpose |
| --- | --- |
| [app.py](app.py) | Starts the desktop app on a local browser address. |
| [aws_app.py](aws_app.py) and [backend/](backend/) | Start the hosted Python app, verify signed sessions, and load or save the current user's history. |
| [frontend/](frontend/) | Contains the landing page, trial forms, profile view, and interactive charts. |
| [experiment.py](experiment.py) and [trial_api.py](trial_api.py) | Manage submissions, locking, grading, and access to completed trials. |
| [analysis_core.py](analysis_core.py), [runner.py](runner.py), and [comparison.py](comparison.py) | Compute the reference, run submitted Python in isolation, and prepare scores and figures. |
| [runtime/](runtime/) and [vendor/](vendor/) | Supply the isolated Python runtime and the bundled chart libraries. |
| [aws/](aws/) and [Dockerfile.aws](Dockerfile.aws) | Build and deploy the AWS website. |
| [ppt/](ppt/) | Contains the PowerPoint presentation explaining the grader. |

Run the tests from the project root with `python -m unittest discover -s tests -v`. To exercise the hosted sign-in and storage checks, use an environment with the packages in [requirements-aws.txt](requirements-aws.txt).
