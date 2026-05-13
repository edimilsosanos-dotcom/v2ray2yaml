"""Map normalized URI dicts to Clash/Mihomo proxy dicts and assemble configs.

Intermediate-dict convention
----------------------------

The dict produced by :mod:`v2ray2yaml.parsers` uses a shared key set across
protocols. One key has a protocol-dependent meaning that is worth calling
out explicitly:

``path``
    For VLESS the grpc service name lives in ``service_name`` and ``path``
    is used only by ``ws``/``h2``/``tcp+http`` transports. For VMess the
    ``path`` JSON field is overloaded at the URI level: when ``net == 'grpc'``
    the server puts the grpc service name in ``path``, so the parser keeps
    it verbatim and :func:`to_clash_proxy` reads ``path`` as the grpc
    service name for VMess only. See the ``grpc_name`` assignment below.
"""

from __future__ import annotations

import sys
from typing import Any, Callable, Dict, List, Optional

__all__ = ["to_clash_proxy", "build_config", "dedup_names"]

Logger = Callable[[str], None]


def _default_logger(msg: str) -> None:
    print(f"[warn] {msg}", file=sys.stderr)


_REALITY_MODES = {"reality", "xtls"}
_KNOWN_NETWORKS = {"tcp", "ws", "grpc", "h2"}


def _bool_tls(tls_mode: str) -> bool:
    tls_mode = (tls_mode or "").lower()
    return tls_mode in ("tls", "reality", "xtls")


def to_clash_proxy(
    normalized: Dict[str, Any],
    logger: Optional[Logger] = None,
) -> Dict[str, Any]:
    """Convert a normalized VMess/VLESS intermediate dict to a Clash proxy dict.

    The output dict is ordered in a way that matches common Clash examples:
    name, type, server, port, uuid, vmess-specific (alterId/cipher), udp,
    tls/servername/flow/client-fingerprint/skip-cert-verify/alpn, network,
    network-specific opts, and finally reality-opts.

    ``logger`` receives warnings for misconfigurations that Clash/Mihomo
    would otherwise accept silently but fail on at connect time (missing
    REALITY public key, empty grpc service name, unknown transports).
    Defaults to a stderr writer.
    """
    log = logger or _default_logger
    protocol = normalized["protocol"]
    server = normalized["server"]
    port = int(normalized["port"])
    # Mirror the parser convention (``f"{protocol}-{server}:{port}"``) when the
    # upstream dict has no usable name, rather than a generic literal that
    # masks a class of parser bugs behind a plausible-looking proxy name.
    name = normalized.get("name") or f"{protocol}-{server}:{port}"
    proxy: Dict[str, Any] = {}
    proxy["name"] = name
    proxy["type"] = protocol
    proxy["server"] = server
    proxy["port"] = port
    proxy["uuid"] = normalized["uuid"]

    if protocol == "vmess":
        proxy["alterId"] = int(normalized.get("alterId") or 0)
        proxy["cipher"] = normalized.get("cipher") or "auto"

    proxy["udp"] = True

    tls_mode = (normalized.get("tls_mode") or "").lower()
    proxy["tls"] = _bool_tls(tls_mode)

    sni = normalized.get("sni") or ""
    if proxy["tls"] and sni:
        proxy["servername"] = sni

    if protocol == "vless":
        flow = normalized.get("flow") or ""
        if flow:
            proxy["flow"] = flow

    fp = normalized.get("fp") or ""
    if tls_mode in _REALITY_MODES:
        # Clash requires a client fingerprint for REALITY; default to chrome.
        proxy["client-fingerprint"] = fp or "chrome"
    elif fp:
        proxy["client-fingerprint"] = fp

    skip = normalized.get("skip_cert_verify")
    if skip is not None:
        proxy["skip-cert-verify"] = bool(skip)

    alpn = list(normalized.get("alpn") or [])
    if alpn:
        proxy["alpn"] = alpn

    network = (normalized.get("network") or "tcp").lower()
    proxy["network"] = network

    host = normalized.get("host") or ""
    path = normalized.get("path") or ""
    header_type = (normalized.get("header_type") or "").lower()
    service_name = normalized.get("service_name") or ""

    if network == "ws":
        ws_opts: Dict[str, Any] = {}
        if path:
            ws_opts["path"] = path
        if host:
            ws_opts["headers"] = {"Host": host}
        if ws_opts:
            proxy["ws-opts"] = ws_opts
    elif network == "grpc":
        # VLESS puts the grpc service name in `service_name`; VMess URIs
        # overload the `path` JSON field to carry it instead. See the
        # module docstring for the full rule.
        grpc_name = service_name if protocol == "vless" else path
        if grpc_name:
            proxy["grpc-opts"] = {"grpc-service-name": grpc_name}
        else:
            # Mihomo will accept an empty service name and fail at connect
            # time; surface the misconfiguration at conversion time instead
            # and omit grpc-opts entirely.
            log(
                f"{protocol} proxy {name!r}: network=grpc without a service name; "
                "omitting grpc-opts (connection will fail until the link is fixed)"
            )
    elif network == "h2":
        h2_opts: Dict[str, Any] = {}
        if host:
            h2_opts["host"] = [host]
        if path:
            h2_opts["path"] = path
        if h2_opts:
            proxy["h2-opts"] = h2_opts
    elif network == "tcp" and header_type == "http":
        # NOTE: Mihomo accepts http-opts without a Host header in current versions; revisit if upstream tightens this.
        http_opts: Dict[str, Any] = {
            "method": "GET",
            "path": [path or "/"],
        }
        if host:
            http_opts["headers"] = {"Host": [host]}
        proxy["http-opts"] = http_opts
    elif network not in _KNOWN_NETWORKS:
        # kcp, quic, httpupgrade, domainsocket, etc. We preserve the value
        # so a newer Mihomo can still accept it, but warn so the user knows
        # no transport-specific opts were mapped.
        log(
            f"{protocol} proxy {name!r}: unknown transport 'network={network}'; "
            "emitting bare network key without transport-specific opts"
        )

    if tls_mode == "reality":
        if normalized.get("pbk"):
            reality: Dict[str, Any] = {"public-key": normalized["pbk"]}
            if normalized.get("sid"):
                reality["short-id"] = normalized["sid"]
            proxy["reality-opts"] = reality
        else:
            # No public key means the REALITY handshake cannot succeed.
            # Emitting an empty reality-opts would silently ship a broken
            # proxy; warn and skip the block instead.
            log(
                f"{protocol} proxy {name!r}: security=reality without a public "
                "key (pbk); omitting reality-opts (connection will fail until "
                "the link is fixed)"
            )

    return proxy


# ---------------------------------------------------------------------------
# Name deduplication
# ---------------------------------------------------------------------------


def dedup_names(proxies: List[Dict[str, Any]]) -> None:
    """Disambiguate duplicate proxy names in-place: ``name``, ``name #2``, ..."""
    seen: Dict[str, int] = {}
    for p in proxies:
        base = p.get("name") or "proxy"
        count = seen.get(base, 0) + 1
        seen[base] = count
        if count > 1:
            p["name"] = f"{base} #{count}"


# ---------------------------------------------------------------------------
# Full config assembly
# ---------------------------------------------------------------------------


_PROXIES_SENTINEL = "__PROXIES__"


def _default_groups(names: List[str]) -> List[Dict[str, Any]]:
    return [
        {
            "name": "PROXY",
            "type": "select",
            "proxies": ["auto", "DIRECT"] + list(names),
        },
        {
            "name": "auto",
            "type": "url-test",
            "proxies": list(names),
            "url": "http://www.gstatic.com/generate_204",
            "interval": 300,
        },
    ]


def build_config(
    proxies: List[Dict[str, Any]],
    template: Optional[Dict[str, Any]] = None,
    name_prefix: str = "",
) -> Dict[str, Any]:
    """Build a complete Clash/Mihomo config.

    ``proxies`` is a list of already-mapped Clash proxy dicts (as returned by
    :func:`to_clash_proxy`). The prefix is applied first, then names are
    deduplicated. When ``template`` is provided (already-parsed dict) we
    mutate its ``proxies`` list and substitute the ``__PROXIES__`` sentinel in
    any ``proxy-groups[*].proxies`` list with the actual proxy names.
    """
    # Apply prefix first so dedup considers the final name.
    if name_prefix:
        for p in proxies:
            p["name"] = f"{name_prefix}{p.get('name', '')}"
    dedup_names(proxies)
    names = [p["name"] for p in proxies]

    if template is None:
        return {
            "proxies": proxies,
            "proxy-groups": _default_groups(names),
            "rules": ["MATCH,PROXY"],
        }

    # Template merge: shallow copy so the caller's template is not mutated.
    merged: Dict[str, Any] = dict(template)
    merged["proxies"] = proxies

    groups = merged.get("proxy-groups")
    if isinstance(groups, list):
        new_groups: List[Dict[str, Any]] = []
        for g in groups:
            if not isinstance(g, dict):
                new_groups.append(g)
                continue
            g2 = dict(g)
            ps = g2.get("proxies")
            if isinstance(ps, list):
                expanded: List[Any] = []
                substituted = False
                for item in ps:
                    if item == _PROXIES_SENTINEL:
                        expanded.extend(names)
                        substituted = True
                    else:
                        expanded.append(item)
                if not substituted and not ps:
                    expanded = list(names)
                g2["proxies"] = expanded
            elif ps is None:
                g2["proxies"] = list(names)
            new_groups.append(g2)
        merged["proxy-groups"] = new_groups

    if "rules" not in merged:
        merged["rules"] = ["MATCH,PROXY"]

    return merged
