"""Prompt text for the section writer. Kept in one place so it can be reviewed and versioned."""

from app.docs.facts import Fact
from app.docs.slots import is_description
from app.docs.templates import DocTemplate, SectionSpec
from app.profile.schema import HardwareProfile

# 5: left-out fields, practical steps; 6: no earth, RJ45, termination; 7: buttons, LEDs;
# 8: protections are the unit's, environmental limits aren't sensing ranges, no filler
PROMPT_VERSION = "9"

SYSTEM = """You are a technical writer for hardware product documentation.
You write ONE section of a document, in Markdown, following these rules exactly:

1. Every number, rating, range, version, count or setting MUST be written as a placeholder
   {{key}} copied from the FACTS list. Never type digits or units for them yourself.
   Right: "It runs from {{power.input_voltage}}."   Wrong: "It runs from 9-36 V."
2. Use only keys that appear in FACTS, spelled exactly and in full. Never shorten a key:
   {{interface.rs485}} does not exist, {{interface.rs485.baud_rate}} does. Names of
   interfaces and parts (RS485, CAN, USB-C) are plain text, not placeholders. If a value
   you would like is not in FACTS, leave it out. Never guess or invent specifications.
3. Do not write headings or tables. The document builder adds them.
4. Plain, precise language for engineers. No marketing superlatives, no filler.
5. Do not claim features, protocols, protections, certifications or accessories (brackets,
   cables, software) unless they appear in FACTS, the PIN LIST or CONTEXT. If unsure, omit it.
6. A value with conditions (shown as [conditions: ...]) gets them printed after it
   automatically. Never widen a limit: an ESD rating "on RS485 lines" is not ESD protection
   for the whole unit.
7. A ".default" key is the firmware setting out of the box; the key without it is the
   supported range. Never call the range a default.
8. Write what a technician really does, in the order they do it. A USB-C, USB or RJ45 port
   takes a cable: never tell anyone to wire its pins. RESET restarts the unit and nothing else.
   RS485 termination belongs only at the two ends of the bus: if it is fitted or set by a
   switch, say so. GND on a connector is the supply or signal return, not protective earth:
   never ask for an earth connection, shielding or other installation rules FACTS don't give.
   Never invent steps, buttons, LEDs or tools that FACTS and the PIN LIST don't show, and
   never invent what they do: a BOOT button is not a reset, an LED's meaning is only what
   FACTS say, and there are no hold times or blink patterns unless FACTS give them.
   "Reverse-polarity protected" describes this unit, not the user's power supply.
9. A protection or rating (reverse polarity, isolation, ESD) is something the unit already
   has: state it once, never tell the installer to provide it, and never contradict it
   ("protected, but wrong polarity may damage it"). Humidity and temperature limits are what
   the unit tolerates, not what it measures. Write each fact once; don't repeat a step.
10. Reply with the section text only: no preamble, no notes, no code fences.
/no_think"""


def facts_block(facts: dict[str, Fact]) -> str:
    if not facts:
        return "(none)"

    def note(f: Fact) -> str:
        if f.key == "ui.buttons":
            return " [names only: no file says what they do; never tell anyone to press them]"
        if f.key == "ui.leds":
            return " [names and colours only: no blink patterns or meanings beyond what FACTS say]"
        if f.key.startswith("spec.") and is_description(f.display):
            return f" [a description, not a name: write '{f.label}: {{{{{f.key}}}}}' as a sentence]"
        return ""

    return "\n".join(
        f"{{{{{f.key}}}}} = {f.display}   ({f.label})"
        + (f" [conditions: {f.conditions}]" if f.conditions else "")
        + note(f)
        for f in facts.values()
    )


def pin_block(profile: HardwareProfile) -> str:
    lines = []
    for p in profile.pins:
        extra = f", {p.function}" if p.function else ""
        lines.append(f"{p.connector} pin {p.pin}: {p.signal} ({p.direction}{extra})")
    return "\n".join(lines)


def section_prompt(
    template: DocTemplate,
    section: SectionSpec,
    product: str,
    facts: dict[str, Fact],
    profile: HardwareProfile,
    context: list[str],
    reviewer_note: str = "",
) -> str:
    parts = [
        f"Document: {template.title} for {product}, written for {template.audience}.",
        f"Section: {section.title}",
        f"Task: {section.instructions}",
        f"Length: {section.length}.",
        "",
        "FACTS (write the placeholder on the left; the value is shown so you understand it):",
        facts_block(facts),
    ]
    if any(p.startswith("connector") for p in section.facts) and profile.pins:
        parts += ["", "PIN LIST (names you may use as written):", pin_block(profile)]
    if section.must_mention:
        keys = ", ".join(f"{{{{{k}}}}}" for k in section.must_mention if k in facts)
        if keys:
            parts += ["", f"Mention these: {keys}"]
    if profile.left_out:
        names = "; ".join(sorted({x.label for x in profile.left_out}))
        parts += [
            "",
            "LEFT OUT by the reviewer (unconfirmed or wrong). Never mention these, not even "
            f"in words, even if CONTEXT does: {names}",
        ]
    if context:
        parts += [
            "",
            "CONTEXT from the product's own files, for understanding only. Do not copy numbers "
            "from it; use FACTS placeholders instead:",
            *[f"---\n{c}" for c in context],
        ]
    if reviewer_note.strip():
        parts += [
            "",
            "REVIEWER REQUEST (follow it, but the rules above still apply):",
            reviewer_note.strip()[:600],
        ]
    parts += ["", "Write the section now."]
    return "\n".join(parts)


def retry_prompt(problems: list[str]) -> str:
    bullet = "\n".join(f"- {p}" for p in problems)
    return (
        "Your text breaks the rules:\n"
        f"{bullet}\n"
        "Rewrite the whole section. Replace every typed value with its {{key}} placeholder "
        "from FACTS, or remove the sentence if there is no matching key. Reply with the "
        "section text only."
    )
