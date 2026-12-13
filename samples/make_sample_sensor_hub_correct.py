"""Generate the CLEAN 'Environmental Sensor Hub (ESH-410)' test project.

Run from backend/:   .\\py.ps1 ..\\samples\\make_sample_sensor_hub_correct.py

The same invented product as make_sample_sensor_hub.py, with every planted problem fixed
and the gaps filled, to see what the tool produces from complete, consistent inputs:

  fixed      README now says IP54 and firmware 2.1.0, like the spec sheet and config
             input current 120 mA typ / 290 mA max at 12 V = 3.48 W, under 3.5 W max
             buck U4 is a TPS54360 (4.5-60 V), so a 30 V input has margin
             Ethernet PHY is the industrial KSZ8081RNAIA (-40 to 85 °C), the same part on
             the BOM, the board photo and the component datasheet
  added      what each LED shows, what BOOT does, both SW1 positions, humidity accuracy,
             terminal wire size and torque, a static-IP fallback, the Modbus register map
"""

from pathlib import Path

import pymupdf
from make_samples import _table
from openpyxl import Workbook
from openpyxl.styles import Font

OUT = Path(__file__).resolve().parent / "env-sensor-hub-correct"


def bom_csv() -> None:
    (OUT / "ESH-410_BOM_revA.csv").write_text(
        "Reference,Qty,Value,Manufacturer,MPN,Footprint,Description,DNP\n"
        "U1,1,STM32G474RET6,STMicroelectronics,STM32G474RET6,LQFP-64,MCU ARM Cortex-M4 170MHz,\n"
        "U2,1,KSZ8081RNAIA,Microchip,KSZ8081RNAIA-TR,QFN-24,Ethernet PHY 10/100 industrial -40 to 85C,\n"
        "U3,1,THVD1450DR,Texas Instruments,THVD1450DR,SOIC-8,RS485 transceiver 3.3V,\n"
        "U4,1,TPS54360,Texas Instruments,TPS54360DDAR,HSOP-8,Buck 4.5-60V to 3.3V,\n"
        "U5,1,SHT40-AD1B,Sensirion,SHT40-AD1B-R2,DFN-4,On-board temperature/humidity sensor,\n"
        "T1,1,HX1198FNL,Pulse Electronics,HX1198FNL,SOIC-16,Ethernet magnetics transformer,\n"
        "D1,1,SMBJ33A,Littelfuse,SMBJ33A,SMB,TVS input protection,\n"
        "F1,1,0.5A PTC,Bourns,MF-MSMF050-2,1812,Resettable fuse input,\n"
        '"R1-R4",4,10k,Yageo,RC0603FR-0710KL,0603,Resistor 10k 1%,\n'
        "R5,1,120R,Yageo,RC0603FR-07120RL,0603,RS485 termination (switched by SW1),\n"
        '"R7,R8",2,680R,Yageo,RC0603FR-07680RL,0603,RS485 failsafe bias (switched by SW1),\n'
        "SW1,1,DIP-2,C&K,TDA02H0SB1,DIP-4,DIP switch RS485 termination and bias,\n"
        "C1-C10,10,100nF,Murata,GRM188R71H104KA93D,0603,Decoupling,\n"
        "LED1-LED3,3,LED,Kingbright,APHHS1005,0402,Status LEDs,\n"
        "J1,1,2-pin 5.08,Phoenix Contact,1715721,TB-5.08-2,Power input terminal,\n"
        "J2,1,3-pin 5.08,Phoenix Contact,1715734,TB-5.08-3,RS485 terminal,\n"
        "J3,1,RJ45,Amphenol,RJHSE-5380,RJ45-TH,RJ45 Ethernet jack,\n"
        "J4,1,4-pin JST-PH,JST,B4B-PH-K-S,JST-PH-4,Sensor probe connector (I2C),\n"
        "J5,1,USB-C,GCT,USB4105-GF-A,USB-C-16P,USB-C service port,\n"
        "R6,1,0R,Yageo,RC0603JR-070RL,0603,Option jumper,x\n",
        encoding="utf-8",
    )


def pinout_xlsx() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Connectors"
    ws.append(["ESH-410 Environmental Sensor Hub - connectors (rev A)"])
    ws.append([])
    ws.append(["Connector", "Pin", "Signal", "Direction", "Voltage (V)", "Description"])
    for c in ws[3]:
        c.font = Font(bold=True)
    rows = [
        ("J1", 1, "VIN", "Power", "10-30", "Supply input +"),
        (None, 2, "GND", "Ground", None, "Supply return"),
        ("J2", 1, "RS485_A", "I/O", None, "RS485 non-inverting"),
        (None, 2, "RS485_B", "I/O", None, "RS485 inverting"),
        (None, 3, "GND", "Ground", None, "RS485 reference"),
        ("J3", 1, "TX+", "Output", None, "Ethernet transmit +"),
        (None, 2, "TX-", "Output", None, "Ethernet transmit -"),
        (None, 3, "RX+", "Input", None, "Ethernet receive +"),
        (None, 6, "RX-", "Input", None, "Ethernet receive -"),
        ("J4", 1, "3V3", "Power", "3.3", "Probe supply"),
        (None, 2, "SDA", "I/O", "3.3", "I2C data"),
        (None, 3, "SCL", "Output", "3.3", "I2C clock"),
        (None, 4, "GND", "Ground", None, "Probe ground"),
        ("J5", "A6", "USB_DP", "I/O", "3.3", "USB data +"),
        (None, "A7", "USB_DM", "I/O", "3.3", "USB data -"),
        (None, "A4", "VBUS", "Power", "5", "USB bus power (service only)"),
    ]
    for r in rows:
        ws.append(list(r))
    wb.save(OUT / "ESH-410_pinout.xlsx")


def specs_xlsx() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Electrical"
    ws.append(["Parameter", "Min", "Typ", "Max", "Unit", "Conditions"])
    ws.append(["Input voltage", 10, 24, 30, "VDC", "Reverse-polarity protected"])
    ws.append(["Input current", None, 120, 290, "mA", "at 12 V"])
    ws.append(["Power consumption", None, None, 3.5, "W", ""])
    ws.append(["RS485 baud rate", 9600, None, 115200, "bps", ""])
    ws.append(["ESD protection", None, None, 8, "kV", "IEC 61000-4-2 contact, all external ports"])
    ws.append(["Isolation voltage", None, None, 1500, "V", "Ethernet port"])
    ws.append(["Operating temperature", -40, None, 85, "°C", ""])
    ws.append(["Storage temperature", -40, None, 105, "°C", ""])
    ws.append(["Humidity", 0, None, 95, "%RH", "non-condensing"])
    ws.append(["Temperature accuracy", None, 0.2, None, "°C", "on-board sensor, 0-60 °C"])
    ws.append(["Humidity accuracy", None, 1.8, None, "%RH", "on-board sensor, 25 °C, 20-80 %RH"])

    g = wb.create_sheet("General")
    g.append(["Product name", "Environmental Sensor Hub"])
    g.append(["Model", "ESH-410"])
    g.append(["Hardware revision", "A"])
    g.append(["Dimensions", "90 x 70 x 32 mm"])
    g.append(["Weight", "160 g"])
    g.append(["IP rating", "IP54"])
    g.append(["Mounting", "DIN rail (TS35) or wall"])
    g.append(["Processor", "STM32G474 Cortex-M4"])
    g.append(["Ethernet", "10/100 Mbit/s, RJ45"])
    g.append(["MTBF", "180000 h"])
    g.append(["Terminal wire size", "0.2-2.5 mm² (24-12 AWG), J1 and J2"])
    g.append(["Terminal screw torque", "0.5-0.6 Nm"])
    g.append(["Probe cable", "JST PHR-4 housing, max 3 m"])

    u = wb.create_sheet("Indicators and controls")
    u.append(["Parameter", "Value"])
    u.append(["PWR LED (green)", "On: power applied"])
    u.append(["LINK LED (yellow)", "On: Ethernet link up; flashing: Ethernet traffic"])
    u.append(["STAT LED (blue)", "Slow blink (1 Hz): normal operation; fast blink (5 Hz): sensor fault; off: firmware not running"])
    u.append(["BOOT button", "Hold while applying power to start the USB bootloader for firmware update"])
    u.append(["SW1-1", "ON: 120 Ω RS485 termination enabled (set ON only at the two ends of the bus)"])
    u.append(["SW1-2", "ON: RS485 failsafe bias enabled (set ON at one unit per bus)"])
    wb.save(OUT / "ESH-410_specifications.xlsx")


def firmware_files() -> None:
    (OUT / "firmware_config.json").write_text(
        "{\n"
        '  "firmware": {"version": "2.1.0", "build": "2026-12-01"},\n'
        '  "rs485": {"baudrate": 19200, "parity": "even", "modbus_address": 10},\n'
        '  "network": {"dhcp": true, "fallback_ip": "192.168.1.100", "modbus_tcp_port": 502, "mqtt_enabled": false},\n'
        '  "sampling": {"interval_s": 10}\n'
        "}\n",
        encoding="utf-8",
    )
    (OUT / "device_settings.ini").write_text(
        "[console]\nbaud = 115200\n\n[sensor]\nprobe_i2c_khz = 100\n", encoding="utf-8"
    )


def readme() -> None:
    (OUT / "README.md").write_text(
        "# Environmental Sensor Hub (ESH-410)\n\n"
        "Collects temperature and humidity from an on-board sensor and an external I2C probe,\n"
        "and serves them over Ethernet (Modbus TCP) and RS485 (Modbus RTU).\n\n"
        "## Key specs\n\n"
        "- **Input voltage:** 10-30 VDC\n"
        "- **IP rating:** IP54\n"
        "- **Firmware version:** 2.1.0\n\n"
        "## Interfaces\n\n"
        "| Interface | Details |\n"
        "|---|---|\n"
        "| Ethernet | 10/100 Mbit/s, RJ45 |\n"
        "| RS485 | Modbus RTU |\n"
        "| Sensor port | I2C probe, JST-PH 4-pin |\n"
        "| USB | USB-C service port |\n\n"
        "## Network\n\n"
        "DHCP is on by default. If no DHCP server answers within 30 s, the unit uses the\n"
        "fallback address 192.168.1.100 (subnet 255.255.255.0).\n\n"
        "## Modbus registers (input registers, function 04)\n\n"
        "- 30001: on-board temperature, signed, 0.01 degC per bit\n"
        "- 30002: on-board relative humidity, 0.01 %RH per bit\n"
        "- 30003: probe temperature, signed, 0.01 degC per bit\n"
        "- 30004: probe relative humidity, 0.01 %RH per bit\n"
        "- 30005: status bits (bit 0 = probe present, bit 1 = sensor fault)\n\n"
        "The same registers are served over Modbus TCP (port 502) and Modbus RTU\n"
        "(address 10, 19200 baud, 8 data bits, even parity, 1 stop bit).\n\n"
        "## Firmware update\n\n"
        "Hold BOOT while applying power, connect the USB-C service port to a PC and run\n"
        "the update tool. Release BOOT once the PC detects the bootloader.\n",
        encoding="utf-8",
    )


def product_datasheet() -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "ESH-410 Environmental Sensor Hub", fontsize=16, fontname="hebo")
    page.insert_text((50, 80), "Preliminary datasheet - hardware revision A", fontsize=10)
    y = 110
    for line in (
        "Model: ESH-410",
        "Power consumption: max 3.5 W",
        "Ethernet: 10/100 Mbit/s",
        "Certifications: CE, FCC Part 15 Class B, RoHS",
    ):
        page.insert_text((50, y), line, fontsize=10)
        y += 16
    page.insert_text((50, y + 14), "Electrical characteristics", fontsize=12, fontname="hebo")
    _table(
        page, 50, y + 24, [170, 60, 60, 60, 50],
        [
            ["Parameter", "Min", "Typ", "Max", "Unit"],
            ["Input voltage", "10", "24", "30", "V"],
            ["Operating temperature", "-40", "", "85", "°C"],
            ["Isolation voltage", "", "", "1500", "V"],
        ],
    )
    doc.save(OUT / "ESH-410_Datasheet_prelim.pdf")


def component_datasheet() -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "KSZ8081RNA 10BASE-T/100BASE-TX PHY", fontsize=14, fontname="hebo")
    page.insert_text((50, 80), "(synthetic excerpt for testing; KSZ8081RNAIA, industrial temperature grade)", fontsize=9)
    bottom = _table(
        page, 50, 100, [150, 50, 50, 50, 50, 40],
        [
            ["Parameter", "Symbol", "Min", "Typ", "Max", "Unit"],
            ["Supply voltage", "VDD", "3.135", "3.3", "3.465", "V"],
            ["Supply current", "IDD", "", "41", "55", "mA"],
            ["Data rate", "", "", "", "100", "Mbps"],
            ["Operating temperature (RNAIA)", "TA", "-40", "", "85", "°C"],
        ],
    )
    page.insert_text((50, bottom + 30), "Pin description", fontsize=12, fontname="hebo")
    _table(
        page, 50, bottom + 40, [40, 60, 200],
        [
            ["Pin", "Name", "Function"],
            ["5", "TXP", "Transmit output +"],
            ["6", "TXM", "Transmit output -"],
            ["3", "RXP", "Receive input +"],
            ["4", "RXM", "Receive input -"],
        ],
    )
    doc.save(OUT / "KSZ8081RNA.pdf")


def board_photo() -> None:
    """A drawn top view with silkscreen. Small chip markings on purpose: the whole-board
    view is hard to read, the close-up pass should get them."""
    doc = pymupdf.open()
    page = doc.new_page(width=800, height=520)
    green, gold, white, black = (0.02, 0.25, 0.45), (0.85, 0.68, 0.25), (1, 1, 1), (0.08, 0.08, 0.08)
    page.draw_rect(pymupdf.Rect(0, 0, 800, 520), color=None, fill=(0.15, 0.15, 0.15))
    page.draw_rect(pymupdf.Rect(30, 30, 770, 490), color=gold, fill=green, width=2, radius=0.03)
    for x, y in ((50, 50), (750, 50), (50, 470), (750, 470)):
        page.draw_circle((x, y), 9, color=gold, fill=(0.15, 0.15, 0.15), width=3)

    def label(x: float, y: float, text: str, size: float = 12) -> None:
        page.insert_text((x, y), text, fontsize=size, fontname="hebo", color=white)

    def chip(r: pymupdf.Rect, ref: str, marking: str, pins: int, size: float = 7) -> None:
        page.draw_rect(r, color=None, fill=black)
        step = r.width / (pins + 1)
        for i in range(1, pins + 1):
            x = r.x0 + i * step
            page.draw_line((x, r.y0 - 5), (x, r.y0), color=gold, width=1.5)
            page.draw_line((x, r.y1), (x, r.y1 + 5), color=gold, width=1.5)
        page.insert_text((r.x0 + 4, r.y0 + r.height / 2 + 3), marking, fontsize=size, color=white)
        label(r.x0, r.y0 - 10, ref, 10)

    def terminal(x: float, y: float, n: int, ref: str, names: list[str]) -> None:
        page.draw_rect(pymupdf.Rect(x, y, x + 34, y + 30 * n), color=None, fill=(0.1, 0.45, 0.2))
        for i in range(n):
            page.draw_circle((x + 17, y + 15 + 30 * i), 8, color=(0.7, 0.7, 0.7), width=3)
            label(x + 40, y + 20 + 30 * i, names[i], 9)
        label(x, y - 8, ref)

    terminal(60, 80, 2, "J1", ["VIN", "GND"])
    terminal(60, 210, 3, "J2", ["A", "B", "GND"])
    # RJ45
    page.draw_rect(pymupdf.Rect(660, 70, 760, 160), color=(0.6, 0.6, 0.6), fill=(0.78, 0.78, 0.8))
    page.draw_rect(pymupdf.Rect(685, 120, 735, 160), color=None, fill=(0.2, 0.2, 0.2))
    label(660, 62, "J3 ETH")
    # JST probe connector
    page.draw_rect(pymupdf.Rect(680, 300, 760, 325), color=None, fill=(0.95, 0.95, 0.9))
    label(670, 292, "J4 PROBE", 10)
    for i, n in enumerate(("3V3", "SDA", "SCL", "GND")):
        label(682 + 20 * i, 340, n, 6)
    # USB-C
    page.draw_rect(pymupdf.Rect(712, 400, 770, 440), color=(0.6, 0.6, 0.6), fill=(0.75, 0.75, 0.78), radius=0.3)
    label(690, 392, "J5 USB-C", 10)

    chip(pymupdf.Rect(330, 170, 450, 290), "U1", "STM32G474RET6", 12, 8)
    chip(pymupdf.Rect(520, 90, 590, 140), "U2", "KSZ8081RNAIA", 6)
    chip(pymupdf.Rect(200, 220, 260, 255), "U3", "THVD1450", 4)
    chip(pymupdf.Rect(200, 90, 250, 115), "U4", "TPS54360", 3, 6)
    chip(pymupdf.Rect(500, 380, 525, 400), "U5", "SHT40", 2, 5)
    chip(pymupdf.Rect(560, 170, 630, 230), "T1", "HX1198FNL", 8)
    # DIP switch
    page.draw_rect(pymupdf.Rect(200, 300, 250, 330), color=None, fill=(0.85, 0.1, 0.1))
    for i in range(2):
        page.draw_rect(pymupdf.Rect(208 + 20 * i, 306, 220 + 20 * i, 324), color=None, fill=white)
    label(200, 345, "SW1 TERM", 9)
    for i, (name, col) in enumerate((("PWR", (0.1, 0.9, 0.2)), ("LINK", (1, 0.85, 0.1)), ("STAT", (0.1, 0.6, 1)))):
        x = 320 + 55 * i
        page.draw_rect(pymupdf.Rect(x, 80, x + 16, 90), color=None, fill=col)
        label(x - 6, 108, name, 10)
    page.draw_rect(pymupdf.Rect(330, 380, 360, 410), color=(0.6, 0.6, 0.6), fill=(0.3, 0.3, 0.3))
    page.draw_circle((345, 395), 9, color=None, fill=(0.2, 0.2, 0.2))
    label(328, 428, "BOOT", 10)
    label(470, 478, "ESH-410  REV A  (c) 2026", 13)
    page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5)).save(OUT / "PCB_top_revA.png")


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
