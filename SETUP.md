# DocuBase Setup Guide

## Installation Steps

### 1. Python Dependencies

Already installed:
```bash
pip install -r requirements.txt
```

✅ Status: COMPLETE

### 2. System Dependencies (Required for PDF Processing)

DocuBase needs **poppler-utils** for PDF extraction.

#### Windows Installation

**Option A: Manual Installation (Recommended)**
1. Download poppler for Windows:
   - Go to: https://github.com/oschwartz10612/poppler-windows/releases
   - Download: `Release-24.08.0-0.zip` (or latest version)
   - Extract to: `C:\Program Files\poppler`

2. Add to PATH:
   - Open System Properties → Environment Variables
   - Edit `Path` variable
   - Add: `C:\Program Files\poppler\Library\bin`
   - Click OK

3. Verify installation:
   ```bash
   pdfinfo -v
   ```

**Option B: Using Chocolatey**
```bash
choco install poppler
```

**Option C: Using Scoop**
```bash
scoop install poppler
```

#### macOS Installation
```bash
brew install poppler
```

#### Ubuntu/Debian Installation
```bash
sudo apt-get install poppler-utils
```

### 3. Optional: Tesseract OCR (For Scanned Documents)

If you plan to process scanned PDFs or images with text:

**Windows:**
```bash
# Download from: https://github.com/UB-Mannheim/tesseract/wiki
# Or use Chocolatey:
choco install tesseract
```

**macOS:**
```bash
brew install tesseract
```

**Ubuntu/Debian:**
```bash
sudo apt-get install tesseract-ocr
```

---

## Quick Test

Once poppler is installed:

```bash
# Test system dependencies
pdfinfo -v

# Process a PDF
python pipeline.py raw/your-document.pdf

# Build the graph
python graph_builder.py

# View the graph
start graph/index.html  # Windows
```

---

## Alternative: Cloud-Based Processing

If you can't install poppler locally, you can use the **cloud-based mini pipeline**
that uses Claude's PDF vision API directly:

```bash
python mini_pipeline.py raw/document.pdf
```

This bypasses poppler entirely and uses Claude to process PDFs directly.
(See `mini_pipeline.py` for implementation)

---

## Troubleshooting

### Issue: "pdfinfo not found"
- **Cause:** Poppler not installed or not in PATH
- **Fix:** Follow Windows installation steps above, restart terminal

### Issue: "pytesseract not installed"
- **Cause:** Python package or Tesseract OCR missing
- **Fix:** `pip install pytesseract` and install Tesseract system binary

### Issue: "UnicodeEncodeError"
- **Cause:** Windows console encoding issues
- **Fix:** Already patched in pipeline.py (use UTF-8 encoding)

### Issue: "Anthropic API key not found"
- **Cause:** ANTHROPIC_API_KEY environment variable not set
- **Fix:**
  ```bash
  # Windows PowerShell
  $env:ANTHROPIC_API_KEY="your-key-here"

  # Windows CMD
  set ANTHROPIC_API_KEY=your-key-here

  # Or add to System Environment Variables permanently
  ```

---

## Recommended Setup Order

1. ✅ Install Python packages (already done)
2. ⏳ Install poppler (Windows instructions above)
3. ⏳ Set ANTHROPIC_API_KEY environment variable
4. ⏳ Test with one PDF: `python pipeline.py raw/test.pdf`
5. ⏳ Build graph: `python graph_builder.py`
6. ⏳ Explore: Open `graph/index.html`

---

## Current Status

| Component | Status | Notes |
|-----------|--------|-------|
| Python 3.13 | ✅ Installed | Working |
| Python packages | ✅ Installed | networkx, python-louvain, etc. |
| Poppler-utils | ❌ Missing | **Required for pipeline.py** |
| Tesseract OCR | ⏭ Optional | For scanned documents |
| Anthropic API key | ⏳ Unknown | Set as environment variable |
| Graph builder | ✅ Tested | Working with test data |
| Ollama | ✅ Available | llama3.1:latest ready |

---

## Next Steps

**To start processing PDFs:**

1. Install poppler using one of the Windows methods above
2. Restart your terminal/PowerShell
3. Test: `pdfinfo -v`
4. Process your first PDF: `python pipeline.py raw/W7KYNROWRCJS5Q4BRHWS65K5BQ7JHZKG.pdf`

**Alternative (skip poppler for now):**

Use the mini pipeline that processes PDFs directly with Claude's vision API
(creates this file next if requested).
