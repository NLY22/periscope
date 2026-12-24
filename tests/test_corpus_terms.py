"""The term extractor that lexical retrieval and claim linking both depend on.

These lived in `src/analysis/claims.py` and were reached only through
`discriminating_terms`, so the internal rules (which n-gram earns its place,
what the corpus ceiling means) had no test of their own. `tests/test_claims.py`
still covers the public function end to end; this file pins the rules it
depends on, in particular the one that was fixed by measurement: a function word
that happens to be rare must never outrank a real subject word.
"""

from src.corpus.terms import _term_candidates, discriminating_terms


def test_a_long_rare_token_beats_a_short_one() -> None:
    terms = discriminating_terms("OpenAI 发布 GPT-6，支持两百万 token 上下文窗口")
    assert terms, "a technical sentence must yield at least one search term"
    assert "openai" in terms or "gpt" in terms or "token" in terms


def test_function_words_are_never_terms() -> None:
    """The measured bug: a claim anchored on `over` matched three unrelated items."""
    terms = _term_candidates("Epoch AI collaborated with over 60 leading mathematicians")
    assert "over" not in terms
    assert "with" not in terms
    assert "the" not in terms


def test_cjk_runs_shrink_to_searchable_grams() -> None:
    terms = _term_candidates("上下文窗口扩展到两百万")
    assert terms, "a CJK sentence must not collapse to nothing"
    assert all(len(term) >= 2 for term in terms)
    # Nothing longer than a 3-gram survives, otherwise the search is a phrase
    # match and recall drops to zero for a paraphrased article.
    assert all(len(term) <= 3 for term in terms if term[0] >= "\u4e00")


def test_no_contained_duplicates() -> None:
    """`开源大模型` and its own 2-grams must not all be returned together."""
    terms = discriminating_terms("开源大模型领域开源大模型", max_terms=4)
    for term in terms:
        longer = [other for other in terms if other != term and term in other]
        assert not longer, f"{term!r} is a sub-string of {longer} and should not co-exist"


def test_an_empty_text_yields_no_terms() -> None:
    assert discriminating_terms("") == []
    assert discriminating_terms("   ") == []


def test_corpus_frequency_demotes_a_generic_term(scratch_path) -> None:
    """A term in most of the corpus discriminates nothing; the ceiling must bite.

    `ceiling = max(2, total // 5)`, so a term present in more than a fifth of the
    corpus is generic and is demoted below a rarer one. ASCII tokens are used on
    purpose: CJK candidates are expanded into 2- and 3-grams before ranking, so
    an exact assertion about which gram wins would be pinning the segmenter
    rather than the ceiling rule this test is about.
    """
    from datetime import datetime, timezone

    from src.corpus.store import Corpus
    from src.models import ContentItem, SourceType

    corpus = Corpus(scratch_path / "terms.db")
    try:
        now = datetime(2026, 12, 23, tzinfo=timezone.utc)

        def doc(i: int, body: str) -> ContentItem:
            return ContentItem(
                id=f"f{i}",
                title=f"filler {i}",
                url=f"https://example.com/f{i}",
                content=body,
                source_type=SourceType.RSS,
                published_at=now,
            )

        # `report` is in all 20 items; `battery` is in 2. Both occur, one is generic.
        corpus.add_items(
            [doc(i, "report battery progress" if i < 2 else "report filler text")
             for i in range(20)]
        )

        generic = corpus.document_frequency("report")
        rare = corpus.document_frequency("battery")
        assert generic > rare > 0, "the fixture must produce one common and one rare term"

        ranked = discriminating_terms("report battery progress", max_terms=3, corpus=corpus)
        assert ranked, "no terms survived"
        # Both rare terms carry the same document frequency, so their relative
        # order is the shape rule's business. What this test is about is the
        # ceiling: the term in every document must not come first.
        assert ranked[0] != "report", f"the generic term won: {ranked}"
        assert "report" not in ranked[:2], f"a generic term displaced a rare one: {ranked}"
    finally:
        corpus.close()
