#!/usr/bin/env python3
import glob
import sys
import zipfile


REQUIRED = {
    "wyrmcache-*/share/man/man1/wyrmcache.1",
    "wyrmcache-*/share/man/man5/wyrmcache-config.5",
}


def main() -> int:
    wheels = sorted(glob.glob("dist/*.whl"))
    if not wheels:
        print("No wheels found in dist/", file=sys.stderr)
        return 1
    wheel = wheels[-1]
    with zipfile.ZipFile(wheel, "r") as handle:
        names = set(handle.namelist())
    missing = []
    for pattern in REQUIRED:
        if not any(_match(pattern, name) for name in names):
            missing.append(pattern)
    if missing:
        print(f"Wheel missing required manpages: {wheel}", file=sys.stderr)
        for item in missing:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print(f"Manpages present in wheel: {wheel}")
    return 0


def _match(pattern: str, value: str) -> bool:
    # Minimal glob match for the leading wheel root directory.
    if pattern.startswith("wyrmcache-*/"):
        suffix = pattern[len("wyrmcache-*/") :]
        parts = value.split("/", 1)
        if len(parts) != 2:
            return False
        return parts[1] == suffix and parts[0].startswith("wyrmcache-")
    return value == pattern


if __name__ == "__main__":
    raise SystemExit(main())
