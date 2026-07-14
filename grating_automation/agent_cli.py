# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .agent_api import run_agent_action
from .interop import DEFAULT_LT_EXE


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="JSON action runner for AI agents using Grating Automation.")
    parser.add_argument("--request", "-r", help="Path to a JSON request file. If omitted, stdin is used.")
    parser.add_argument("--output", "-o", help="Optional path to write the JSON response.")
    parser.add_argument("--lt-exe", default=DEFAULT_LT_EXE, help="Path to LightTools lt.exe.")
    parser.add_argument("--compact", action="store_true", help="Write compact JSON instead of indented JSON.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.request:
        request_text = Path(args.request).read_text(encoding="utf-8")
    else:
        request_text = sys.stdin.read()

    response = run_agent_action(json.loads(request_text), lt_exe=args.lt_exe)
    response_text = json.dumps(response, ensure_ascii=False, indent=None if args.compact else 2)
    if args.output:
        Path(args.output).write_text(response_text + "\n", encoding="utf-8")
    else:
        print(response_text)
    return 0 if response.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
