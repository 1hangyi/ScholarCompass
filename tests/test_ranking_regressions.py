"""Offline regressions for identity resolution and deterministic ranking."""
import itertools
import unittest
from unittest.mock import patch

import catalog
from catalog import coverage, deduplicate, rank
from benchmarks.catalog_speed import all_pairs_reference


def record(source, source_id, *, title="Search method", doi="", arxiv_id="", authors=None, year=2024):
    return {"source": source, "source_id": source_id, "title": title, "doi": doi,
            "arxiv_id": arxiv_id, "authors": ["Alice Example"] if authors is None else authors,
            "year": year, "abstract": "A complete scientific abstract.", "url": ""}


class IdentityRegressionTests(unittest.TestCase):
    def test_identifier_bridge_unifies_existing_groups_and_keeps_provenance(self):
        records = [record("arxiv", "a", arxiv_id="2401.00001v1", title="Preprint"),
                   record("crossref", "b", doi="10.0000/published", title="Published title"),
                   record("openalex", "c", doi="10.0000/published", arxiv_id="2401.00001v2", title="Bridge")]
        # Network completion order must not change the merge or its audit log.
        expected = deduplicate(records)
        for order in itertools.permutations(records):
            self.assertEqual(deduplicate(order), expected)
        papers, decisions, _ = expected
        self.assertEqual(len(papers), 1)
        self.assertEqual(len(papers[0]["records"]), 3)
        self.assertEqual(papers[0]["identifiers"], ["arxiv:2401.00001", "doi:10.0000/published"])
        self.assertEqual(len(decisions), 2)
        self.assertEqual({d["reason"] for d in decisions}, {"exact_identifier"})

    def test_exact_identifiers_take_priority_over_earlier_weak_title_match(self):
        records = [record("arxiv", "a"),
                   record("crossref", "b", title="A different title", doi="10.0000/same"),
                   record("openalex", "c", doi="10.0000/same")]
        papers, _, _ = deduplicate(records)
        self.assertEqual(len(papers), 1)
        self.assertEqual(len(papers[0]["records"]), 3)

    def test_weak_match_requires_title_author_year_on_the_same_record_pair(self):
        records = [record("arxiv", "a", doi="10.0000/same", title="Old title", authors=["Alice"], year=2000),
                   record("crossref", "b", doi="10.0000/same", title="New title", authors=["Bob"], year=2024),
                   record("openalex", "c", title="Old title", authors=["Bob"], year=2024)]
        papers, decisions, _ = deduplicate(records)
        self.assertEqual(len(papers), 2)
        self.assertEqual(len(decisions), 1)
        self.assertEqual(sorted(len(p["records"]) for p in papers), [1, 2])

    def test_missing_doi_does_not_bridge_conflicting_publication_dois(self):
        records = [record("arxiv", "a", doi="10.0000/one"), record("crossref", "b"),
                   record("openalex", "c", doi="10.0000/two")]
        papers, _, possible = deduplicate(records)
        self.assertEqual(len(papers), 2)
        self.assertEqual(len(possible), 1)
        self.assertFalse(any({"doi:10.0000/one", "doi:10.0000/two"} <= set(p["identifiers"]) for p in papers))

    def test_unrelated_authors_never_invoke_expensive_title_similarity(self):
        records = [record("openalex", str(i), title=f"Search method {i}", authors=[f"Author {i}"])
                   for i in range(50)]
        with patch.object(catalog.difflib, "SequenceMatcher", side_effect=AssertionError("unrelated authors")):
            papers, _, possible = deduplicate(records)
        self.assertEqual(len(papers), 50)
        self.assertEqual(possible, [])

    def test_author_without_letters_or_digits_is_not_a_match(self):
        papers, _, possible = deduplicate([record("arxiv", "a", authors=["---"]),
                                            record("crossref", "b", authors=["---"])])
        self.assertEqual(len(papers), 2)
        self.assertEqual(possible, [])

    def test_unmerged_metadata_records_have_distinct_feedback_ids(self):
        scenarios = ([record("arxiv", "a", year=2000), record("crossref", "b", year=2024)],
                     [record("arxiv", "a", authors=[]), record("crossref", "b", authors=[])],
                     [record("arxiv", "a", year=None), record("crossref", "b", year=None)])
        for records in scenarios:
            with self.subTest(records=records):
                papers, _, _ = deduplicate(records)
                self.assertEqual(len(papers), 2)
                self.assertEqual(len({p["id"] for p in papers}), 2)

    def test_author_index_matches_all_pairs_reference(self):
        for author_pool in (4, 12):
            papers = [{"id": f"P{i}", "title": f"Search configuration {i:04d}",
                       "authors": [f"Author {i % author_pool}"]} for i in range(12)]
            with self.subTest(author_pool=author_pool):
                self.assertEqual(catalog._possible_versions(papers), all_pairs_reference(papers))


class LexicalRegressionTests(unittest.TestCase):
    def test_equal_scores_keep_candidate_order_even_with_different_years(self):
        papers = [{"id": "first", "title": "Search", "abstract": "", "year": 2020},
                  {"id": "second", "title": "Search", "abstract": "", "year": 2025}]
        self.assertEqual([p["id"] for p in rank(papers, "search")], ["first", "second"])
        self.assertEqual([p["id"] for p in rank(papers, "search", {"second": "include"})], ["second", "first"])
        self.assertEqual(rank(papers, "search", {"first": "exclude"})[-1]["screening"], "excluded_by_user")

    def test_coverage_tokenizes_each_paper_once_and_preserves_topic_matches(self):
        papers = [{"id": "code", "title": "Code generation", "abstract": "Search verifier."},
                  {"id": "protein", "title": "Protein folding", "abstract": "Structure prediction."}]
        topics = [{"name": "code", "query": "code generation"},
                  {"name": "biology", "query": "protein structure"},
                  {"name": "unmatched", "query": "image synthesis"}]
        with patch.object(catalog, "tokens", wraps=catalog.tokens) as tokenize:
            result = coverage(papers, topics)
        self.assertEqual(tokenize.call_count, len(papers) + len(topics))
        self.assertEqual([r["paper_ids"] for r in result], [["code"], ["protein"], []])
        self.assertEqual(coverage([], topics)[0]["covered"], False)
        self.assertEqual(coverage(papers, []), [])


if __name__ == "__main__":
    unittest.main()
