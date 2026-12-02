"""Run unittest and the standalone behavioral regressions."""
import argparse
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, help='New directory for regression artifacts and logs')
    parser.add_argument('--unit-only', action='store_true', help='Run unittest discovery only')
    args = parser.parse_args()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    repo = Path(__file__).resolve().parents[1]
    jobs = {'unittest': ['-m', 'unittest', 'discover', '-s', 'tests']}
    if not args.unit_only:
        for name in ('workbench', 'components', 'registry', 'fusion', 'profile'):
            jobs[name] = [f'tests/test_{name}.py', '--output', str(output / name)]
    failed = []
    for name, command in jobs.items():
        logfile = output / f'{name}.log'
        with logfile.open('wb') as stream:
            code = subprocess.run([sys.executable, *command], cwd=repo, stdout=stream, stderr=subprocess.STDOUT).returncode
        print(f"{'FAIL' if code else 'PASS'} {name} {logfile}", flush=True)
        if code:
            failed.append(name)
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
