# Elementary Nevron

Can independently written Python programs identify the same failed SSH logins? Elementary Nevron gives each participant the same server log and investigation questions. After everyone submits, the app runs their code, checks the results against an answer key, and lets the class compare the evidence behind each score.

For Windows and Mac setup, open [START HERE.txt](START%20HERE.txt). Once the app opens, choose **Test-run results** to see the completed experiment.

## The investigation

The input is the full Loghub OpenSSH log, with 655,147 lines. Each participant counts SSH messages beginning with `Failed password for `, groups them by hour and source IP address, and identifies every source tied for the most failures. For each leading source, the program must return the original line numbers. This lets someone investigating a suspicious spike go back to the records that produced it. The app verifies the log's SHA-256 checksum before using it. [Loghub dataset and citation](data/Source.txt) · [Public data release](https://zenodo.org/records/8196385)

To run a trial, choose the number of AI entries and whether a human will participate. Give each participant the task instructions and the log in a separate session. They return `methodology.txt` and `solution.py`. Save both files under their name. Enter time spent solving in seconds if known, then choose **Lock and grade** when everyone has submitted. The app runs each script offline. After grading, **Open audit** shows the reference counts and supporting line numbers.

## How scoring works

| Part | How the program awards the 25 points |
| --- | --- |
| Total failures | An exact match earns 25 points. Any other total earns zero. |
| Counts by hour | Multiply 25 by the number of hours with the correct count, then divide by the number of distinct hours in either result. |
| Counts by source IP | Use the same calculation for distinct source addresses. |
| Evidence for the leading sources | Multiply 25 by the number of matching eligible (source IP, line number) pairs, then divide by the number of distinct pairs in either result. |

The four parts add up to a percentage. For example, suppose four hours appear in the log and one has zero failures. A submission that omits that hour and gets everything else right earns 18.75 points for hourly counts and **93.75% overall**. A missing section earns zero. Two explicitly empty collections earn full credit for that section. For evidence, the declared source count must agree with its IP count and its number of unique, positive line numbers. The [participant instructions](Master%20AI%20Instructions.txt) give the full rules.

## What the trial showed

| Recorded submission | Rubric score | Reported time spent solving |
| --- | ---: | ---: |
| Duck.ai · GPT-6 Luna | 100% | Unreported |
| Qwen · Qwen3.7-Plus | 100% | Unreported |
| Codex · independent local session | 100% | 113.2 seconds |

All three scripts matched every count and every required evidence pair on this log. Only one participant reported a time, and the trial included no human submission. A speed comparison or a conclusion about human performance would require more observations.

The dashboard uses **Plotly** to compare the hourly patterns, busiest source addresses and rubric scores. A zero on the hourly chart means the log contains records in that hour and none qualified as failures. A gap means the selected entry has no count for that hour. In **Explore two measures**, try solving time on one axis and score on the other. The table shows which entries have enough data to appear in the plot. The AI average includes each AI with an available value for that measure, including the selected AI when comparing it with the group.

A follow-up experiment could run the locked scripts on the same unseen logs, then compare the results case by case. Multiple fresh submissions per model would help measure how often it produces a correct solution.

## Project files

- `app.py` starts the local web app. `experiment.py` stores trials in SQLite and manages submission, locking and grading.
- `analysis_core.py` computes the answer key and scores each output. `runner.py` runs the submitted scripts in isolation.
- `comparison.py` uses Python's Plotly library to prepare figures and comparison data. `results.js` draws the interactive charts with the bundled Plotly browser library.
- `test_run/` contains the original submissions, recorded output, timing data and replay script. [Recorded trial notes](test_run/Results.txt)

To run the automated checks, use `python -m unittest discover -v` in the Python environment used to launch the app. The app keeps trials in `.local/trials.sqlite3`. Reopening the same project folder resumes the active trial.
