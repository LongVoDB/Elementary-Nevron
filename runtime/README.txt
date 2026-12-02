Elementary Nevron submission runtime

The AWS website and the default desktop launcher run each solution.py in an isolated CPython WASI environment. The website already includes everything it needs. The following setup information is for people running the project on their own computers.

What a submitted script can access

The script receives its own solution.py and SSH.log in a read-only input directory. A second read-only directory contains the Python standard library. The runner starts a fresh process for each submission, limits execution to five minutes, and gives the guest no network sockets, host credentials, other submissions, or private answer key. The app reads the script's JSON output and passes it to the grader.

Windows x64 and AWS

The Windows x64 desktop distribution includes CPython 3.14.7 for WASI and Wasmtime 51.0.0. The AWS build installs the native Linux version of Wasmtime and uses the same bundled CPython archive. Participants can use Python's standard library on the website.

macOS, Linux and Windows ARM

Install the matching native Wasmtime package in the Python environment that launches the desktop app. The install requires internet access once.

    python -m pip install wasmtime==51.0.0

For complete Windows and macOS launch instructions, see START HERE.txt in the project root.

Optional scientific packages on the desktop

For a local trial using NumPy, pandas, or Matplotlib, prepare the Docker image from the project root. All participants in the same comparison should use the same environment.

    docker build -t elementary-nevron-python:1 ./runner_docker

In PowerShell, select it with this command.

    $env:NEVRON_RUNNER = 'docker'

In a macOS or Linux shell, select it with this command.

    export NEVRON_RUNNER=docker

Start a local Linux Docker engine before launching the app. The image includes CPython 3.12, NumPy 2.2.6, pandas 2.2.3, and Matplotlib 3.10.3. Each script runs in a fresh offline container as a non-root user with read-only inputs and a temporary workspace. NEVRON_DOCKER_IMAGE selects another locally installed image. Set NEVRON_RUNNER back to wasi to use the standard-library environment again.

Runtime sources

CPython WASI release
https://github.com/brettcannon/cpython-wasi-build/releases/tag/v3.14.7
Archive SHA-256 2e064d3fb8172471d39d741348efa722349c40b96301f69968dff714999c584b
The archive includes CPython's license. The runner checks its checksum before extraction.

Wasmtime Python release
https://pypi.org/project/wasmtime/51.0.0/
Windows x64 wheel SHA-256 ee0f1c5da515e1b8caaeb755102421a610704777830771d06290fb1e37a9cc49
The win64 directory contains the original wheel contents and license.
