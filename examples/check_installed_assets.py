"""Check the offline help shipped inside an installed Python distribution."""

import argparse
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

from packready.scanner import scan


def check(name: str, directory: str) -> int:
    try:
        dist = distribution(name)
    except PackageNotFoundError:
        print(f"Distribution not installed: {name}")
        return 2
    folder = Path(directory)
    if folder.anchor or ".." in folder.parts or not folder.parts:
        print("Use a relative path inside the installed distribution.")
        return 2
    root = Path(dist.locate_file(folder))
    if not root.is_dir():
        print(f"Missing installed folder: {folder}")
        return 1
    report = scan(root)
    summary = report["summary"]
    print(f"{name} {dist.version}: {summary['sources']} sources, "
          f"{summary['resolved']} of {summary['references']} references resolved")
    for item in report["findings"]:
        print(f"{item['title']}: {item['target']}")
        for source in item["sources"]:
            print(f"  {source['file']}:{source.get('line') or '?'}")
    if not summary["sources"] or report["coverage"]["limit_reached"]:
        print("No supported source files or scan limit reached.")
        return 1
    return int(report["status"] != "clear" or summary["excluded"] > 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("distribution", help="Installed distribution name")
    parser.add_argument("directory", help="Package data directory, e.g. trail_guide/help")
    args = parser.parse_args()
    raise SystemExit(check(args.distribution, args.directory))
