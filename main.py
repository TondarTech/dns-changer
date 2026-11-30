"""Entry point for TondarTech DNS Changer desktop application."""

from dns_changer.app import DNSChangerApp


def main() -> None:
    DNSChangerApp().run()


if __name__ == "__main__":
    main()
