"""Tests for DNSBackend command execution, parsing, and latency measurement."""

import socket
import subprocess
from typing import List, Sequence

from dns_changer.backend import DNSBackend, NetworkConnection, measure_dns_latency


def _proc(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


def test_linux_status_parses_wifi_ignoring_bridges_and_loopback(monkeypatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    calls: List[Sequence[str]] = []

    def fake_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess:
        calls.append(cmd)
        if "show" in cmd and "--active" in cmd:
            return _proc(
                stdout=(
                    "br-04acda6fa3f4:bridge:br-04acda6fa3f4\n"
                    "lo:loopback:lo\n"
                    "OfficeWifi:802-11-wireless:wlo1\n"
                )
            )
        return _proc(
            stdout=(
                "ipv4.dns:1.1.1.1 1.0.0.1\n"
                "ipv4.ignore-auto-dns:yes\n"
                "IP4.DNS[1]:1.1.1.1\n"
                "IP4.DNS[2]:1.0.0.1\n"
            )
        )

    backend = DNSBackend(runner=fake_runner, system_name="Linux")
    status = backend.get_status()

    assert status.connection_name == "OfficeWifi"
    assert status.device == "wlo1"
    assert status.active_dns == ["1.1.1.1", "1.0.0.1"]
    assert status.is_custom_dns is True


def test_linux_set_and_reset_dns(monkeypatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    commands: List[List[str]] = []

    def fake_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess:
        commands.append(list(cmd))
        return _proc(returncode=0)

    backend = DNSBackend(runner=fake_runner, system_name="Linux")
    res_set = backend.set_dns(["1.1.1.1", "1.0.0.1"], connection_name="OfficeWifi")
    assert res_set.success is True
    assert [
        "nmcli",
        "connection",
        "modify",
        "OfficeWifi",
        "ipv4.dns",
        "1.1.1.1 1.0.0.1",
        "ipv4.ignore-auto-dns",
        "yes",
    ] in commands
    assert ["nmcli", "connection", "up", "OfficeWifi"] in commands

    commands.clear()
    res_reset = backend.reset_dns(connection_name="OfficeWifi")
    assert res_reset.success is True
    assert [
        "nmcli",
        "connection",
        "modify",
        "OfficeWifi",
        "ipv4.dns",
        "",
        "ipv4.ignore-auto-dns",
        "no",
    ] in commands


def test_linux_set_dns_escalates_with_pkexec_on_permission_error(monkeypatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    commands: List[List[str]] = []

    def fake_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess:
        cmd_list = list(cmd)
        commands.append(cmd_list)
        if cmd_list[0] == "nmcli" and "modify" in cmd_list:
            return _proc(returncode=1, stderr="Error: Not authorized to control networking.")
        return _proc(returncode=0)

    backend = DNSBackend(runner=fake_runner, system_name="Linux")
    res = backend.set_dns(["8.8.8.8"], connection_name="OfficeWifi")
    assert res.success is True
    assert any(c[0] == "pkexec" and "modify" in c for c in commands)


def test_measure_dns_latency_success_and_timeout(monkeypatch) -> None:
    class FakeSocket:
        def __init__(self, reply: bytes | None) -> None:
            self._reply = reply

        def settimeout(self, _t: float) -> None:
            pass

        def sendto(self, _data: bytes, _addr: tuple) -> None:
            pass

        def recvfrom(self, _buf: int) -> tuple[bytes, tuple]:
            if self._reply is None:
                raise socket.timeout("timed out")
            return self._reply, ("1.1.1.1", 53)

        def close(self) -> None:
            pass

    monkeypatch.setattr(socket, "socket", lambda *_args: FakeSocket(b"\x12\x34\x81\x80"))
    latency = measure_dns_latency("1.1.1.1")
    assert latency is not None and latency >= 0.0

    monkeypatch.setattr(socket, "socket", lambda *_args: FakeSocket(None))
    assert measure_dns_latency("1.1.1.1") is None


def test_linux_list_connections_returns_all_with_active_indicator(monkeypatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")

    def fake_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess:
        if cmd == ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"]:
            return _proc(
                stdout=(
                    "wlo1:wifi:connected:OfficeWifi\n"
                    "eno1:ethernet:disconnected:\n"
                    "br-04acda6fa3f4:bridge:connected (externally):br-04acda6fa3f4\n"
                    "lo:loopback:connected (externally):lo\n"
                    "veth123:ethernet:unmanaged:\n"
                )
            )
        if cmd == ["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"]:
            return _proc(
                stdout=(
                    "OfficeWifi:802-11-wireless\n"
                    "OldWifi:802-11-wireless\n"
                    "Wired connection 1:802-3-ethernet\n"
                )
            )
        raise AssertionError(f"Unexpected command: {cmd}")

    backend = DNSBackend(runner=fake_runner, system_name="Linux")
    conns = backend.list_connections()

    assert conns == [
        NetworkConnection(name="OfficeWifi", device="wlo1", connection_type="wifi", is_active=True),
        NetworkConnection(name="Wired connection 1", device="eno1", connection_type="ethernet", is_active=False),
    ]


def test_linux_get_status_for_specific_inactive_connection(monkeypatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")

    def fake_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess:
        assert "show" in cmd and "HomeWifi" in cmd
        return _proc(
            stdout=(
                "connection.type:802-11-wireless\n"
                "ipv4.dns:\n"
                "ipv4.ignore-auto-dns:no\n"
            )
        )

    backend = DNSBackend(runner=fake_runner, system_name="Linux")
    status = backend.get_status(connection_name="HomeWifi")

    assert status.connection_name == "HomeWifi"
    assert status.connection_type == "802-11-wireless"
    assert status.active_dns == []
    assert status.is_custom_dns is False


def test_macos_and_windows_list_connections() -> None:
    def mac_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess:
        if cmd == ["networksetup", "-listallnetworkservices"]:
            return _proc(stdout="An asterisk (*) denotes that a network service is disabled.\nWi-Fi\n*Bluetooth\nUSB 10/100 LAN\n")
        return _proc(returncode=1)

    mac_backend = DNSBackend(runner=mac_runner, system_name="Darwin")
    mac_conns = mac_backend.list_connections()
    assert [c.name for c in mac_conns] == ["Wi-Fi", "USB 10/100 LAN"]
    assert mac_conns[0].is_active is True
    assert mac_conns[1].is_active is False

    def win_runner(_cmd: Sequence[str]) -> subprocess.CompletedProcess:
        return _proc(
            stdout=(
                "Admin State    State          Type             Interface Name\n"
                "-------------------------------------------------------------------------\n"
                "Enabled        Disconnected   Dedicated        Ethernet\n"
                "Enabled        Connected      Dedicated        Wi-Fi\n"
            )
        )

    win_backend = DNSBackend(runner=win_runner, system_name="Windows")
    win_conns = win_backend.list_connections()
    assert win_conns == [
        NetworkConnection(name="Wi-Fi", device="", connection_type="Dedicated", is_active=True),
        NetworkConnection(name="Ethernet", device="", connection_type="Dedicated", is_active=False),
    ]


def test_windows_get_status_static_and_dhcp() -> None:
    def static_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess:
        assert cmd == ["netsh", "interface", "ip", "show", "dnsservers", "name=Ethernet"]
        return _proc(
            stdout=(
                'Configuration for interface "Ethernet"\n'
                "    Statically Configured DNS Servers:    1.1.1.1\n"
                "                                          1.0.0.1\n"
                "    Register with which suffix:           Primary only\n"
            )
        )

    static_backend = DNSBackend(runner=static_runner, system_name="Windows")
    static_status = static_backend.get_status(connection_name="Ethernet")
    assert static_status.connection_name == "Ethernet"
    assert static_status.active_dns == ["1.1.1.1", "1.0.0.1"]
    assert static_status.is_custom_dns is True

    def dhcp_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess:
        assert cmd == ["netsh", "interface", "ip", "show", "dnsservers", "name=Wi-Fi"]
        return _proc(
            stdout=(
                'Configuration for interface "Wi-Fi"\n'
                "    DNS servers configured through DHCP:  192.168.1.1\n"
                "    Register with which suffix:           Primary only\n"
            )
        )

    dhcp_backend = DNSBackend(runner=dhcp_runner, system_name="Windows")
    dhcp_status = dhcp_backend.get_status(connection_name="Wi-Fi")
    assert dhcp_status.connection_name == "Wi-Fi"
    assert dhcp_status.active_dns == ["192.168.1.1"]
    assert dhcp_status.is_custom_dns is False

    def none_runner(_cmd: Sequence[str]) -> subprocess.CompletedProcess:
        return _proc(
            stdout=(
                'Configuration for interface "Ethernet"\n'
                "    DNS servers configured through DHCP:  None\n"
                "    Register with which suffix:           Primary only\n"
            )
        )

    none_backend = DNSBackend(runner=none_runner, system_name="Windows")
    none_status = none_backend.get_status(connection_name="Ethernet")
    assert none_status.active_dns == []
    assert none_status.is_custom_dns is False
