# DocuBase Knowledge Base Schema

## What This Is
A graph-first personal knowledge base that ingests any document type — PDFs,
scanned books, scientific papers, manuals, forms with handwritten text — and
turns them into:
1. A queryable knowledge graph with topology-based clustering
2. A structured wiki with inline visual asset references
3. Interactive HTML visualization of concept relationships
4. Persistent JSON graph for instant queries without re-reading sources

Inspired by graphify's graph-first approach combined with DocuBase's document
intelligence pipeline.

## Folder Layout
- `raw/`          — Drop documents here. Never edit files here by hand.
- `wiki/`         — AI-maintained wiki, one .md file per document + topic files.
- `graph/`        — **NEW** Knowledge graph artifacts:
  - `graph.json`  — Persistent graph with nodes, edges, communities
  - `index.html`  — Interactive vis.js visualization
  - `cache/`      — SHA256 hashes for incremental processing
- `assets/images/`  — Extracted raster images from documents.
- `assets/graphs/`  — Extracted charts and graphs.
- `assets/tables/`  — Extracted tables as PNG or CSV.
- `assets/figures/` — Diagrams, technical drawings, equations.
- `outputs/`      — Generated reports, Q&A answers, research briefs.
- `cache/`        — Query answer cache (high-confidence responses).
- `logs/`         — Processing logs per document.

## Wiki Rules
- Every processed document gets its own `wiki/<doc_slug>.md` file.
- Every wiki file begins with: title, source filename, page count, and a
  one-paragraph summary of the entire document.
- Pages are summarized individually under `## Page N` headers.
- Visual assets are referenced inline using markdown:
  `![description](../assets/<type>/<filename>)` at the exact location in the
  page summary where the asset originally appeared.
- Related topics link to each other using `[[topic-name]]` wiki-link syntax.
- `wiki/INDEX.md` is always kept up to date: one row per document with slug,
  title, page count, doc type, and processing date.
- `wiki/ENTITIES.md` is DEPRECATED — replaced by `graph/graph.json` for
  queryable entity relationships with confidence scoring.

## Graph Rules (Inspired by Graphify)
- Every entity is a node with: name, type, description, source_documents[]
- Every relationship is a directed edge with:
  - Classification: EXTRACTED (0.85-1.0) | INFERRED (0.6-0.84) | AMBIGUOUS (<0.6)
  - Confidence score (0.0-1.0)
  - Supporting evidence (document + page references)
- Community detection (Louvain algorithm) groups related concepts automatically
- "God nodes" (high-degree hubs) are automatically identified
- Graph is incrementally updated: SHA256 cache detects content changes
- graph.json enables queries without re-reading 30K wiki files

## Processing Philosophy (Two-Pass Hybrid: Deterministic + AI)
### Pass 1: Deterministic Extraction (Zero AI Tokens)
1. SHA256 hash check — skip if unchanged since last processing
2. Page classification — text, scanned, hybrid, or form (pdfinfo analysis)
3. Visual asset extraction — pdfimages extracts all rasters per page
4. Text extraction — pdftotext for digital text, Tesseract OCR for scans
5. Asset classification — size/aspect heuristics (table vs figure vs image)

### Pass 2: AI-Powered Analysis
6. Page summarization — Claude processes text + inline asset references
7. Document summary rollup — consolidates all page summaries
8. Entity + relationship extraction with confidence scoring:
   - EXTRACTED: directly stated in text (0.85-1.0)
   - INFERRED: reasonable from context (0.6-0.84)
   - AMBIGUOUS: uncertain, flagged for review (<0.6)
9. Graph construction — NetworkX with nodes, edges, communities
10. Wiki generation — markdown with [[wiki-links]] and asset references
11. Graph persistence — graph.json + interactive HTML visualization

## Model Configuration
- **Local (Ollama)**: Use for testing, privacy-sensitive docs, or cost control.
  - Recommended: llama3.1:latest (good balance of speed/quality)
  - Alternative: minimax-m2.5:cloud or gpt-oss:120b-cloud for complex docs
- **Cloud (Anthropic)**: Use for production, high-accuracy needs, vision tasks.
  - Default: claude-sonnet-4-20250514
  - Vision-capable for direct image/PDF processing
- Model selection is configurable per document or globally via config file.

## Scalability Notes
- Designed for 30,000+ documents.
- Each document processed independently; no shared state required.
- Asset filenames use `<doc_slug>_p<page>_<asset_type>_<n>.<ext>` convention.
- **SHA256-based incremental processing**: file modification without content
  change doesn't trigger reprocessing (unlike timestamp-based checks).
- **Graph queries are instant**: graph.json loads once, serves unlimited queries
  without re-reading wiki markdown (71.5x token reduction vs file scanning).
- **Topology-based clustering**: Louvain community detection runs on the full
  graph post-processing, not per-document (scalable to millions of entities).
- Rate limiting and retry logic included for both Ollama and Anthropic APIs.
- **Parallel processing**: --workers N for concurrent document ingestion.

## New Dependencies
```bash
pip install networkx python-louvain  # Graph processing (Louvain algorithm)
pip install jinja2                    # HTML template generation

# Note: graspologic (Leiden algorithm) not yet compatible with Python 3.13
# Using python-louvain (Louvain algorithm) as alternative
```
