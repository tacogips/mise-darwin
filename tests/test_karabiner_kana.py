from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / "dotfiles/.config/karabiner/karabiner.json"
APPLE = "com.apple.inputmethod.Kotoeri.KanaTyping.Japanese"
KONBU = "dev.tacogips.inputmethod.konbu.Kana"


class KanaLayoutTests(unittest.TestCase):
    def test_kana_conditions_and_punctuation(self) -> None:
        profiles = json.loads(CONFIG.read_text())["profiles"]
        (profile,) = [p for p in profiles if p.get("selected")]
        punctuation: dict[str, list[str]] = {}
        layout = {"input_source_if": 0, "input_source_unless": 0}
        for rule in profile["complex_modifications"]["rules"]:
            for mapping in rule["manipulators"]:
                key = mapping["from"]["key_code"]
                conditions = mapping.get("conditions", [])
                if key != "slash" and "KanaTyping" not in str(conditions):
                    continue
                (condition,) = conditions
                patterns = [s["input_source_id"] for s in condition["input_sources"]]
                for source in (APPLE, KONBU):
                    self.assertTrue(any(re.search(p, source) for p in patterns))
                for source in (
                    "com.apple.keylayout.ABC",
                    "dev.tacogips.inputmethod.konbu.Japanese",
                    "dev.tacogips.inputmethod.konbu.Roman",
                    KONBU + "Extra",
                ):
                    self.assertFalse(any(re.search(p, source) for p in patterns))
                if key != "slash":
                    layout[condition["type"]] += 1
                    continue
                self.assertEqual(condition["type"], "input_source_if")
                modifiers = mapping["from"]["modifiers"]
                self.assertEqual(modifiers["optional"], ["caps_lock"])
                (trigger,) = modifiers["mandatory"]
                self.assertNotIn(trigger, punctuation)
                (output,) = mapping["to"]
                self.assertEqual(output["key_code"], "slash")
                punctuation[trigger] = output["modifiers"]

        self.assertEqual(layout, {"input_source_if": 5, "input_source_unless": 20})
        self.assertEqual(
            punctuation, {"shift": ["right_option", "left_shift"], "option": ["left_shift"]}
        )

    def test_konbu_kana_own_chords(self) -> None:
        (profile,) = [
            p for p in json.loads(CONFIG.read_text())["profiles"] if p.get("selected")
        ]
        mappings = [
            m for rule in profile["complex_modifications"]["rules"] for m in rule["manipulators"]
        ]
        for trigger, output in (("quote", "quote"), ("backslash", "open_bracket")):
            with self.subTest(trigger=trigger):
                (index,) = [
                    i
                    for i, m in enumerate(mappings)
                    if m["to"] == [{"key_code": output, "modifiers": ["right_option", "left_shift"]}]
                ]
                mapping = mappings[index]
                self.assertEqual(mapping["from"]["key_code"], trigger)
                self.assertEqual(mapping["from"]["modifiers"]["mandatory"], ["shift"])
                (condition,) = mapping["conditions"]
                self.assertEqual(condition["type"], "input_source_if")
                (source,) = [s["input_source_id"] for s in condition["input_sources"]]
                self.assertTrue(re.search(source, KONBU))
                self.assertFalse(re.search(source, APPLE))
                # Karabiner takes the first match: the shared Kana rule must come later.
                for i, other in enumerate(mappings):
                    if (
                        i != index
                        and other["from"].get("key_code") == trigger
                        and other["from"].get("modifiers", {}).get("mandatory") == ["shift"]
                        and other["conditions"][0]["type"] == "input_source_if"
                    ):
                        self.assertGreater(i, index)
