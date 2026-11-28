"""Extra relay ports may not take a port a local service holds: Postfix listens on every
address, so it would not start (Reinder's old setup needed relay port 8000, then the web
app's own port)."""
from __future__ import annotations

import mailfilter_config as mfc


def _codes(cfg) -> list[str]:
    return [p.code for p in mfc.validate(cfg) if p.field.startswith("relay_ports")]


def test_port_8000_is_free_for_relay(tmp_path, monkeypatch):
    monkeypatch.setenv("MF_ETC", str(tmp_path))
    cfg = mfc.GatewayConfig(relay_ports=[mfc.RelayPort(port=8000)])
    assert _codes(cfg) == []


def test_internal_ports_are_reserved(tmp_path, monkeypatch):
    monkeypatch.setenv("MF_ETC", str(tmp_path))
    (tmp_path / "mailfilter.env").write_text("MF_WEB_PORT=8443\nMF_APP_PORT=18000\n")
    for port in (18000, 8443, 8080, 8180, 6060, 25):
        cfg = mfc.GatewayConfig(relay_ports=[mfc.RelayPort(port=port)])
        assert _codes(cfg) == ["port_reserved"], port


def test_app_port_default_without_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MF_ETC", str(tmp_path))
    cfg = mfc.GatewayConfig(relay_ports=[mfc.RelayPort(port=18000)])
    assert _codes(cfg) == ["port_reserved"]
