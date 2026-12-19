#!/usr/bin/env python3
"""Runs every tests/test_*.py, each in a process of its own (as CI always has), and fails if any of them fails.

CI used to list each test file by name, so a new file that wasn't added to the list never ran. This finds them all.

    cd beats && python3 -P tests/run_all.py              # every test file
    cd beats && python3 -P tests/run_all.py --coverage   # and measure which code the tests reach (pip install coverage)
    cd beats && python3 -P tests/run_all.py -j 1 grid    # one at a time, only the files whose name holds "grid"

With --coverage each file writes its own .coverage.* data in beats/; combine them with `python3 -m coverage combine`,
then `python3 -m coverage report` (or `xml`, `html`).
"""

import argparse
import concurrent.futures
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BEATS = os.path.dirname(HERE)


def run(name, coverage, seconds_allowed):
    command = [sys.executable, "-P"]
    if coverage:
        command += ["-m", "coverage", "run", "--parallel-mode", "--source=beats"]
    command.append(os.path.join("tests", name))
    environment = dict(os.environ, PYTHONPATH=BEATS + os.pathsep + os.environ.get("PYTHONPATH", ""))
    started = time.monotonic()
    # A file that hangs is stopped and counted as failed, so the others' results and the coverage report still come.
    try:
        done = subprocess.run(command, cwd=BEATS, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, timeout=seconds_allowed)
        code, output = done.returncode, done.stdout
    except subprocess.TimeoutExpired as stopped:
        partial = stopped.stdout.decode(errors="replace") if isinstance(stopped.stdout, bytes) else stopped.stdout
        code, output = 1, f"Stopped: still running after {seconds_allowed} s.\n{partial or ''}"
    return name, code, time.monotonic() - started, output


def main():
    parser = argparse.ArgumentParser(description="Run every Siansa Beats test file.")
    parser.add_argument("only", nargs="*", help="run only the files whose name holds one of these words")
    parser.add_argument("-j", "--jobs", type=int, default=min(4, os.cpu_count() or 1), help="files run at once")
    parser.add_argument("--timeout", type=int, default=300, help="seconds one file may take before it's stopped")
    parser.add_argument("--coverage", action="store_true", help="measure which code the tests reach")
    arguments = parser.parse_args()

    names = sorted(n for n in os.listdir(HERE) if n.startswith("test_") and n.endswith(".py"))
    if arguments.only:
        names = [n for n in names if any(word in n for word in arguments.only)]
    if not names:
        sys.exit("No test files found.")

    failed = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, arguments.jobs)) as pool:
        running = [pool.submit(run, n, arguments.coverage, arguments.timeout) for n in names]
        for finished in concurrent.futures.as_completed(running):
            name, code, seconds, output = finished.result()
            print(f"{'ok  ' if code == 0 else 'FAIL'} {seconds:6.1f}s  {name}", flush=True)
            if code != 0:
                failed.append((name, output))

    for name, output in failed:
        print(f"\n===== {name} =====\n{output.rstrip()}")
    print(f"\n{len(names) - len(failed)} of {len(names)} test files passed.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
