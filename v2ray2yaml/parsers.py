"""URI and subscription parsers for VMess and VLESS.

Each parser returns a *normalized intermediate dict* that :mod:`v2ray2yaml.clash`
then maps to a Clash proxy dict. Keeping the intermediate form separate from
the Clash shape lets us add new output targets later without touching the
URI parsing code.
"""

from __future__ import annotations

import base64
import binascii
import json
import sys
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse

__all__ = [
    "parse_vmess",
    "parse_vless",
    "parse_links",
    "decode_subscription",
]

Logger = Callable[[str], None]


def _default_logger(msg: str) -> None:
    print(f"[warn] {msg}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Base64 helpers
# ---------------------------------------------------------------------------


def _b64decode_any(s: str) -> bytes:
    """Decode standard or URL-safe base64, tolerating missing padding."""
    if not isinstance(s, str):
        raise ValueError("expected str")
    raw = s.strip().replace("\n", "").replace("\r", "").replace(" ", "")
    if not raw:
        raise ValueError("empty base64 input")
    # Pad to a multiple of 4.
    pad = (-len(raw)) % 4
    padded = raw + ("=" * pad)
    # Try urlsafe first (handles '-'/'_'), then standard.
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            return decoder(padded)
        except (binascii.Error, ValueError):
            continue
    raise ValueError(f"not valid base64: {s!r}")


# ---------------------------------------------------------------------------
# VMess
# ---------------------------------------------------------------------------


def _coerce_int(value: Any, default: int = 0) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(str(value).strip())
        except (TypeError, ValueError):
            return default


def _as_list_csv(value: Any) -> List[str]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in str(value).split(",") if p.strip()]


def parse_vmess(uri: str) -> Dict[str, Any]:
    """Parse a ``vmess://`` URI into the normalized intermediate dict."""
    if not uri.startswith("vmess://"):
        raise ValueError(f"not a vmess:// URI: {uri!r}")
    payload = uri[len("vmess://") :]
    # Strip a fragment if present (rare, but harmless)
    if "#" in payload:
        payload = payload.split("#", 1)[0]
    try:
        decoded = _b64decode_any(payload)
    except ValueError as exc:
        raise ValueError(f"vmess: failed to base64-decode payload: {exc}") from exc
    try:
        data = json.loads(decoded.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"vmess: payload is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("vmess: payload JSON must be an object")

    add = str(data.get("add") or "").strip()
    port = _coerce_int(data.get("port"))
    if not add or port <= 0:
        raise ValueError(f"vmess: missing server/port in payload: {data!r}")

    ps = data.get("ps")
    name = str(ps).strip() if ps not in (None, "") else f"vmess-{add}:{port}"

    net = (str(data.get("net") or "tcp")).lower()
    header_type = str(data.get("type") or "").lower()  # TCP/KCP header type
    tls_mode = str(data.get("tls") or "").lower()  # '', 'tls', 'reality', 'xtls'
    host = str(data.get("host") or "").strip()
    sni = str(data.get("sni") or "").strip() or host
    path = str(data.get("path") or "").strip()
    if not path and net in ("ws", "h2"):
        path = "/"

    verify_cert = data.get("verify_cert")
    if isinstance(verify_cert, str):
        v = verify_cert.strip().lower()
        if v in ("true", "1", "yes"):
            verify_cert = True
        elif v in ("false", "0", "no"):
            verify_cert = False
        else:
            verify_cert = None
    elif not isinstance(verify_cert, bool):
        verify_cert = None

    skip_cert_verify: Optional[bool] = None
    if verify_cert is not None:
        skip_cert_verify = not verify_cert

    return {
        "protocol": "vmess",
        "name": name,
        "server": add,
        "port": port,
        "uuid": str(data.get("id") or "").strip(),
        "alterId": _coerce_int(data.get("aid"), 0),
        "cipher": str(data.get("scy") or "auto").strip() or "auto",
        "network": net,
        "header_type": header_type,
        "tls_mode": tls_mode,
        "host": host,
        "sni": sni,
        "path": path,
        "alpn": _as_list_csv(data.get("alpn")),
        "fp": str(data.get("fp") or "").strip(),
        "skip_cert_verify": skip_cert_verify,
        "pbk": str(data.get("pbk") or "").strip(),
        "sid": str(data.get("sid") or "").strip(),
        "service_name": "",  # VMess uses `path` for grpc-service-name; kept for symmetry
        "flow": "",  # VMess has no flow
    }


# ---------------------------------------------------------------------------
# VLESS
# ---------------------------------------------------------------------------


def _qp_first(qs: Dict[str, List[str]], key: str, default: str = "") -> str:
    v = qs.get(key)
    if not v:
        return default
    return str(v[0])


def parse_vless(uri: str) -> Dict[str, Any]:
    """Parse a ``vless://`` URI into the normalized intermediate dict."""
    if not uri.startswith("vless://"):
        raise ValueError(f"not a vless:// URI: {uri!r}")
    parsed = urlparse(uri)
    uuid = unquote(parsed.username or "")
    server = parsed.hostname or ""
    try:
        port = parsed.port or 0
    except ValueError as exc:
        raise ValueError(f"vless: invalid port: {exc}") from exc
    if not server or not port:
        raise ValueError(f"vless: missing host/port in {uri!r}")

    fragment = unquote(parsed.fragment or "")
    name = fragment.strip() or f"vless-{server}:{port}"

    qs = parse_qs(parsed.query, keep_blank_values=True)

    network = _qp_first(qs, "type", "tcp").lower() or "tcp"
    security = _qp_first(qs, "security", "").lower()
    header_type = _qp_first(qs, "headerType", "").lower()
    host = unquote(_qp_first(qs, "host", ""))
    path = unquote(_qp_first(qs, "path", ""))
    service_name = unquote(_qp_first(qs, "serviceName", ""))
    sni = _qp_first(qs, "sni", "") or host
    flow = _qp_first(qs, "flow", "")
    fp = _qp_first(qs, "fp", "")
    pbk = _qp_first(qs, "pbk", "")
    sid = _qp_first(qs, "sid", "")
    alpn = _as_list_csv(_qp_first(qs, "alpn", ""))
    allow_insecure_raw = _qp_first(qs, "allowInsecure", "").strip().lower()
    skip_cert_verify: Optional[bool]
    if allow_insecure_raw in ("1", "true", "yes"):
        skip_cert_verify = True
    elif allow_insecure_raw in ("0", "false", "no"):
        skip_cert_verify = False
    else:
        skip_cert_verify = None

    if not path and network in ("ws", "h2"):
        path = "/"

    return {
        "protocol": "vless",
        "name": name,
        "server": server,
        "port": int(port),
        "uuid": uuid,
        "alterId": 0,
        "cipher": "",
        "network": network,
        "header_type": header_type,
        "tls_mode": security,
        "host": host,
        "sni": sni,
        "path": path,
        "alpn": alpn,
        "fp": fp,
        "skip_cert_verify": skip_cert_verify,
        "pbk": pbk,
        "sid": sid,
        "service_name": service_name,
        "flow": flow,
    }


# ---------------------------------------------------------------------------
# Subscription
# ---------------------------------------------------------------------------


def decode_subscription(text: str) -> str:
    """If ``text`` is a base64-encoded subscription, return the decoded body.

    The heuristic is intentionally small: if the input already contains a
    ``vmess://`` or ``vless://`` substring, it's returned unchanged. Otherwise
    we attempt base64 decoding (standard or URL-safe, with auto-padding). If
    the decoded bytes look like UTF-8 text containing one of those schemes,
    the decoded text is returned. Any decoding failure returns the original
    input so the caller can still attempt line-wise parsing.
    """
    if not isinstance(text, str):
        return ""
    if "vmess://" in text or "vless://" in text:
        return text
    stripped = text.strip()
    if not stripped:
        return text
    try:
        decoded = _b64decode_any(stripped)
    except ValueError:
        return text
    try:
        as_text = decoded.decode("utf-8")
    except UnicodeDecodeError:
        return text
    if "vmess://" in as_text or "vless://" in as_text or "trojan://" in as_text or "ss://" in as_text:
        return as_text
    return text


# ---------------------------------------------------------------------------
# parse_links
# ---------------------------------------------------------------------------


_SUPPORTED_SCHEMES = ("vmess://", "vless://")
_KNOWN_UNSUPPORTED = ("trojan://", "ss://", "ssr://", "hysteria://", "hysteria2://", "tuic://")


def parse_links(text: str, logger: Optional[Logger] = None) -> List[Dict[str, Any]]:
    """Parse every recognizable link in ``text`` into normalized dicts.

    ``text`` may be raw newline-separated links or a base64-encoded
    subscription blob. Unknown/unsupported schemes and parse failures are
    logged via ``logger`` (which defaults to a stderr writer) and skipped.
    """
    log = logger or _default_logger
    body = decode_subscription(text)
    out: List[Dict[str, Any]] = []
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("vmess://"):
            try:
                out.append(parse_vmess(line))
            except Exception as exc:  # noqa: BLE001 - we want to log any failure
                log(f"skipping invalid vmess link: {exc}")
            continue
        if line.startswith("vless://"):
            try:
                out.append(parse_vless(line))
            except Exception as exc:  # noqa: BLE001
                log(f"skipping invalid vless link: {exc}")
            continue
        if any(line.startswith(s) for s in _KNOWN_UNSUPPORTED):
            scheme = line.split("://", 1)[0]
            log(f"skipping unsupported protocol '{scheme}://' (not yet implemented)")
            continue
        log(f"skipping unrecognized line: {line[:60]}")
    return out
