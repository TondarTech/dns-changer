"""System DNS management backend for Linux (NetworkManager), macOS, and Windows."""

from __future__ import annotations

import ipaddress
import platform
import shutil
import socket
import struct
import subprocess
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence


Runner = Callable[[Sequence[str]], subprocess.CompletedProcess]


def _default_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(cmd),
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )


@dataclass
class NetworkConnection:
    """A configured network connection or interface on the device."""

    name: str
    device: str
    connection_type: str
    is_active: bool


@dataclass
class NetworkStatus:
    """Current active network interface and DNS configuration."""

    connection_name: str
    device: str
    connection_type: str
    active_dns: List[str]
    is_custom_dns: bool
    backend_name: str


@dataclass
class OperationResult:
    """Result of a DNS change, reset, or flush operation."""

    success: bool
    message: str


class DNSBackend:
    """Cross-platform DNS configuration backend."""

    _PREFERRED_TYPES = ("802-11-wireless", "802-3-ethernet", "wifi", "ethernet", "gsm", "cdma")
    _IGNORED_TYPES = {"loopback", "bridge", "tun", "tap", "veth", "dummy"}

    def __init__(self, runner: Optional[Runner] = None, system_name: Optional[str] = None) -> None:
        self._runner = runner or _default_runner
        self.system_name = system_name or platform.system()

    def _run(self, cmd: Sequence[str]) -> subprocess.CompletedProcess:
        return self._runner(cmd)

    def _run_privileged_linux(self, cmd: Sequence[str]) -> subprocess.CompletedProcess:
        """Run a Linux command, falling back to pkexec if permission is denied."""
        proc = self._run(cmd)
        if proc.returncode == 0:
            return proc
        stderr_lower = (proc.stderr or "").lower()
        needs_auth = any(
            token in stderr_lower
            for token in ("not authorized", "permission denied", "authentication", "insufficient privileges")
        )
        if needs_auth and shutil.which("pkexec"):
            return self._run(["pkexec", *cmd])
        return proc

    def list_connections(self) -> List[NetworkConnection]:
        """List all configured network connections/interfaces on the device."""
        if self.system_name == "Linux":
            return self._list_connections_linux()
        if self.system_name == "Darwin":
            return self._list_connections_macos()
        if self.system_name == "Windows":
            return self._list_connections_windows()
        return []

    def get_status(self, connection_name: Optional[str] = None) -> NetworkStatus:
        """Detect the active (or specified) network connection and its current DNS servers."""
        if self.system_name == "Linux":
            return self._get_status_linux(connection_name)
        if self.system_name == "Darwin":
            return self._get_status_macos(connection_name)
        if self.system_name == "Windows":
            return self._get_status_windows(connection_name)
        return NetworkStatus("", "", "", [], False, self.system_name)

    def set_dns(self, servers: List[str], connection_name: Optional[str] = None) -> OperationResult:
        """Apply custom DNS servers to the active (or specified) connection."""
        cleaned = [s.strip() for s in servers if s.strip()]
        if not cleaned:
            return OperationResult(False, "At least one DNS server address is required.")

        if self.system_name == "Linux":
            return self._set_dns_linux(cleaned, connection_name)
        if self.system_name == "Darwin":
            return self._set_dns_macos(cleaned, connection_name)
        if self.system_name == "Windows":
            return self._set_dns_windows(cleaned, connection_name)
        return OperationResult(False, f"Unsupported operating system: {self.system_name}")

    def reset_dns(self, connection_name: Optional[str] = None) -> OperationResult:
        """Reset DNS to automatic (DHCP) for the active (or specified) connection."""
        if self.system_name == "Linux":
            return self._reset_dns_linux(connection_name)
        if self.system_name == "Darwin":
            return self._reset_dns_macos(connection_name)
        if self.system_name == "Windows":
            return self._reset_dns_windows(connection_name)
        return OperationResult(False, f"Unsupported operating system: {self.system_name}")

    def flush_cache(self) -> OperationResult:
        """Flush the local OS DNS resolver cache."""
        if self.system_name == "Linux":
            if shutil.which("resolvectl"):
                proc = self._run(["resolvectl", "flush-caches"])
                if proc.returncode == 0:
                    return OperationResult(True, "DNS cache flushed via resolvectl.")
                return OperationResult(False, proc.stderr.strip() or "Failed to flush DNS cache.")
            return OperationResult(False, "resolvectl not available on this system.")
        if self.system_name == "Darwin":
            proc = self._run(["dscacheutil", "-flushcache"])
            if proc.returncode == 0:
                return OperationResult(True, "macOS DNS cache flushed.")
            return OperationResult(False, proc.stderr.strip() or "Failed to flush DNS cache.")
        if self.system_name == "Windows":
            proc = self._run(["ipconfig", "/flushdns"])
            if proc.returncode == 0:
                return OperationResult(True, "Windows DNS cache flushed.")
            return OperationResult(False, proc.stderr.strip() or "Failed to flush DNS cache.")
        return OperationResult(False, f"Unsupported OS: {self.system_name}")

    # --- Linux (NetworkManager / nmcli) ---

    def _parse_active_nmcli_connection(self, output: str) -> tuple[str, str, str]:
        candidates: List[tuple[str, str, str]] = []
        for raw_line in output.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            parts = line.split(":")
            if len(parts) < 3:
                continue
            device = parts[-1].strip()
            conn_type = parts[-2].strip()
            name = ":".join(parts[:-2]).strip()
            if conn_type in self._IGNORED_TYPES or device == "lo":
                continue
            candidates.append((name, conn_type, device))

        if not candidates:
            return "", "", ""

        for pref in self._PREFERRED_TYPES:
            for item in candidates:
                if item[1] == pref:
                    return item
        return candidates[0]

    def _list_connections_linux(self) -> List[NetworkConnection]:
        if not shutil.which("nmcli"):
            return []
        proc = self._run(
            ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"]
        )
        if proc.returncode != 0:
            return []

        # Map connection type -> first saved connection name for disconnected devices
        saved_by_type: dict[str, str] = {}
        conn_proc = self._run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"])
        if conn_proc.returncode == 0:
            for raw_line in conn_proc.stdout.splitlines():
                line = raw_line.strip()
                if not line or ":" not in line:
                    continue
                c_name, c_type = line.rsplit(":", 1)
                c_name = c_name.strip()
                c_type = c_type.strip()
                if c_name and c_type not in self._IGNORED_TYPES and c_type not in saved_by_type:
                    saved_by_type[c_type] = c_name

        type_map = {
            "wifi": "802-11-wireless",
            "ethernet": "802-3-ethernet",
        }

        connections: List[NetworkConnection] = []
        for raw_line in proc.stdout.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            parts = line.split(":")
            if len(parts) < 4:
                continue
            device = parts[0].strip()
            dev_type = parts[1].strip()
            state = parts[2].strip().lower()
            conn_name = ":".join(parts[3:]).strip()

            if not device or dev_type in self._IGNORED_TYPES or device == "lo":
                continue
            if state == "unmanaged":
                continue

            is_active = state.startswith("connected") or state == "connecting"
            if not conn_name:
                nm_type = type_map.get(dev_type, dev_type)
                conn_name = saved_by_type.get(nm_type, device)

            connections.append(
                NetworkConnection(
                    name=conn_name,
                    device=device,
                    connection_type=dev_type,
                    is_active=is_active,
                )
            )

        pref_rank = {t: idx for idx, t in enumerate(self._PREFERRED_TYPES)}
        connections.sort(
            key=lambda c: (
                not c.is_active,
                pref_rank.get(c.connection_type, len(self._PREFERRED_TYPES)),
                c.name.lower(),
            )
        )
        return connections

    def _get_status_linux(self, connection_name: Optional[str] = None) -> NetworkStatus:
        if not shutil.which("nmcli"):
            return NetworkStatus(
                connection_name=connection_name or "Unknown",
                device="",
                connection_type="",
                active_dns=self._read_resolv_conf() if not connection_name else [],
                is_custom_dns=False,
                backend_name="resolv.conf (nmcli not found)",
            )

        name = connection_name or ""
        conn_type = ""
        device = ""

        if not name:
            active_proc = self._run(
                ["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"]
            )
            if active_proc.returncode != 0:
                return NetworkStatus(
                    connection_name="Disconnected",
                    device="",
                    connection_type="",
                    active_dns=self._read_resolv_conf(),
                    is_custom_dns=False,
                    backend_name="nmcli",
                )

            name, conn_type, device = self._parse_active_nmcli_connection(active_proc.stdout)
            if not name:
                return NetworkStatus(
                    connection_name="No active connection",
                    device="",
                    connection_type="",
                    active_dns=self._read_resolv_conf(),
                    is_custom_dns=False,
                    backend_name="nmcli",
                )

        detail_proc = self._run(
            [
                "nmcli",
                "-t",
                "-f",
                "connection.type,GENERAL.DEVICES,IP4.DNS,ipv4.dns,ipv4.ignore-auto-dns",
                "connection",
                "show",
                name,
            ]
        )
        active_dns: List[str] = []
        configured_dns: List[str] = []
        ignore_auto = False

        if detail_proc.returncode == 0:
            for line in detail_proc.stdout.splitlines():
                if ":" not in line:
                    continue
                key, val = line.split(":", 1)
                val = val.strip()
                if key == "connection.type" and val and not conn_type:
                    conn_type = val
                elif key == "GENERAL.DEVICES" and val and not device:
                    device = val
                elif key.startswith("IP4.DNS") and val:
                    active_dns.append(val)
                elif key == "ipv4.dns" and val:
                    configured_dns = [v.strip() for v in val.replace(",", " ").split() if v.strip()]
                elif key == "ipv4.ignore-auto-dns":
                    ignore_auto = val.lower() == "yes"

        if not active_dns:
            if connection_name:
                active_dns = configured_dns
            else:
                active_dns = configured_dns or self._read_resolv_conf()

        is_custom = bool(ignore_auto or configured_dns)
        return NetworkStatus(
            connection_name=name,
            device=device,
            connection_type=conn_type,
            active_dns=active_dns,
            is_custom_dns=is_custom,
            backend_name="nmcli",
        )

    def _set_dns_linux(self, servers: List[str], connection_name: Optional[str]) -> OperationResult:
        if not shutil.which("nmcli"):
            return OperationResult(False, "NetworkManager (nmcli) is required on Linux.")
        target = connection_name or self._get_status_linux().connection_name
        if not target or target in ("Disconnected", "No active connection", "Unknown"):
            return OperationResult(False, "No active network connection found.")

        dns_arg = " ".join(servers)
        mod_proc = self._run_privileged_linux(
            [
                "nmcli",
                "connection",
                "modify",
                target,
                "ipv4.dns",
                dns_arg,
                "ipv4.ignore-auto-dns",
                "yes",
            ]
        )
        if mod_proc.returncode != 0:
            return OperationResult(
                False, mod_proc.stderr.strip() or f"Failed to update DNS on {target}."
            )

        up_proc = self._run_privileged_linux(["nmcli", "connection", "up", target])
        if up_proc.returncode != 0:
            return OperationResult(
                False,
                up_proc.stderr.strip() or f"DNS saved, but failed to reactivate {target}.",
            )
        return OperationResult(True, f"Applied DNS ({', '.join(servers)}) to {target}.")

    def _reset_dns_linux(self, connection_name: Optional[str]) -> OperationResult:
        if not shutil.which("nmcli"):
            return OperationResult(False, "NetworkManager (nmcli) is required on Linux.")
        target = connection_name or self._get_status_linux().connection_name
        if not target or target in ("Disconnected", "No active connection", "Unknown"):
            return OperationResult(False, "No active network connection found.")

        mod_proc = self._run_privileged_linux(
            [
                "nmcli",
                "connection",
                "modify",
                target,
                "ipv4.dns",
                "",
                "ipv4.ignore-auto-dns",
                "no",
            ]
        )
        if mod_proc.returncode != 0:
            return OperationResult(
                False, mod_proc.stderr.strip() or f"Failed to reset DNS on {target}."
            )

        up_proc = self._run_privileged_linux(["nmcli", "connection", "up", target])
        if up_proc.returncode != 0:
            return OperationResult(
                False,
                up_proc.stderr.strip() or f"DNS reset, but failed to reactivate {target}.",
            )
        return OperationResult(True, f"Reset {target} to automatic (DHCP) DNS.")

    @staticmethod
    def _read_resolv_conf() -> List[str]:
        try:
            with open("/etc/resolv.conf", "r", encoding="utf-8") as fh:
                servers = []
                for line in fh:
                    stripped = line.strip()
                    if stripped.startswith("nameserver "):
                        parts = stripped.split()
                        if len(parts) >= 2:
                            servers.append(parts[1])
                return servers
        except OSError:
            return []

    # --- macOS (networksetup) ---

    def _get_active_macos_service(self) -> str:
        proc = self._run(["networksetup", "-listallnetworkservices"])
        if proc.returncode != 0:
            return ""
        for line in proc.stdout.splitlines():
            clean = line.strip()
            if not clean or clean.startswith("An asterisk") or clean.startswith("*"):
                continue
            if "Wi-Fi" in clean or "Ethernet" in clean:
                return clean
        for line in proc.stdout.splitlines():
            clean = line.strip()
            if clean and not clean.startswith("An asterisk") and not clean.startswith("*"):
                return clean
        return ""

    def _list_connections_macos(self) -> List[NetworkConnection]:
        proc = self._run(["networksetup", "-listallnetworkservices"])
        if proc.returncode != 0:
            return []
        active_service = self._get_active_macos_service()
        connections: List[NetworkConnection] = []
        for line in proc.stdout.splitlines():
            clean = line.strip()
            if not clean or clean.startswith("An asterisk") or clean.startswith("*"):
                continue
            connections.append(
                NetworkConnection(
                    name=clean,
                    device="",
                    connection_type="",
                    is_active=(clean == active_service),
                )
            )
        connections.sort(key=lambda c: (not c.is_active, c.name.lower()))
        return connections

    def _get_status_macos(self, connection_name: Optional[str] = None) -> NetworkStatus:
        service = connection_name or self._get_active_macos_service()
        if not service:
            return NetworkStatus("No active service", "", "", [], False, "networksetup")
        proc = self._run(["networksetup", "-getdnsservers", service])
        if proc.returncode != 0:
            return NetworkStatus(service, "", "", [], False, "networksetup")
        out = proc.stdout.strip()
        if "aren't any DNS Servers" in out:
            return NetworkStatus(service, "", "", [], False, "networksetup")
        servers = [line.strip() for line in out.splitlines() if line.strip()]
        return NetworkStatus(service, "", "", servers, bool(servers), "networksetup")

    def _set_dns_macos(self, servers: List[str], connection_name: Optional[str]) -> OperationResult:
        service = connection_name or self._get_active_macos_service()
        if not service:
            return OperationResult(False, "No active macOS network service found.")
        proc = self._run(["networksetup", "-setdnsservers", service, *servers])
        if proc.returncode != 0:
            return OperationResult(False, proc.stderr.strip() or "Failed to set DNS.")
        return OperationResult(True, f"Applied DNS ({', '.join(servers)}) to {service}.")

    def _reset_dns_macos(self, connection_name: Optional[str]) -> OperationResult:
        service = connection_name or self._get_active_macos_service()
        if not service:
            return OperationResult(False, "No active macOS network service found.")
        proc = self._run(["networksetup", "-setdnsservers", service, "Empty"])
        if proc.returncode != 0:
            return OperationResult(False, proc.stderr.strip() or "Failed to reset DNS.")
        return OperationResult(True, f"Reset {service} to automatic (DHCP) DNS.")

    # --- Windows (netsh) ---

    def _list_connections_windows(self) -> List[NetworkConnection]:
        proc = self._run(["netsh", "interface", "show", "interface"])
        if proc.returncode != 0:
            return [NetworkConnection("Wi-Fi", "", "", True)]
        connections: List[NetworkConnection] = []
        for line in proc.stdout.splitlines():
            parts = line.split(None, 3)
            if len(parts) < 4:
                continue
            admin_state, state, iface_type, name = parts
            if admin_state.lower() in ("admin", "---") or state.lower() == "state":
                continue
            is_active = state.lower() == "connected"
            connections.append(
                NetworkConnection(
                    name=name.strip(),
                    device="",
                    connection_type=iface_type.strip(),
                    is_active=is_active,
                )
            )
        if not connections:
            return [NetworkConnection("Wi-Fi", "", "", True)]
        connections.sort(key=lambda c: (not c.is_active, c.name.lower()))
        return connections

    def _get_status_windows(self, connection_name: Optional[str] = None) -> NetworkStatus:
        iface = connection_name
        if not iface:
            active = next((c for c in self._list_connections_windows() if c.is_active), None)
            iface = active.name if active else "Wi-Fi"

        proc = self._run(["netsh", "interface", "ip", "show", "dnsservers", f"name={iface}"])
        if proc.returncode != 0:
            return NetworkStatus(iface, "", "", [], False, "netsh")

        servers: List[str] = []
        is_custom = False
        in_dns_block = False

        for raw_line in proc.stdout.splitlines():
            stripped = raw_line.strip()
            if not stripped:
                in_dns_block = False
                continue

            if ":" in stripped:
                label, value = stripped.split(":", 1)
                label_lower = label.lower()
                if "dns" in label_lower and ("server" in label_lower or "dhcp" in label_lower or "static" in label_lower):
                    in_dns_block = True
                    if "static" in label_lower:
                        is_custom = True
                    elif "dhcp" in label_lower:
                        is_custom = False
                    candidate = value.strip()
                    if candidate and self._is_valid_ip(candidate):
                        servers.append(candidate)
                else:
                    in_dns_block = False
            elif in_dns_block and self._is_valid_ip(stripped):
                servers.append(stripped)

        return NetworkStatus(iface, "", "", servers, is_custom, "netsh")

    @staticmethod
    def _is_valid_ip(value: str) -> bool:
        try:
            ipaddress.ip_address(value)
            return True
        except ValueError:
            return False

    def _set_dns_windows(self, servers: List[str], connection_name: Optional[str]) -> OperationResult:
        iface = connection_name or "Wi-Fi"
        primary = self._run(
            ["netsh", "interface", "ip", "set", "dns", f"name={iface}", "static", servers[0]]
        )
        if primary.returncode != 0:
            return OperationResult(False, primary.stderr.strip() or "Failed to set primary DNS.")
        for extra in servers[1:]:
            self._run(["netsh", "interface", "ip", "add", "dns", f"name={iface}", extra, "index=2"])
        return OperationResult(True, f"Applied DNS ({', '.join(servers)}) to {iface}.")

    def _reset_dns_windows(self, connection_name: Optional[str]) -> OperationResult:
        iface = connection_name or "Wi-Fi"
        proc = self._run(["netsh", "interface", "ip", "set", "dns", f"name={iface}", "dhcp"])
        if proc.returncode != 0:
            return OperationResult(False, proc.stderr.strip() or "Failed to reset DNS.")
        return OperationResult(True, f"Reset {iface} to automatic (DHCP) DNS.")


def measure_dns_latency(server_ip: str, timeout: float = 2.0) -> Optional[float]:
    """Measure DNS query round-trip latency in milliseconds via UDP port 53.

    Returns latency in ms (rounded to 1 decimal) or None if unreachable/timeout.
    """
    # Standard DNS query for example.com (A record, recursion desired)
    transaction_id = b"\x12\x34"
    flags = b"\x01\x00"  # Standard query, recursion desired
    counts = struct.pack(">HHHH", 1, 0, 0, 0)
    qname = b"\x07example\x03com\x00"
    qtype_qclass = struct.pack(">HH", 1, 1)  # Type A, Class IN
    packet = transaction_id + flags + counts + qname + qtype_qclass

    family = socket.AF_INET6 if ":" in server_ip else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        start = time.perf_counter()
        sock.sendto(packet, (server_ip, 53))
        data, _ = sock.recvfrom(512)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        if len(data) >= 2 and data[:2] == transaction_id:
            return round(elapsed_ms, 1)
        return None
    except OSError:
        return None
    finally:
        sock.close()
