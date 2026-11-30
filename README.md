# TondarTech DNS Changer

A cross-platform desktop DNS Changer built with Python and Kivy.

## Features

- **Built-in DNS Presets**: Cloudflare (`1.1.1.1`), Google (`8.8.8.8`), Quad9 (`9.9.9.9`), AdGuard DNS, OpenDNS, Shecan, Electro, and 403.online.
- **Custom DNS & Persistence**: Enter any IPv4/IPv6 primary and secondary DNS servers, apply immediately, or save as a custom preset (`~/.config/dns-changer/presets.json`).
- **Live Network Status**: Detects the active network connection and current DNS servers (DHCP vs. Custom).
- **DNS Latency Tester**: Measures real UDP port-53 DNS query response times across all presets without requiring root privileges.
- **One-Click Reset & Flush**: Restore automatic DHCP DNS or flush the OS DNS resolver cache.

## Requirements

- Python 3.10+
- Kivy `>= 2.3.0`
- On Linux: NetworkManager (`nmcli`). PolicyKit (`pkexec`) is used automatically if privilege elevation is required.

## Setup & Run

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

## Running Tests

```bash
.venv/bin/pytest -v
```
