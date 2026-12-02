Isolated submission environments

Windows x64
The built-in runner uses the bundled CPython 3.14.7 standard library and Wasmtime 51.0.0. It runs offline. The guest receives two read-only directories. One contains its own solution.py and SSH.log. The other contains Python's standard library. It receives no host environment, network sockets, other submissions or private answer key. Each execution starts a new process. The five-minute execution limit protects a batch from a script that never stops.

macOS, Linux and Windows ARM
Use a Python environment with the matching native Wasmtime package. Install it once in the same environment that launches the application.

  python -m pip install wasmtime==51.0.0

Scientific packages
For a trial in which participants use pandas, NumPy or Matplotlib, prepare the project's Docker image once with network access. Run these commands in PowerShell from the main program directory before launching the program.

  docker build -t elementary-nevron-python:1 ./runner_docker
  $env:NEVRON_RUNNER = 'docker'

For other shells, use export NEVRON_RUNNER=docker. Start Docker with a local Linux engine. The image includes CPython 3.12, pandas 2.2.3, NumPy 2.2.6 and Matplotlib 3.10.3. All participants in a comparison should use the same environment. The grading command requires the image to be installed already. It runs each script in a fresh, offline, non-root container with read-only input files and a small temporary workspace. Docker users with another prebuilt image can set NEVRON_DOCKER_IMAGE to its local tag or digest. Return NEVRON_RUNNER to wasi for the bundled standard-library environment.

Provenance
CPython WASI release https://github.com/brettcannon/cpython-wasi-build/releases/tag/v3.14.7
Archive SHA-256 2e064d3fb8172471d39d741348efa722349c40b96301f69968dff714999c584b
The archive contains CPython's license. The runner verifies the archive before unpacking it.

Wasmtime Python release https://pypi.org/project/wasmtime/51.0.0/
Windows x64 wheel SHA-256 ee0f1c5da515e1b8caaeb755102421a610704777830771d06290fb1e37a9cc49
The win64 directory contains the original wheel contents, including the license.
