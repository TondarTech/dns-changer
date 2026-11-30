"""Tests for DNSBackend command execution, parsing, and latency measurement."""

import socket
import subprocess
from typing import List, Sequence

from dns_changer.backend import DNSBackend, measure_dns_latency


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
