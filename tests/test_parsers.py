"""Tests for URI / subscription parsers."""

from __future__ import annotations

import base64
import json
from typing import Dict, List

import pytest

from v2ray2yaml.parsers import (
    decode_subscription,
    parse_links,
    parse_vless,
    parse_vmess,
)


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------


def _vmess_uri(payload: Dict[str, object], *, urlsafe: bool = False) -> str:
    """Encode a vmess JSON payload into a ``vmess://<base64>`` URI."""
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if urlsafe:
        # urlsafe, no padding (a common server encoding)
        return "vmess://" + base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    return "vmess://" + base64.b64encode(raw).decode("ascii")


def _vmess_payload(**overrides: object) -> Dict[str, object]:
    base: Dict[str, object] = {
        "v": "2",
        "ps": "node-A",
        "add": "1.2.3.4",
        "port": "443",
        "id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "aid": "0",
        "scy": "auto",
        "net": "tcp",
        "type": "none",
        "host": "",
        "path": "",
        "tls": "",
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# parse_vmess
# ---------------------------------------------------------------------------


def test_parse_vmess_standard_base64():
    uri = _vmess_uri(_vmess_payload(ps="std", add="1.1.1.1", port="8443", tls="tls"))
    d = parse_vmess(uri)
    assert d["protocol"] == "vmess"
    assert d["name"] == "std"
    assert d["server"] == "1.1.1.1"
    assert d["port"] == 8443
    assert d["uuid"] == "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    assert d["tls_mode"] == "tls"
    assert d["network"] == "tcp"


def test_parse_vmess_urlsafe_unpadded_base64():
    # Construct a payload whose base64 encoding actually needs padding,
    # so that stripping '=' forces the parser's auto-pad path.
    payload = _vmess_payload(ps="urlsafe", add="example.invalid", port="12345")
    uri = _vmess_uri(payload, urlsafe=True)
    # Sanity: the encoded portion must not end with '='.
    assert not uri.endswith("=")
    d = parse_vmess(uri)
    assert d["name"] == "urlsafe"
    assert d["server"] == "example.invalid"
    assert d["port"] == 12345


def test_parse_vmess_ws_populates_host_and_path():
    uri = _vmess_uri(
        _vmess_payload(net="ws", host="ws.example.com", path="/ray", tls="tls")
    )
    d = parse_vmess(uri)
    assert d["network"] == "ws"
    assert d["host"] == "ws.example.com"
    assert d["path"] == "/ray"
    # When no explicit sni, the host propagates into sni.
    assert d["sni"] == "ws.example.com"


def test_parse_vmess_grpc_keeps_path_as_service_name_source():
    # VMess encodes the grpc service name in the `path` field; the parser
    # must keep it verbatim so clash.py can use it as grpc-service-name.
    uri = _vmess_uri(_vmess_payload(net="grpc", path="my-grpc-service"))
    d = parse_vmess(uri)
    assert d["network"] == "grpc"
    assert d["path"] == "my-grpc-service"


def test_parse_vmess_tcp_http_header_type():
    uri = _vmess_uri(
        _vmess_payload(net="tcp", type="http", host="h.example.com", path="/api")
    )
    d = parse_vmess(uri)
    assert d["network"] == "tcp"
    assert d["header_type"] == "http"
    assert d["host"] == "h.example.com"
    assert d["path"] == "/api"


def test_parse_vmess_aid_string_coerced_to_int():
    uri = _vmess_uri(_vmess_payload(aid="0"))
    d = parse_vmess(uri)
    assert d["alterId"] == 0
    assert isinstance(d["alterId"], int)


# ---------------------------------------------------------------------------
# parse_vless
# ---------------------------------------------------------------------------


UUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def test_parse_vless_basic_tcp_tls():
    uri = (
        f"vless://{UUID}@1.2.3.4:443"
        "?encryption=none&security=tls&sni=example.com&type=tcp#simple"
    )
    d = parse_vless(uri)
    assert d["protocol"] == "vless"
    assert d["name"] == "simple"
    assert d["server"] == "1.2.3.4"
    assert d["port"] == 443
    assert d["uuid"] == UUID
    assert d["tls_mode"] == "tls"
    assert d["network"] == "tcp"
    assert d["sni"] == "example.com"


def test_parse_vless_reality_fields():
    uri = (
        f"vless://{UUID}@r.example.com:443"
        "?encryption=none&security=reality&sni=example.com"
        "&fp=chrome&pbk=SOMEPUBLIC&sid=cafebabe"
        "&flow=xtls-rprx-vision&type=tcp#reality-node"
    )
    d = parse_vless(uri)
    assert d["tls_mode"] == "reality"
    assert d["pbk"] == "SOMEPUBLIC"
    assert d["sid"] == "cafebabe"
    assert d["flow"] == "xtls-rprx-vision"
    assert d["fp"] == "chrome"


def test_parse_vless_ws_with_encoded_path():
    uri = (
        f"vless://{UUID}@ws.example.com:443"
        "?encryption=none&security=tls&type=ws&host=ws.example.com&path=%2Fws#wsnode"
    )
    d = parse_vless(uri)
    assert d["network"] == "ws"
    # %2F must URL-decode to a literal forward slash.
    assert d["path"] == "/ws"
    assert d["host"] == "ws.example.com"


def test_parse_vless_grpc_service_name():
    uri = (
        f"vless://{UUID}@g.example.com:443"
        "?encryption=none&security=tls&type=grpc&serviceName=foo.bar.Service#grpcnode"
    )
    d = parse_vless(uri)
    assert d["network"] == "grpc"
    assert d["service_name"] == "foo.bar.Service"


def test_parse_vless_allow_insecure_sets_skip_cert_verify():
    uri_on = (
        f"vless://{UUID}@i.example.com:443"
        "?encryption=none&security=tls&allowInsecure=1&type=tcp#insecure"
    )
    uri_off = (
        f"vless://{UUID}@i.example.com:443"
        "?encryption=none&security=tls&allowInsecure=0&type=tcp#secure"
    )
    assert parse_vless(uri_on)["skip_cert_verify"] is True
    assert parse_vless(uri_off)["skip_cert_verify"] is False


def test_parse_vless_fragment_chinese_percent_encoded():
    uri = (
        f"vless://{UUID}@c.example.com:443"
        "?encryption=none&security=tls&type=tcp#%E4%B8%AD%E6%96%87"
    )
    d = parse_vless(uri)
    assert d["name"] == "中文"


# ---------------------------------------------------------------------------
# decode_subscription + parse_links
# ---------------------------------------------------------------------------


def test_decode_subscription_roundtrip_base64_blob():
    vmess = _vmess_uri(_vmess_payload(ps="sub-a"))
    vless = (
        f"vless://{UUID}@b.example.com:443"
        "?encryption=none&security=tls&type=tcp#sub-b"
    )
    blob = vmess + "\n" + vless + "\n"
    encoded = base64.b64encode(blob.encode("utf-8")).decode("ascii")
    assert "vmess://" not in encoded  # sanity
    decoded = decode_subscription(encoded)
    assert "vmess://" in decoded
    assert "vless://" in decoded


def test_decode_subscription_returns_text_unchanged_when_already_decoded():
    text = "vmess://foo\nvless://bar\n"
    assert decode_subscription(text) == text


def test_parse_links_mixed_blob_with_invalid_line():
    records: List[str] = []
    logger = records.append

    vmess = _vmess_uri(_vmess_payload(ps="valid-vmess"))
    vless = (
        f"vless://{UUID}@v.example.com:443"
        "?encryption=none&security=tls&type=tcp#valid-vless"
    )
    blob = "\n".join(
        [
            "# this is a comment line",
            "",
            vmess,
            "vmess://not-actually-base64-****",  # malformed payload
            vless,
            "",
        ]
    )
    result = parse_links(blob, logger=logger)
    assert len(result) == 2
    names = [r["name"] for r in result]
    assert "valid-vmess" in names
    assert "valid-vless" in names
    # The invalid line must have produced at least one warning.
    assert any("vmess" in msg.lower() for msg in records)


def test_parse_links_trojan_is_logged_and_skipped():
    records: List[str] = []
    blob = "trojan://password@t.example.com:443#trojan-node\n"
    result = parse_links(blob, logger=records.append)
    assert result == []
    assert any("unsupported" in msg.lower() for msg in records)


def test_parse_vmess_rejects_non_vmess_uri():
    with pytest.raises(ValueError):
        parse_vmess("vless://whatever")


def test_parse_vless_rejects_non_vless_uri():
    with pytest.raises(ValueError):
        parse_vless("vmess://whatever")


# ---------------------------------------------------------------------------
# Review issue #4: VMess verify_cert -> skip_cert_verify inversion
# ---------------------------------------------------------------------------


def test_parse_vmess_verify_cert_false_inverts_to_skip_cert_verify_true():
    uri = _vmess_uri(_vmess_payload(verify_cert=False, tls="tls"))
    d = parse_vmess(uri)
    assert d["skip_cert_verify"] is True


def test_parse_vmess_verify_cert_true_inverts_to_skip_cert_verify_false():
    uri = _vmess_uri(_vmess_payload(verify_cert=True, tls="tls"))
    d = parse_vmess(uri)
    assert d["skip_cert_verify"] is False


def test_parse_vmess_verify_cert_string_values_accepted():
    # Some servers emit the field as a string rather than a bool.
    d_true = parse_vmess(_vmess_uri(_vmess_payload(verify_cert="true", tls="tls")))
    d_false = parse_vmess(_vmess_uri(_vmess_payload(verify_cert="false", tls="tls")))
    assert d_true["skip_cert_verify"] is False
    assert d_false["skip_cert_verify"] is True


def test_parse_vmess_without_verify_cert_leaves_skip_unset():
    # When the payload carries no verify_cert, the intermediate dict must
    # hold None so the mapper can omit skip-cert-verify entirely.
    d = parse_vmess(_vmess_uri(_vmess_payload(tls="tls")))
    assert d["skip_cert_verify"] is None


# ---------------------------------------------------------------------------
# IPv6 host round-trip (review: test coverage gaps)
# ---------------------------------------------------------------------------


def test_parse_vless_ipv6_host_strips_brackets():
    # urlparse.hostname returns the IPv6 literal without brackets. The
    # intermediate dict must carry the bracket-free form so clash.py can
    # emit `server: <addr>` and the YAML dumper will quote it because of
    # the colons.
    uri = f"vless://{UUID}@[2001:db8::1]:443?encryption=none&security=tls&type=tcp#v6"
    d = parse_vless(uri)
    assert d["server"] == "2001:db8::1"
    assert d["port"] == 443
    assert d["name"] == "v6"


def test_ipv6_server_gets_quoted_in_yaml_output():
    # End-to-end: the colons in an IPv6 literal must trigger the emitter's
    # quoting so the output remains valid YAML (otherwise `server: 2001:db8::1`
    # would be parsed as a mapping key).
    from v2ray2yaml.clash import to_clash_proxy
    from v2ray2yaml.yamlgen import dump, load

    uri = f"vless://{UUID}@[2001:db8::1]:443?encryption=none&security=tls&type=tcp#v6"
    proxy = to_clash_proxy(parse_vless(uri))
    text = dump({"proxies": [proxy]})
    # The server value must be quoted (either single or double) because of
    # the colons.
    assert "server: '2001:db8::1'" in text or 'server: "2001:db8::1"' in text
    # And must round-trip through our loader back to the original literal.
    parsed = load(text)
    assert parsed["proxies"][0]["server"] == "2001:db8::1"
