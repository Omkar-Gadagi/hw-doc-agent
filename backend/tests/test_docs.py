"""Phase 4 generation logic without a database or a real LLM: facts, the slot contract,
auto-linking, deterministic tables, and the generator's retry / left-out behaviour."""

import pytest

from app.docs.facts import build_facts, select
from app.docs.generator import clean, generate
from app.docs.slots import autolink, check, match_fact, render
from app.docs.tables import EMPTY, TABLES
from app.docs.templates import DATASHEET, PIN_WIRING, QUICK_START, TEMPLATES
from app.eval.score import load_dir
from app.llm.client import ChatResult, strip_thinking
from app.profile.builder import build_profile
from app.profile.review import Decision, apply_decisions, finalize
from app.profile.schema import HardwareProfile
from tests.test_extractors import SAMPLES


@pytest.fixture(scope="module")
def profile() -> HardwareProfile:
    built = build_profile(load_dir(SAMPLES))
    decision = Decision(
        field_key="environmental.operating_temperature", action="accept", decided_by="t"
    )
    return finalize(apply_decisions(built, [decision]))


@pytest.fixture(scope="module")
def facts(profile):
    return build_facts(profile)


# --- facts ------------------------------------------------------------------------------


def test_facts_expose_values_parts_and_derived(facts) -> None:
    assert facts["power.input_voltage"].display == "9–36 V (typical 24 V)"
    assert facts["power.input_voltage"].conditions == "Reverse-polarity protected"
    assert facts["power.input_voltage.max"].display == "36 V"
    assert facts["interface.can.bitrate.max"].display == "1 Mbps"
    assert facts["interfaces.list"].display.startswith("RS485")
    assert facts["connectors.list"].display == "J1, J2, J3, J4"
    assert facts["connectors.count"].display == "4"
    assert facts["connector.J2.pin_count"].display == "3"


def test_select_hides_parts_and_raw_settings(facts) -> None:
    every = select(facts, ("*",))
    assert "power.input_voltage" in every
    assert "power.input_voltage.max" not in every
    assert not any(k.startswith(("firmware.config.", "component.")) for k in every)
    assert set(select(facts, ("power.",))) <= {k for k in facts if k.startswith("power.")}


# --- slot contract ----------------------------------------------------------------------


def test_check_accepts_placeholders(facts) -> None:
    r = check("Runs from {{power.input_voltage}} over {{interfaces.list}}.", facts)
    assert r.issues == []
    assert r.used_keys == ["power.input_voltage", "interfaces.list"]


@pytest.mark.parametrize(
    ("text", "code", "level"),
    [
        ("", "empty", "error"),
        ("Uses {{power.made_up}}.", "unknown_key", "error"),
        ("Runs from 12 V.", "typed_value", "error"),
        ("Supports -40 to 85 °C.", "typed_value", "error"),
        ("Has 7 status lights.", "bare_number", "warning"),
    ],
)
def test_check_flags_violations(facts, text, code, level) -> None:
    issues = check(text, facts).issues
    assert any(i.code == code and i.level == level for i in issues), issues


def test_check_ignores_names_lists_pins_and_code(facts) -> None:
    text = (
        "1. Wire RS485 A to pin 1 and pin 2 on J2.\n"
        "2. Run `set baud 9600` from USB-C.\n"
        "3. Use an STM32F407 based setup."
    )
    assert check(text, facts).issues == []


def test_must_mention_is_a_warning(facts) -> None:
    r = check("A gateway.", facts, ("power.input_voltage",))
    assert [i.code for i in r.issues] == ["not_mentioned"] and not r.errors


def test_autolink_replaces_only_approved_values(facts) -> None:
    text, linked = autolink("CAN up to 1000 kbps, input 9-36 V, logic at 12 V.", facts)
    assert "{{interface.can.bitrate.max}}" in text
    assert "{{power.input_voltage}}" in text
    assert "12 V" in text  # not in the profile: stays, and check() rejects it
    assert [k for _, k in linked] == ["interface.can.bitrate.max", "power.input_voltage"]
    assert [i.code for i in check(text, facts).errors] == ["typed_value"]


def test_autolink_drops_unit_after_placeholder_and_skips_code(facts) -> None:
    text, _ = autolink("Set {{interface.can.bitrate}} kbps. Keep `9-36 V` as is.", facts)
    assert text == "Set {{interface.can.bitrate}}. Keep `9-36 V` as is."


def test_match_fact_respects_dimension(facts) -> None:
    assert match_fact("36 V", facts) == "power.input_voltage.max"
    assert match_fact("36 mA", facts) is None


def test_match_fact_never_uses_part_values_or_widens_one_number(facts) -> None:
    # MAX3485's supply is 3.0-3.6 V (typ 3.3): a typed 3.3 V is the USB pin level, not that.
    assert "component.MAX3485ESA.power.input_voltage.typ" in facts
    assert match_fact("3.3 V", facts) == "connector.J4.pin.A6.voltage"
    # One number is a part of a range, never the whole range.
    assert match_fact("24 V", facts) == "power.input_voltage.typ"
    assert match_fact("9-36 V", facts) == "power.input_voltage"


def test_render_swaps_known_placeholders(facts) -> None:
    out = render("Max {{power.input_voltage.max}}; {{nope}}", facts)
    assert out == "Max 36 V; {{nope}}"


def test_clean_and_strip_thinking() -> None:
    assert clean("```markdown\n## Overview\nText here\n```") == "Text here"
    assert strip_thinking("<think>hmm</think>\nAnswer") == "Answer"


# --- tables -----------------------------------------------------------------------------


def test_tables_are_rendered_from_the_profile(profile) -> None:
    ratings = TABLES["ratings_electrical"](profile)
    assert "| Parameter | Min | Typ | Max | Unit |" in ratings
    assert "Input voltage" in ratings and "| 9 | 24 | 36 | V |" in ratings
    pins = TABLES["pins_by_connector"](profile)
    assert "#### J2" in pins and "RS485_A" in pins
    assert TABLES["pins"](profile.model_copy(update={"pins": []})) == EMPTY


# --- generator --------------------------------------------------------------------------


class FakeWriter:
    """Answers each section from a script keyed by section title, one reply per attempt."""

    def __init__(self, replies: dict[str, list[str]], default: str) -> None:
        self.replies = replies
        self.default = default
        self.calls: list[list[dict[str, str]]] = []

    def __call__(self, messages: list[dict[str, str]]) -> ChatResult:
        self.calls.append(messages)
        prompt = messages[1]["content"]
        for title, answers in self.replies.items():
            if f"Section: {title}\n" in prompt and answers:
                return ChatResult(answers.pop(0), "fake", 10, 5)
        return ChatResult(self.default, "fake", 10, 5)


GOOD = "The {{product.name}} runs from {{power.input_voltage}} and offers {{interfaces.list}}."


def test_generate_ready_document(profile) -> None:
    writer = FakeWriter({}, GOOD)
    progress: list[str] = []
    doc = generate(
        DATASHEET, profile, 3, writer, model="fake", on_section=lambda i, n, t: progress.append(t)
    )
    assert doc.status == "ready" and doc.errors == 0
    assert progress == [s.title for s in DATASHEET.sections]
    assert len(writer.calls) == sum(1 for s in DATASHEET.sections if s.kind == "prose")
    assert doc.markdown.startswith("# RS485 Industrial Gateway — Datasheet")
    assert "Profile v3" in doc.markdown and "{{" not in doc.markdown
    assert "## Electrical characteristics" in doc.markdown and "| 9 | 24 | 36 | V |" in doc.markdown
    assert "checked against it" in doc.markdown


def test_generate_retries_then_succeeds(profile) -> None:
    writer = FakeWriter({"Overview": ["It runs from 12 V.", GOOD]}, GOOD)
    doc = generate(DATASHEET, profile, 1, writer)
    overview = doc.sections[0]
    assert overview.attempts == 2 and overview.status == "ok"
    retry = writer.calls[1]
    assert retry[-1]["role"] == "user" and "'12 V' is typed as text" in retry[-1]["content"]
    assert doc.status == "ready"


def test_failed_section_is_left_out(profile) -> None:
    writer = FakeWriter({"Overview": ["Runs from 12 V.", "Still 12 V."]}, GOOD)
    doc = generate(DATASHEET, profile, 1, writer)
    overview = doc.sections[0]
    assert overview.status == "error" and overview.attempts == 2
    assert overview.draft and "12 V" in overview.draft
    assert "Left out" in overview.markdown and "12 V" not in doc.markdown
    assert doc.status == "needs_attention" and doc.errors >= 1


def test_generate_uses_retrieved_context(profile) -> None:
    from app.docs.generator import Snippet

    writer = FakeWriter({}, GOOD)
    doc = generate(
        QUICK_START,
        profile,
        1,
        writer,
        retriever=lambda q: [Snippet("README.md", "chunk#0", "Mount on a DIN rail.")],
    )
    assert "Mount on a DIN rail." in writer.calls[0][1]["content"]
    assert doc.sections[0].sources == ["README.md · chunk#0"]


def test_pin_list_is_given_to_wiring_sections(profile) -> None:
    writer = FakeWriter({}, GOOD)
    generate(PIN_WIRING, profile, 1, writer)
    prompts = [c[1]["content"] for c in writer.calls]
    wiring = next(p for p in prompts if "Section: Wiring instructions" in p)
    assert "PIN LIST" in wiring and "J2 pin 1: RS485_A" in wiring


def test_every_template_table_exists() -> None:
    for t in TEMPLATES.values():
        for s in t.sections:
            assert s.kind != "table" or s.table in TABLES


def test_check_refuses_unsupported_practice(facts) -> None:
    def codes(text: str) -> list[str]:
        return [i.code for i in check(text, facts).errors]

    assert codes("Connect the unit to a reliable earth ground.") == ["unsupported_practice"]
    assert codes("Ensure the cable is shielded and grounded at both ends.") == [
        "unsupported_practice"
    ]
    assert codes("Connect J4 pin A6 (USB_DP) and pin A7 to the USB cable.") == [
        "unsupported_practice"
    ]
    assert codes("Plug a USB-C cable into J4 for the service console.") == []
    assert codes("Connect J2 pin 1 (RS485_A) and pin 2 (RS485_B) to the bus.") == []
    assert codes("J1 pin 2 (GND) is the supply return.") == []


def test_check_refuses_shielding_advice(facts) -> None:
    text = "Ensure proper shielding and grounding of the Ethernet cable for reliable communication."
    assert [i.code for i in check(text, facts).errors] == ["unsupported_practice"]


def test_check_catches_quick_start_habits(facts) -> None:
    def codes(text: str) -> list[str]:
        return [i.code for i in check(text, facts).errors]

    usb = "Ensure the USB cable is securely connected to J4 pins A6 (USB_DP) and A7 (USB_DM)."
    assert codes(usb) == ["unsupported_practice"]
    assert "typed_value" in codes("Press and hold the RESET button for at least 5 seconds.")


def test_numbered_steps_with_blank_lines_are_one_list() -> None:
    from app.export.blocks import parse

    blocks = parse("1. Mount it.\n\n2. Power it.\n\n3. Check the LED.\n\nDone.")
    assert blocks[0].type == "list" and len(blocks[0].items) == 3
    assert blocks[1].type == "para"


def test_settings_table_shows_on_off(profile) -> None:
    from app.docs.tables import settings

    assert "| True" not in settings(profile) and "| False" not in settings(profile)


def test_check_refuses_invented_button_and_led_behaviour(facts) -> None:
    from app.docs.facts import Fact

    f = dict(facts)
    f["ui.buttons"] = Fact("ui.buttons", "Buttons", "ui", "BOOT, RESET")
    f["ui.leds"] = Fact("ui.leds", "LED indicators", "ui", "PWR (green), STAT (blue)")

    def codes(text: str) -> list[str]:
        return [i.code for i in check(text, f).errors]

    assert codes("Press the BOOT button to reset the unit to its default settings.") == [
        "unsupported_practice"
    ]
    assert codes("Press RESET to restart the unit.") == []
    assert codes("Verify the LED labeled STAT is stable blue.") == ["unsupported_practice"]
    assert codes("The PWR LED lights when power is applied.") == []
    assert codes("It supports 10/100 Mbit/s as specified in the FACTS.") == ["unsupported_practice"]


def test_check_catches_wrong_connector_boot_press_and_usb_signals(facts) -> None:
    from app.docs.facts import Fact

    f = dict(facts)
    f["ui.buttons"] = Fact("ui.buttons", "Buttons", "ui", "BOOT, RESET")

    def codes(text: str) -> list[str]:
        return [i.code for i in check(text, f).errors]

    # Sample: J2 RS485, J3 CAN, J4 USB.
    assert f["connector.J3.interfaces"].display == "CAN"
    assert codes("Verify the RS485 connections at J3 are secure.") == ["wrong_connector"]
    assert codes("Connect the RS485 bus to J2.") == []
    assert codes("- Press the BOOT button.") == ["unsupported_practice"]
    assert codes("Press RESET to restart the unit.") == []
    assert codes("Check the USB_DP and USB_DM connections at J4 are correct.") == [
        "unsupported_practice"
    ]
    assert codes("Plug a USB-C cable into J4.") == []


def test_bom_gives_connector_types_and_switch_functions() -> None:
    from pathlib import Path

    sensor_hub = Path(SAMPLES).parent / "env-sensor-hub"
    f = build_facts(build_profile(load_dir(sensor_hub)))
    assert f["connector.J1.type"].display == (
        "2-pin 5.08 mm terminal block (Phoenix Contact 1715721)"
    )
    assert f["connector.J4.type"].display.startswith("4-pin JST-PH")
    assert "SW1" in f["board.switch.SW1"].display and "termination" in f["board.switch.SW1"].display
    assert f["board.termination"].display == (
        "120 Ω termination resistors fitted on the board (R5, for RS485), "
        "switched on or off with SW1"
    )


def test_render_keeps_unit_properties_off_values_and_says_things_once() -> None:
    from app.docs.facts import Fact

    f = {
        "v": Fact(
            "v", "Input voltage", "power", "10–30 V", conditions="Reverse-polarity protected"
        ),
        "usb": Fact("usb", "USB", "interface", "USB-C service port"),
    }
    assert render("A supply of {{v}}.", f) == "A supply of 10–30 V."
    assert render("Use the {{usb}} service port.", f) == "Use the USB-C service port."


def test_check_refuses_contradicting_protection_advice(facts) -> None:
    def codes(text: str) -> list[str]:
        return [i.code for i in check(text, facts).errors]

    assert codes(
        "The unit is reverse-polarity protected, but wrong polarity may cause damage."
    ) == ["unsupported_practice"]
    assert codes(
        "Ensure that the Ethernet connection is properly isolated from other devices."
    ) == ["unsupported_practice"]
    assert codes("The unit is reverse-polarity protected.") == []


def test_numbered_list_keeps_its_start_number_in_exports() -> None:
    from app.export.blocks import parse

    blocks = parse("1. One\n2. Two\n\n- note\n\n3. Three\n4. Four")
    assert [b.start for b in blocks if b.type == "list" and b.ordered] == [1, 3]


def test_render_does_not_repeat_condition_parts_the_sentence_says() -> None:
    from app.docs.facts import Fact

    f = {
        "esd": Fact(
            "esd",
            "ESD",
            "protection",
            "8 kV",
            conditions="IEC 61000-4-2 contact, all external ports",
        )
    }
    assert render("ESD protection of {{esd}} on all external ports.", f) == (
        "ESD protection of 8 kV (IEC 61000-4-2 contact) on all external ports."
    )


def test_render_drops_words_the_value_already_starts_with() -> None:
    from app.docs.facts import Fact

    f = {
        "ip": Fact("ip", "IP rating", "environmental", "IP54"),
        "usb": Fact("usb", "USB", "interface", "USB-C service port"),
    }
    assert render("Rated for IP{{ip}}.", f) == "Rated for IP54."
    assert render("Use the USB-C {{usb}}.", f) == "Use the USB-C service port."
    assert render("Sealed to {{ip}}.", f) == "Sealed to IP54."


def test_check_refuses_environmental_limit_as_measuring_range(facts) -> None:
    key = next(k for k in facts if k.startswith("environmental.operating_temperature"))

    def codes(text: str) -> list[str]:
        return [i.code for i in check(text, facts).errors]

    assert codes(f"Measures temperature over a range of {{{{{key}}}}}.") == ["unsupported_practice"]
    assert codes(f"Rated for an operating temperature of {{{{{key}}}}}.") == []


def test_check_catches_quick_start_v4_slips(facts) -> None:
    from app.docs.facts import Fact

    f = dict(facts)
    f["ui.buttons"] = Fact("ui.buttons", "Buttons", "ui", "BOOT")
    f["ui.leds"] = Fact("ui.leds", "LED indicators", "ui", "PWR (green), STAT (blue)")

    def codes(text: str) -> list[str]:
        return [i.code for i in check(text, f).errors]

    assert codes(
        "Ensure the polarity is correct: the unit is reverse-polarity protected, but incorrect "
        "connections may still cause damage."
    ) == ["unsupported_practice"]
    assert codes("- Ensure that the reset button (if present) is not stuck.") == [
        "unsupported_practice"
    ]
    assert codes("- Check the blue STAT LED for activity.") == ["unsupported_practice"]
    assert codes("- Check the green PWR LED is lit.") == []
    assert codes("It runs {{product.name}} and {{product.name}}.") == ["unsupported_practice"]


def test_check_catches_quick_start_v4_second_pass(facts) -> None:
    def codes(text: str) -> list[str]:
        return [i.code for i in check(text, facts).errors]

    assert codes("Confirm that the power supply is reverse-polarity protected.") == [
        "unsupported_practice"
    ]
    assert codes("Verify that the USB communication is not blocked by any firewall.") == [
        "unsupported_practice"
    ]
    assert codes("Ensure the parity is as per {{product.name}}.") == ["unsupported_practice"]
    assert codes("The unit is reverse-polarity protected.") == []
    assert codes("Check that no firewall blocks Modbus TCP port 502 on the network.") == []


def test_config_numbers_get_the_unit_from_their_key() -> None:
    from pathlib import Path

    f = build_facts(build_profile(load_dir(Path(SAMPLES).parent / "env-sensor-hub")))
    assert f["firmware.config.sensor_probe_i2c_khz"].display == "100 kHz"
    assert f["firmware.config.network_dhcp"].display == "On"


def test_check_refuses_panels_other_documents_and_led_errors(facts) -> None:
    from app.docs.facts import Fact

    f = dict(facts)
    f["ui.leds"] = Fact("ui.leds", "LED indicators", "ui", "PWR (green), STAT (blue)")

    def codes(text: str) -> list[str]:
        return [i.code for i in check(text, f).errors]

    assert codes("Check the PWR LED on the front panel.") == ["unsupported_practice"]
    assert codes("Follow the reset procedure outlined in the documentation.") == [
        "unsupported_practice"
    ]
    assert codes("Check the STAT LED for any indication of errors.") == ["unsupported_practice"]
    assert codes("Check that the PWR LED is lit.") == []


def test_described_specs_keep_their_words() -> None:
    from pathlib import Path

    p = build_profile(load_dir(Path(SAMPLES).parent / "env-sensor-hub-correct"))
    assert p.fields["spec.stat_led_blue"].display.startswith("Slow blink (1 Hz): normal operation")
    assert "AWG" in p.fields["spec.terminal_wire_size"].display
    assert p.fields["spec.terminal_screw_torque"].display == "0.5 – 0.6 Nm"  # still a measure
    assert not [k for k, f in p.fields.items() if f.status == "conflict"]


def test_led_behaviour_from_the_files_is_allowed_for_that_led_only() -> None:
    from pathlib import Path

    f = build_facts(build_profile(load_dir(Path(SAMPLES).parent / "env-sensor-hub-correct")))
    f["ui.leds"] = type(f["product.name"])("ui.leds", "LEDs", "ui", "PWR (green), STAT (blue)")

    def codes(text: str) -> list[str]:
        return [i.code for i in check(text, f).errors]

    assert codes("Ensure the PWR LED is on and the STAT LED shows slow blinking.") == []
    assert codes("The PWR LED blinks when the unit starts.") == ["unsupported_practice"]


def test_a_description_is_not_a_part_name() -> None:
    from pathlib import Path

    f = build_facts(build_profile(load_dir(Path(SAMPLES).parent / "env-sensor-hub-correct")))

    def codes(text: str) -> list[str]:
        return [i.code for i in check(text, f).errors]

    assert codes("Termination is enabled by setting {{spec.sw1_1}} to ON.") == [
        "unsupported_practice"
    ]
    assert codes("Update by holding the {{spec.boot_button}} at power-on.") == [
        "unsupported_practice"
    ]
    assert codes("SW1-1: {{spec.sw1_1}}.") == []


def test_clean_sample_reads_like_a_datasheet() -> None:
    from pathlib import Path

    from app.docs.tables import ratings

    p = build_profile(load_dir(Path(SAMPLES).parent / "env-sensor-hub-correct"))
    f = build_facts(p)
    assert f["spec.humidity_accuracy"].display.endswith("%RH")
    assert f["environmental.humidity"].display.endswith("%RH")
    assert f["spec.boot_button"].display.startswith("Hold BOOT while applying power")
    elec = ratings(p, ("power", "protection"))
    assert "| Parameter | Rating | Conditions |" in elec
    assert "| Isolation voltage | 1.5 kV | Ethernet port |" in elec


def test_name_the_part() -> None:
    from app.docs.facts import name_the_part

    assert name_the_part("BOOT button", "Hold while powering") == "Hold BOOT while powering"
    assert name_the_part("BOOT button", "Hold BOOT while powering") == "Hold BOOT while powering"
    assert name_the_part("PWR LED", "On: power applied") == "On: power applied"
