"""Catalog of known profile fields: key, label, category, value type and the phrases that
identify each field in spec sheets, READMEs, datasheets and firmware configs.

Labels that match nothing here are not dropped: they become `spec.<slug>` fields, so
the engineer still sees them at Gate 1.
"""

import re
from dataclasses import dataclass, field

from app.profile.reading import plain_unit
from app.profile.units import CANONICAL, in_dimension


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
        aliases=(
            "product title",
            "name of product",
            "name of the product",
            "equipment name",
            "project name",
            "product name",
            "product",
            "device name",
            "name",
        ),
        config_keys=("product_name", "device_name"),
    ),
    FieldDef(
        "product.model",
        "Model / part number",
        "product",
        kind="text",
        required=True,
        aliases=(
            "model no",
            "model name",
            "part no",
            "part code",
            "product part number",
            "product number",
            "item code",
            "type designation",
            "model",
            "model number",
            "part number",
            "product code",
            "order code",
            "sku",
        ),
        config_keys=("model", "product_model", "device_model", "model_name"),
    ),
    FieldDef(
        "product.revision",
        "Hardware revision",
        "product",
        kind="text",
        aliases=(
            "hardware version",
            "hw version",
            "hw rev",
            "board version",
            "pcb version",
            "pcb rev",
            "hardware revision",
            "hw revision",
            "board revision",
            "pcb revision",
            "revision",
        ),
        config_keys=("hw_rev", "hw_revision", "hardware_revision", "board_rev", "board_revision"),
    ),
    FieldDef(
        "product.manufacturer",
        "Manufacturer",
        "product",
        kind="text",
        aliases=(
            "manufactured by",
            "make",
            "manufacturer",
            "vendor",
            "brand",
        ),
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
            "input supply",
            "dc input",
            "supply input",
            "power input",
            "supply voltage range",
            "voltage supply",
            "nominal voltage",
            "nominal supply voltage",
            "rated voltage",
            "rated input voltage",
            "mains voltage",
            "power supply voltage",
            "working voltage",
            "input voltage",
            "supply voltage",
            "operating voltage",
            "power supply",
            "vin",
            "input voltage range",
            "supply range",
        ),
    ),
    FieldDef(
        "power.input_current",
        "Input current",
        "power",
        "current",
        aliases=(
            "current draw",
            "rated input current",
            "max current consumption",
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
        aliases=(
            "power requirement",
            "max power consumption",
            "input power",
            "power consumption",
            "power dissipation",
            "power draw",
            "power",
        ),
    ),
    FieldDef(
        "power.reverse_polarity",
        "Reverse polarity protection",
        "power",
        kind="text",
        aliases=(
            "reverse voltage protection",
            "reverse battery protection",
            "reverse polarity",
            "reverse polarity protection",
        ),
    ),
    # --- interfaces ---
    FieldDef(
        "interface.rs485.baud_rate",
        "RS485 baud rate",
        "interface",
        "data_rate",
        aliases=(
            "rs485 baudrate",
            "modbus baud rate",
            "modbus baudrate",
            "modbus rtu baud rate",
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
        aliases=(
            "uart baudrate",
            "baudrate",
            "serial baudrate",
            "uart baud rate",
            "serial baud rate",
            "baud rate",
        ),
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
        aliases=(
            "can baudrate",
            "can data rate",
            "can bus speed",
            "can bus bitrate",
            "can bus baud rate",
            "can bitrate",
            "can bit rate",
            "can baud rate",
            "can speed",
        ),
        config_keys=("can_bitrate", "can_baud", "can_baudrate", "can_speed"),
    ),
    FieldDef(
        "interface.data_rate",
        "Data rate",
        "interface",
        "data_rate",
        aliases=(
            "data rate",
            "max data rate",
            "signaling rate",
            "transmission rate",
        ),
    ),
    FieldDef(
        "interface.ethernet",
        "Ethernet",
        "interface",
        kind="text",
        aliases=("ethernet port", "ethernet interface", "ethernet", "lan"),
    ),
    FieldDef(
        "interface.usb",
        "USB",
        "interface",
        kind="text",
        aliases=(
            "usb port",
            "usb interface",
            "usb",
        ),
    ),
    FieldDef(
        "interface.wireless",
        "Wireless",
        "interface",
        kind="text",
        aliases=(
            "wireless interface",
            "wireless connectivity",
            "wireless",
            "wifi",
            "wi-fi",
            "bluetooth",
            "cellular",
            "lte",
        ),
    ),
    # --- processing ---
    FieldDef(
        "processor.mcu",
        "Processor / MCU",
        "processor",
        kind="text",
        aliases=(
            "controller",
            "main controller",
            "main processor",
            "host processor",
            "host controller",
            "cpu processor",
            "processor mcu",
            "processor",
            "mcu",
            "microcontroller",
            "cpu",
            "soc",
        ),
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
        aliases=(
            "esd immunity",
            "esd withstand",
            "electrostatic discharge",
            "esd",
            "esd protection",
            "esd rating",
        ),
    ),
    FieldDef(
        "protection.isolation",
        "Isolation voltage",
        "protection",
        "voltage",
        aliases=(
            "dielectric strength",
            "dielectric withstand",
            "dielectric withstand voltage",
            "isolation strength",
            "hipot",
            "isolation",
            "isolation voltage",
            "galvanic isolation",
        ),
    ),
    # --- reliability ---
    FieldDef(
        "reliability.mtbf",
        "MTBF",
        "reliability",
        kind="text",
        aliases=(
            "mtbf",
            "mean time between failures",
            "mean time between failure",
        ),
    ),
    # --- environmental ---
    FieldDef(
        "environmental.operating_temperature",
        "Operating temperature",
        "environmental",
        "temperature",
        required=True,
        aliases=(
            "working temperature",
            "working temperature range",
            "operating ambient temperature",
            "operational temperature",
            "temperature operating",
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
        aliases=(
            "temperature storage",
            "non operating temperature",
            "storage temperature",
            "storage temp",
        ),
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
        aliases=(
            "ip class",
            "ip protection",
            "protection degree",
            "degree of protection",
            "enclosure protection",
            "ingress protection rating",
            "ip code",
            "ip grade",
            "ip rating",
            "ingress protection",
            "enclosure rating",
        ),
    ),
    # --- mechanical ---
    FieldDef(
        "mechanical.dimensions",
        "Dimensions",
        "mechanical",
        "length",
        required=True,
        kind="dimensions",
        aliases=(
            "overall dimensions",
            "overall size",
            "enclosure dimensions",
            "enclosure size",
            "product dimensions",
            "outer dimensions",
            "mechanical dimensions",
            "physical dimensions",
            "dimensions",
            "size",
            "board size",
            "outline",
            "l x w x h",
        ),
    ),
    FieldDef(
        "mechanical.weight",
        "Weight",
        "mechanical",
        "mass",
        aliases=("net weight", "weight", "mass"),
    ),
    FieldDef(
        "mechanical.mounting",
        "Mounting",
        "mechanical",
        kind="text",
        aliases=(
            "mounting method",
            "mounting style",
            "mounting arrangement",
            "installation method",
            "mounting",
            "mounting type",
            "installation",
        ),
    ),
    # --- firmware / compliance ---
    FieldDef(
        "firmware.version",
        "Firmware version",
        "firmware",
        kind="text",
        required=True,
        aliases=(
            "firmware ver",
            "fw ver",
            "fw rev",
            "firmware revision",
            "firmware rev",
            "firmware release",
            "sw version",
            "software ver",
            "firmware version",
            "fw version",
            "software version",
        ),
        config_keys=("version", "fw_version", "firmware_version", "fw_ver", "app_version"),
    ),
    FieldDef(
        "compliance.certifications",
        "Certifications",
        "compliance",
        kind="text",
        aliases=(
            "standards",
            "applicable standards",
            "standards compliance",
            "regulatory compliance",
            "regulatory approvals",
            "compliance standards",
            "certifications",
            "certification",
            "compliance",
            "approvals",
        ),
    ),
)

BY_KEY: dict[str, FieldDef] = {f.key: f for f in CATALOG}

_WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> list[str]:
    t = text.lower().replace("rs-485", "rs485").replace("rs-232", "rs232").replace("wi-fi", "wifi")
    return _WORD.findall(t)


_PAREN = re.compile(r"\(([^)]{1,24})\)|\[([^\]]{1,24})\]")
_AXES = re.compile(r"^[LWHDTlwhdt](?:\s*[x×X*]\s*[LWHDTlwhdt])+$")


def words_of(text: str) -> list[str]:
    return _words(text)


def is_known_unit(text: str) -> bool:
    unit = plain_unit(text)[0]
    return any(in_dimension(unit, d) for d in CANONICAL if d != "percent") or unit in {
        "%", "%RH", "Nm", "N·m", "bar", "Pa", "kPa", "dB", "dBm", "s", "ms", "min", "h", "hrs",
    }  # fmt: skip


def split_label_unit(label: str) -> tuple[str, str | None]:
    """'Input Voltage (VDC)' -> ('Input Voltage', 'VDC'). Other words in brackets
    ('Supply voltage (sensor)') are part of the label: they change what it means."""
    unit = None
    for m in _PAREN.finditer(label):
        inner = (m.group(1) or m.group(2)).strip()
        if _AXES.match(inner):
            label = label.replace(m.group(0), " ")
        elif unit is None and is_known_unit(inner):
            unit = inner
            label = label.replace(m.group(0), " ")
    label = re.sub(r"^\s*\d+(?:\.\d+)*[.)]?\s+(?=[A-Za-z])", "", label)  # "3.2 Supply voltage"
    return re.sub(r"\s+", " ", label).strip(" :-–"), unit


# Words that may stand next to a known name without changing what it names. Anything else
# ("supply voltage FOR SENSORS", "MOTOR supply voltage") makes it a different parameter,
# which is then kept under its own name instead of overwriting the product's value.
_NEUTRAL = {
    "range", "rated", "nominal", "max", "maximum", "min", "minimum", "typ", "typical", "dc",
    "ac", "operating", "main", "system", "device", "unit", "product", "total", "overall",
    "the", "of", "value", "values", "rating", "spec", "specification", "requirement",
    "requirements", "limit", "limits", "v", "w", "a", "c", "ma", "mm", "kg", "g", "vdc", "deg",
    "type", "level", "ambient", "relative", "allowed", "permissible", "recommended", "and",
    "supported", "default", "non", "condensing", "noncondensing", "approx",
    "lxwxh", "l", "h", "d", "x", "input",
}  # fmt: skip
# One-word names too general to accept company: "output power", "board name", "backup memory".
_ALONE = {"power", "memory", "name", "storage", "size", "product", "make", "isolation", "overview"}


def match_label(label: str) -> FieldDef | None:
    """Best catalog field for a human label: the longest known name whose words are all in
    the label, with nothing left over that would change its meaning."""
    words = _words(split_label_unit(label)[0])
    if not words:
        return None
    wset = set(words)
    best: tuple[int, int, FieldDef] | None = None
    for i, fd in enumerate(CATALOG):
        for alias in fd.aliases:
            aw = set(_words(alias))
            if not aw <= wset:
                continue
            extra = wset - aw
            if extra and (not extra <= _NEUTRAL or (len(aw) == 1 and aw <= _ALONE)):
                continue
            if best is None or (len(aw), -i) > best[:2]:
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
