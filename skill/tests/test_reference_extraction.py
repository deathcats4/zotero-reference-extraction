import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from reference_extraction.library_index import build_library_index_from_items
from reference_extraction.bridge_config import project_id_from_prefs
from reference_extraction.matcher import library_match
from reference_extraction.note_parser import parse_result_note
from reference_extraction.relevance import classify_candidates, score_candidate
from reference_extraction.reports import build_markdown
from reference_extraction.schema import build_evidence_bundle
from triage_reference_candidates import load_fixture, load_evidence


FIXTURE = ROOT / "tests" / "fixtures" / "two-seed-input.json"


class ReferenceExtractionTests(unittest.TestCase):
    def test_installed_daemon_namespace_is_read_from_actions_tags_pref(self):
        rule = json.dumps({
            "enabled": True,
            "data": 'const PROJECT_ID = "real-namespace";\nconst SOURCE_MODE = "auto";',
        })
        pref = f'user_pref("extensions.actionsTags.rules.codex_reference_queue_daemon", {json.dumps(rule)});'
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "prefs.js"
            path.write_text(pref, encoding="utf-8")
            self.assertEqual(project_id_from_prefs(path), "real-namespace")

    def test_fixture_merges_shared_candidate_and_keeps_occurrences(self):
        candidates, seeds, library = load_fixture(str(FIXTURE))
        shared = next(item for item in candidates if item.get("doi") == "10.5555/missing-pyrite")
        self.assertEqual(len(seeds), 2)
        self.assertEqual(shared["sharedSeedCount"], 2)
        self.assertEqual(len(shared["occurrences"]), 2)

    def test_saved_evidence_can_be_loaded_without_result_notes(self):
        payload = {
            "seeds": [{"zoteroKey": "SEED0001", "title": "Seed paper", "candidateCount": 1}],
            "candidates": [{"candidateId": "doi:10.5555/example", "title": "Example paper", "doi": "10.5555/example"}],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "evidence.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            candidates, seeds = load_evidence(str(path))
        self.assertEqual(candidates[0]["candidateId"], "doi:10.5555/example")
        self.assertEqual(seeds[0]["zoteroKey"], "SEED0001")

    def test_matcher_reports_exact_duplicate_and_possible_match(self):
        candidates, _seeds, library = load_fixture(str(FIXTURE))
        known = next(item for item in candidates if item.get("doi") == "10.5555/known-pyrite")
        duplicate = next(item for item in candidates if "trace element zoning" in item.get("title", ""))
        possible = next(item for item in candidates if "hydrothermal systems" in item.get("title", ""))
        self.assertEqual(library_match(known, library)["status"], "in_library")
        self.assertEqual(library_match(duplicate, library)["status"], "duplicate_in_library")
        self.assertEqual(library_match(possible, library, fuzzy=True)["status"], "possible_match")

    def test_matcher_recognizes_unique_truncated_title_variant(self):
        library = build_library_index_from_items([
            {
                "key": "BAYIN001",
                "data": {
                    "title": "The multiple roles of sulfate-reducing bacteria and Fe-Ti oxides in the genesis of the Bayinwula roll front-type uranium deposit, Erlian Basin, NE China",
                    "date": "2015-06-01",
                    "creators": [{"lastName": "Bonnetti"}],
                },
            }
        ], source="fixture")
        candidate = {
            "title": "The multiple roles of sulfate-reducing bacteria and Fe-Ti oxides in the genesis of the Bayinwula roll front-type uranium deposit",
            "authors": ["Bonnetti"],
            "year": "2015",
        }
        result = library_match(candidate, library)
        self.assertEqual(result["status"], "in_library")
        self.assertEqual(result["method"], "title_variant_same_year_first_author")
        self.assertEqual(result["matchedKeys"], ["BAYIN001"])

    def test_html_result_note_parser_stays_compatible(self):
        note = {"data": {"note": """<p><strong>Source:</strong> PDF/current-reader; <strong>Count:</strong> 1;</p>
        <table><tbody><tr><td>1</td><td><strong>A title with evidence</strong><br>Author One</td>
        <td>2020</td><td>DOI: 10.5555/Example.</td><td></td></tr></tbody></table>"""}}
        rows = parse_result_note(note)
        self.assertEqual(rows[0]["doi"], "10.5555/example")
        self.assertEqual(rows[0]["source"], "PDF/current-reader")

    def test_evidence_bundle_contains_contract_fields(self):
        candidates, seeds, library = load_fixture(str(FIXTURE))
        for candidate in candidates:
            candidate["libraryMatch"] = library_match(candidate, library, fuzzy=True)
            score_candidate(candidate, ["pyrite", "sulfur isotopes", "fractionation"])
        classify_candidates(candidates, 10)
        bundle = build_evidence_bundle(
            project_id="fixture-project",
            topic="fictional pyrite topic",
            profile=["pyrite", "sulfur isotopes", "fractionation"],
            seeds=seeds,
            candidates=candidates,
            library_index=library,
            run_id="20260816T000000Z-reference-review",
            generated_at="2026-08-16T00:00:00Z",
        )
        self.assertEqual(bundle["schemaVersion"], "1.0.0")
        self.assertTrue(bundle["readOnly"])
        self.assertTrue(all("occurrences" in item for item in bundle["candidates"]))
        self.assertTrue(all("triage" in item for item in bundle["candidates"]))

    def test_zero_priority_cap_keeps_all_priority_candidates(self):
        candidates, _seeds, library = load_fixture(str(FIXTURE))
        for candidate in candidates:
            candidate["libraryMatch"] = library_match(candidate, library, fuzzy=True)
            score_candidate(candidate, ["pyrite", "sulfur isotopes", "fractionation"])
        classify_candidates(candidates, 0)
        self.assertEqual(sum(item["tier"] == "priority_review" for item in candidates), 4)

    def test_markdown_report_uses_chinese_user_facing_labels(self):
        candidates, seeds, library = load_fixture(str(FIXTURE))
        for candidate in candidates:
            candidate["libraryMatch"] = library_match(candidate, library, fuzzy=True)
            score_candidate(candidate, ["pyrite", "sulfur isotopes", "fractionation"])
        classify_candidates(candidates, 10)
        bundle = build_evidence_bundle(
            project_id="fixture-project",
            topic="虚构黄铁矿课题",
            profile=["pyrite", "sulfur isotopes", "fractionation"],
            seeds=seeds,
            candidates=candidates,
            library_index=library,
            run_id="20260816T000000Z-reference-review",
            generated_at="2026-08-16T00:00:00Z",
        )
        markdown = build_markdown(bundle)
        self.assertIn("# 参考文献候选审查", markdown)
        self.assertIn("库中缺失", markdown)
        self.assertIn("标题包含课题词", markdown)
        self.assertNotIn("# Reference candidate triage", markdown)


if __name__ == "__main__":
    unittest.main()
