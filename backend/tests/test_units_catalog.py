import pytest

from app.profile.catalog import match_config_key, match_label, split_label_unit
from app.profile.schema import Measure
from app.profile.units import format_measure, measure_from_columns, parse_measure


@pytest.mark.parametrize(
    ("text", "dim", "expected"),
    [
        ("9-36 VDC", "voltage", Measure(min=9, max=36, unit="V")),
        ("9 V to 36 V", "voltage", Measure(min=9, max=36, unit="V")),
        ("-40 to +85 °C", "temperature", Measure(min=-40, max=85, unit="degC")),
        ("-40 ~ 85 ° C", "temperature", Measure(min=-40, max=85, unit="degC")),
        ("-40 °C", "temperature", Measure(typ=-40, unit="degC")),
        ("±15 kV", "voltage", Measure(min=-15000, max=15000, unit="V")),
        ("max 2 W", "power", Measure(max=2, unit="W")),
        ("< 150 mA", "current", Measure(max=0.15, unit="A")),
        ("115200 baud", "data_rate", Measure(typ=115200, unit="bps")),
        ("1 Mbps", "data_rate", Measure(typ=1_000_000, unit="bps")),
        ("5 - 95 %RH", "percent", Measure(min=5, max=95, unit="%RH")),
        ("48 MHz", "frequency", Measure(typ=48e6, unit="Hz")),
        ("10 cm", "length", Measure(typ=100, unit="mm")),
        ("2,5 mm", "length", Measure(typ=2.5, unit="mm")),
    ],
)
def test_parse_measure(text: str, dim: str, expected: Measure) -> None:
    assert parse_measure(text, dimension=dim) == expected


def test_numbers_glued_to_words_are_not_values() -> None:
    assert parse_measure("RS485", dimension="voltage") is None
    assert parse_measure("MAX3485 transceiver") is None


def test_min_typ_max_columns() -> None:
    m = measure_from_columns("9", "24", "36", "VDC", "voltage")
    assert m == Measure(min=9, typ=24, max=36, unit="V")
    m = measure_from_columns("", "85", "160", "mA", "current")
    assert m == Measure(typ=0.085, max=0.16, unit="A")
    assert measure_from_columns("-", "", "n/a", "V", "voltage") is None


def test_format_measure_picks_readable_prefix() -> None:
    assert format_measure(Measure(typ=0.0011, max=0.0022, unit="A")) == "1.1 (max 2.2) mA"
    assert format_measure(Measure(min=-15000, max=15000, unit="V")) == "±15 kV"
    assert format_measure(Measure(typ=500000, max=1e6, unit="bps")) == "500 (max 1000) kbps"
    assert format_measure(Measure(min=-40, max=85, unit="degC")) == "-40 – 85°C"


@pytest.mark.parametrize(
    ("label", "key"),
    [
        ("Input Voltage (VDC)", "power.input_voltage"),
        ("Supply voltage", "power.input_voltage"),
        ("Operating temperature range", "environmental.operating_temperature"),
        ("Storage Temperature", "environmental.storage_temperature"),
        ("RS-485 baud rate", "interface.rs485.baud_rate"),
        ("Power", "power.consumption"),
        ("IP rating", "environmental.ip_rating"),
    ],
)
def test_match_label(label: str, key: str) -> None:
    fd = match_label(label)
    assert fd is not None and fd.key == key


def test_match_label_rejects_partial_single_words() -> None:
    assert match_label("Power supply connector pinout notes") is None or (
        match_label("Power supply connector pinout notes").key != "power.consumption"
    )
    assert match_label("Lead time") is None


def test_split_label_unit() -> None:
    assert split_label_unit("Input Voltage (VDC)") == ("Input Voltage", "VDC")
    assert split_label_unit("Weight") == ("Weight", None)


@pytest.mark.parametrize(
    ("path", "key"),
    [
        ("rs485.baudrate", "interface.rs485.baud_rate"),
        ("RS485_BAUD", "interface.rs485.baud_rate"),
        ("can.bitrate", "interface.can.bitrate"),
        ("console.baud", "interface.uart.baud_rate"),
        ("firmware.version", "firmware.version"),
        ("FW_VERSION", "firmware.version"),
        ("HW_REVISION", "product.revision"),
        ("version", "firmware.version"),
    ],
)
def test_match_config_key(path: str, key: str) -> None:
    fd = match_config_key(path)
    assert fd is not None and fd.key == key


def test_nested_version_is_not_firmware_version() -> None:
    assert match_config_key("dependencies.lwip.version") is None
