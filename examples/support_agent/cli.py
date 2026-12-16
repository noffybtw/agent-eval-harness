"""The toy agent as a command: customer message on stdin, answer on stdout (scripted fake model).

Used by the command-target example: `python examples/support_agent/cli.py [v1|v2]`.
"""

from __future__ import annotations

import sys
from pathlib import Path

from agent import HERE, answer

from agent_eval_harness.providers import FakeProvider

if __name__ == "__main__":
    version = sys.argv[1] if len(sys.argv) > 1 else "v2"
    provider = FakeProvider.from_script(Path(HERE) / "fake_script.yaml", default="I am not sure.")
    print(answer(sys.stdin.read().strip(), provider, version).text)
