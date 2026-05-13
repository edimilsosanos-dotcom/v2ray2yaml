"""End-to-end tests for the v2ray2yaml CLI entry point."""

from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Dict

from v2ray2yaml import cli


UUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def _vmess_uri(payload: Dict[str, object]) -> str:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return "vmess://" + base64.b64encode(raw).decode("ascii")


def _vmess_payload(**overrides: object) -> Dict[str, object]:
    base: Dict[str, object] = {
        "v": "2",
        "ps": "cli-node",
        "add": "1.2.3.4",
        "port": "443",
        "id": UUID,
        "aid": "0",
        "scy": "auto",
        "net": "ws",
        "type": "none",
        "host": "ex.com",
        "path": "/ws",
        "tls": "tls",
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# In-process CLI invocation via monkeypatching stdin/stdout
# ---------------------------------------------------------------------------


def _run_main(monkeypatch, capsys, args, stdin_text: str = "") -> tuple[int, str, str]:
    """Run cli.main() with monkeypatched stdin, capturing stdout/stderr."""
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin_text))
    code = cli.main(args)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_cli_stdin_to_stdout_single_vmess(monkeypatch, capsys):
    uri = _vmess_uri(_vmess_payload(ps="single"))
    code, out, _ = _run_main(monkeypatch, capsys, [], stdin_text=uri + "\n")
    assert code == 0
    assert "type: vmess" in out
    assert "server: 1.2.3.4" in out
    assert "port: 443" in out
    assert "network: ws" in out
    assert "proxies:" in out
    assert "proxy-groups:" in out
    assert "rules:" in out


def test_cli_file_input_and_output(tmp_path: Path):
    vmess = _vmess_uri(_vmess_payload(ps="file-a", add="1.1.1.1"))
    vless = (
        f"vless://{UUID}@2.2.2.2:443"
        "?encryption=none&security=tls&type=tcp#file-b"
    )
    in_path = tmp_path / "links.txt"
    in_path.write_text(vmess + "\n" + vless + "\n", encoding="utf-8")
    out_path = tmp_path / "config.yaml"
    code = cli.main(["-i", str(in_path), "-o", str(out_path)])
    assert code == 0
    text = out_path.read_text(encoding="utf-8")
    assert "name: file-a" in text
    assert "name: file-b" in text
    assert "type: vmess" in text
    assert "type: vless" in text


def test_cli_accepts_base64_subscription_via_stdin(monkeypatch, capsys):
    vmess = _vmess_uri(_vmess_payload(ps="sub-a"))
    vless = (
        f"vless://{UUID}@sub.example.com:443"
        "?encryption=none&security=tls&type=tcp#sub-b"
    )
    blob = (vmess + "\n" + vless + "\n").encode("utf-8")
    b64 = base64.b64encode(blob).decode("ascii")
    code, out, _ = _run_main(monkeypatch, capsys, [], stdin_text=b64)
    assert code == 0
    assert "name: sub-a" in out
    assert "name: sub-b" in out


def test_cli_name_prefix_applied(monkeypatch, capsys):
    vmess = _vmess_uri(_vmess_payload(ps="node-1", add="1.1.1.1"))
    vless = (
        f"vless://{UUID}@2.2.2.2:443"
        "?encryption=none&security=tls&type=tcp#node-2"
    )
    stdin = vmess + "\n" + vless + "\n"
    code, out, _ = _run_main(
        monkeypatch, capsys, ["--name-prefix", "JP-"], stdin_text=stdin
    )
    assert code == 0
    assert "name: JP-node-1" in out
    assert "name: JP-node-2" in out
    # The plain (non-prefixed) names should NOT appear as proxy names.
    assert "name: node-1" not in out
    assert "name: node-2" not in out


def test_cli_exit_code_zero_when_mixed_with_invalid_lines(monkeypatch, capsys):
    uri = _vmess_uri(_vmess_payload(ps="still-ok"))
    stdin = "vmess://not-base64-garbage-****\n" + uri + "\n"
    code, out, err = _run_main(monkeypatch, capsys, [], stdin_text=stdin)
    assert code == 0
    assert "name: still-ok" in out
    # The invalid line should have generated a warning on stderr.
    assert "vmess" in err.lower()


def test_cli_exit_code_one_when_no_valid_links(monkeypatch, capsys):
    # Only comments and an unsupported scheme: nothing should parse.
    stdin = "# just a comment\ntrojan://password@host:443#name\n"
    code, out, err = _run_main(monkeypatch, capsys, [], stdin_text=stdin)
    assert code == 1
    assert out == ""
    assert "no proxies" in err.lower()


def test_cli_module_invocation_via_subprocess(tmp_path: Path):
    # Verify `python -m v2ray2yaml` works from the repo root without install.
    uri = _vmess_uri(_vmess_payload(ps="subproc"))
    result = subprocess.run(
        [sys.executable, "-m", "v2ray2yaml"],
        input=uri + "\n",
        capture_output=True,
        text=True,
        cwd=str(Path(__file__).resolve().parents[1]),
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "type: vmess" in result.stdout
    assert "name: subproc" in result.stdout


def test_cli_newline_in_fragment_produces_valid_round_trippable_yaml(monkeypatch, capsys):
    # Review issue #1: a URI fragment that URL-decodes to a string with a
    # newline must not produce unparseable YAML. The dumper should switch
    # to double-quoted form and the output must round-trip through our
    # own loader.
    from v2ray2yaml.yamlgen import load

    uri = (
        f"vless://{UUID}@n.example.com:443"
        "?encryption=none&security=tls&type=tcp#name%0Aevil"
    )
    code, out, _ = _run_main(monkeypatch, capsys, [], stdin_text=uri + "\n")
    assert code == 0
    # The double-quoted form must be used (no raw newline in the scalar).
    assert '"name\\nevil"' in out
    # And the output must parse back through our loader.
    parsed = load(out)
    assert parsed["proxies"][0]["name"] == "name\nevil"


def test_cli_warns_on_unknown_vmess_transport(monkeypatch, capsys):
    # Review issue #6: when VMess specifies an unknown transport like `kcp`,
    # the mapper (called from the CLI) must emit a warning to stderr.
    uri = _vmess_uri(_vmess_payload(ps="kcp-node", net="kcp"))
    code, _out, err = _run_main(monkeypatch, capsys, [], stdin_text=uri + "\n")
    assert code == 0
    assert "unknown transport" in err.lower() or "kcp" in err.lower()
