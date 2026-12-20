"""A second fictional product written the way a different company writes its documents:
Word requirement specs with cover pages, "shall" statements, merged cells and serial-number
columns, a PDF functional spec, an Indian-style BOM and zipped Gerbers.

It exists to prove the tool does not depend on one template. Nothing here is a real product.
Run from backend/:  .\\py.ps1 ..\\samples\\make_sample_company_style.py
"""

import io
import zipfile
from pathlib import Path

import pymupdf
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from openpyxl import Workbook
from openpyxl.styles import Font

OUT = Path(__file__).parent / "company-style-bmu"


def table(doc, rows, widths=None, style="Table Grid"):
    t = doc.add_table(rows=0, cols=len(rows[0]))
    t.style = style
    for r in rows:
        cells = t.add_row().cells
        for c, text in zip(cells, r, strict=True):
            c.text = text
    return t


def section_row(t, index, text):
    """A full-width merged heading row inside a table."""
    row = t.rows[index]
    for c in row.cells:
        c.text = ""
    row.cells[0].merge(row.cells[-1]).text = text


def cover(doc, title, number, revision):
    doc.add_heading(title, 0)
    doc.add_paragraph("Voltaris Power Systems (fictional)")
    doc.add_paragraph("Project: BMU-200 Battery Monitoring Unit")
    table(
        doc,
        [
            ["Document No.", number],
            ["Revision", revision],
            ["Date", "12-Nov-2026"],
            ["Name", "R. Example"],
        ],
    )
    doc.add_heading("Revision History", 1)
    table(
        doc,
        [
            ["Rev", "Date", "Description", "Author"],
            ["1.0", "01-Sep-2026", "First release, input 9 to 60 V", "R. Example"],
            [revision, "12-Nov-2026", "Input range updated", "R. Example"],
        ],
    )


def hardware_spec():
    d = Document()
    cover(d, "Hardware Requirement & Specification", "VPS-HRS-0200", "1.3")
    d.add_heading("1 Scope", 1)
    d.add_paragraph(
        "This document defines the hardware requirements of the BMU-200, which measures the "
        "voltage, current and temperature of a 48 V battery bank and reports them over CAN bus."
    )
    d.add_heading("2 Product Identification", 1)
    table(
        d,
        [
            ["Product Title", "Battery Monitoring Unit"],
            ["Model No.", "BMU-200"],
            ["Hardware Version", "B2"],
        ],
    )
    d.add_heading("3 Electrical Specifications", 1)
    t = table(
        d,
        [
            ["Sl. No.", "Parameters", "Specifications", "Remarks"],
            ["", "", "", ""],
            ["1", "Supply Voltage", "18 V to 60 V DC (nominal 48 V)", "From battery bank"],
            ["2", "Current Consumption", "Max. 1,200 mA", "With all relays ON"],
            ["3", "Power Consumption", "≤ 25 W", ""],
            ["4", "Dielectric Strength", "1.5 kVrms for 1 minute", "Between CAN and supply"],
            ["5", "ESD Immunity", "±8 kV contact, ±15 kV air", "As per IEC 61000-4-2"],
            ["", "", "", ""],
            ["6", "Cell voltage inputs", "16 channels, 0 to 5 V", "Differential"],
            ["7", "Supply voltage for sensors", "5 V ± 5 %, 100 mA max", "On J3"],
            ["8", "Relay contact rating", "5 A continuous, 10 A peak at 30 V DC", "2 nos."],
        ],
    )
    section_row(t, 1, "A. Power")
    section_row(t, 7, "B. Inputs and outputs")
    d.add_heading("4 Environmental Specifications", 1)
    table(
        d,
        [
            ["Parameter", "Min", "Max", "UOM"],
            ["Working Temperature", "-30", "+70", "˚C"],
            ["Storage Temperature", "-40", "+85", "˚C"],
            ["Relative Humidity (non-condensing)", "10", "90", "% RH"],
        ],
    )
    d.add_heading("5 Mechanical Specifications", 1)
    d.add_paragraph("Overall Dimensions: 145 mm (L) x 90 mm (W) x 40 mm (H)")
    d.add_paragraph("Net Weight: approx. 350 gms")
    d.add_paragraph("Degree of Protection: IP20")
    d.add_paragraph("Mounting Arrangement: DIN rail, 35 mm")
    d.add_paragraph("Applicable Standards: IEC 61010-1, EN 55032 Class A, RoHS")
    d.add_heading("6 Connector Details", 1)
    for title, rows in (
        (
            "J1 – Power Input Connector (2-pin, 5.08 mm)",
            [["1", "VBAT+", "Battery positive"], ["2", "VBAT-", "Battery negative"]],
        ),
        (
            "J2 – CAN Bus Connector (3-pin, 3.81 mm)",
            [
                ["1", "CAN_H", "CAN high"],
                ["2", "CAN_L", "CAN low"],
                ["3", "CAN_GND", "Isolated CAN ground"],
            ],
        ),
        (
            "J3 – Temperature Sensor Connector",
            [
                ["1", "5V_SENS", "Sensor supply"],
                ["2", "NTC1", "Temperature sensor 1"],
                ["3", "NTC2", "Temperature sensor 2"],
                ["4", "GND", "Sensor return"],
            ],
        ),
    ):
        d.add_paragraph(title)
        table(d, [["Pin No.", "Signal Name", "Description"], *rows])
    d.save(OUT / "HRS_BMU200_Rev1.3.docx")


def firmware_spec():
    d = Document()
    cover(d, "Firmware Requirement & Specification", "VPS-FRS-0200", "1.1")
    d.add_heading("1 Firmware Identification", 1)
    table(d, [["Firmware Version", "3.4.0"], ["Controller", "NXP S32K144, Cortex-M4F"]])
    d.add_heading("2 Functional Requirements", 1)
    table(
        d,
        [
            ["Req. ID", "Requirement", "Priority"],
            ["FW-001", "The firmware shall sample all 16 cell voltages every 100 ms.", "High"],
            ["FW-002", "The firmware shall open relay K1 when any cell exceeds 3.65 V.", "High"],
            ["FW-003", "The firmware shall send the pack status on CAN ID 0x180.", "High"],
        ],
    )
    d.add_heading("3 Configurable Parameters", 1)
    table(
        d,
        [
            ["Parameter ID", "Parameter Name", "Default Value", "Range", "Unit"],
            ["P01", "CAN Baudrate", "500", "125 / 250 / 500", "kbps"],
            ["P02", "Cell over-voltage limit", "3.65", "3.00 - 4.30", "V"],
            ["P03", "Cell under-voltage limit", "2.80", "2.00 - 3.50", "V"],
            ["P04", "Over-temperature limit", "60", "40 - 80", "°C"],
        ],
    )
    p = d.add_paragraph("Node address: ")
    # A tracked change: the deleted text must not be read, the inserted text must be.
    for tag, text_tag, text in (("w:del", "w:delText", "7"), ("w:ins", "w:t", "16")):
        change, run, t = OxmlElement(tag), OxmlElement("w:r"), OxmlElement(text_tag)
        change.set(qn("w:id"), "1")
        change.set(qn("w:author"), "R. Example")
        t.text = text
        run.append(t)
        change.append(run)
        p._p.append(change)
    d.save(OUT / "Firmware Requirement Spec BMU200.docx")


def operation():
    d = Document()
    cover(d, "Product Operation", "VPS-OP-0200", "1.0")
    d.add_heading("1 Power-up Sequence", 1)
    for s in (
        "Connect the battery bank to J1 and switch on the breaker.",
        "The RUN LED blinks once per second when the unit is healthy.",
        "The unit sends its first status message within 2 seconds.",
    ):
        d.add_paragraph(s, style="List Number")
    d.add_heading("2 LED Indications", 1)
    table(
        d,
        [
            ["LED", "Colour", "State", "Meaning"],
            ["PWR", "Green", "ON", "Supply present"],
            ["RUN", "Green", "Blinking at 1 Hz", "Normal operation"],
            ["ALM", "Red", "ON", "Cell voltage or temperature out of limits"],
        ],
    )
    d.add_heading("3 Push Button", 1)
    table(
        d,
        [
            ["Button", "Operation", "Action"],
            ["SW1", "Press for 5 seconds", "Clears a latched alarm"],
        ],
    )
    d.save(OUT / "Product Operation.docx")


def functional_pdf():
    doc = pymupdf.open()
    page = doc.new_page()
    html = """
    <h1>Product Functional Requirement</h1><p>BMU-200 Battery Monitoring Unit</p>
    <p>3.1 The product shall measure pack current up to 200 A with an external shunt.</p>
    <p>3.2 The unit shall operate over an ambient range of -30 to +70 deg C.</p>
    <p>3.3 The unit shall accept a supply voltage of 18 V to 60 V DC.</p>
    <p>3.4 Two relay outputs shall disconnect the charger and the load.</p>
    <p>Accuracy of cell voltage measurement: +/-5 mV</p>
    <p>CAN termination: 120 ohm, fitted, enabled by jumper JP1</p>"""
    page.insert_htmlbox(pymupdf.Rect(50, 50, 545, 780), html)
    doc.save(OUT / "Functional_Requirements_BMU.pdf")


def wiring():
    wb = Workbook()
    ws = wb.active
    ws.title = "Interconnection"
    ws.append(["BMU-200 INTERCONNECTION / WIRING DETAILS"])
    ws["A1"].font = Font(bold=True)
    ws.append([])
    ws.append(["Wire No.", "From", "To", "Wire Colour", "Wire Size (sq.mm)", "Remarks"])
    for r in (
        ["W1", "Battery +", "J1-1 (VBAT+)", "Red", 1.5, "Through 2 A fuse"],
        ["W2", "Battery -", "J1-2 (VBAT-)", "Black", 1.5, None],
        ["W3", "CAN_H of controller", "J2-1 (CAN_H)", "Yellow", 0.5, "Twisted with W4"],
        ["W4", "CAN_L of controller", "J2-2 (CAN_L)", "Green", 0.5, "Twisted with W3"],
    ):
        ws.append(r)
    wb.save(OUT / "Wiring Diagram Details.xlsx")


def bom():
    wb = Workbook()
    ws = wb.active
    ws.title = "BMU-200 B2"
    for r in (
        ["VOLTARIS POWER SYSTEMS (fictional)"],
        ["BILL OF MATERIAL - BMU-200 REV B2"],
        [],
        [
            "Sl. No.",
            "Item Description",
            "Make",
            "Make Part No.",
            "Ref. Designation",
            "Qty / Board",
            "Package",
        ],
        [1, "MCU Cortex-M4F 80 MHz", "NXP", "FS32K144HAT0MLHT", "U1", 1, "LQFP-64"],
        [2, "Isolated CAN transceiver", "Texas Instruments", "ISO1042DWR", "U2", 1, "SOIC-16"],
        [3, "Buck regulator 65 V input", "Texas Instruments", "LM5164DDAR", "U3", 1, "HSOIC-8"],
        [4, "Resistor 120R 1% CAN termination", "Yageo", "RC1206FR-07120RL", "R20", 1, "1206"],
        [5, "Capacitor 100nF 100V", "Murata", "GRM188R72A104KA35D", "C1 to C4, C7", 5, "0603"],
        [6, "Relay 5 A, 5 V coil", "Omron", "G5Q-1A-DC5", "K1 & K2", 2, "THT"],
        ["", "TOTAL", "", "", "", 11, ""],
    ):
        ws.append(r)
    wb.save(OUT / "BMU200_Bill of Material.xlsx")


def gerbers():
    """A 140 x 85 mm, 4-layer board: outline, copper, mask, silkscreen and drill files."""
    head = "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.100000*%\nD10*\n"

    def rect(w, h):
        pts = [(0, 0), (w, 0), (w, h), (0, h), (0, 0)]
        out = [
            f"X{int(x * 1e6)}Y{int(y * 1e6)}D0{2 if i == 0 else 1}*" for i, (x, y) in enumerate(pts)
        ]
        return "\n".join(out) + "\n"

    files = {
        "BMU200-Edge_Cuts.gm1": "%TF.FileFunction,Profile,NP*%\n" + head + rect(140, 85) + "M02*\n",
        "BMU200-F_Silkscreen.gto": "%TF.FileFunction,Legend,Top*%\n"
        + head
        + rect(100, 60)
        + "M02*\n",
        "BMU200-F_Mask.gts": "%TF.FileFunction,Soldermask,Top*%\n"
        + head
        + rect(120, 70)
        + "M02*\n",
        "BMU200.drl": "M48\nMETRIC,TZ\nT1C0.300\nT2C3.200\n%\nT1\nX10.0Y10.0\n"
        "X20.0Y10.0\nT2\nX5.0Y5.0\nM30\n",
    }
    for i, name in enumerate(("F_Cu.gtl", "In1_Cu.g2", "In2_Cu.g3", "B_Cu.gbl"), start=1):
        side = {1: "Top", 4: "Bot"}.get(i, "Inr")
        files[f"BMU200-{name}"] = (
            f"%TF.FileFunction,Copper,L{i},{side}*%\n" + head + rect(130, 80) + "M02*\n"
        )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(f"gerber/{name}", text)
    (OUT / "BMU200_Gerber_RevB2.zip").write_bytes(buf.getvalue())


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for make in (hardware_spec, firmware_spec, operation, functional_pdf, wiring, bom, gerbers):
        make()
    print(f"Wrote sample project to {OUT}")
