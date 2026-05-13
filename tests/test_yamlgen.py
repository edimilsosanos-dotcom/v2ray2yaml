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
