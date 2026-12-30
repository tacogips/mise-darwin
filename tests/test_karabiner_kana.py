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
            punctuation, {"shift": ["left_option", "left_shift"], "option": ["left_shift"]}
        )
