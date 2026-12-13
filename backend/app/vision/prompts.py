"""Prompts for the vision model. Versioned: a new version re-analyzes images."""

# ruff: noqa: E501  (prompt text is kept exactly as the model sees it)

PROMPT_VERSION = (
    "4"  # 2: headers are connectors, not switches; 3: close-up re-read; 4: keep marking
)

IMAGE = """You are inspecting a photo or render of an electronics product or circuit board.
The image is {width} x {height} pixels.

Report only what you can actually read or see. Copy text exactly as printed. Do not guess
values that are not visible, and never invent electrical ratings.

Reply with one JSON object and nothing else, in this shape:
{{
  "summary": "one sentence: what the image shows",
  "connectors": [{{"label": "J1", "type": "terminal block | USB-C | header | ...", "box": [x0, y0, x1, y1]}}],
  "components": [{{"ref": "U1", "marking": "text printed on the part", "box": [x0, y0, x1, y1]}}],
  "leds": [{{"label": "PWR", "color": "green", "box": [x0, y0, x1, y1]}}],
  "buttons": [{{"label": "RESET", "box": [x0, y0, x1, y1]}}],
  "switches": [{{"label": "SW1", "box": [x0, y0, x1, y1]}}],
  "markings": [{{"text": "other printed text such as product name, model or revision", "box": [x0, y0, x1, y1]}}]
}}
Boxes are pixel coordinates in this image. Use [] for anything not present.
Connector labels are reference designators printed next to the connector (J1, P2, CN3, X1).
A pin header or a row of pads is a connector, not a switch. Switches are physical slide,
DIP, rotary or toggle switches; buttons are push buttons.
Component refs are designators such as U1, Q2, IC3; marking is the text on the chip body."""

PAGE = """This is page {page} of a scanned technical document. Transcribe all readable text as
Markdown. Keep tables as Markdown pipe tables and keep "Label: value" lines on one line.
Copy numbers and units exactly as printed. Do not add commentary, summaries or anything
that is not on the page. If the page has no readable text, reply with an empty string."""

ZOOM = """This is a close-up of one part of a circuit board: {name}.
Read the text printed ON the part body (chip marking, part number) exactly as printed,
and the reference designator printed NEXT to it on the board (U3, J1, ...), if visible.
If a character is unclear, give your best reading of the whole marking; if nothing is
readable, use "". Reply with one JSON object and nothing else:
{{"text": "marking on the part", "label": "designator next to it"}}"""
