"""Catalog of known profile fields: key, label, category, value type and the phrases that
identify each field in spec sheets, READMEs, datasheets and firmware configs.

Labels that match nothing here are not dropped: they become `spec.<slug>` fields, so
the engineer still sees them at Gate 1.
"""

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class FieldDef:
    key: str
    label: str
    category: str
    dimension: str | None = None  # see units.CANONICAL; None = text
    aliases: tuple[str, ...] = ()
    config_keys: tuple[str, ...] = ()  # normalized firmware-config key names
    required: bool = False
    kind: str = "measure"  # measure | text | dimensions | int
    exclude: tuple[str, ...] = field(default=())  # label words that veto a match


CATALOG: tuple[FieldDef, ...] = (
    # --- product ---
    FieldDef(
        "product.name",
        "Product name",
        "product",
        kind="text",
        required=True,
        aliases=("product name", "product", "device name", "name"),
        config_keys=("product_name", "device_name"),
    ),
    FieldDef(
        "product.model",
        "Model / part number",
        "product",
        kind="text",
        required=True,
        aliases=("model", "model number", "part number", "product code", "order code", "sku"),
        config_keys=("model", "product_model", "device_model", "model_name"),
    ),
    FieldDef(
        "product.revision",
        "Hardware revision",
        "product",
        kind="text",
        aliases=("hardware revision", "hw revision", "board revision", "pcb revision", "revision"),
        config_keys=("hw_rev", "hw_revision", "hardware_revision", "board_rev", "board_revision"),
    ),
    FieldDef(
        "product.manufacturer",
        "Manufacturer",
        "product",
        kind="text",
        aliases=("manufacturer", "vendor", "brand"),
    ),
    FieldDef(
        "product.description",
        "Description",
        "product",
        kind="text",
        aliases=("description", "overview", "summary"),
    ),
    # --- power ---
    FieldDef(
        "power.input_voltage",
        "Input voltage",
        "power",
        "voltage",
        required=True,
        aliases=(
            "input voltage",
            "supply voltage",
            "operating voltage",
            "power supply",
            "vin",
            "input voltage range",
            "supply range",
            "vcc",
            "vdd",
        ),
    ),
    FieldDef(
        "power.input_current",
        "Input current",
        "power",
        "current",
        aliases=(
            "input current",
            "supply current",
            "current consumption",
            "operating current",
            "quiescent current",
            "icc",
        ),
    ),
    FieldDef(
        "power.consumption",
        "Power consumption",
        "power",
        "power",
        aliases=("power consumption", "power dissipation", "power draw", "power"),
    ),
    FieldDef(
        "power.reverse_polarity",
        "Reverse polarity protection",
        "power",
        kind="text",
        aliases=("reverse polarity", "reverse polarity protection"),
    ),
    # --- interfaces ---
    FieldDef(
        "interface.rs485.baud_rate",
        "RS485 baud rate",
        "interface",
        "data_rate",
        aliases=(
            "rs485 baud rate",
            "rs-485 baud rate",
            "rs485 data rate",
            "rs-485 data rate",
            "rs485 speed",
        ),
        config_keys=(
            "rs485_baud",
            "rs485_baudrate",
            "rs485_baud_rate",
            "modbus_baud",
            "modbus_baudrate",
        ),
    ),
    FieldDef(
        "interface.uart.baud_rate",
        "UART baud rate",
        "interface",
        "data_rate",
        aliases=("uart baud rate", "serial baud rate", "baud rate"),
        config_keys=(
            "baud",
            "baudrate",
            "baud_rate",
            "uart_baud",
            "uart_baudrate",
            "serial_baud",
            "serial_baudrate",
            "console_baud",
        ),
    ),
    FieldDef(
        "interface.can.bitrate",
        "CAN bitrate",
        "interface",
        "data_rate",
        aliases=("can bitrate", "can bit rate", "can baud rate", "can speed"),
        config_keys=("can_bitrate", "can_baud", "can_baudrate", "can_speed"),
    ),
    FieldDef(
        "interface.data_rate",
        "Data rate",
        "interface",
        "data_rate",
        aliases=("data rate", "max data rate", "signaling rate", "transmission rate"),
    ),
    FieldDef(
        "interface.ethernet", "Ethernet", "interface", kind="text", aliases=("ethernet", "lan")
    ),
    FieldDef("interface.usb", "USB", "interface", kind="text", aliases=("usb",)),
    FieldDef(
        "interface.wireless",
        "Wireless",
        "interface",
        kind="text",
        aliases=("wireless", "wifi", "wi-fi", "bluetooth", "cellular", "lte"),
    ),
    # --- processing ---
    FieldDef(
        "processor.mcu",
        "Processor / MCU",
        "processor",
        kind="text",
        aliases=("processor", "mcu", "microcontroller", "cpu", "soc"),
    ),
    FieldDef(
        "processor.clock",
        "Clock frequency",
        "processor",
        "frequency",
        aliases=("clock frequency", "clock speed", "cpu clock", "core clock"),
    ),
    FieldDef(
        "memory.flash",
        "Flash memory",
        "memory",
        kind="text",
        aliases=("flash", "flash memory", "storage"),
    ),
    FieldDef("memory.ram", "RAM", "memory", kind="text", aliases=("ram", "sram", "memory")),
    # --- protection ---
    FieldDef(
        "protection.esd",
        "ESD protection",
        "protection",
        "voltage",
        aliases=("esd", "esd protection", "esd rating"),
    ),
    FieldDef(
        "protection.isolation",
        "Isolation voltage",
        "protection",
        "voltage",
        aliases=("isolation", "isolation voltage", "galvanic isolation"),
    ),
    # --- reliability ---
    FieldDef(
        "reliability.mtbf",
        "MTBF",
        "reliability",
        kind="text",
        aliases=("mtbf", "mean time between failures", "mean time between failure"),
    ),
    # --- environmental ---
    FieldDef(
        "environmental.operating_temperature",
        "Operating temperature",
        "environmental",
        "temperature",
        required=True,
        aliases=(
            "operating temperature",
            "operating temp",
            "ambient temperature",
            "operating temperature range",
            "temperature range",
        ),
    ),
    FieldDef(
        "environmental.storage_temperature",
        "Storage temperature",
        "environmental",
        "temperature",
        aliases=("storage temperature", "storage temp"),
    ),
    FieldDef(
        "environmental.humidity",
        "Humidity",
        "environmental",
        "percent",
        aliases=("humidity", "relative humidity", "operating humidity"),
    ),
    FieldDef(
        "environmental.ip_rating",
        "Ingress protection",
        "environmental",
        kind="text",
        aliases=("ip rating", "ingress protection", "enclosure rating"),
    ),
    # --- mechanical ---
    FieldDef(
        "mechanical.dimensions",
        "Dimensions",
        "mechanical",
        "length",
        required=True,
        kind="dimensions",
        aliases=("dimensions", "size", "board size", "outline", "l x w x h"),
    ),
    FieldDef("mechanical.weight", "Weight", "mechanical", "mass", aliases=("weight", "mass")),
    FieldDef(
        "mechanical.mounting",
        "Mounting",
        "mechanical",
        kind="text",
        aliases=("mounting", "mounting type", "installation"),
    ),
    # --- firmware / compliance ---
    FieldDef(
        "firmware.version",
        "Firmware version",
        "firmware",
        kind="text",
        required=True,
        aliases=("firmware version", "fw version", "software version"),
        config_keys=("version", "fw_version", "firmware_version", "fw_ver", "app_version"),
    ),
    FieldDef(
        "compliance.certifications",
        "Certifications",
        "compliance",
        kind="text",
        aliases=("certifications", "certification", "compliance", "approvals"),
    ),
)

BY_KEY: dict[str, FieldDef] = {f.key: f for f in CATALOG}

_WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> list[str]:
    t = text.lower().replace("rs-485", "rs485").replace("rs-232", "rs232").replace("wi-fi", "wifi")
    return _WORD.findall(t)


_UNIT_IN_LABEL = re.compile(r"\(([^)]{1,12})\)|\[([^\]]{1,12})\]")


def split_label_unit(label: str) -> tuple[str, str | None]:
    """'Input Voltage (VDC)' -> ('Input Voltage', 'VDC')."""
    m = _UNIT_IN_LABEL.search(label)
    if not m:
        return label.strip(), None
    unit = (m.group(1) or m.group(2)).strip()
    return (label[: m.start()] + label[m.end() :]).strip(), unit


def match_label(label: str) -> FieldDef | None:
    """Best catalog field for a human label: the alias with the most words that are all
    present in the label. Single-word aliases must match the whole label (avoids 'power'
    matching 'power supply connector')."""
    words = _words(split_label_unit(label)[0])
    if not words:
        return None
    wset = set(words)
    best: tuple[int, int, FieldDef] | None = None
    for i, fd in enumerate(CATALOG):
        for alias in fd.aliases:
            aw = _words(alias)
            single_word = len(aw) == 1
            ok = words == aw if single_word else set(aw) <= wset and len(wset) <= len(aw) + 3
            if ok and (best is None or len(aw) > best[0]):
                best = (len(aw), -i, fd)
    return best[2] if best else None


def normalize_config_key(key: str) -> str:
    """'UART.BaudRate' / 'uart-baud-rate' -> 'uart_baudrate' style tokens joined by '_'."""
    spaced = re.sub(r"([a-z])([A-Z])", r"\1_\2", key)
    return "_".join(_WORD.findall(spaced.lower()))


def match_config_key(path: str) -> FieldDef | None:
    """Match a flattened config key path like 'rs485.baudrate' or 'RS485_BAUD'."""
    norm = normalize_config_key(path)
    leaf = normalize_config_key(re.split(r"[.\[/]", path)[-1])
    parts = set(norm.split("_"))
    # Interface-specific baud rates: decide by which bus the path mentions.
    if any(t in leaf for t in ("baud", "bitrate", "speed")):
        if "rs485" in parts or "modbus" in parts or "485" in parts:
            return BY_KEY["interface.rs485.baud_rate"]
        if "can" in parts:
            return BY_KEY["interface.can.bitrate"]
        if parts & {"uart", "serial", "console"} or leaf in {"baud", "baudrate", "baud_rate"}:
            return BY_KEY["interface.uart.baud_rate"]
    for fd in CATALOG:
        if norm in fd.config_keys or leaf in fd.config_keys:
            # 'version' alone only counts at the top level or under firmware/app sections
            if (
                leaf == "version"
                and norm != "version"
                and not (parts & {"firmware", "fw", "app", "application"})
            ):
                continue
            return fd
    return None


def slug(text: str) -> str:
    return "_".join(_words(text))[:60] or "unnamed"
