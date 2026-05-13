# v2ray2yaml

[English](README.md) | [简体中文](README.zh-CN.md)

## 概述

`v2ray2yaml` 是一个小巧、仅依赖标准库的 Python 3 命令行工具，用于将
**VLESS** 与 **VMess** 分享链接（也包括 base64 编码的订阅整体内容）转换为
开箱即用的 **Clash / Mihomo** YAML 配置。它只做名字所暗示的那一件事：
解析链接，把每个字段正确地映射到 Clash 代理结构，并输出一个干净的、块式
风格的 `config.yaml`，可以直接放到本地 Clash 客户端使用。工具本身不提供
订阅服务器，运行时不会发起任何网络请求，也没有任何第三方依赖。

> 将 VLESS/VMess 链接自动转换为 Clash/Mihomo 可用的 YAML 配置。

## 安装

安装是**可选的**。本包运行时零依赖，作为普通的 Python 包发布，所以你既可以
安装它，也可以直接在仓库目录里运行。

以可编辑模式安装（会同时提供 `v2ray2yaml` 命令行脚本）：

```sh
pip install -e .
v2ray2yaml --help
```

免安装方式（在任何 Python >= 3.9 的环境下，从仓库根目录运行即可）：

```sh
python -m v2ray2yaml --help
```

下面的示例统一使用 `python -m v2ray2yaml` 形式，这样无需任何安装步骤即可
运行。

## 用法

单条链接通过 stdin 输入，YAML 从 stdout 输出：

```sh
echo 'vmess://eyJ2IjoiMiIsInBzIjoidGVzdCIsImFkZCI6IjEuMi4zLjQiLCJwb3J0IjoiNDQzIiwiaWQiOiJhYWFhYWFhYS1iYmJiLWNjY2MtZGRkZC1lZWVlZWVlZWVlZWUiLCJhaWQiOiIwIiwibmV0Ijoid3MiLCJ0eXBlIjoibm9uZSIsImhvc3QiOiJleC5jb20iLCJwYXRoIjoiL3dzIiwidGxzIjoidGxzIn0=' \
  | python -m v2ray2yaml
```

读取链接文件并写入文件：

```sh
python -m v2ray2yaml -i links.txt -o config.yaml
```

通过 stdin 传入 base64 编码的订阅文本（工具会自动识别并解码）：

```sh
cat my-subscription.txt | python -m v2ray2yaml -o config.yaml
```

将解析得到的代理合并进一份现有的 Clash 模板，替换任意
`proxy-groups[*].proxies` 列表中的 `__PROXIES__` 占位符：

```sh
python -m v2ray2yaml -i links.txt -t my-template.yaml -o config.yaml
```

为每个代理名称加上前缀（在把多个地区合并进同一份配置时很实用）：

```sh
python -m v2ray2yaml -i jp.txt --name-prefix 'JP-' -o jp.yaml
```

加前缀后如果出现同名节点，会自动去重为 `name`、`name #2`、`name #3`、……

## 支持的协议

| 协议     | 传输方式                   | TLS 模式             |
| -------- | -------------------------- | -------------------- |
| VMess    | tcp, ws, grpc, h2          | (none), tls          |
| VLESS    | tcp, ws, grpc, h2          | (none), tls, reality, xtls |

对 VLESS 而言，Reality 参数（`pbk`、`sid`）以及 `flow` 字段
（`xtls-rprx-vision` 等）都会被保留。

## 字段映射

### VMess URI JSON -> Clash YAML

| VMess JSON 键  | Clash YAML 字段                                     | 说明                                                                  |
| -------------- | --------------------------------------------------- | --------------------------------------------------------------------- |
| `ps`           | `name`                                              | 为空时回退为 `vmess-<add>:<port>`。                                   |
| `add`          | `server`                                            |                                                                       |
| `port`         | `port`                                              | 强制转为 int。                                                        |
| `id`           | `uuid`                                              |                                                                       |
| `aid`          | `alterId`                                           | 强制转为 int（字符串 `"0"` -> `0`）。                                 |
| `scy`          | `cipher`                                            | 默认值为 `auto`。                                                     |
| `net`          | `network`                                           | `tcp` / `ws` / `grpc` / `h2`。                                        |
| `type`         | `http-opts.method` / `http-opts.path` / `headers`   | 仅当 `net=tcp` 且 `type=http` 时生效。                                |
| `host`         | `ws-opts.headers.Host`、`h2-opts.host[0]`、`http-opts.headers.Host[0]` | h2 与 http-opts 使用列表形式。                 |
| `path`         | `ws-opts.path`、`grpc-opts.grpc-service-name`（vmess）、`h2-opts.path`、`http-opts.path[0]` | VMess 会把 `path` 兼作 grpc service name。 |
| `tls`          | `tls`（布尔）、`reality-opts`                       | `""` / `tls` / `reality`。取 `reality` 时会写入 `reality-opts`。      |
| `sni`          | `servername`                                        | 为空时回退为 `host`。                                                 |
| `alpn`         | `alpn`（列表）                                      | 逗号分隔的输入会被拆成列表。                                          |
| `fp`           | `client-fingerprint`                                | 当 `tls=reality` 且 `fp` 为空时，默认填为 `chrome`。                  |
| `verify_cert`  | `skip-cert-verify`（取反）                          | 仅当 URI 中显式存在该字段时才会输出。                                 |
| `pbk`          | `reality-opts.public-key`                           |                                                                       |
| `sid`          | `reality-opts.short-id`                             |                                                                       |

### VLESS URI 查询参数 -> Clash YAML

| VLESS 查询参数    | Clash YAML 字段                                    | 说明                                                                      |
| ----------------- | -------------------------------------------------- | ------------------------------------------------------------------------- |
| `security`        | `tls`（布尔）、`reality-opts`                      | `tls` / `reality` / `xtls`。取 `reality` 时会写入 `reality-opts`。        |
| `type`            | `network`                                          | `tcp` / `ws` / `grpc` / `h2`。                                            |
| `host`            | `ws-opts.headers.Host`、`h2-opts.host[0]`          |                                                                           |
| `path`            | `ws-opts.path`、`h2-opts.path`                     | 会做 URL 解码（`%2F` -> `/`）。                                           |
| `serviceName`     | `grpc-opts.grpc-service-name`                      | VLESS 专用的 grpc 标识。                                                  |
| `flow`            | `flow`                                             | 仅当存在时才会输出（如 `xtls-rprx-vision`）。                             |
| `fp`              | `client-fingerprint`                               | 在 REALITY 下若缺失，默认填为 `chrome`。                                  |
| `pbk`             | `reality-opts.public-key`                          |                                                                           |
| `sid`             | `reality-opts.short-id`                            |                                                                           |
| `sni`             | `servername`                                       | 为空时回退为 `host`。                                                     |
| `alpn`            | `alpn`（列表）                                     | 逗号分隔的输入会被拆成列表。                                              |
| `allowInsecure`   | `skip-cert-verify`                                 | `1` / `true` / `yes` -> `true`；`0` / `false` / `no` -> `false`。         |
| `headerType`      | `http-opts`（当 `type=tcp` 且 `headerType=http` 时）| 生成 `method: GET`、`path: [<path>]`、`headers.Host: [<host>]`。          |

URI 片段部分（`#` 之后的内容）会经过 URL 解码后作为 `name` 字段，因此中文
或 emoji 节点名可以完整保留。示例：`#%E4%B8%AD%E6%96%87` 会得到
`name: 中文`。

## 在本地配合 Clash 使用

把生成的 YAML 写入 Clash / Mihomo 客户端的配置目录，然后在客户端里重新
加载配置即可。常见位置：

- **Clash / Clash Premium（Linux / macOS）：** `~/.config/clash/config.yaml`
- **Clash（Windows 经典版）：** `%USERPROFILE%\.config\clash\config.yaml`
- **Clash Verge / Clash Verge Rev：** 放在与其它配置文件同级的
  `~/.config/clash-verge/profiles/` 下（Windows 上则是对应的 `%APPDATA%`
  目录），然后在 **Profiles** 选项卡中选中它。
- **Mihomo Party / FlClash 以及同类分叉：** 把文件放到客户端的 *Profiles*
  目录，再点击 *Reload* 或重启客户端。

Linux Clash 用户的一行命令示例：

```sh
python -m v2ray2yaml -i links.txt -o ~/.config/clash/config.yaml
# 随后在 Clash UI 中重新加载配置，或者重启 clash
```

## 已知限制

- 没有内建的订阅 HTTP 服务器。请自行拉取订阅 URL
  （例如：`curl -sL <url> | python -m v2ray2yaml -o config.yaml`）。
- 目前仅支持 **VMess** 与 **VLESS**。`trojan://`、`ss://`、`ssr://`、
  `hysteria://`、`hysteria2://`、`tuic://` 等链接会被记录为 "unsupported"
  并跳过，不会导致整次运行失败。
- `--template` 参数使用的是本工具内置的最小化 YAML 加载器。它只理解工具
  自己输出的那一个块式子集（两空格缩进、不允许 tab、不允许非空的流式
  集合、不支持锚点 / 标签 / 多行折叠标量）。如果要喂给它复杂的上游模板，
  请先简化为块式风格，或先用一个完整的 YAML 库做预处理，再交给
  `v2ray2yaml`。

## 开发

测试位于 `tests/` 目录下，使用原生 pytest（不依赖任何 fixtures 或插件）。
用 pyenv 的 3.11 解释器运行全部用例：

```sh
python -m pytest tests/ -v
```

本项目在设计上**仅使用标准库**。请不要在运行时新增对 `yaml`、`requests`、
`httpx`、`aiohttp`、`pydantic` 或任何其它第三方包的导入，无论是在源码中
还是测试中。正是这一约束，保证了 `python -m v2ray2yaml` 在一份刚克隆下来
的仓库中、不需要任何 `pip install` 步骤，就能直接运行。
