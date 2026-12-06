"""Run the AI learning reference locally. Defaults to offline preserved inputs."""
import argparse
from datetime import datetime
from pathlib import Path
import re
import subprocess
import sys

from pipeline.run_pipeline import build


REFERENCE = Path(__file__).resolve().parent
COLLECTORS = {"info": "collect_charger_info.py", "status": "collect_charger_status.py",
              "registration": "collect_vehicle_registration.py"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=REFERENCE.parent)
    parser.add_argument("--output-root", type=Path, default=REFERENCE / "data" / "runs")
    parser.add_argument("--run-id", default=datetime.now().strftime("%Y%m%d_%H%M%S"))
    parser.add_argument("--collector", choices=COLLECTORS, help="Optional existing collector command; the default is offline.")
    parser.add_argument("collector_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    project = args.project_root.resolve()
    if args.collector:
        collector_args = args.collector_args[1:] if args.collector_args[:1] == ["--"] else args.collector_args
        return subprocess.run([sys.executable, str(project / "collector" / COLLECTORS[args.collector]), *collector_args],
                              cwd=project, check=False).returncode
    if args.collector_args:
        parser.error("Extra arguments require --collector")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", args.run_id):
        parser.error("--run-id accepts 1 to 50 letters, digits, underscores or hyphens")
    output = args.output_root.resolve() / args.run_id
    if output.exists():
        parser.error(f"Output exists; choose a new run ID: {output.name}")
    summary = build(project, output)
    print(f"PASS: {len(summary['tables'])} DuckDB tables; run {args.run_id}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
