"""Map normalized URI dicts to Clash/Mihomo proxy dicts and assemble configs."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

__all__ = ["to_clash_proxy", "build_config", "dedup_names"]

_REALITY_MODES = {"reality", "xtls"}


def _bool_tls(tls_mode: str) -> bool:
    tls_mode = (tls_mode or "").lower()
    return tls_mode in ("tls", "reality", "xtls")


def to_clash_proxy(normalized: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a normalized VMess/VLESS intermediate dict to a Clash proxy dict.

    The output dict is ordered in a way that matches common Clash examples:
    name, type, server, port, uuid, vmess-specific (alterId/cipher), udp,
    tls/servername/flow/client-fingerprint/skip-cert-verify/alpn, network,
    network-specific opts, and finally reality-opts.
    """
    protocol = normalized["protocol"]
    proxy: Dict[str, Any] = {}
    proxy["name"] = normalized["name"]
    proxy["type"] = protocol
    proxy["server"] = normalized["server"]
    proxy["port"] = int(normalized["port"])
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
        # VLESS uses serviceName; VMess overloads `path` for the service name.
        grpc_name = service_name if protocol == "vless" else path
        if grpc_name:
            proxy["grpc-opts"] = {"grpc-service-name": grpc_name}
        else:
            proxy["grpc-opts"] = {"grpc-service-name": ""}
    elif network == "h2":
        h2_opts: Dict[str, Any] = {}
        if host:
            h2_opts["host"] = [host]
        if path:
            h2_opts["path"] = path
        if h2_opts:
            proxy["h2-opts"] = h2_opts
    elif network == "tcp" and header_type == "http":
        http_opts: Dict[str, Any] = {
            "method": "GET",
            "path": [path or "/"],
        }
        if host:
            http_opts["headers"] = {"Host": [host]}
        proxy["http-opts"] = http_opts

    if tls_mode == "reality":
        reality: Dict[str, Any] = {}
        if normalized.get("pbk"):
            reality["public-key"] = normalized["pbk"]
        if normalized.get("sid"):
            reality["short-id"] = normalized["sid"]
        proxy["reality-opts"] = reality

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
