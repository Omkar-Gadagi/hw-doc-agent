"""The three LLM-assisted V1 documents, as ordered sections.

prose sections: the LLM writes text under the slot contract (facts shown = `facts`).
table sections: rendered by code from the profile (`table` names a renderer in tables.TABLES).
"""

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class SectionSpec:
    id: str
    title: str
    kind: Literal["prose", "table", "figure"]
    instructions: str = ""
    facts: tuple[str, ...] = ()  # fact key prefixes shown to the LLM ("*" = all)
    must_mention: tuple[str, ...] = ()
    table: str | None = None
    length: str = "80-150 words"
    retrieval: str = ""  # extra words for the source-text search
    figure_kinds: tuple[str, ...] = ("product_image", "pcb_image")  # figure sections
    optional: bool = False  # table sections: left out when there is nothing to show


@dataclass(frozen=True)
class DocTemplate:
    kind: str
    title: str
    audience: str
    sections: tuple[SectionSpec, ...] = field(default_factory=tuple)


PRODUCT = ("product.", "interfaces.list", "connectors.")

DATASHEET = DocTemplate(
    kind="datasheet",
    title="Datasheet / Technical Specification",
    audience="engineers evaluating or designing in the product",
    sections=(
        SectionSpec(
            "overview",
            "Overview",
            "prose",
            "Write a product overview in one or two short paragraphs: what the product is, "
            "what it connects or controls, how it is powered and its main operating range.",
            facts=(*PRODUCT, "power.", "interface.", "processor.", "environmental.", "mechanical."),
            must_mention=("product.name", "power.input_voltage", "interfaces.list"),
            length="100-160 words",
            retrieval="overview description purpose",
        ),
        SectionSpec(
            "features",
            "Features",
            "prose",
            "Write a bulleted list of 5 to 8 key features, one line each, most important first. "
            "Only what FACTS state: no 'compliant with', 'future updates' or 'robust' claims.",
            facts=("*",),
            must_mention=("interfaces.list",),
            length="5-8 bullets",
            retrieval="features interfaces protection",
        ),
        SectionSpec("views", "Product views", "figure"),
        SectionSpec(
            "electrical", "Electrical characteristics", "table", table="ratings_electrical"
        ),
        SectionSpec("interfaces", "Interfaces", "table", table="interfaces"),
        SectionSpec("processing", "Processing and firmware", "table", table="processing"),
        SectionSpec(
            "environmental", "Environmental and mechanical", "table", table="ratings_environmental"
        ),
        SectionSpec("other", "Other specifications", "table", table="other", optional=True),
        SectionSpec("pinout", "Connector pinout", "table", table="pins"),
        SectionSpec(
            "applications",
            "Typical applications",
            "prose",
            "Write a bulleted list of 2 to 4 typical applications, one line each. Use the uses "
            "CONTEXT names; otherwise only restate what the product does over its interfaces "
            "(e.g. 'temperature and humidity monitoring over Modbus TCP'). Never name markets "
            "the files don't, and never say it controls equipment unless FACTS list outputs.",
            facts=(*PRODUCT, "interface.", "environmental."),
            length="2-4 bullets",
            retrieval="application use case industrial",
        ),
        SectionSpec("ordering", "Ordering information", "table", table="ordering"),
    ),
)

PIN_WIRING = DocTemplate(
    kind="pin_wiring",
    title="Pin & Wiring Guide",
    audience="installers and engineers wiring the product",
    sections=(
        SectionSpec(
            "intro",
            "About this guide",
            "prose",
            "Explain in one short paragraph what this guide covers and list the connectors "
            "by name with what each is for.",
            facts=(*PRODUCT, "connector."),
            must_mention=("product.name", "connectors.list"),
            length="60-110 words",
        ),
        SectionSpec("connectors", "Connector overview", "table", table="connectors"),
        SectionSpec("board", "Board view", "figure", figure_kinds=("pcb_image",)),
        SectionSpec("pins", "Pin assignments", "table", table="pins_by_connector"),
        SectionSpec("wires", "Wiring list", "table", table="wiring_list", optional=True),
        SectionSpec(
            "wiring",
            "Wiring instructions",
            "prose",
            "Give wiring instructions for each interface in the PIN LIST (power first, then each "
            "bus or port). Start each with the interface name in bold, then 2-4 sentences: which "
            "connector and its type, which signals to use, polarity and termination where "
            "relevant. Use connector and signal names exactly as in the PIN LIST. A cable port "
            "(RJ45, USB) just takes its cable: don't list its pins. If FACTS say termination "
            "resistors are fitted, say which switch sets them and that only the units at the "
            "two ends of the bus have them on; do not tell anyone to add more.",
            facts=(
                "power.",
                "interface.",
                "protection.",
                "connector.",
                "interfaces.list",
                "board.",
                "spec.",
            ),
            must_mention=("power.input_voltage",),
            length="150-260 words",
            retrieval="wiring termination shield ground polarity cable",
        ),
        SectionSpec(
            "safety",
            "Electrical safety",
            "prose",
            "Write a bulleted list of 3 to 5 safety and protection notes for installation: "
            "supply range, the protections and ratings FACTS give (state them as what the unit "
            "withstands), and power off before wiring. No grounding, isolation or handling "
            "rules FACTS don't give.",
            facts=("power.", "protection.", "environmental."),
            must_mention=("power.input_voltage",),
            length="3-5 bullets",
            retrieval="safety protection isolation esd",
        ),
    ),
)

QUICK_START = DocTemplate(
    kind="quick_start",
    title="Quick Start Guide",
    audience="a technician setting the product up for the first time",
    sections=(
        SectionSpec(
            "before",
            "Before you start",
            "prose",
            "Say in one sentence what the product is, then give a short bulleted list of what "
            "the user needs: power supply, cables, a PC or controller for the interfaces.",
            facts=(*PRODUCT, "power.", "interface."),
            must_mention=("product.name", "power.input_voltage"),
            length="60-120 words",
        ),
        SectionSpec(
            "steps",
            "Setup steps",
            "prose",
            "Write numbered setup steps (each line starts with 1., 2., ...): mount the unit, "
            "connect power, connect each interface, connect the console or PC, power on, and "
            "check it works. One or two sentences per step, no sub-lists. Use connector and "
            "signal names from the PIN LIST. For RS485, say which switch sets termination if "
            "FACTS name one.",
            facts=(
                "power.",
                "interface.",
                "connector.",
                "firmware.version",
                "mechanical.mounting",
                "ui.",
                "board.",
                "spec.",
            ),
            must_mention=("power.input_voltage",),
            length="6-9 steps",
            retrieval="setup install mount connect power console",
        ),
        SectionSpec("defaults", "Default settings", "table", table="settings"),
        SectionSpec(
            "troubleshooting",
            "Troubleshooting",
            "prose",
            "Write a bulleted list of 4 to 6 common problems, each as "
            "'**Problem**: what to check'. If FACTS list LED indicators, say which LED to look at. "
            "For a bus or network problem, name the settings the other end must match (baud "
            "rate, parity, address, port) and, for RS485, A/B swapped and termination.",
            facts=(
                "power.",
                "interface.",
                "firmware.",
                "connectors.list",
                "connector.",
                "ui.",
                "board.",
                "spec.",
            ),
            length="4-6 bullets",
            retrieval="troubleshooting problem error led",
        ),
    ),
)

TEMPLATES: dict[str, DocTemplate] = {t.kind: t for t in (DATASHEET, PIN_WIRING, QUICK_START)}
