"""Tests for the stdlib-only YAML emitter and minimal loader."""

from __future__ import annotations

import pytest

from v2ray2yaml.yamlgen import YAMLError, dump, load


# ---------------------------------------------------------------------------
# Scalar formatting
# ---------------------------------------------------------------------------


def test_dump_simple_scalars():
    assert dump(None) == "null\n"
    assert dump(True) == "true\n"
    assert dump(False) == "false\n"
    assert dump(0) == "0\n"
    assert dump(42) == "42\n"
    assert dump(1.5) == "1.5\n"
    assert dump("plain") == "plain\n"
    assert dump("with space") == "with space\n"


def test_dump_quotes_ambiguous_strings():
    # Empty string MUST be quoted.
    assert dump("") == "''\n"
    # Strings that look like numbers must be quoted so they round-trip as str.
    assert dump("123") == "'123'\n"
    # Reserved YAML words must be quoted when they are strings.
    assert dump("true") == "'true'\n"
    assert dump("null") == "'null'\n"
    # Strings starting with '-' must be quoted (could look like a sequence item).
    assert dump("- dash") == "'- dash'\n"
    # Strings containing ': ' must be quoted (ambiguous with mapping).
    assert dump("with: colon") == "'with: colon'\n"
    # '#' must be quoted to avoid comment interpretation.
    assert dump("with#hash") == "'with#hash'\n"
    assert dump("with #hash") == "'with #hash'\n"
    # Internal single quotes are escaped by doubling.
    assert dump("can't") == "'can''t'\n"


def test_dump_list_of_dicts_block_shape():
    text = dump({"proxies": [{"name": "foo", "type": "vmess", "port": 443}]})
    # The first key of each mapping shares the dash line, remaining keys
    # are indented two spaces deeper than the dash.
    assert "proxies:\n" in text
    assert "  - name: foo\n" in text
    assert "    type: vmess\n" in text
    assert "    port: 443\n" in text


def test_dump_then_load_roundtrip_nested():
    obj = {
        "proxies": [
            {"name": "a", "type": "vmess", "port": 443, "tls": True, "alpn": ["h2", "http/1.1"]},
            {"name": "b", "type": "vless", "port": 8443, "tls": False},
        ],
        "proxy-groups": [
            {"name": "PROXY", "type": "select", "proxies": ["auto", "DIRECT", "a", "b"]},
        ],
        "rules": ["MATCH,PROXY"],
        "meta": {"note": None, "count": 2, "flag": True},
    }
    assert load(dump(obj)) == obj


def test_dump_then_load_preserves_quoted_string_vs_number():
    # The key fact: the string "123" must survive as a string, not an int.
    obj = {"port_str": "123", "port_int": 123, "bool_str": "true", "flag": True, "blank": ""}
    parsed = load(dump(obj))
    assert parsed["port_str"] == "123" and isinstance(parsed["port_str"], str)
    assert parsed["port_int"] == 123 and isinstance(parsed["port_int"], int)
    assert parsed["bool_str"] == "true" and isinstance(parsed["bool_str"], str)
    assert parsed["flag"] is True
    assert parsed["blank"] == ""


def test_dump_then_load_chinese_string():
    obj = {"name": "中文节点", "region": "香港-01"}
    text = dump(obj)
    # Chinese should be emitted directly (UTF-8), no escapes.
    assert "中文节点" in text
    assert load(text) == obj


def test_load_accepts_empty_flow_sentinels():
    # Empty collections are the one place where flow-style is tolerated.
    assert load("items: []\n") == {"items": []}
    assert load("opts: {}\n") == {"opts": {}}


def test_load_rejects_tab_indentation():
    # YAML forbids tabs in leading whitespace; our loader must refuse them.
    with pytest.raises(YAMLError):
        load("a:\n\tb: 1\n")


def test_load_rejects_flow_style_collections():
    # Non-empty flow style collections must raise.
    with pytest.raises(YAMLError):
        load("key: [a, b]\n")
    with pytest.raises(YAMLError):
        load("key: {a: b}\n")


# ---------------------------------------------------------------------------
# Control characters + double-quote emitter (v1 review issue #1)
# ---------------------------------------------------------------------------


def test_dump_uses_double_quotes_for_newline_in_scalar():
    # A scalar containing a raw newline cannot survive single-quoted form.
    # The dumper must switch to double-quoted with a \n escape.
    text = dump({"name": "alpha\nbeta"})
    # The literal newline must NOT appear mid-scalar; the escape must.
    assert text == 'name: "alpha\\nbeta"\n'


def test_dump_double_quotes_escape_other_control_chars():
    obj = {"v": "tab:\tend", "w": "cr:\rend", "x": "bell:\x07end"}
    text = dump(obj)
    # Tab -> \t, CR -> \r, other C0 -> \xNN form.
    assert '"tab:\\tend"' in text
    assert '"cr:\\rend"' in text
    assert '"bell:\\x07end"' in text


def test_dump_double_quotes_escape_backslash_and_quote():
    # Backslash and double quote are only escaped when the string actually
    # takes the double-quoted path, which happens when the string contains
    # a control character (single-quoted YAML has no escape syntax for those).
    obj = {"a": 'has "quote" and \\ backslash\nplus newline'}
    text = dump(obj)
    assert text == 'a: "has \\"quote\\" and \\\\ backslash\\nplus newline"\n'
    # And it must round-trip through the loader.
    assert load(text) == obj


def test_dump_then_load_roundtrips_newline_in_string():
    # The whole point of the fix: a scalar with a newline must survive a
    # dump+load cycle through our own loader.
    obj = {"proxies": [{"name": "alpha\nbeta", "type": "vmess"}]}
    parsed = load(dump(obj))
    assert parsed == obj
    assert parsed["proxies"][0]["name"] == "alpha\nbeta"


def test_load_accepts_double_quoted_string():
    # The loader must now accept double-quoted scalars (the dumper emits them).
    assert load('a: "plain"\n') == {"a": "plain"}
    assert load('a: "line1\\nline2"\n') == {"a": "line1\nline2"}
    assert load('a: "with \\"quote\\""\n') == {"a": 'with "quote"'}
    assert load('a: "hex\\x09tab"\n') == {"a": "hex\ttab"}


# ---------------------------------------------------------------------------
# Widened _NUMBER_RE (v1 review issue #3)
# ---------------------------------------------------------------------------


def test_dump_quotes_yaml12_hex_and_octal_integer_strings():
    # Hex / octal integer literals must be quoted so they round-trip as str.
    assert dump({"x": "0x10"}) == "x: '0x10'\n"
    assert dump({"x": "0X1F"}) == "x: '0X1F'\n"
    assert dump({"x": "0o17"}) == "x: '0o17'\n"
    assert dump({"x": "0O7"}) == "x: '0O7'\n"


def test_dump_quotes_yaml12_special_floats_as_strings():
    assert dump({"x": ".inf"}) == "x: '.inf'\n"
    assert dump({"x": "-.inf"}) == "x: '-.inf'\n"
    assert dump({"x": "+.inf"}) == "x: '+.inf'\n"
    assert dump({"x": ".nan"}) == "x: '.nan'\n"
    assert dump({"x": ".NaN"}) == "x: '.NaN'\n"


def test_dump_quotes_yaml12_scientific_notation_strings():
    # Strings that look like scientific notation must be quoted.
    assert dump({"x": "1e5"}) == "x: '1e5'\n"
    assert dump({"x": "-1.5E-3"}) == "x: '-1.5E-3'\n"
    assert dump({"x": "+6.022e23"}) == "x: '+6.022e23'\n"


def test_dump_then_load_preserves_yaml12_numeric_strings():
    obj = {"a": "0x10", "b": ".inf", "c": ".nan", "d": "0o17", "e": "1e5"}
    parsed = load(dump(obj))
    for k, v in obj.items():
        assert parsed[k] == v
        assert isinstance(parsed[k], str)


# ---------------------------------------------------------------------------
# v2 review issue #1: Unicode line terminators route through double-quote
# ---------------------------------------------------------------------------


def test_dump_escapes_unicode_line_separator_as_unicode_escape():
    # U+2028 (LINE SEPARATOR) is a YAML 1.2 line break and must not survive
    # as a raw code point in the output, otherwise a conforming parser will
    # split the scalar mid-line. It must be escaped via \uNNNN.
    text = dump({"name": "alpha\u2028beta"})
    assert text == 'name: "alpha\\u2028beta"\n'
    # And it must round-trip cleanly through our own loader.
    assert load(text) == {"name": "alpha\u2028beta"}


def test_dump_escapes_nel_and_paragraph_separator():
    # NEL (U+0085) and PARAGRAPH SEPARATOR (U+2029) likewise.
    obj = {
        "nel": "a\u0085b",
        "ps": "a\u2029b",
    }
    text = dump(obj)
    assert '"a\\u0085b"' in text
    assert '"a\\u2029b"' in text
    assert load(text) == obj


def test_load_accepts_long_unicode_escape():
    # \UNNNNNNNN (8 hex digits) must also be accepted on the loader side.
    assert load('a: "\\U00002028"\n') == {"a": "\u2028"}
    assert load('a: "\\U0001F600"\n') == {"a": "\U0001f600"}


# ---------------------------------------------------------------------------
# v2 review issue #2: loader must NOT interpret exponent / leading-dot /
# trailing-dot strings as numbers (the dumper never emits those forms bare,
# so the loader should treat them as plain strings).
# ---------------------------------------------------------------------------


def test_load_leaves_scientific_notation_as_string():
    # Pre-v2 behavior: a hand-authored template with bare ``1e5`` loaded as
    # the string ``"1e5"``. The narrower _LOADER_NUMBER_RE restores that.
    assert load("a: 1e5\n") == {"a": "1e5"}
    assert load("a: -1.5E-3\n") == {"a": "-1.5E-3"}


def test_load_leaves_leading_dot_and_trailing_dot_as_string():
    assert load("a: .5\n") == {"a": ".5"}
    assert load("a: 1.\n") == {"a": "1."}
    assert load("a: -.5\n") == {"a": "-.5"}


def test_load_still_parses_plain_ints_and_floats():
    # Regression guard: plain decimal int/float must keep working.
    assert load("a: 0\n") == {"a": 0}
    assert load("a: 42\n") == {"a": 42}
    assert load("a: -3\n") == {"a": -3}
    assert load("a: 1.5\n") == {"a": 1.5}
    assert load("a: -2.5\n") == {"a": -2.5}
    # And the types must be correct, not just the values.
    parsed = load("a: 42\nb: 1.5\n")
    assert isinstance(parsed["a"], int)
    assert isinstance(parsed["b"], float)
