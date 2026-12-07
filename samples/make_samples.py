"""Generate the synthetic 'RS485 Industrial Gateway' sample project used as golden set v0.

Run from backend/:   .\\py.ps1 ..\\samples\\make_samples.py
The outputs are committed, so this only needs re-running when the sample changes.

The data is invented for testing. It contains deliberate real-world messiness:
ref ranges, a DNP part, units in headers, merged-style connector cells, a README that
disagrees with the spec sheet (a conflict to detect) and a component datasheet whose
pin table must NOT be mistaken for the product pin map.
"""

from pathlib import Path

import pymupdf
from openpyxl import Workbook
from openpyxl.styles import Font

OUT = Path(__file__).resolve().parent / "rs485-gateway"


def bom_csv() -> None:
    (OUT / "Gateway_BOM_revB.csv").write_text(
        "Reference,Qty,Value,Manufacturer,MPN,Footprint,Description,DNP\n"
        "U1,1,STM32F407VGT6,STMicroelectronics,STM32F407VGT6,LQFP-100,MCU ARM Cortex-M4 168MHz,\n"
        "U2,1,MAX3485ESA+,Analog Devices,MAX3485ESA+,SOIC-8,RS485 transceiver 3.3V,\n"
        "U3,1,TCAN1042HGVDRQ1,Texas Instruments,TCAN1042HGVDRQ1,SOIC-8,CAN FD transceiver,\n"
        "U4,1,LMR36015FSC,Texas Instruments,LMR36015FSCRNXR,VQFN-12,Buck 4.2-60V to 3.3V,\n"
        '"R1-R4",4,10k,Yageo,RC0603FR-0710KL,0603,Resistor 10k 1%,\n'
        '"R5, R6",2,120R,Yageo,RC0603FR-07120RL,0603,RS485/CAN termination,\n'
        "C1-C6,6,100nF,Murata,GRM188R71H104KA93D,0603,Decoupling,\n"
        "D1,1,SMBJ36A,Littelfuse,SMBJ36A,SMB,TVS input protection,\n"
        "J1,1,2-pin 5.08,Phoenix Contact,1715721,TB-5.08-2,Power input terminal,\n"
        "J2,1,3-pin 5.08,Phoenix Contact,1715734,TB-5.08-3,RS485 terminal,\n"
        "J3,1,3-pin 5.08,Phoenix Contact,1715734,TB-5.08-3,CAN terminal,\n"
        "J4,1,USB-C,GCT,USB4105-GF-A,USB-C-16P,USB-C debug/console,\n"
        "R7,1,0R,Yageo,RC0603JR-070RL,0603,Option jumper,x\n",
        encoding="utf-8",
    )


def pinout_xlsx() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Pinout"
    ws.append(["RS485 Industrial Gateway - connector pinout (rev B)"])
    ws.append([])
    ws.append(["Connector", "Pin", "Signal", "Direction", "Voltage (V)", "Description"])
    for c in ws[3]:
        c.font = Font(bold=True)
    rows = [
        ("J1", 1, "VIN", "Power", "9-36", "Supply input +"),
        (None, 2, "GND", "Ground", None, "Supply return"),
        ("J2", 1, "RS485_A", "I/O", None, "RS485 non-inverting"),
        (None, 2, "RS485_B", "I/O", None, "RS485 inverting"),
        (None, 3, "GND_ISO", "Ground", None, "RS485 reference"),
        ("J3", 1, "CAN_H", "I/O", None, "CAN high"),
        (None, 2, "CAN_L", "I/O", None, "CAN low"),
        (None, 3, "GND", "Ground", None, "CAN reference"),
        ("J4", "A6", "USB_DP", "I/O", "3.3", "USB data +"),
        (None, "A7", "USB_DM", "I/O", "3.3", "USB data -"),
        (None, "A4", "VBUS", "Power", "5", "USB bus power"),
    ]
    for r in rows:
        ws.append(list(r))
    wb.save(OUT / "connector_pinout.xlsx")


def specs_xlsx() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Electrical"
    ws.append(["Parameter", "Min", "Typ", "Max", "Unit", "Conditions"])
    ws.append(["Input voltage", 9, 24, 36, "VDC", "Reverse-polarity protected"])
    ws.append(["Input current", None, 85, 160, "mA", "at 24 V"])
    ws.append(["Power consumption", None, None, 2, "W", ""])
    ws.append(["RS485 baud rate", 1200, None, 921600, "bps", ""])
    ws.append(["CAN bitrate", None, 500, 1000, "kbps", ""])
    ws.append(["ESD protection", None, None, 15, "kV", "IEC 61000-4-2 contact, RS485 lines"])
    ws.append(["Operating temperature", -40, None, 85, "°C", ""])
    ws.append(["Storage temperature", -40, None, 105, "°C", ""])
    ws.append(["Humidity", 5, None, 95, "%RH", "non-condensing"])

    g = wb.create_sheet("General")
    g.append(["Product name", "RS485 Industrial Gateway"])
    g.append(["Model", "IGW-485C"])
    g.append(["Hardware revision", "B"])
    g.append(["Dimensions", "100 x 60 x 25 mm"])
    g.append(["Weight", "120 g"])
    g.append(["IP rating", "IP20"])
    g.append(["Mounting", "DIN rail (TS35)"])
    g.append(["Processor", "STM32F407 Cortex-M4"])
    g.append(["MTBF", "250000 h"])  # not in the catalog: kept as spec.mtbf
    wb.save(OUT / "electrical_specs.xlsx")


def firmware_files() -> None:
    (OUT / "config.yaml").write_text(
        "firmware:\n"
        "  version: 1.4.2\n"
        "  build: 2026-11-28\n"
        "rs485:\n"
        "  baudrate: 115200\n"
        "  parity: none\n"
        "  modbus_address: 1\n"
        "can:\n"
        "  bitrate: 500000\n"
        "console:\n"
        "  baud: 115200\n"
        "watchdog_ms: 2000\n",
        encoding="utf-8",
    )
    (OUT / "board_config.h").write_text(
        "#ifndef BOARD_CONFIG_H\n#define BOARD_CONFIG_H\n\n"
        '#define HW_REVISION        "B"\n'
        '#define FW_VERSION         "1.4.2"\n'
        "#define RS485_BAUD         115200UL   // default line speed\n"
        "#define CAN_BITRATE        500000UL\n"
        "#define LED_BLINK_MS       (500)\n"
        "\n#endif\n",
        encoding="utf-8",
    )


def readme() -> None:
    (OUT / "README.md").write_text(
        "# RS485 Industrial Gateway\n\n"
        "DIN-rail gateway bridging RS485 (Modbus RTU) and CAN to USB.\n\n"
        "## Key specs\n\n"
        "- **Input voltage:** 9-36 VDC\n"
        "- **Operating temperature:** -20 to 70 °C\n"  # deliberately disagrees with spec sheet
        "- **Firmware version:** 1.4.2\n\n"
        "## Interfaces\n\n"
        "| Interface | Details |\n"
        "|---|---|\n"
        "| RS485 | 2-wire, isolated |\n"
        "| CAN | CAN FD capable |\n"
        "| USB | USB-C console |\n",
        encoding="utf-8",
    )


def _table(page: pymupdf.Page, x: float, y: float, widths: list[float], rows: list[list[str]]):
    h = 18
    total_w = sum(widths)
    for r, row in enumerate(rows):
        top = y + r * h
        page.draw_line((x, top), (x + total_w, top))
        cx = x
        for w, text in zip(widths, row, strict=False):
            page.insert_text((cx + 3, top + 13), text, fontsize=8.5,
                             fontname="hebo" if r == 0 else "helv")
            cx += w
    bottom = y + len(rows) * h
    page.draw_line((x, bottom), (x + total_w, bottom))
    cx = x
    for w in [*widths, 0]:
        page.draw_line((cx, y), (cx, bottom))
        cx += w
    return bottom


def product_datasheet() -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "IGW-485C RS485 Industrial Gateway", fontsize=16, fontname="hebo")
    page.insert_text((50, 80), "Product datasheet - hardware revision B", fontsize=10)
    y = 110
    for line in (
        "Model: IGW-485C",
        "Power consumption: max 2 W",
        "Dimensions: 100 x 60 x 25 mm",
        "Certifications: CE, FCC Part 15 Class A, RoHS",
    ):
        page.insert_text((50, y), line, fontsize=10)
        y += 16
    page.insert_text((50, y + 14), "Electrical characteristics", fontsize=12, fontname="hebo")
    _table(
        page, 50, y + 24, [170, 60, 60, 60, 50],
        [
            ["Parameter", "Min", "Typ", "Max", "Unit"],
            ["Input voltage", "9", "24", "36", "V"],
            ["Operating temperature", "-40", "", "85", "°C"],
            ["Isolation voltage", "", "", "2500", "V"],
        ],
    )
    doc.save(OUT / "IGW-485C_Datasheet.pdf")


def component_datasheet() -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "MAX3485 3.3V-Powered RS-485/RS-422 Transceiver", fontsize=14,
                     fontname="hebo")
    page.insert_text((50, 80), "(synthetic excerpt for testing)", fontsize=9)
    bottom = _table(
        page, 50, 100, [150, 50, 50, 50, 50, 40],
        [
            ["Parameter", "Symbol", "Min", "Typ", "Max", "Unit"],
            ["Supply voltage", "VCC", "3.0", "3.3", "3.6", "V"],
            ["Supply current", "ICC", "", "1.1", "2.2", "mA"],
            ["Data rate", "", "", "", "10", "Mbps"],
            ["Operating temperature", "TA", "-40", "", "85", "°C"],
        ],
    )
    page.insert_text((50, bottom + 30), "Pin description", fontsize=12, fontname="hebo")
    _table(
        page, 50, bottom + 40, [40, 60, 200],
        [
            ["Pin", "Name", "Function"],
            ["1", "RO", "Receiver output"],
            ["2", "RE", "Receiver enable"],
            ["6", "A", "Non-inverting driver output"],
            ["7", "B", "Inverting driver output"],
        ],
    )
    doc.save(OUT / "MAX3485.pdf")


def board_photo() -> None:
    """A drawn top view of the board with silkscreen, for the vision model to read.

    Planted for the image checks: every pin-map connector is visible (J1-J4), plus a
    J5 debug header that is NOT in the pin map; U3 is marked TJA1051T although the BOM
    says TCAN1042 (a substituted part); LEDs PWR/RUN/ERR and a RESET button exist only
    on the board, so they become AI suggestions.
    """
    doc = pymupdf.open()
    page = doc.new_page(width=800, height=500)
    green, gold, white, black = (0.05, 0.36, 0.2), (0.85, 0.68, 0.25), (1, 1, 1), (0.08, 0.08, 0.08)
    page.draw_rect(pymupdf.Rect(0, 0, 800, 500), color=None, fill=(0.15, 0.15, 0.15))
    page.draw_rect(pymupdf.Rect(30, 30, 770, 470), color=gold, fill=green, width=2, radius=0.03)
    for x, y in ((50, 50), (750, 50), (50, 450), (750, 450)):  # mounting holes
        page.draw_circle((x, y), 9, color=gold, fill=(0.15, 0.15, 0.15), width=3)

    def label(x: float, y: float, text: str, size: float = 13) -> None:
        page.insert_text((x, y), text, fontsize=size, fontname="hebo", color=white)

    def chip(r: pymupdf.Rect, ref: str, marking: str, pins: int) -> None:
        page.draw_rect(r, color=None, fill=black)
        step = r.width / (pins + 1)
        for i in range(1, pins + 1):
            x = r.x0 + i * step
            page.draw_line((x, r.y0 - 6), (x, r.y0), color=gold, width=2)
            page.draw_line((x, r.y1), (x, r.y1 + 6), color=gold, width=2)
        page.insert_text((r.x0 + 6, r.y0 + r.height / 2 + 4), marking, fontsize=10, color=white)
        label(r.x0, r.y0 - 12, ref, 12)

    def terminal(x: float, y: float, n: int, ref: str, names: list[str]) -> None:
        page.draw_rect(pymupdf.Rect(x, y, x + 34, y + 30 * n), color=None, fill=(0.1, 0.45, 0.2))
        for i in range(n):
            page.draw_circle((x + 17, y + 15 + 30 * i), 8, color=(0.7, 0.7, 0.7), width=3)
            label(x + 40, y + 20 + 30 * i, names[i], 10)
        label(x, y - 8, ref)

    terminal(60, 90, 2, "J1", ["VIN", "GND"])
    terminal(60, 230, 3, "J2", ["A", "B", "GND_ISO"])
    terminal(60, 360, 3, "J3", ["CAN_H", "CAN_L", "GND"])
    page.draw_rect(pymupdf.Rect(712, 220, 770, 262), color=(0.6, 0.6, 0.6), fill=(0.75, 0.75, 0.78), radius=0.3)
    label(690, 210, "J4 USB-C")
    for i in range(4):  # unpopulated SWD header
        page.draw_circle((600 + 18 * i, 440), 5, color=gold, fill=black, width=2)
    label(592, 425, "J5 SWD")

    chip(pymupdf.Rect(330, 150, 470, 290), "U1", "STM32F407VGT6", 10)
    chip(pymupdf.Rect(200, 230, 280, 270), "U2", "MAX3485", 4)
    chip(pymupdf.Rect(200, 370, 280, 410), "U3", "TJA1051T", 4)
    chip(pymupdf.Rect(200, 90, 280, 130), "U4", "LMR36015", 4)
    for i, (name, col) in enumerate((("PWR", (0.1, 0.9, 0.2)), ("RUN", (0.1, 0.6, 1)), ("ERR", (1, 0.2, 0.1)))):
        x = 560 + 50 * i
        page.draw_rect(pymupdf.Rect(x, 90, x + 16, 100), color=None, fill=col)
        label(x - 4, 120, name, 11)
    page.draw_rect(pymupdf.Rect(560, 330, 590, 360), color=(0.6, 0.6, 0.6), fill=(0.3, 0.3, 0.3))
    page.draw_circle((575, 345), 9, color=None, fill=(0.85, 0.2, 0.2))
    label(545, 380, "RESET", 11)
    label(500, 465, "IGW-485C  REV B  (c) 2026", 14)
    page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5)).save(OUT / "PCB_top.png")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    bom_csv()
    pinout_xlsx()
    specs_xlsx()
    firmware_files()
    readme()
    product_datasheet()
    component_datasheet()
    board_photo()
    print(f"Wrote sample project to {OUT}")


if __name__ == "__main__":
    main()
