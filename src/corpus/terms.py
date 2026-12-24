"""Discriminating term extraction for FTS5 lexical retrieval and claim linking."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, List, Optional

if TYPE_CHECKING:
    from .store import Corpus


# Terms too generic to discriminate between claims; kept small on purpose —
# evidence linking prefers recall, the grader decides precision.
_STOPWORDS = {
    # English function words and light verbs
    "the", "and", "for", "with", "from", "that", "this", "have", "has",
    "was", "were", "will", "are", "its", "our", "you", "your", "not",
    "but", "all", "can", "new", "says", "said", "about", "after", "before",
    "over", "under", "into", "onto", "than", "then", "them", "they", "their",
    "there", "these", "those", "been", "being", "does", "did", "doing",
    "more", "most", "much", "many", "less", "least", "very", "just", "only",
    "also", "even", "still", "such", "some", "any", "each", "both", "few",
    "other", "another", "same", "own", "when", "where", "which", "while",
    "who", "whom", "whose", "why", "how", "what", "because", "during",
    "through", "between", "within", "without", "against", "along", "among",
    "around", "across", "behind", "below", "above", "upon", "toward",
    "towards", "since", "until", "unless", "however", "therefore", "thus",
    "may", "might", "must", "shall", "should", "would", "could", "make",
    "makes", "made", "using", "used", "use", "get", "gets", "got",
    "one", "two", "three", "first", "second", "next", "last", "now",
    "according", "including", "include", "includes", "based", "across",
    "released", "announced", "introduced", "launched", "reported",
    # Chinese function words and light verbs
    "因为", "所以", "这个", "那个", "我们", "他们", "可以", "已经", "就是",
    "不是", "什么", "怎么", "觉得", "感觉", "一下", "目前", "相关", "表示",
    "取得", "获得", "进行", "通过", "以及", "并且", "而且", "但是", "如果",
    "由于", "为了", "关于", "对于", "根据", "按照", "包括", "其中", "同时",
    "曾经", "正在", "将要", "应该", "可能", "必须", "需要", "能够",
    "综合", "总体", "方面", "情况", "问题", "工作", "时候", "地方", "方式",
    "发布", "宣布", "推出", "介绍", "报道", "显示", "表明", "认为", "指出",
}

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_.+#-]*|[\u4e00-\u9fff]+")

# Characters that carry grammar rather than topic.
_CJK_FUNCTION = set(
    "的了是在和与或就都也很更被把从对为以于之及其并等这那们我你他她它有没有不"
    "么吗呢吧啊呀哦哪些什么怎样如何并且但因为如果所一二三四五六七八九十几半全"
)


def _penalty(gram: str) -> int:
    return sum(1 for ch in gram if ch in _CJK_FUNCTION)


def _cjk_candidates(run: str) -> List[str]:
    """Sliding 2- and 3-grams of one uninterrupted CJK run."""
    if len(run) <= 2:
        return [run]
    out = [run[i : i + 3] for i in range(len(run) - 2)]
    out += [run[i : i + 2] for i in range(len(run) - 1)]
    return out


def _term_candidates(text: str) -> List[str]:
    """All searchable terms in order of first appearance, deduped."""
    out: List[str] = []
    seen = set()
    for token in _TOKEN_RE.findall(text.lower()):
        grams = _cjk_candidates(token) if token[0] >= "\u4e00" else [token]
        for gram in grams:
            if gram in seen or gram in _STOPWORDS or len(gram) < 2:
                continue
            if _penalty(gram) > (1 if len(gram) == 2 else 2):
                continue
            seen.add(gram)
            out.append(gram)
    return out


def discriminating_terms(
    text: str,
    max_terms: int = 4,
    corpus: Optional["Corpus"] = None,
) -> List[str]:
    """Pick the terms a corpus search should use to find this claim's topic.

    With a `corpus`, terms are scored by measured document frequency; without one,
    selection falls back to shape heuristics.
    """
    candidates = _term_candidates(text)
    if not candidates:
        return []
    if corpus is None:
        ranked = sorted(
            candidates,
            key=lambda g: (_penalty(g), -len(g), candidates.index(g)),
        )
    else:
        total = corpus.stats()["items"]
        ceiling = max(2, total // 5)  # present in >20% of corpus = generic
        freq = {g: corpus.document_frequency(g) for g in candidates}
        ranked = sorted(
            candidates,
            key=lambda g: (
                freq[g] == 0,
                _penalty(g),
                freq[g] > ceiling,
                -freq[g],
                -len(g),
            ),
        )
    chosen: List[str] = []
    for term in ranked:
        if any(term in c or c in term for c in chosen):
            continue
        chosen.append(term)
        if len(chosen) == max_terms:
            break
    return chosen
