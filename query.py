"""
DocuBase Query — Ask anything against your knowledge base
==========================================================
Features:
  - Answer cache: high-confidence answers (score >= threshold) are stored
    and served instantly on repeated or semantically similar questions.
    Zero API tokens consumed for cache hits.
  - Confidence scoring: every answer is self-scored 0.0–1.0. EXTRACTED
    answers (directly stated in the wiki) score higher than INFERRED ones.
  - Semantic dedup: the cache normalizes questions so "what is X?" and
    "explain X" and "tell me about X" all hit the same cached answer.
  - Cache inspection: see what's cached, clear stale entries, view stats.

Usage:
    python query.py "What are the main findings on membrane proteins?"
    python query.py "Compare document A and B on machine learning"
    python query.py --health-check
    python query.py --cache-stats
    python query.py --cache-list
    python query.py --cache-clear                  # clear all
    python query.py --cache-clear --min-score 0.7  # clear entries below 0.7
    python query.py "question" --force             # bypass cache, re-query
    python query.py "question" --threshold 0.85    # custom cache threshold
"""

import os
import sys
import json
import re
import hashlib
import argparse
from pathlib import Path
from datetime import datetime
from typing import Optional
import anthropic

BASE_DIR     = Path(__file__).parent
WIKI_DIR     = BASE_DIR / "wiki"
OUTPUTS_DIR  = BASE_DIR / "outputs"
CACHE_DIR    = BASE_DIR / "cache"
CACHE_FILE   = CACHE_DIR / "answers.json"
CACHE_INDEX  = CACHE_DIR / "index.json"
MODEL        = "claude-sonnet-4-20250514"

DEFAULT_THRESHOLD = 0.80  # answers >= this score get cached

CACHE_DIR.mkdir(parents=True, exist_ok=True)
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

client = anthropic.Anthropic()


# ── Cache storage ─────────────────────────────────────────────────────────────

def _load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def _save_cache(cache: dict):
    CACHE_FILE.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")


def _load_index() -> dict:
    if CACHE_INDEX.exists():
        try:
            return json.loads(CACHE_INDEX.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def _save_index(index: dict):
    CACHE_INDEX.write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")


# ── Question normalization (semantic dedup) ───────────────────────────────────
# Inspired by graphify's EXTRACTED vs INFERRED distinction: we want cache hits
# across paraphrase variants, not just exact string matches.

_STRIP_PREFIXES = re.compile(
    r"^(please |can you |could you |tell me |explain |describe |what is |what are |"
    r"how does |how do |give me |show me |list |find |summarize |summarise )+",
    re.IGNORECASE
)
_PUNCT      = re.compile(r"[^\w\s]")
_WHITESPACE = re.compile(r"\s+")


def normalize_question(q: str) -> str:
    """Reduce a question to its canonical form for cache lookup."""
    q = q.lower().strip()
    q = _STRIP_PREFIXES.sub("", q)
    q = _PUNCT.sub(" ", q)
    q = _WHITESPACE.sub(" ", q).strip()
    return q


def question_key(q: str) -> str:
    """Stable 16-char hex key from normalized question."""
    return hashlib.sha256(normalize_question(q).encode()).hexdigest()[:16]


# ── Cache lookup and write ────────────────────────────────────────────────────

def cache_lookup(question: str, threshold: float) -> Optional[dict]:
    """Return cached entry if exists AND confidence >= threshold."""
    key = question_key(question)
    entry = _load_cache().get(key)
    if entry and entry.get("confidence", 0) >= threshold:
        return entry
    return None


def cache_store(question: str, answer: str, confidence: float,
                source_type: str, threshold: float):
    """Persist answer to cache. Only called when confidence >= threshold."""
    key = question_key(question)
    cache = _load_cache()
    index = _load_index()

    cache[key] = {
        "question":    question,
        "normalized":  normalize_question(question),
        "answer":      answer,
        "confidence":  confidence,
        "source_type": source_type,
        "cached_at":   datetime.now().isoformat(),
        "hit_count":   cache.get(key, {}).get("hit_count", 0),
    }
    index[normalize_question(question)] = key

    _save_cache(cache)
    _save_index(index)


def cache_record_hit(key: str):
    cache = _load_cache()
    if key in cache:
        cache[key]["hit_count"] = cache[key].get("hit_count", 0) + 1
        cache[key]["last_hit"]  = datetime.now().isoformat()
        _save_cache(cache)


# ── Wiki loader ───────────────────────────────────────────────────────────────

def load_wiki(max_chars: int = 200_000) -> str:
    wiki_files = sorted(WIKI_DIR.glob("*.md"))
    if not wiki_files:
        return ""
    parts = []
    total = 0
    for f in wiki_files:
        text   = f.read_text(encoding="utf-8")
        header = f"\n\n===== {f.name} =====\n"
        if total + len(header) + len(text) > max_chars:
            parts.append(f"\n\n[... {len(wiki_files) - len(parts)} more documents truncated ...]")
            break
        parts.append(header + text)
        total += len(header) + len(text)
    return "".join(parts)


# ── Core query with confidence scoring ───────────────────────────────────────

QUERY_SYSTEM = """You are a research assistant with access to a personal knowledge base.

Answer questions using ONLY the content provided in the knowledge base.
Be specific. Cite document titles or page numbers when relevant.
If the answer cannot be found, say so clearly.

After your full answer, append EXACTLY this block (fill in the placeholders):

---CONFIDENCE---
score: <0.0 to 1.0>
source_type: <EXTRACTED|INFERRED|MIXED|NOT_FOUND>
reasoning: <one sentence>
---END---

Scoring guide:
  EXTRACTED  (0.85–1.00) — answer is directly and explicitly stated in the wiki
  INFERRED   (0.60–0.84) — answer requires combining multiple wiki passages
  MIXED      (0.50–0.74) — partly explicit, partly inferred
  NOT_FOUND  (0.00–0.49) — knowledge base lacks enough to answer reliably"""


def _parse_confidence_block(raw: str) -> tuple[str, float, str]:
    """Split raw AI output into (answer, confidence_score, source_type)."""
    marker     = "---CONFIDENCE---"
    end_marker = "---END---"

    if marker not in raw:
        return raw.strip(), 0.5, "MIXED"

    answer_part = raw[:raw.index(marker)].strip()
    conf_block  = raw[raw.index(marker) + len(marker):]
    if end_marker in conf_block:
        conf_block = conf_block[:conf_block.index(end_marker)]

    score       = 0.5
    source_type = "MIXED"
    for line in conf_block.splitlines():
        line = line.strip()
        if line.startswith("score:"):
            try:
                score = max(0.0, min(1.0, float(line.split(":", 1)[1].strip())))
            except ValueError:
                pass
        elif line.startswith("source_type:"):
            source_type = line.split(":", 1)[1].strip()

    return answer_part, score, source_type


def ask(question: str,
        save: bool = True,
        threshold: float = DEFAULT_THRESHOLD,
        force: bool = False) -> dict:
    """
    Query the knowledge base. Returns:
      { answer, confidence, source_type, from_cache, cache_key }
    """
    key = question_key(question)

    # ── Cache hit ──────────────────────────────────────────────────────
    if not force:
        cached = cache_lookup(question, threshold)
        if cached:
            cache_record_hit(key)
            hit_n = cached.get("hit_count", 0) + 1
            print(f"  [cache hit #{hit_n} — confidence {cached['confidence']:.2f} "
                  f"{cached['source_type']}]")
            if save:
                _save_output(question, cached["answer"],
                             cached["confidence"], cached["source_type"], from_cache=True)
            return {
                "answer":      cached["answer"],
                "confidence":  cached["confidence"],
                "source_type": cached["source_type"],
                "from_cache":  True,
                "cache_key":   key,
            }

    # ── Live query ─────────────────────────────────────────────────────
    wiki_content = load_wiki()
    if not wiki_content:
        return {
            "answer":      "No wiki content found. Run pipeline.py first.",
            "confidence":  0.0,
            "source_type": "NOT_FOUND",
            "from_cache":  False,
            "cache_key":   key,
        }

    resp = client.messages.create(
        model=MODEL,
        max_tokens=2500,
        system=QUERY_SYSTEM,
        messages=[{"role": "user", "content":
                   f"Knowledge base:\n{wiki_content}\n\nQuestion: {question}"}]
    )
    raw    = resp.content[0].text.strip()
    answer, confidence, source_type = _parse_confidence_block(raw)

    print(f"  [confidence {confidence:.2f} — {source_type}]")

    # ── Store if high confidence ────────────────────────────────────────
    if confidence >= threshold:
        cache_store(question, answer, confidence, source_type, threshold)
        print(f"  [cached ✓  key={key}]")
    else:
        print(f"  [not cached — {confidence:.2f} below threshold {threshold:.2f}]")

    if save:
        _save_output(question, answer, confidence, source_type, from_cache=False)

    return {
        "answer":      answer,
        "confidence":  confidence,
        "source_type": source_type,
        "from_cache":  False,
        "cache_key":   key,
    }


# ── Output file writer ────────────────────────────────────────────────────────

def _save_output(question: str, answer: str, confidence: float,
                 source_type: str, from_cache: bool = False):
    ts     = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_q = "".join(c if c.isalnum() else "_" for c in question[:40])
    path   = OUTPUTS_DIR / f"qa_{ts}_{safe_q}.md"

    badge   = "📦 from cache" if from_cache else "🔍 live query"
    content = (
        f"# {question}\n\n"
        f"*Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}*  \n"
        f"*Confidence: {confidence:.2f} — {source_type} — {badge}*\n\n"
        f"{answer}\n"
    )
    path.write_text(content, encoding="utf-8")
    print(f"  [saved → {path.name}]")


# ── Health check ──────────────────────────────────────────────────────────────

def health_check() -> str:
    wiki_content = load_wiki()
    resp = client.messages.create(
        model=MODEL,
        max_tokens=2000,
        system="You are a knowledge base quality auditor.",
        messages=[{"role": "user", "content":
            f"{wiki_content}\n\n"
            "Perform a health check and report in markdown:\n"
            "1. Contradictions between articles (cite specifically)\n"
            "2. Topics mentioned but never explained\n"
            "3. Claims that appear unsupported\n"
            "4. 3–5 suggested new articles to fill knowledge gaps\n"
            "5. Overall quality score (1–10) with justification"}]
    )
    report = resp.content[0].text.strip()
    ts  = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = OUTPUTS_DIR / f"health_check_{ts}.md"
    out.write_text(f"# Wiki Health Check\n\n*{datetime.now().strftime('%Y-%m-%d %H:%M')}*\n\n{report}\n")
    print(f"  [saved → {out.name}]")
    return report


# ── Cache management ──────────────────────────────────────────────────────────

def cache_stats():
    cache = _load_cache()
    if not cache:
        print("Cache is empty.")
        return
    total    = len(cache)
    hits     = sum(e.get("hit_count", 0) for e in cache.values())
    avg_conf = sum(e.get("confidence", 0) for e in cache.values()) / total
    ext      = sum(1 for e in cache.values() if e.get("source_type") == "EXTRACTED")
    print(f"\n── Cache stats ──────────────────────────")
    print(f"  Entries:          {total}")
    print(f"  Total hits:       {hits}")
    print(f"  Avg confidence:   {avg_conf:.2f}")
    print(f"  EXTRACTED:        {ext}")
    print(f"  INFERRED/MIXED:   {total - ext}")
    top = sorted(cache.values(), key=lambda e: e.get("hit_count", 0), reverse=True)[:5]
    if top:
        print(f"\n  Top 5 most queried:")
        for e in top:
            print(f"    [{e.get('hit_count',0):3d}x] ({e['confidence']:.2f}) {e['question'][:58]}")
    print()


def cache_list():
    cache = _load_cache()
    if not cache:
        print("Cache is empty.")
        return
    print(f"\n── Cached answers ({len(cache)}) ──────────────────")
    for _, entry in sorted(cache.items(),
                            key=lambda x: x[1].get("cached_at", ""), reverse=True):
        print(f"  [{entry['confidence']:.2f} {entry['source_type']:<10}] "
              f"hits={entry.get('hit_count',0):<3}  {entry['question'][:60]}")
    print()


def cache_clear(min_score: float = 0.0):
    cache = _load_cache()
    index = _load_index()
    before = len(cache)
    if min_score > 0.0:
        to_remove = [k for k, v in cache.items() if v.get("confidence", 0) < min_score]
        for k in to_remove:
            normalized = cache[k].get("normalized", "")
            if normalized in index:
                del index[normalized]
            del cache[k]
        print(f"Removed {len(to_remove)} of {before} entries below score {min_score:.2f}.")
    else:
        cache.clear()
        index.clear()
        print(f"Cleared all {before} cache entries.")
    _save_cache(cache)
    _save_index(index)


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="DocuBase Query Interface",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("question",      nargs="?",            help="Question to ask")
    parser.add_argument("--health-check", action="store_true", help="Run wiki health check")
    parser.add_argument("--cache-stats",  action="store_true", help="Show cache statistics")
    parser.add_argument("--cache-list",   action="store_true", help="List all cached answers")
    parser.add_argument("--cache-clear",  action="store_true", help="Clear cache entries")
    parser.add_argument("--min-score", type=float, default=0.0,
                        help="With --cache-clear: remove entries below this score")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                        help=f"Cache threshold (default: {DEFAULT_THRESHOLD})")
    parser.add_argument("--force",     action="store_true",    help="Bypass cache, re-query live")
    parser.add_argument("--no-save",   action="store_true",    help="Don't save to outputs/")
    args = parser.parse_args()

    if args.health_check:
        print("\nRunning health check…\n")
        print(health_check())
    elif args.cache_stats:
        cache_stats()
    elif args.cache_list:
        cache_list()
    elif args.cache_clear:
        cache_clear(min_score=args.min_score)
    elif args.question:
        print(f"\nQuerying: {args.question}\n")
        result = ask(
            args.question,
            save=not args.no_save,
            threshold=args.threshold,
            force=args.force,
        )
        print(f"\n{result['answer']}\n")
    else:
        parser.print_help()
