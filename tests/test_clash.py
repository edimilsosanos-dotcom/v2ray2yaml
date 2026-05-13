"""Tests for the Clash/Mihomo mapping and config assembly."""

from __future__ import annotations

from typing import Any, Dict

from v2ray2yaml.clash import build_config, dedup_names, to_clash_proxy


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _vmess_norm(**overrides: Any) -> Dict[str, Any]:
    base: Dict[str, Any] = {
        "protocol": "vmess",
        "name": "vm-node",
        "server": "1.2.3.4",
        "port": 443,
        "uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "alterId": 0,
        "cipher": "auto",
        "network": "tcp",
        "header_type": "",
        "tls_mode": "",
        "host": "",
        "sni": "",
        "path": "",
        "alpn": [],
        "fp": "",
        "skip_cert_verify": None,
        "pbk": "",
        "sid": "",
        "service_name": "",
        "flow": "",
    }
    base.update(overrides)
    return base


def _vless_norm(**overrides: Any) -> Dict[str, Any]:
    base = _vmess_norm()
    base.update(
        {
            "protocol": "vless",
            "name": "vl-node",
            "alterId": 0,
            "cipher": "",
        }
    )
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# VMess transport-specific options
# ---------------------------------------------------------------------------


def test_vmess_ws_emits_ws_opts_with_host_header():
    n = _vmess_norm(network="ws", host="ws.example.com", path="/ray", tls_mode="tls")
    p = to_clash_proxy(n)
    assert p["type"] == "vmess"
    assert p["network"] == "ws"
    assert p["ws-opts"] == {"path": "/ray", "headers": {"Host": "ws.example.com"}}


def test_vmess_grpc_uses_path_as_service_name():
    # For VMess, the intermediate dict carries the grpc-service-name in `path`.
    n = _vmess_norm(network="grpc", path="my.svc.Name", tls_mode="tls")
    p = to_clash_proxy(n)
    assert p["network"] == "grpc"
    assert p["grpc-opts"] == {"grpc-service-name": "my.svc.Name"}


def test_vmess_h2_host_is_a_list():
    n = _vmess_norm(network="h2", host="h2.example.com", path="/h2", tls_mode="tls")
    p = to_clash_proxy(n)
    assert p["network"] == "h2"
    assert p["h2-opts"]["host"] == ["h2.example.com"]
    assert p["h2-opts"]["path"] == "/h2"


def test_vmess_tcp_http_header_lists():
    n = _vmess_norm(
        network="tcp",
        header_type="http",
        host="h.example.com",
        path="/api",
    )
    p = to_clash_proxy(n)
    assert p["network"] == "tcp"
    assert p["http-opts"]["method"] == "GET"
    assert p["http-opts"]["path"] == ["/api"]
    assert p["http-opts"]["headers"]["Host"] == ["h.example.com"]


# ---------------------------------------------------------------------------
# VLESS-specific options
# ---------------------------------------------------------------------------


def test_vless_reality_defaults_client_fingerprint_to_chrome():
    n = _vless_norm(
        tls_mode="reality",
        sni="example.com",
        pbk="PUBLIC123",
        sid="cafebabe",
        network="tcp",
        fp="",  # explicitly absent
    )
    p = to_clash_proxy(n)
    assert p["type"] == "vless"
    assert p["tls"] is True
    assert p["client-fingerprint"] == "chrome"
    assert p["reality-opts"] == {
        "public-key": "PUBLIC123",
        "short-id": "cafebabe",
    }


def test_vless_with_flow_emits_flow_key():
    n = _vless_norm(
        tls_mode="reality",
        flow="xtls-rprx-vision",
        pbk="K",
        sid="S",
    )
    p = to_clash_proxy(n)
    assert p["flow"] == "xtls-rprx-vision"


def test_skip_cert_verify_only_when_set():
    # When the intermediate dict has no skip_cert_verify hint, the Clash
    # proxy dict must not contain the key at all.
    absent = to_clash_proxy(_vless_norm(tls_mode="tls", skip_cert_verify=None))
    assert "skip-cert-verify" not in absent
    # When the hint is set to False, the key must still be emitted.
    explicit_false = to_clash_proxy(_vless_norm(tls_mode="tls", skip_cert_verify=False))
    assert explicit_false["skip-cert-verify"] is False
    # When True, ditto.
    explicit_true = to_clash_proxy(_vless_norm(tls_mode="tls", skip_cert_verify=True))
    assert explicit_true["skip-cert-verify"] is True


def test_alpn_list_preserved():
    n = _vless_norm(tls_mode="tls", alpn=["h2", "http/1.1"])
    p = to_clash_proxy(n)
    assert p["alpn"] == ["h2", "http/1.1"]


# ---------------------------------------------------------------------------
# build_config / dedup
# ---------------------------------------------------------------------------


def test_build_config_default_groups_and_rules():
    p1 = to_clash_proxy(_vmess_norm(name="A", server="1.1.1.1"))
    p2 = to_clash_proxy(_vless_norm(name="B", server="2.2.2.2"))
    cfg = build_config([p1, p2])

    assert cfg["rules"] == ["MATCH,PROXY"]

    groups = cfg["proxy-groups"]
    assert [g["name"] for g in groups] == ["PROXY", "auto"]

    proxy_group = groups[0]
    assert proxy_group["type"] == "select"
    assert proxy_group["proxies"] == ["auto", "DIRECT", "A", "B"]

    auto_group = groups[1]
    assert auto_group["type"] == "url-test"
    assert auto_group["proxies"] == ["A", "B"]
    assert auto_group["url"] == "http://www.gstatic.com/generate_204"
    assert auto_group["interval"] == 300


def test_name_prefix_applied_before_dedup():
    p1 = to_clash_proxy(_vmess_norm(name="same"))
    p2 = to_clash_proxy(_vmess_norm(name="same"))
    p3 = to_clash_proxy(_vmess_norm(name="same"))
    cfg = build_config([p1, p2, p3], name_prefix="JP-")
    names = [p["name"] for p in cfg["proxies"]]
    # Prefix applied first, then dedup.
    assert names == ["JP-same", "JP-same #2", "JP-same #3"]
    # The proxy-groups must reference the deduplicated names too.
    auto = next(g for g in cfg["proxy-groups"] if g["name"] == "auto")
    assert auto["proxies"] == names


def test_dedup_names_mutates_in_place():
    items = [{"name": "same"}, {"name": "same"}, {"name": "same"}]
    dedup_names(items)
    assert [p["name"] for p in items] == ["same", "same #2", "same #3"]


def test_build_config_with_template_substitutes_sentinel():
    template = {
        "mixed-port": 7890,
        "proxy-groups": [
            {
                "name": "MY-GROUP",
                "type": "select",
                "proxies": ["DIRECT", "__PROXIES__"],
            },
            {
                "name": "AUTO-FROM-TEMPLATE",
                "type": "url-test",
                "proxies": ["__PROXIES__"],
                "url": "http://connectivitycheck.gstatic.com/generate_204",
                "interval": 600,
            },
        ],
        "rules": ["MATCH,MY-GROUP"],
    }
    p1 = to_clash_proxy(_vmess_norm(name="A"))
    p2 = to_clash_proxy(_vless_norm(name="B"))
    cfg = build_config([p1, p2], template=template)

    # Proxies are injected.
    assert cfg["proxies"] == [p1, p2]
    # The top-level scalar from the template is preserved.
    assert cfg["mixed-port"] == 7890
    # Rules are taken from the template, not overwritten.
    assert cfg["rules"] == ["MATCH,MY-GROUP"]

    my_group = cfg["proxy-groups"][0]
    assert my_group["proxies"] == ["DIRECT", "A", "B"]

    auto_group = cfg["proxy-groups"][1]
    assert auto_group["proxies"] == ["A", "B"]
    assert auto_group["url"] == "http://connectivitycheck.gstatic.com/generate_204"
    assert auto_group["interval"] == 600


def test_build_config_sets_udp_and_tls_flag():
    p = to_clash_proxy(_vless_norm(tls_mode="tls"))
    assert p["udp"] is True
    assert p["tls"] is True
    # no TLS -> tls is False
    p2 = to_clash_proxy(_vmess_norm(tls_mode=""))
    assert p2["tls"] is False
