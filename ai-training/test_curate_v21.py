import unittest

import dataset
from curate_v21 import (
    QASC,
    QUAC,
    article_source,
    assign_splits,
    equation_issue,
    external,
    extract_quac_turn,
    link_shared_facts,
    vi_examples,
)


class V21CurationTests(unittest.TestCase):
    def test_quac_answer_must_have_exact_source_offset(self):
        excerpt = "The railway stopped carrying passengers during the winter closure."
        entry = {"question": "Why did the railway stop carrying passengers?", "yesno": "x",
                 "orig_answer": {"text": "during the winter closure", "answer_start": 39}}
        self.assertIsNone(extract_quac_turn(excerpt, entry))
        entry["orig_answer"]["answer_start"] = excerpt.index("during")
        self.assertEqual(extract_quac_turn(excerpt, entry)[1], "The excerpt states: “during the winter closure”")
        entry["orig_answer"] = {"text": "CANNOTANSWER", "answer_start": 0}
        self.assertTrue(extract_quac_turn(excerpt, entry)[2])

    def test_link_shared_support_fact_chain_in_same_split(self):
        def item(ident, facts):
            return external(ident, QASC, "science", ident, "practice", ["A question?", "An answer."],
                            {"source_facts": facts})

        first = item("a", ["water", "ocean"])
        second = item("b", ["ocean", "mineral"])
        third = item("c", ["mineral", "soil"])
        independent = item("d", ["light", "shadow"])
        rows = [first, second, third, independent]
        link_shared_facts(rows)
        group = first.data["source_group"]
        self.assertEqual({row.data["source_group"] for row in rows[:3]}, {group})
        self.assertNotEqual(group, independent.data["source_group"])
        splits = assign_splits(rows, {group: "validation"})
        self.assertEqual({row.data["id"] for row in splits["validation"]}, {"a", "b", "c"})

    def test_wikipedia_source_identity_is_shared_across_adapters(self):
        self.assertEqual(article_source("Printing press"), article_source("Printing_press"))
        row = external("test", QUAC, "history", "article", "source_grounding", ["Question?", "Answer."], {})
        self.assertEqual(row.data["license"], "CC-BY-SA-4.0")
        self.assertIsNone(dataset.record_error(row.data))

    def test_fixtures_match_schema_and_explicit_arithmetic(self):
        self.assertFalse(equation_issue("Em tính 6 × 9 = 54."))
        self.assertTrue(equation_issue("Em tính 6 × 9 = 51."))
        self.assertFalse(equation_issue("Ta có 4/7 × 3/6 = 2/7."))
        for item in vi_examples():
            self.assertIsNone(dataset.record_error(item.data))
            self.assertEqual(item.data["license"], "Project-original")
            self.assertEqual(item.language, "vi")


if __name__ == "__main__":
    unittest.main()
