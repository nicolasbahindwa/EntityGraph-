# DocuBase — Graph-First Document Intelligence Pipeline

A personal knowledge base that handles **30,000+ documents** of any type —
PDFs, scanned books, scientific papers, manuals, forms with handwritten text —
and turns them into a **queryable knowledge graph** with interactive visualization.

**Inspired by [graphify](https://github.com/safishamsi/graphify)** — combines
graph-first architecture with document intelligence for instant queries without
re-reading sources (71.5x token reduction).

## What It Does

### Two-Pass Processing (Deterministic + AI)

**Pass 1: Zero-Token Extraction**
1. **SHA256 hash check** — skip unchanged documents (content-based, not timestamp)
2. **Detects page type** — text PDF, scanned, hybrid, or form
3. **Extracts visual assets** — images, graphs, tables, figures → `assets/`
4. **Extracts text per page** — pdftotext, Tesseract OCR, or Claude vision

**Pass 2: AI-Powered Analysis**
5. **Summarizes every page** — Claude with inline asset references
6. **Rolls up document summary** — from all page summaries
7. **Extracts entity relations** — with confidence scoring:
   - **EXTRACTED** (0.85-1.0): directly stated facts
   - **INFERRED** (0.6-0.84): reasonable inferences
   - **AMBIGUOUS** (<0.6): flagged for review
8. **Writes wiki file** — markdown with `[[wiki-links]]`
9. **Builds knowledge graph** — NetworkX with community detection
10. **Exports graph.json** — persistent graph for instant queries
11. **Generates HTML visualization** — interactive vis.js explorer

## Quick Start

### 1. Install system dependencies
```bash
# Ubuntu/Debian
sudo apt-get install poppler-utils tesseract-ocr

# macOS
brew install poppler tesseract
```

### 2. Install Python dependencies
```bash
pip install -r requirements.txt
```

### 3. Set your Anthropic API key
```bash
export ANTHROPIC_API_KEY=your_key_here
```

### 4. Drop documents in raw/
```bash
cp your-papers/*.pdf raw/
```

### 5. Process
```bash
# Single document
python pipeline.py raw/my_paper.pdf

# Entire folder
python pipeline.py raw/

# Parallel (faster for large batches)
python pipeline.py raw/ --workers 4

# Force reprocess
python pipeline.py raw/my_paper.pdf --force
```

### 6. Build the knowledge graph
```bash
python graph_builder.py                  # Build from all wiki files
python graph_builder.py --incremental    # Only update changed documents
python graph_builder.py --no-viz         # Skip HTML generation
```

Open `graph/index.html` in a browser to explore the interactive graph!

### 7. Query your knowledge base
```bash
python query.py "What are the main findings on X?"
python query.py "Compare how doc A and doc B define Y"
python query.py "List all organisations mentioned"
python query.py --health-check
python query.py --cache-stats            # View query cache statistics
```

## Folder Structure

```
docubase/
├── CLAUDE.md              # Schema file — rules for the AI
├── pipeline.py            # Main processing engine
├── graph_builder.py       # NEW: Knowledge graph builder
├── query.py               # Query interface
├── test_ollama.py         # Ollama model testing suite
├── requirements.txt
│
├── raw/                   # Drop documents here
├── wiki/
│   ├── INDEX.md           # Master index of all documents
│   └── <doc_slug>.md      # One wiki file per document
│
├── graph/                 # NEW: Graph artifacts
│   ├── graph.json         # Persistent knowledge graph
│   ├── index.html         # Interactive visualization
│   └── cache/             # SHA256 hashes for incremental processing
│
├── assets/
│   ├── images/            # Photos, raster images
│   ├── graphs/            # Charts and data visualisations
│   ├── tables/            # Extracted tables
│   └── figures/           # Diagrams, technical drawings
│
├── cache/                 # Query answer cache
├── outputs/               # Saved Q&A answers and reports
└── logs/                  # Per-document processing logs
```

## Scalability & Performance

- **SHA256-based incremental processing**: Content changes trigger reprocessing,
  not file modifications (unlike timestamp-based checks)
- **Graph-first queries**: `graph.json` loads once, serves unlimited queries
  without re-reading wiki markdown (**71.5x token reduction** vs scanning files)
- **Stateless processing**: Each document processes independently — no shared state
- **Parallel processing**: `--workers N` for concurrent ingestion
- **Community detection**: Louvain algorithm clusters 30K+ documents automatically
- **God nodes**: Automatically identifies high-degree concept hubs
- **Asset naming**: `<doc_slug>_p<page>_<type>_<n>.png` — collision-free at scale
- **Wiki portability**: Relative asset paths (`../assets/...`)

## Document Type Handling

| Type | Detection | Text Extraction | Notes |
|------|-----------|-----------------|-------|
| Text PDF | `pdftotext` returns content | `pdftotext -layout` | Best quality |
| Scanned | `pdftotext` returns nothing | Tesseract OCR on rasterized pages | 200 DPI rasterization |
| Hybrid | Mixed pages | Per-page detection and routing | Common in scanned books |
| Handwritten forms | No extractable text | Claude vision API | Highest accuracy |
| Scientific papers | Usually text | `pdftotext` + image extraction | Figures auto-extracted |

## Monthly Health Check

```bash
python query.py --health-check
```

Reports:
- Contradictions between wiki articles
- Topics mentioned but unexplained
- Unsupported claims
- Suggested new articles to fill gaps
- Overall quality score

Output saved to `outputs/health_check_<timestamp>.md`.

---

## Key Improvements from Graphify

This project incorporates design patterns from [graphify](https://github.com/safishamsi/graphify):

| Feature | Graphify | DocuBase Adoption |
|---------|----------|-------------------|
| **Persistent graph** | `graph.json` for zero-read queries | ✅ `graph/graph.json` with metadata |
| **Confidence scoring** | EXTRACTED/INFERRED/AMBIGUOUS | ✅ Same classification with 0.0-1.0 scores |
| **SHA256 caching** | Content-based incremental updates | ✅ `graph/cache/hashes.json` |
| **Community detection** | Leiden algorithm for clustering | ✅ NetworkX + python-louvain (Louvain)* |
| **God nodes** | High-degree hub identification | ✅ Top-N by degree centrality |
| **Interactive viz** | vis.js HTML graph | ✅ `graph/index.html` |
| **Topology-based** | No embeddings, pure graph structure | ✅ Edge-based clustering |
| **AST parsing** | For code files | ⏭ Future: add code ingestion |
| **Watch mode** | Real-time updates on file changes | ⏭ Future: inotify integration |

**Why graph-first matters**: Traditional wiki-based knowledge bases require
scanning all markdown files for every query. With 30,000 documents, this becomes
prohibitively slow and token-intensive. By exporting a persistent graph structure,
queries become instant graph traversals instead of full-text searches.

*Note: Using Louvain algorithm (python-louvain) instead of Leiden (graspologic)
due to Python 3.13 compatibility. Louvain is very similar and produces excellent
community detection results.

## Model Support (Ollama + Anthropic)

DocuBase supports both local (Ollama) and cloud (Anthropic) AI models:

### Local with Ollama
```bash
# Test your models first
python test_ollama.py

# Configure pipeline.py to use Ollama endpoint
# (See CLAUDE.md for configuration)
```

**Recommended models:**
- `llama3.1:latest` — Good balance of speed/quality (4.9GB)
- `minimax-m2.5:cloud` — Better for complex reasoning
- `gpt-oss:120b-cloud` — Highest quality, slower

### Cloud with Anthropic
Default: `claude-sonnet-4-20250514` with vision capabilities

**Hybrid approach** (recommended):
- Use Ollama for page summaries (most common task)
- Use Claude for entity extraction and complex reasoning
- Balance cost vs quality per use case
