import json
import re
import unittest
from fractions import Fraction

from curate_v2 import (
    PromptFilter,
    dial_prefix,
    gives_answer,
    original_rows,
    parse_gsm,
    practice,
)


class CurationTests(unittest.TestCase):
    def test_arithmetic_and_same_final(self):
        self.assertEqual(parse_gsm("The total is 12<<3*4=12>>.\n#### 12")[0], 12)
        self.assertIsNone(parse_gsm("The total is 13<<3*4=13>>.\n#### 13"))
        self.assertIsNone(parse_gsm("The total is 12<<3*4=12>>.\n#### 13"))
        self.assertIsNone(parse_gsm("Unexpected <<open('/etc/hosts')=0>>.\n#### 0"))

    def test_mathdial_keeps_hints_before_reveal(self):
        sample = {
            "self-correctness": "Yes",
            "question": "How many cards are in the stack?",
            "conversation": "Teacher: (probing) What operation would combine the stacks?"
                            "|EOM|Student: I would add them."
                            "|EOM|Teacher: (telling) The result is twenty-one.",
        }
        turns, acts = dial_prefix(sample, Fraction(21))
        self.assertEqual(turns, ["What operation would combine the stacks?"])
        self.assertEqual(acts, ["probing"])
        self.assertTrue(gives_answer("Try a total of twenty-one.", Fraction(21)))

    def test_practice_rejects_wrong_choice_or_calculation(self):
        with self.assertRaises(ValueError):
            practice("How many?", [3, 4, 4], 4, "2 + 2", "2 + 2 = 4")
        with self.assertRaises(ValueError):
            practice("How many?", [3, 4, 7], 4, "2 + 3", "2 + 3 = 4")
        moves = json.loads(practice("How many?", [3, 4, 7], 4, "2 + 2", "2 + 2 = 4"))
        self.assertEqual(moves["options"][moves["correct_option_index"]], "4")

    def test_original_practice_and_code_can_be_checked(self):
        fixtures = list(original_rows())
        self.assertTrue(any(c.language == "vi" for c in fixtures))
        for c in fixtures:
            if c.data["task_type"] == "practice":
                output = json.loads(c.data["messages"][-1]["content"])
                self.assertEqual(len(output["options"]), len(set(output["options"])))
                expected = output["options"][output["correct_option_index"]]
                self.assertTrue(output["explanation"].rstrip(".").endswith(expected)
                                or re.search(rf"= {expected}\b", output["explanation"]))
            if c.locator["rule"] == "python-boolean-precedence":
                prompt, answer = (m["content"] for m in c.data["messages"][1:])
                expression = re.search(r"(?:True|False) and not (?:True|False)", prompt)[0]
                # The regex allows only four expressions authored in the fixture.
                actual = eval(compile(expression, "<authored Boolean fixture>", "eval"), {"__builtins__": {}}, {})
                self.assertTrue(answer.rstrip(".").endswith(str(actual)))

    def test_prompt_dedup_is_case_and_whitespace_insensitive(self):
        heldout = PromptFilter()
        heldout.add("How much paint is needed to cover the west wall?")
        self.assertTrue(heldout.contains("HOW MUCH paint is needed to cover the WEST wall?"))
        self.assertFalse(heldout.contains("Explain why a sorted Python list can be searched efficiently."))


if __name__ == "__main__":
    unittest.main()
