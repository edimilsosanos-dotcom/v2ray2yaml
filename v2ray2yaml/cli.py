"""Command-line entry point for v2ray2yaml."""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional, Sequence

from v2ray2yaml import __version__
from v2ray2yaml.clash import build_config, to_clash_proxy
from v2ray2yaml.parsers import parse_links
from v2ray2yaml.yamlgen import YAMLError, dump, load


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="v2ray2yaml",
        description=(
            "Convert VLESS/VMess links (or a base64-encoded subscription blob) "
            "into a Clash/Mihomo YAML configuration."
        ),
    )
    parser.add_argument(
        "-i",
        "--input",
        default="-",
        help="Input file path, or '-' for stdin (default).",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="-",
        help="Output file path, or '-' for stdout (default).",
    )
    parser.add_argument(
        "-t",
        "--template",
        default=None,
        help=(
            "Optional path to a Clash YAML template. The template must be "
            "written in the block-style YAML subset this tool emits. "
            "Groups may reference '__PROXIES__' as a placeholder for the "
            "list of generated proxy names."
        ),
    )
    parser.add_argument(
        "--name-prefix",
        default="",
        help="Prefix applied to every proxy name before dedup.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"v2ray2yaml {__version__}",
    )
    return parser


def _read_input(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _write_output(path: str, content: str) -> None:
    if path == "-":
        sys.stdout.write(content)
        sys.stdout.flush()
        return
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def _load_template(path: str) -> Optional[dict]:
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()
    try:
        obj = load(raw)
    except YAMLError as exc:
        print(
            f"[error] template at {path!r} uses unsupported YAML syntax: {exc}",
            file=sys.stderr,
        )
        raise SystemExit(2) from exc
    if obj is None:
        return {}
    if not isinstance(obj, dict):
        print(
            f"[error] template at {path!r} must be a YAML mapping at the top level",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return obj


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        text = _read_input(args.input)
    except OSError as exc:
        print(f"[error] cannot read input {args.input!r}: {exc}", file=sys.stderr)
        return 2

    normalized = parse_links(text)
    proxies = []

    def _warn(msg: str) -> None:
        print(f"[warn] {msg}", file=sys.stderr)

    for n in normalized:
        try:
            proxies.append(to_clash_proxy(n, logger=_warn))
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] skipping proxy due to mapping error: {exc}", file=sys.stderr)

    if not proxies:
        print(
            "[error] no proxies could be parsed from input",
            file=sys.stderr,
        )
        return 1

    template: Optional[dict] = None
    if args.template:
        template = _load_template(args.template)

    config = build_config(proxies, template=template, name_prefix=args.name_prefix)
    yaml_text = dump(config)

    try:
        _write_output(args.output, yaml_text)
    except OSError as exc:
        print(f"[error] cannot write output {args.output!r}: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":  # pragma: no cover - handled by __main__.py
    raise SystemExit(main())
