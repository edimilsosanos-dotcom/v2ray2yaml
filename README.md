# v2ray2yaml

[English](README.md) | [简体中文](README.zh-CN.md)

## Overview

`v2ray2yaml` is a small, stdlib-only Python 3 CLI that converts **VLESS** and
**VMess** share links (including a base64-encoded subscription blob) into a
ready-to-use **Clash / Mihomo** YAML configuration. It does the one job its
name implies: parse the links, map every field correctly onto the Clash proxy
shape, and emit a clean block-style `config.yaml` you can drop into your
local Clash client. There is no subscription server, no network fetch at
runtime, and no third-party dependency.

> 将 VLESS/VMess 链接自动转换为 Clash/Mihomo 可用的 YAML 配置。

## Install

Installation is **optional**. The package has zero runtime dependencies and
ships as a normal Python package, so you can either install it or run it
directly from a checkout.

Install as an editable package (gives you the `v2ray2yaml` console script):

```sh
pip install -e .
v2ray2yaml --help
```

No-install path (works from the repo root on any Python >= 3.9):

```sh
python -m v2ray2yaml --help
```

The `python -m v2ray2yaml` form is used throughout the examples below so they
work without any install step.

## Usage

Single link on stdin, YAML on stdout:

```sh
echo 'vmess://eyJ2IjoiMiIsInBzIjoidGVzdCIsImFkZCI6IjEuMi4zLjQiLCJwb3J0IjoiNDQzIiwiaWQiOiJhYWFhYWFhYS1iYmJiLWNjY2MtZGRkZC1lZWVlZWVlZWVlZWUiLCJhaWQiOiIwIiwibmV0Ijoid3MiLCJ0eXBlIjoibm9uZSIsImhvc3QiOiJleC5jb20iLCJwYXRoIjoiL3dzIiwidGxzIjoidGxzIn0=' \
  | python -m v2ray2yaml
```

File of links to a file:

```sh
python -m v2ray2yaml -i links.txt -o config.yaml
```

Base64-encoded subscription text via stdin (the tool auto-detects and decodes):

```sh
cat my-subscription.txt | python -m v2ray2yaml -o config.yaml
```

Merge the parsed proxies into an existing Clash template, replacing the
`__PROXIES__` placeholder inside any `proxy-groups[*].proxies` list:

```sh
python -m v2ray2yaml -i links.txt -t my-template.yaml -o config.yaml
```

Apply a prefix to every proxy name (useful when merging several regions into
one config):

```sh
python -m v2ray2yaml -i jp.txt --name-prefix 'JP-' -o jp.yaml
```

Duplicate names after prefixing are automatically disambiguated as `name`,
`name #2`, `name #3`, ...

## Supported protocols

| Protocol | Transports                 | TLS modes            |
| -------- | -------------------------- | -------------------- |
| VMess    | tcp, ws, grpc, h2          | (none), tls          |
| VLESS    | tcp, ws, grpc, h2          | (none), tls, reality, xtls |

Reality parameters (`pbk`, `sid`) and the `flow` field (`xtls-rprx-vision`
etc.) are preserved for VLESS.

## Field mapping

### VMess URI JSON -> Clash YAML

| VMess JSON key | Clash YAML field                                    | Notes                                                                 |
| -------------- | --------------------------------------------------- | --------------------------------------------------------------------- |
| `ps`           | `name`                                              | Falls back to `vmess-<add>:<port>` when empty.                        |
| `add`          | `server`                                            |                                                                       |
| `port`         | `port`                                              | Coerced to int.                                                       |
| `id`           | `uuid`                                              |                                                                       |
| `aid`          | `alterId`                                           | Coerced to int (string `"0"` -> `0`).                                 |
| `scy`          | `cipher`                                            | Defaults to `auto`.                                                   |
| `net`          | `network`                                           | `tcp` / `ws` / `grpc` / `h2`.                                         |
| `type`         | `http-opts.method` / `http-opts.path` / `headers`   | Only when `net=tcp` and `type=http`.                                  |
| `host`         | `ws-opts.headers.Host`, `h2-opts.host[0]`, `http-opts.headers.Host[0]` | List form for h2/http-opts.                      |
| `path`         | `ws-opts.path`, `grpc-opts.grpc-service-name` (vmess), `h2-opts.path`, `http-opts.path[0]` | VMess overloads `path` for the grpc service name.  |
| `tls`          | `tls` (bool), `reality-opts`                        | `""` / `tls` / `reality`. `reality` sets `reality-opts`.              |
| `sni`          | `servername`                                        | Falls back to `host` if empty.                                        |
| `alpn`         | `alpn` (list)                                       | Comma-separated input is split into a list.                           |
| `fp`           | `client-fingerprint`                                | Defaulted to `chrome` when `tls=reality` and `fp` is empty.           |
| `verify_cert`  | `skip-cert-verify` (inverted)                       | Only emitted when explicitly present in the URI.                      |
| `pbk`          | `reality-opts.public-key`                           |                                                                       |
| `sid`          | `reality-opts.short-id`                             |                                                                       |

### VLESS URI query param -> Clash YAML

| VLESS query param | Clash YAML field                                   | Notes                                                                     |
| ----------------- | -------------------------------------------------- | ------------------------------------------------------------------------- |
| `security`        | `tls` (bool), `reality-opts`                       | `tls` / `reality` / `xtls`. `reality` emits `reality-opts`.               |
| `type`            | `network`                                          | `tcp` / `ws` / `grpc` / `h2`.                                             |
| `host`            | `ws-opts.headers.Host`, `h2-opts.host[0]`          |                                                                           |
| `path`            | `ws-opts.path`, `h2-opts.path`                     | URL-decoded (`%2F` -> `/`).                                               |
| `serviceName`     | `grpc-opts.grpc-service-name`                      | VLESS-specific grpc identifier.                                           |
| `flow`            | `flow`                                              | Only emitted when present (e.g. `xtls-rprx-vision`).                      |
| `fp`              | `client-fingerprint`                                | Defaulted to `chrome` under REALITY if absent.                            |
| `pbk`             | `reality-opts.public-key`                           |                                                                           |
| `sid`             | `reality-opts.short-id`                             |                                                                           |
| `sni`             | `servername`                                        | Falls back to `host` if empty.                                            |
| `alpn`            | `alpn` (list)                                       | Comma-separated input is split into a list.                               |
| `allowInsecure`   | `skip-cert-verify`                                  | `1` / `true` / `yes` -> `true`; `0` / `false` / `no` -> `false`.          |
| `headerType`      | `http-opts` (when `type=tcp` and `headerType=http`) | Produces `method: GET`, `path: [<path>]`, `headers.Host: [<host>]`.       |

The URI fragment (after `#`) is URL-decoded and becomes the `name` field, so
Chinese or emoji node names survive round-trip. Example:
`#%E4%B8%AD%E6%96%87` becomes `name: 中文`.

## Using with Clash locally

Write the generated YAML into your Clash / Mihomo client's profile directory,
then reload the profile in the client. Common locations:

- **Clash / Clash Premium (Linux / macOS):** `~/.config/clash/config.yaml`
- **Clash (Windows, classic):** `%USERPROFILE%\.config\clash\config.yaml`
- **Clash Verge / Clash Verge Rev:** save it next to your other profiles
  under `~/.config/clash-verge/profiles/` (or the equivalent `%APPDATA%`
  directory on Windows) and select it from the **Profiles** tab.
- **Mihomo Party / FlClash / equivalent forks:** drop the file into the
  client's *Profiles* directory and click *Reload* / restart the client.

Example one-liner for a Linux Clash user:

```sh
python -m v2ray2yaml -i links.txt -o ~/.config/clash/config.yaml
# then reload the profile in the Clash UI, or restart clash
```

## Limitations

- There is no built-in subscription HTTP server. Fetch your subscription URL
  yourself (e.g. `curl -sL <url> | python -m v2ray2yaml -o config.yaml`).
- Only **VMess** and **VLESS** are currently supported. `trojan://`,
  `ss://`, `ssr://`, `hysteria://`, `hysteria2://`, and `tuic://` links are
  logged as "unsupported" and skipped without failing the run.
- The `--template` flag uses the minimal YAML loader bundled with this tool.
  It understands only the block-style subset the tool itself emits
  (2-space indent, no tabs, no non-empty flow collections, no anchors/tags/
  multi-line folded scalars). If you feed it a complex upstream template,
  either simplify it into block style or pre-process with a full YAML
  library before running `v2ray2yaml`.

## Development

Tests live under `tests/` and use plain pytest (no fixtures / plugins
required). Run the full suite with the pyenv 3.11 interpreter:

```sh
python -m pytest tests/ -v
```

This project is **stdlib-only by design**. Do not add runtime imports of
`yaml`, `requests`, `httpx`, `aiohttp`, `pydantic`, or any other third-party
package, neither in source nor in tests. That constraint is what keeps
`python -m v2ray2yaml` usable on a freshly-cloned checkout without any
`pip install` step.
