#!/usr/bin/env python3
import pathlib
import sys

import pypandoc


def _manual_mappings() -> list[tuple[str, str]]:
    return [
        ("docs/man/wyrmcache.1.md", "docs/man/wyrmcache.1"),
        ("docs/man/wyrmcache-config.5.md", "docs/man/wyrmcache-config.5"),
    ]


def _doc_mappings(root: pathlib.Path) -> list[tuple[str, str]]:
    plugin_dir = root / "docs" / "plugins"
    mappings: list[tuple[str, str]] = [
        ("README.md", "docs/man/wyrmcache-overview.7"),
        ("docs/OTEL.md", "docs/man/wyrmcache-otel.7"),
        ("docs/SCOPES.md", "docs/man/wyrmcache-scopes.7"),
        ("docs/plugins/README.md", "docs/man/wyrmcache-plugins.7"),
    ]
    for plugin_doc in sorted(plugin_dir.glob("*.md")):
        if plugin_doc.name == "README.md":
            continue
        name = plugin_doc.stem.replace("_", "-")
        mappings.append(
            (f"docs/plugins/{plugin_doc.name}", f"docs/man/wyrmcache-plugin-{name}.7")
        )
    return mappings


def _mappings(root: pathlib.Path) -> list[tuple[str, str]]:
    return _manual_mappings() + _doc_mappings(root)


def generated_outputs(root: pathlib.Path) -> list[pathlib.Path]:
    return [root / dest_rel for _, dest_rel in _mappings(root)]


def main() -> int:
    root = pathlib.Path(__file__).resolve().parent.parent
    for source_rel, dest_rel in _mappings(root):
        source = root / source_rel
        dest = root / dest_rel
        if not source.exists():
            print(f"Missing manpage source: {source}", file=sys.stderr)
            return 1
        pypandoc.convert_file(str(source), "man", outputfile=str(dest))
        print(f"Generated {dest_rel} from {source_rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
