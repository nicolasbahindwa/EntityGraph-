"""
DocuBase — Document Intelligence Pipeline
=========================================
Processes any document type into a structured wiki with:
  - Page-by-page summaries
  - Visual asset extraction (images, graphs, tables, figures)
  - Document-level summary rollup
  - Entity/concept relationship graph
  - Full wiki output with inline asset references

Usage:
    python pipeline.py raw/mydoc.pdf
    python pipeline.py raw/                  # process all in raw/
    python pipeline.py raw/ --force          # reprocess even if wiki exists
    python pipeline.py raw/ --workers 4      # parallel processing
"""

import os
import sys
import json
import argparse
import hashlib
import logging
import subprocess
import tempfile
import shutil
from pathlib import Path
from datetime import datetime
from typing import Optional

# Fix Windows console encoding for Unicode characters
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass  # Ignore if reconfigure fails

# Third-party — install via: pip install pymupdf Pillow requests
try:
    import pymupdf  # PyMuPDF - replaces poppler
    from PIL import Image
    import requests
except ImportError as e:
    print(f"ERROR: Required package not installed: {e}")
    print("Install with: pip install pymupdf Pillow requests")
    sys.exit(1)

BASE_DIR    = Path(__file__).parent
RAW_DIR     = BASE_DIR / "raw"
WIKI_DIR    = BASE_DIR / "wiki"
ASSETS_DIR  = BASE_DIR / "assets"
OUTPUTS_DIR = BASE_DIR / "outputs"
LOGS_DIR    = BASE_DIR / "logs"

# Ollama configuration
OLLAMA_BASE_URL = "http://localhost:11434"
OLLAMA_MODEL = "llama3.1:latest"  # Change to minimax-m2.5:cloud or gpt-oss:120b-cloud if preferred

# ── No system dependency checker needed - using PyMuPDF (pure Python) ───────
# PyMuPDF handles all PDF operations without external tools

# ── Logging ──────────────────────────────────────────────────────────────────

def get_logger(doc_slug: str) -> logging.Logger:
    log_file = LOGS_DIR / f"{doc_slug}.log"
    logger = logging.getLogger(doc_slug)
    logger.setLevel(logging.DEBUG)
    if not logger.handlers:
        fh = logging.FileHandler(log_file)
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        ch = logging.StreamHandler()
        ch.setFormatter(logging.Formatter("%(levelname)s  %(name)s — %(message)s"))
        logger.addHandler(fh)
        logger.addHandler(ch)
    return logger


# ── Helpers ───────────────────────────────────────────────────────────────────

def slug(path: Path) -> str:
    """Turn a filename into a safe wiki slug."""
    name = path.stem.lower()
    safe = "".join(c if c.isalnum() else "_" for c in name)
    return safe[:60]


def ai(system: str, user: str, max_tokens: int = 1500) -> str:
    """Single AI call to Ollama. Returns text content."""
    prompt = f"{system}\n\nUser: {user}\n\nAssistant:"

    try:
        response = requests.post(
            f"{OLLAMA_BASE_URL}/api/generate",
            json={
                "model": OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "num_predict": max_tokens,
                    "temperature": 0.7
                }
            },
            timeout=300  # 5 minutes for large pages
        )
        response.raise_for_status()
        return response.json()["response"].strip()
    except Exception as e:
        print(f"ERROR: Ollama API call failed: {e}")
        print(f"Make sure Ollama is running: ollama serve")
        raise


def ai_with_image(system: str, prompt: str, image_path: Path, max_tokens: int = 1000) -> str:
    """
    AI call with image using Ollama's vision models.
    Note: llama3.1 doesn't support vision. Falls back to text-only processing.
    For vision, use: llava, bakllava, or other vision-capable models.
    """
    import base64

    # Check if model supports vision (simplified check)
    vision_models = ["llava", "bakllava", "llava-llama3", "llava-phi3"]
    model_supports_vision = any(vm in OLLAMA_MODEL.lower() for vm in vision_models)

    if not model_supports_vision:
        # Fallback: just return a message that vision isn't available
        return f"[Image at {image_path.name} - vision not supported by {OLLAMA_MODEL}, skipping visual analysis]"

    # For vision-capable models, encode image
    with open(image_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()

    prompt_text = f"{system}\n\nUser: {prompt}\n\nAssistant:"

    try:
        response = requests.post(
            f"{OLLAMA_BASE_URL}/api/generate",
            json={
                "model": OLLAMA_MODEL,
                "prompt": prompt_text,
                "images": [b64],
                "stream": False,
                "options": {"num_predict": max_tokens}
            },
            timeout=300  # 5 minutes for vision tasks
        )
        response.raise_for_status()
        return response.json()["response"].strip()
    except Exception as e:
        return f"[Vision analysis failed: {e}]"


# ── Step 1: Document type detection (using PyMuPDF) ──────────────────────────

def detect_doc_type(pdf_path: Path) -> dict:
    """
    Uses PyMuPDF to detect document type per page.
    Returns:
        {
            "page_count": int,
            "pages": [{"n": 1, "type": "text"|"scanned"|"hybrid"|"form"}]
        }
    """
    doc = pymupdf.open(pdf_path)
    page_count = len(doc)
    pages = []

    for n in range(page_count):
        page = doc[n]
        text = page.get_text().strip()

        # Heuristic: if we get meaningful text, it's a text page
        if len(text) > 100:
            page_type = "text"
        elif len(text) > 20:
            page_type = "hybrid"  # some text, probably also images
        else:
            page_type = "scanned"  # no extractable text → needs OCR or vision

        pages.append({"n": n + 1, "type": page_type})  # 1-indexed for display

    doc.close()
    return {"page_count": page_count, "pages": pages}


# ── Step 2: Visual asset extraction (using PyMuPDF) ──────────────────────────

def extract_assets(pdf_path: Path, page_n: int, doc_slug: str, logger) -> list[dict]:
    """
    Extracts all visual assets from a page using PyMuPDF.
    Returns list of:
        {"path": relative_path_from_wiki, "type": "image"|"graph"|"figure"|"table", "label": str}
    """
    assets = []

    doc = pymupdf.open(pdf_path)
    page = doc[page_n - 1]  # PyMuPDF uses 0-indexed pages

    # Extract images from the page
    image_list = page.get_images()

    for i, img in enumerate(image_list):
        xref = img[0]  # Image reference number

        try:
            # Extract image bytes
            base_image = doc.extract_image(xref)
            image_bytes = base_image["image"]
            image_ext = base_image["ext"]

            # Skip tiny images (likely background elements)
            if len(image_bytes) < 5000:
                continue

            # Save to temporary file for classification
            with tempfile.NamedTemporaryFile(suffix=f".{image_ext}", delete=False) as tmp:
                tmp.write(image_bytes)
                tmp_path = Path(tmp.name)

            # Classify image type
            asset_type = classify_asset(tmp_path)

            # Save to assets directory
            asset_dir = ASSETS_DIR / f"{asset_type}s"
            asset_dir.mkdir(parents=True, exist_ok=True)
            filename = f"{doc_slug}_p{page_n:04d}_{asset_type}_{i+1}.{image_ext}"
            dest = asset_dir / filename

            shutil.copy(str(tmp_path), str(dest))
            tmp_path.unlink()  # Clean up temp file

            rel_path = f"../assets/{asset_type}s/{filename}"
            assets.append({
                "path": rel_path,
                "type": asset_type,
                "label": f"{asset_type.title()} from page {page_n}",
                "filename": filename
            })
            logger.info(f"  Extracted {asset_type}: {filename}")

        except Exception as e:
            logger.warning(f"  Failed to extract image {i}: {e}")

    doc.close()
    return assets


def classify_asset(img_path: Path) -> str:
    """
    Simple heuristic asset classifier.
    For a full implementation, pass to AI vision.
    Returns: "image" | "graph" | "figure" | "table"
    """
    # Size-based heuristic as a fast fallback
    # In production: use AI vision call here
    try:
        from PIL import Image
        img = Image.open(img_path)
        w, h = img.size
        aspect = w / h if h > 0 else 1

        if aspect > 2.0:
            return "table"   # very wide = likely table
        elif aspect < 0.5:
            return "figure"  # very tall = likely diagram
        else:
            return "image"   # default
    except Exception:
        return "image"


# ── Step 3: Page text extraction (using PyMuPDF, with OCR fallback) ──────────

def extract_page_text(pdf_path: Path, page_n: int, page_type: str, logger) -> str:
    """
    Extract text for one page using PyMuPDF. Uses:
    - PyMuPDF text extraction for text/hybrid pages
    - OCR (pytesseract) for scanned pages
    - Vision API fallback for handwritten/complex forms
    """
    doc = pymupdf.open(pdf_path)
    page = doc[page_n - 1]  # 0-indexed

    # Try text extraction first
    text = page.get_text()
    doc.close()

    if page_type in ("text", "hybrid") and len(text.strip()) > 50:
        return text.strip()

    # For scanned pages, render to image and try OCR
    if page_type == "scanned":
        doc = pymupdf.open(pdf_path)
        page = doc[page_n - 1]

        # Render page to image at 200 DPI
        pix = page.get_pixmap(dpi=200)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        doc.close()

        # Save to temp file for OCR
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            img.save(tmp.name, "JPEG")
            img_path = Path(tmp.name)

        # Try pytesseract first (fast, local)
        try:
            import pytesseract
            ocr_text = pytesseract.image_to_string(img, config="--psm 3")
            img_path.unlink()  # Clean up temp file

            if len(ocr_text.strip()) > 50:
                logger.info(f"  OCR succeeded for page {page_n}")
                return ocr_text.strip()
        except ImportError:
            logger.debug("  pytesseract not available, using vision API")
        except Exception as e:
            logger.debug(f"  OCR failed: {e}, falling back to vision API")

        # Vision API fallback (handles handwriting, complex forms)
        # Return marker with temp image path
        return f"[VISION_NEEDED:{img_path}]"  # Resolved in page summarizer

    return text.strip()


# ── Step 4: Page summarization ───────────────────────────────────────────────

SUMMARIZE_PAGE_SYSTEM = """You are a precise document analyst.
You receive the extracted text (and possibly an image) of a single page from a document.
Your job: write a concise but complete summary of this page.

Rules:
- 3–6 sentences covering all key information on the page.
- If there are formulas, data, names, dates, measurements — include them.
- Do NOT pad with filler phrases.
- If the page is mostly a visual (graph, image, diagram), describe what it shows.
- Output plain prose only. No headings, no bullets."""

def summarize_page(page_text: str, page_n: int,
                    assets: list[dict], page_type: str, pdf_path: Path, logger) -> str:
    """
    Summarizes one page. Inlines asset markdown references.
    Returns a markdown string ready for the wiki.
    """
    asset_context = ""
    if assets:
        refs = "\n".join(f"- {a['type'].title()}: {a['path']}" for a in assets)
        asset_context = f"\n\nVisual assets extracted from this page:\n{refs}"

    # Handle vision-needed pages
    if page_text.startswith("[VISION_NEEDED:"):
        img_path = Path(page_text[len("[VISION_NEEDED:"):].rstrip("]"))
        if img_path.exists():
            logger.info(f"  Using vision API for page {page_n}")
            prompt = (
                f"This is page {page_n} of a document. "
                "Extract and summarize all content you can see. "
                "Include any text, numbers, form fields, diagrams, or handwriting. "
                "Be thorough but concise."
            )
            summary = ai_with_image(SUMMARIZE_PAGE_SYSTEM, prompt, img_path)
        else:
            summary = f"[Page {page_n}: content could not be extracted]"
    else:
        user_prompt = (
            f"Page {page_n} content:\n\n{page_text[:4000]}"
            f"{asset_context}"
            "\n\nSummarize this page."
        )
        summary = ai(SUMMARIZE_PAGE_SYSTEM, user_prompt)

    # Inline asset references at the end of the page summary
    asset_markdown = ""
    for a in assets:
        asset_markdown += f"\n\n![{a['label']}]({a['path']})"

    return summary + asset_markdown


# ── Step 5: Document summary rollup ──────────────────────────────────────────

ROLLUP_SYSTEM = """You are a senior research analyst.
You receive a series of page summaries from a single document.
Write a single cohesive summary of the entire document.

Rules:
- 1 paragraph, 5–8 sentences.
- Identify the document's purpose, main arguments or findings, key data, and conclusions.
- Do NOT mention page numbers.
- Write for an intelligent reader who has not seen the document."""

def summarize_document(page_summaries: list[str], doc_title: str, logger) -> str:
    pages_text = "\n\n".join(
        f"[Page {i+1}]: {s[:600]}" for i, s in enumerate(page_summaries)
    )
    user_prompt = f"Document: {doc_title}\n\n{pages_text}\n\nWrite the document summary."
    logger.info("  Rolling up document summary…")
    return ai(ROLLUP_SYSTEM, user_prompt, max_tokens=600)


# ── Step 6: Entity graph extraction ──────────────────────────────────────────

ENTITY_SYSTEM = """You are a knowledge graph specialist.
Extract entities and relationships from the document summary and page summaries.

Return a JSON object with this exact structure:
{
  "entities": [
    {"name": "string", "type": "concept|person|place|organisation|technology|event", "description": "1 sentence"}
  ],
  "relations": [
    {"from": "entity name", "relation": "verb phrase", "to": "entity name"}
  ]
}

Rules:
- Only include entities that appear at least twice OR are central to the document.
- Relations should be meaningful (not just "is related to").
- Return ONLY the JSON object. No explanation, no markdown fences."""

def extract_entities(doc_summary: str, page_summaries: list[str], doc_title: str, logger) -> dict:
    sample_pages = "\n".join(page_summaries[:10])  # first 10 pages for efficiency
    user_prompt = (
        f"Document: {doc_title}\n\n"
        f"Document summary:\n{doc_summary}\n\n"
        f"First pages:\n{sample_pages[:3000]}\n\n"
        "Extract entities and relations."
    )
    logger.info("  Extracting entity graph…")
    raw = ai(ENTITY_SYSTEM, user_prompt, max_tokens=2000)

    # Clean potential markdown fences
    raw = raw.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        logger.warning(f"  Entity JSON parse failed: {e}")
        return {"entities": [], "relations": []}


# ── Step 7: Wiki file writer ──────────────────────────────────────────────────

def write_wiki(doc_slug: str, doc_title: str, source_file: Path,
               page_count: int, doc_type_info: dict,
               doc_summary: str, page_summaries: list[str],
               entities: dict, logger):
    """Writes the wiki markdown file for this document."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [
        f"# {doc_title}",
        f"",
        f"**Source:** `{source_file.name}`  ",
        f"**Pages:** {page_count}  ",
        f"**Processed:** {now}  ",
        f"",
        f"## Document Summary",
        f"",
        doc_summary,
        f"",
        f"---",
        f"",
        f"## Page Summaries",
        f"",
    ]

    for i, summary in enumerate(page_summaries):
        page_n = i + 1
        page_type = doc_type_info["pages"][i]["type"] if i < len(doc_type_info["pages"]) else "text"
        lines.append(f"### Page {page_n} _{page_type}_")
        lines.append("")
        lines.append(summary)
        lines.append("")

    # Entity section
    if entities.get("entities"):
        lines.append("---")
        lines.append("")
        lines.append("## Key Entities")
        lines.append("")
        for ent in entities["entities"]:
            lines.append(f"- **{ent['name']}** ({ent['type']}): {ent['description']}")
        lines.append("")

    if entities.get("relations"):
        lines.append("## Entity Relations")
        lines.append("")
        for rel in entities["relations"]:
            lines.append(f"- [[{rel['from']}]] → _{rel['relation']}_ → [[{rel['to']}]]")
        lines.append("")

    wiki_path = WIKI_DIR / f"{doc_slug}.md"
    wiki_path.write_text("\n".join(lines), encoding="utf-8")
    logger.info(f"  Wiki written: {wiki_path}")
    return wiki_path


# ── Index updater ─────────────────────────────────────────────────────────────

def update_index(doc_slug: str, doc_title: str, source_file: Path,
                  page_count: int, doc_summary: str):
    index_path = WIKI_DIR / "INDEX.md"

    new_row = (
        f"| [{doc_title}]({doc_slug}.md) | `{source_file.name}` "
        f"| {page_count} | {datetime.now().strftime('%Y-%m-%d')} | "
        f"{doc_summary[:80].replace('|', '')}… |"
    )

    if not index_path.exists():
        header = (
            "# DocuBase Index\n\n"
            "| Title | Source | Pages | Date | Summary |\n"
            "|-------|--------|-------|------|---------|\n"
        )
        index_path.write_text(header + new_row + "\n", encoding="utf-8")
    else:
        content = index_path.read_text(encoding="utf-8")
        # Remove old entry if re-processing
        lines = [l for l in content.splitlines() if f"]({doc_slug}.md)" not in l]
        lines.append(new_row)
        index_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def update_entity_graph(entities: dict, doc_slug: str, doc_title: str):
    """Merges this document's entities into the global ENTITIES.md."""
    graph_path = WIKI_DIR / "ENTITIES.md"

    if graph_path.exists():
        content = graph_path.read_text(encoding="utf-8")
    else:
        content = "# Global Entity Graph\n\n"

    section = f"\n## From: [{doc_title}]({doc_slug}.md)\n\n"
    if entities.get("entities"):
        for ent in entities["entities"]:
            section += f"- **{ent['name']}** ({ent['type']}): {ent['description']}\n"

    if entities.get("relations"):
        section += "\n**Relations:**\n\n"
        for rel in entities["relations"]:
            section += f"- [[{rel['from']}]] → _{rel['relation']}_ → [[{rel['to']}]]\n"

    # Don't duplicate entries
    marker = f"## From: [{doc_title}]"
    if marker in content:
        before = content[:content.index(marker)]
        after_start = content.index(marker)
        # Find next ## From: or end
        next_section = content.find("\n## From:", after_start + 5)
        if next_section == -1:
            content = before + section
        else:
            content = before + section + content[next_section:]
    else:
        content += section

    graph_path.write_text(content, encoding="utf-8")


# ── Main pipeline ─────────────────────────────────────────────────────────────

def process_document(pdf_path: Path, force: bool = False) -> bool:
    doc_slug = slug(pdf_path)
    wiki_file = WIKI_DIR / f"{doc_slug}.md"

    if wiki_file.exists() and not force:
        print(f"  >> Skipping {pdf_path.name} (already processed -- use --force to reprocess)")
        return True

    logger = get_logger(doc_slug)
    logger.info(f"=== Processing: {pdf_path.name} ===")

    # Test Ollama connection
    try:
        test_resp = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        test_resp.raise_for_status()
        logger.info(f"  Connected to Ollama at {OLLAMA_BASE_URL}")
        logger.info(f"  Using model: {OLLAMA_MODEL}")
    except Exception as e:
        print(f"\nERROR: Cannot connect to Ollama at {OLLAMA_BASE_URL}")
        print(f"  {e}")
        print(f"\nMake sure Ollama is running:")
        print(f"  1. Start Ollama (it should be running in the background)")
        print(f"  2. Or run: ollama serve")
        print(f"  3. Pull model if needed: ollama pull {OLLAMA_MODEL}")
        sys.exit(1)

    # 1. Detect document type per page
    logger.info("Step 1: Detecting document type…")
    doc_type_info = detect_doc_type(pdf_path)
    page_count = doc_type_info["page_count"]
    logger.info(f"  {page_count} pages detected")

    doc_title = pdf_path.stem.replace("_", " ").replace("-", " ").title()

    page_summaries = []

    for page_info in doc_type_info["pages"]:
        page_n = page_info["n"]
        page_type = page_info["type"]

        logger.info(f"  ── Page {page_n}/{page_count} [{page_type}]")

        # 2. Extract visual assets
        assets = extract_assets(pdf_path, page_n, doc_slug, logger)

        # 3. Extract text
        text = extract_page_text(pdf_path, page_n, page_type, logger)

        # 4. Summarize page
        summary = summarize_page(text, page_n, assets, page_type, pdf_path, logger)
        page_summaries.append(summary)

    # 5. Document summary rollup
    doc_summary = summarize_document(page_summaries, doc_title, logger)

    # 6. Entity extraction
    entities = extract_entities(doc_summary, page_summaries, doc_title, logger)
    logger.info(f"  Found {len(entities.get('entities', []))} entities, "
                f"{len(entities.get('relations', []))} relations")

    # 7. Write wiki
    write_wiki(doc_slug, doc_title, pdf_path, page_count, doc_type_info,
               doc_summary, page_summaries, entities, logger)

    # 8. Update index and global entity graph
    update_index(doc_slug, doc_title, pdf_path, page_count, doc_summary)
    update_entity_graph(entities, doc_slug, doc_title)

    logger.info(f"  Done: {doc_slug}")
    return True


def process_directory(raw_dir: Path, force: bool = False, workers: int = 1):
    pdfs = sorted(raw_dir.glob("*.pdf"))
    if not pdfs:
        print(f"No PDF files found in {raw_dir}")
        return

    print(f"\nFound {len(pdfs)} documents to process\n")

    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futures = {ex.submit(process_document, p, force): p for p in pdfs}
            for f in futures:
                try:
                    f.result()
                except Exception as e:
                    print(f"  x Failed: {futures[f].name}: {e}")
    else:
        for pdf in pdfs:
            try:
                process_document(pdf, force)
            except Exception as e:
                print(f"  x Failed: {pdf.name}: {e}")


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DocuBase Document Intelligence Pipeline (PyMuPDF)")
    parser.add_argument("path", help="PDF file or directory of PDFs")
    parser.add_argument("--force", action="store_true", help="Reprocess even if wiki exists")
    parser.add_argument("--workers", type=int, default=1, help="Parallel workers (default: 1)")
    args = parser.parse_args()

    target = Path(args.path)

    if target.is_dir():
        process_directory(target, force=args.force, workers=args.workers)
    elif target.is_file() and target.suffix.lower() == ".pdf":
        process_document(target, force=args.force)
    else:
        print(f"Error: {target} is not a PDF file or directory")
        sys.exit(1)
