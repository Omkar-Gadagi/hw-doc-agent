"""Derive interfaces (RS485, CAN, UART, ...) from pin signal names, per connector."""

import re
from collections import defaultdict

from app.profile.schema import Interface, Pin

PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("RS485", re.compile(r"485|^(RS485|485)?[_\-]?(A|B|D[+\-]|DATA[+\-])$|^(TRX|D)[+\-]$")),
    ("CAN", re.compile(r"^CAN[_\-]?(H|L|HI|LO|HIGH|LOW)$|^CAN\d?[_\-]?(H|L)$")),
    ("USB", re.compile(r"^USB|^VBUS$|^D[PM]$|^USB[_\-]?D[PM+\-]")),
    ("Ethernet", re.compile(r"^(ETH|MDI|TD|RD|TX|RX)[_\-]?\d?[+\-PN]$|^ETH|^MDI")),
    ("UART", re.compile(r"^(UART\d?|SERIAL|DBG|DEBUG|CONSOLE)?[_\-]?(TXD?|RXD?|RTS|CTS)\d?$")),
    ("I2C", re.compile(r"^(I2C\d?[_\-]?)?(SDA|SCL)\d?$")),
    ("SPI", re.compile(r"^(SPI\d?[_\-]?)?(MOSI|MISO|SCK|SCLK|NSS|CS\d?|SS)$")),
    ("GPIO", re.compile(r"^(GPIO|DI|DO|DIN|DOUT|IO)[_\-]?\d+$")),
)

_RS485_HINT = re.compile(r"485")


def _classify(signal: str, connector_signals: set[str]) -> str | None:
    s = signal.upper().replace(" ", "")
    for name, pat in PATTERNS:
        if not pat.search(s):
            continue
        if (
            name == "RS485"
            and s in {"A", "B", "D+", "D-"}
            and not any(_RS485_HINT.search(x) for x in connector_signals)
        ):
            # Bare A/B only counts as RS485 when the connector mentions 485 somewhere.
            continue
        return name
    return None


def derive_interfaces(pins: list[Pin]) -> list[Interface]:
    by_conn: dict[str, list[Pin]] = defaultdict(list)
    for p in pins:
        by_conn[p.connector].append(p)

    out: list[Interface] = []
    for conn, conn_pins in by_conn.items():
        all_signals = {p.signal.upper() for p in conn_pins} | {
            (p.function or "").upper() for p in conn_pins
        }
        groups: dict[str, list[Pin]] = defaultdict(list)
        for p in conn_pins:
            kind = _classify(p.signal, all_signals)
            if kind:
                groups[kind].append(p)
        has_power = any(p.direction in ("power", "ground") for p in conn_pins)
        if has_power and not groups:
            groups["Power"] = [p for p in conn_pins if p.direction in ("power", "ground")]
        for kind, group in groups.items():
            out.append(
                Interface(
                    type=kind,
                    connector=None if conn == "—" else conn,
                    signals=[p.signal for p in group],
                    source=group[0].source,
                )
            )
    return out
