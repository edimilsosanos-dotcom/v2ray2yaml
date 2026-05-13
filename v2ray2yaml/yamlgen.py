"""Minimal, stdlib-only YAML emitter and loader.

The emitter (:func:`dump`) targets a block-style YAML subset sufficient for
emitting Clash/Mihomo configuration files. It supports:

* ``dict`` mappings with 2-space block indentation
* ``list`` sequences with ``- `` prefix (and the "first key on dash line"
  idiom for lists of dicts)
* Scalars: ``None`` -> ``null``, ``bool`` -> ``true``/``false``,
  ``int``/``float`` via :func:`str`, ``str`` emitted bare, single-quoted,
  or double-quoted. Double-quoted form is selected for any string
  containing a control character (anything ``< 0x20`` or ``0x7F``, plus
  the YAML 1.2 Unicode line terminators ``0x85``/``0x2028``/``0x2029``)
  since YAML 1.2 single-quoted scalars have no escape for
  ``\\n``/``\\t``/etc. Supported double-quote escapes (both on emit and
  load): ``\\n``, ``\\t``, ``\\r``, ``\\\"``, ``\\\\``, ``\\0``, ``\\xNN``
  for other C0 controls, and ``\\uNNNN`` / ``\\UNNNNNNNN`` for Unicode
  line terminators.

The loader (:func:`load`) is **only** guaranteed to understand the subset
that :func:`dump` produces. It intentionally rejects tab indentation and
general flow style (``[a, b]`` or ``{a: b}``) except the empty sentinels
``[]`` and ``{}`` that :func:`dump` uses for empty containers. This loader
exists solely so the ``--template`` CLI flag can merge a user-supplied
Clash template written in the same block-style dialect.
"""

from __future__ import annotations

import re
from typing import Any, List, Tuple

__all__ = ["dump", "load", "YAMLError"]


class YAMLError(ValueError):
    """Raised for parse errors the minimal loader refuses to handle."""


# ---------------------------------------------------------------------------
# Scalar formatting
# ---------------------------------------------------------------------------

_RESERVED_WORDS = {
    "true", "false", "null", "yes", "no", "on", "off", "~",
}

# YAML 1.2 core-schema numeric forms that must round-trip as strings when
# they appear as scalar *strings* (as opposed to ints/floats). We quote any
# string that would otherwise be parsed as a number by a YAML 1.2 loader.
#
# Covered forms:
#   - Decimal int / float, optionally signed, optional scientific exponent
#     (e.g. ``42``, ``-3.14``, ``1e-5``, ``+6.022E23``)
#   - Special floats: ``.inf``, ``-.inf``, ``+.inf``, ``.nan`` (case-insensitive)
#   - Hex integers: ``0x[0-9a-fA-F]+``
#   - Octal integers: ``0o[0-7]+``
_NUMBER_RE = re.compile(
    r"""
    ^(?:
        [-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?        # 1, -1, 1.5, 1., 1e5, -1.5E-3
      | [-+]?\.\d+(?:[eE][-+]?\d+)?                # .5, -.5e2
      | [-+]?\.(?:inf|Inf|INF)                     # .inf, -.inf, +.inf
      | \.(?:nan|NaN|NAN)                          # .nan
      | 0[xX][0-9a-fA-F]+                          # 0x10
      | 0[oO][0-7]+                                # 0o17
    )$
    """,
    re.VERBOSE,
)

# Characters that require quoting when they appear anywhere in the string.
_SPECIAL_ANYWHERE = set(":#&*!|>'\"%@`")

# Characters that require quoting when they appear at the start of the string.
_SPECIAL_START = set("-?[]{},")


def _has_control_char(s: str) -> bool:
    """Return True if ``s`` contains any control or YAML line-terminator char.

    Control characters cannot survive a single-quoted YAML scalar (which
    has no escape syntax), so the emitter must switch to double-quoted.
    The Unicode line terminators NEL (U+0085), LINE SEPARATOR (U+2028),
    and PARAGRAPH SEPARATOR (U+2029) are treated as line breaks by a
    conforming YAML 1.2 parser, so they are included here.
    """
    for ch in s:
        code = ord(ch)
        if code < 0x20 or code == 0x7F or code in (0x85, 0x2028, 0x2029):
            return True
    return False


def _needs_quote(s: str) -> bool:
    if s == "":
        return True
    low = s.lower()
    if low in _RESERVED_WORDS:
        return True
    if _NUMBER_RE.match(s):
        return True
    # leading / trailing whitespace is ambiguous
    if s[0] in " \t" or s[-1] in " \t":
        return True
    if s[0] in _SPECIAL_START:
        return True
    if ": " in s or " #" in s or "\t#" in s or s.endswith(":"):
        return True
    for ch in s:
        if ch in _SPECIAL_ANYWHERE:
            return True
        code = ord(ch)
        if code < 0x20 or code == 0x7F or code in (0x85, 0x2028, 0x2029):
            return True
    return False


def _double_quote(s: str) -> str:
    """Emit ``s`` as a double-quoted YAML scalar with standard escapes."""
    out = ['"']
    for ch in s:
        code = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\0":
            out.append("\\0")
        elif code in (0x85, 0x2028, 0x2029):
            # YAML 1.2 Unicode line terminators: emit as \uNNNN so the
            # scalar cannot be split mid-line by a conforming parser.
            out.append(f"\\u{code:04x}")
        elif code < 0x20 or code == 0x7F:
            out.append(f"\\x{code:02x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _quote(s: str) -> str:
    # If the string contains control characters, single quotes cannot
    # represent it (YAML 1.2 single-quoted scalars have no escape syntax),
    # so fall back to double-quoted form.
    if _has_control_char(s):
        return _double_quote(s)
    return "'" + s.replace("'", "''") + "'"


def _format_scalar(v: Any) -> str:
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, int) and not isinstance(v, bool):
        return str(v)
    if isinstance(v, float):
        return str(v)
    if isinstance(v, str):
        return _quote(v) if _needs_quote(v) else s_safe(v)
    raise TypeError(f"Cannot dump scalar of type {type(v).__name__}: {v!r}")


def s_safe(s: str) -> str:
    # Bare strings must have no trailing newlines etc; we already know it's safe.
    return s


def _format_key(k: Any) -> str:
    if not isinstance(k, str):
        k = str(k)
    return _quote(k) if _needs_quote(k) else k


def _is_empty(v: Any) -> bool:
    if isinstance(v, (dict, list)) and not v:
        return True
    return False


# ---------------------------------------------------------------------------
# Dump
# ---------------------------------------------------------------------------


def dump(obj: Any) -> str:
    """Serialize ``obj`` to YAML text (always terminated with ``\\n``)."""
    lines: List[str] = []
    _dump(obj, lines, indent=0)
    if not lines:
        return "\n"
    text = "\n".join(lines)
    if not text.endswith("\n"):
        text += "\n"
    return text


def _dump(obj: Any, lines: List[str], indent: int) -> None:
    ind = " " * indent
    if isinstance(obj, dict):
        if not obj:
            lines.append(ind + "{}")
            return
        for k, v in obj.items():
            key_s = _format_key(k)
            if isinstance(v, dict) and v:
                lines.append(f"{ind}{key_s}:")
                _dump(v, lines, indent + 2)
            elif isinstance(v, list) and v:
                lines.append(f"{ind}{key_s}:")
                _dump(v, lines, indent + 2)
            else:
                lines.append(f"{ind}{key_s}: {_scalar_or_empty(v)}")
    elif isinstance(obj, list):
        if not obj:
            lines.append(ind + "[]")
            return
        for item in obj:
            if isinstance(item, dict) and item:
                keys = list(item.keys())
                first_k = keys[0]
                first_v = item[first_k]
                first_key_s = _format_key(first_k)
                if isinstance(first_v, dict) and first_v:
                    lines.append(f"{ind}- {first_key_s}:")
                    _dump(first_v, lines, indent + 4)
                elif isinstance(first_v, list) and first_v:
                    lines.append(f"{ind}- {first_key_s}:")
                    _dump(first_v, lines, indent + 4)
                else:
                    lines.append(f"{ind}- {first_key_s}: {_scalar_or_empty(first_v)}")
                for k in keys[1:]:
                    v = item[k]
                    key_s = _format_key(k)
                    if isinstance(v, dict) and v:
                        lines.append(f"{ind}  {key_s}:")
                        _dump(v, lines, indent + 4)
                    elif isinstance(v, list) and v:
                        lines.append(f"{ind}  {key_s}:")
                        _dump(v, lines, indent + 4)
                    else:
                        lines.append(f"{ind}  {key_s}: {_scalar_or_empty(v)}")
            elif isinstance(item, list) and item:
                lines.append(f"{ind}-")
                _dump(item, lines, indent + 2)
            else:
                lines.append(f"{ind}- {_scalar_or_empty(item)}")
    else:
        lines.append(ind + _format_scalar(obj))


def _scalar_or_empty(v: Any) -> str:
    if isinstance(v, dict) and not v:
        return "{}"
    if isinstance(v, list) and not v:
        return "[]"
    return _format_scalar(v)


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------


def _tokenize(text: str) -> List[Tuple[int, str]]:
    """Return a list of ``(indent, stripped_content)`` for non-blank lines."""
    tokens: List[Tuple[int, str]] = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        # Reject tabs anywhere in the leading whitespace (YAML forbids them).
        stripped_left = raw.lstrip(" \t")
        leading = raw[: len(raw) - len(stripped_left)]
        if "\t" in leading:
            raise YAMLError(
                f"Tab indentation is not allowed (line {lineno}): {raw!r}"
            )
        content = stripped_left.rstrip()
        if content == "":
            continue
        # Full-line comment
        if content.startswith("#"):
            continue
        tokens.append((len(leading), content))
    return tokens


def _split_key_value(text: str) -> Tuple[str, str]:
    """Split ``"key: value"`` / ``"key:"`` respecting quoted keys.

    Returns (key, value_text). ``value_text`` is the empty string when the
    mapping entry has no inline value (nested block follows).
    """
    if text.startswith("'"):
        # Scan for closing quote, doubling '' as escape.
        i = 1
        n = len(text)
        while i < n:
            if text[i] == "'":
                if i + 1 < n and text[i + 1] == "'":
                    i += 2
                    continue
                # closing quote
                key = text[1:i].replace("''", "'")
                rest = text[i + 1 :]
                break
            i += 1
        else:
            raise YAMLError(f"Unterminated quoted key: {text!r}")
        if rest.startswith(":"):
            value = rest[1:].lstrip(" ")
            return key, value
        raise YAMLError(f"Expected ':' after quoted key: {text!r}")
    if text.startswith('"'):
        # Scan for closing double quote, honoring backslash escapes.
        i = 1
        n = len(text)
        while i < n:
            if text[i] == "\\":
                i += 2
                continue
            if text[i] == '"':
                key = _parse_double_quoted(text[: i + 1])
                rest = text[i + 1 :]
                break
            i += 1
        else:
            raise YAMLError(f"Unterminated double-quoted key: {text!r}")
        if rest.startswith(":"):
            value = rest[1:].lstrip(" ")
            return key, value
        raise YAMLError(f"Expected ':' after double-quoted key: {text!r}")
    # Unquoted key: first ':' followed by space OR end-of-string.
    i = 0
    n = len(text)
    while i < n:
        if text[i] == ":":
            if i + 1 == n:
                return text[:i], ""
            if text[i + 1] == " ":
                return text[:i], text[i + 2 :].lstrip(" ")
        i += 1
    raise YAMLError(f"Not a mapping entry: {text!r}")


def _looks_like_mapping_entry(text: str) -> bool:
    try:
        _split_key_value(text)
    except YAMLError:
        return False
    return True


def _parse_double_quoted(text: str) -> str:
    """Parse a double-quoted YAML scalar, undoing ``_double_quote``."""
    if not text.endswith('"') or len(text) < 2:
        raise YAMLError(f"Unterminated double-quoted string: {text!r}")
    body = text[1:-1]
    out: List[str] = []
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        if i + 1 >= n:
            raise YAMLError(f"Trailing backslash in double-quoted string: {text!r}")
        nxt = body[i + 1]
        if nxt == "n":
            out.append("\n"); i += 2
        elif nxt == "t":
            out.append("\t"); i += 2
        elif nxt == "r":
            out.append("\r"); i += 2
        elif nxt == "\\":
            out.append("\\"); i += 2
        elif nxt == '"':
            out.append('"'); i += 2
        elif nxt == "0":
            out.append("\0"); i += 2
        elif nxt == "x":
            if i + 3 >= n:
                raise YAMLError(f"Truncated \\xNN escape in {text!r}")
            hex_s = body[i + 2 : i + 4]
            try:
                out.append(chr(int(hex_s, 16)))
            except ValueError as exc:
                raise YAMLError(f"Invalid \\xNN escape in {text!r}: {exc}") from exc
            i += 4
        elif nxt == "u":
            if i + 5 >= n:
                raise YAMLError(f"Truncated \\uNNNN escape in {text!r}")
            hex_s = body[i + 2 : i + 6]
            try:
                out.append(chr(int(hex_s, 16)))
            except ValueError as exc:
                raise YAMLError(f"Invalid \\uNNNN escape in {text!r}: {exc}") from exc
            i += 6
        elif nxt == "U":
            if i + 9 >= n:
                raise YAMLError(f"Truncated \\UNNNNNNNN escape in {text!r}")
            hex_s = body[i + 2 : i + 10]
            try:
                out.append(chr(int(hex_s, 16)))
            except (ValueError, OverflowError) as exc:
                raise YAMLError(
                    f"Invalid \\UNNNNNNNN escape in {text!r}: {exc}"
                ) from exc
            i += 10
        else:
            raise YAMLError(
                f"Unsupported escape '\\{nxt}' in double-quoted string: {text!r}"
            )
    return "".join(out)


# Loader-side numeric pattern: only matches the plain decimal int/float forms
# that ``str(int)`` / ``str(float)`` produce and that the dumper emits bare.
# Scientific notation (``1e5``), leading-dot (``.5``), trailing-dot (``1.``),
# special floats (``.inf``, ``.nan``), and hex/octal literals are intentionally
# excluded: the widened dumper ``_NUMBER_RE`` always quotes those forms, so
# the loader never needs to interpret them as numbers. This also preserves
# the pre-fix behavior where hand-authored templates with bare ``1e5``
# loaded as the string ``"1e5"`` rather than the float ``100000.0``.
_LOADER_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def _parse_scalar(text: str) -> Any:
    if text == "" or text == "~" or text.lower() == "null":
        return None
    if text.lower() == "true":
        return True
    if text.lower() == "false":
        return False
    if text == "{}":
        return {}
    if text == "[]":
        return []
    if text.startswith("{") or text.startswith("["):
        # We only support the empty flow forms above.
        raise YAMLError(
            f"Flow-style collections are not supported by this minimal loader: {text!r}"
        )
    if text.startswith("'"):
        if not text.endswith("'") or len(text) < 2:
            raise YAMLError(f"Unterminated single-quoted string: {text!r}")
        return text[1:-1].replace("''", "'")
    if text.startswith('"'):
        return _parse_double_quoted(text)
    if _LOADER_NUMBER_RE.match(text):
        if "." in text or "e" in text or "E" in text:
            return float(text)
        return int(text)
    return text


def load(text: str) -> Any:
    """Parse the block-style YAML subset produced by :func:`dump`."""
    tokens = _tokenize(text)
    if not tokens:
        return None

    pos = [0]

    def peek() -> Tuple[int, str] | None:
        if pos[0] < len(tokens):
            return tokens[pos[0]]
        return None

    def advance() -> None:
        pos[0] += 1

    def parse_block(base_indent: int) -> Any:
        tok = peek()
        if tok is None:
            return None
        ind, text = tok
        if ind != base_indent:
            return None
        if text.startswith("- ") or text == "-":
            return parse_sequence(base_indent)
        if _looks_like_mapping_entry(text):
            return parse_mapping(base_indent)
        advance()
        return _parse_scalar(text)

    def parse_mapping(base_indent: int) -> dict:
        d: dict = {}
        while True:
            tok = peek()
            if tok is None:
                break
            ind, text = tok
            if ind != base_indent:
                break
            if text.startswith("- ") or text == "-":
                break
            if not _looks_like_mapping_entry(text):
                break
            key, value = _split_key_value(text)
            advance()
            if value == "":
                nxt = peek()
                if nxt is not None and nxt[0] > base_indent:
                    d[key] = parse_block(nxt[0])
                else:
                    d[key] = None
            else:
                d[key] = _parse_scalar(value)
        return d

    def parse_sequence(base_indent: int) -> list:
        items: list = []
        while True:
            tok = peek()
            if tok is None:
                break
            ind, text = tok
            if ind != base_indent:
                break
            if text == "-":
                advance()
                nxt = peek()
                if nxt is not None and nxt[0] > base_indent:
                    items.append(parse_block(nxt[0]))
                else:
                    items.append(None)
                continue
            if not text.startswith("- "):
                break
            item_text = text[2:]
            advance()
            if item_text == "{}":
                items.append({})
                continue
            if item_text == "[]":
                items.append([])
                continue
            if _looks_like_mapping_entry(item_text):
                inner_indent = base_indent + 2
                d: dict = {}
                key, value = _split_key_value(item_text)
                if value == "":
                    nxt = peek()
                    if nxt is not None and nxt[0] > inner_indent:
                        d[key] = parse_block(nxt[0])
                    else:
                        d[key] = None
                else:
                    d[key] = _parse_scalar(value)
                # Continue with additional keys at inner_indent
                while True:
                    nxt = peek()
                    if nxt is None or nxt[0] != inner_indent:
                        break
                    ntext = nxt[1]
                    if ntext.startswith("- ") or ntext == "-":
                        break
                    if not _looks_like_mapping_entry(ntext):
                        break
                    k2, v2 = _split_key_value(ntext)
                    advance()
                    if v2 == "":
                        after = peek()
                        if after is not None and after[0] > inner_indent:
                            d[k2] = parse_block(after[0])
                        else:
                            d[k2] = None
                    else:
                        d[k2] = _parse_scalar(v2)
                items.append(d)
            else:
                items.append(_parse_scalar(item_text))
        return items

    base_indent = tokens[0][0]
    return parse_block(base_indent)
