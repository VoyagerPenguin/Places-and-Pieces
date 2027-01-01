# Places & Pieces — Automated Processing Workflow

This document defines the exact, repeatable pipeline for adding a new place to **Places & Pieces**. Every future session processing a folder in `inbox/` MUST follow these rules strictly.

---

## 1. Repository & Version Control Rules
- **NEVER run `git` CLI commands** (no `git init`, `git status`, `git add`, `git commit`, etc.). The repository is managed exclusively via **GitHub Desktop**.
- `.gitignore` at the project root MUST always exclude `inbox/`, `__pycache__/`, `.DS_Store`, `Thumbs.db`, and temporary caches so raw uncompressed photos are never committed or pushed.
- **Strict Incremental Rule:**
  1. **Never overwrite, delete, or alter** existing place folders inside `places/`.
  2. Create a new `places/<place-slug>/` directory containing `data.json`, `photos/`, and `archival/` (create `archival/` even if empty, or whenever archival photos are added).
  3. Append the new place entry to `places/index.json` without removing existing entries.

---

## 2. Folder Architecture
```text
Places & Pieces/
├── .gitignore
├── WORKFLOW.md
├── index.html                  # Landing page (grid of all visited places)
├── place.html                  # Dynamic detail page (?slug=<place-slug>)
├── css/
│   └── styles.css              # Responsive, editorial static site styles
├── js/
│   └── app.js                  # Dynamic loader for places/index.json & data.json
├── scripts/
│   └── optimize_images.py      # PEP 723 Pillow optimizer executed via uv
├── places/
│   ├── index.json              # Master manifest of all logged places
│   └── <place-slug>/
│       ├── data.json           # Structured metadata, grouped items, atmosphere
│       ├── photos/             # Optimized user photos (.webp, <=1600px, no GPS)
│       └── archival/           # Optimized public-domain historical photos (.webp)
└── inbox/                      # GITIGNORED: Drop raw photo folders here
    └── <raw-place-folder>/
```

---

## 3. Step-by-Step Pipeline for a New `inbox/<raw-place-folder>/`

### Step A — Inventory & EXIF Scan
Run the optimizer in scan-only mode via `uv` (never assume global `python` or `pip`):
```powershell
uv run scripts/optimize_images.py --input "inbox/<raw-place-folder>" --scan-only --json
```
This extracts:
- All supported image files in the folder
- Original capture timestamps from EXIF (`DateTimeOriginal` / `DateTimeDigitized` / `DateTime`) to determine the visit date
- Original dimensions and file sizes

### Step B — Visual Inspection, Grouping & Info-Board Reading
Inspect **every photo** in `inbox/<raw-place-folder>/` before writing content or renaming files:
1. **Group related angles together:** Identify when multiple photos depict the same object, exhibit, vehicle, animal, or landmark from different angles and group them into a **single item entry** with a multi-photo carousel rather than separate cards.
2. **Detect info boards, signs, and plaques:**
   - Transcribe key specifications, historical background, and notable details into that item's structured fields (`specs`, `story`, `funFacts`).
   - Keep the compressed photo of the info board attached to that item in `infoBoards` so it renders behind the **"View Original Info Board"** toggle.
3. **Separate atmosphere & scenic shots:** Group general venue, landscape, architecture, or mood shots into the place's `atmosphere` gallery ("Atmosphere & Highlights").
4. **Assign clean descriptive filenames:** Map each raw photo to a lowercase-hyphenated `.webp` filename describing its actual subject (e.g., `p51-mustang-front.webp`, `p51-mustang-plaque.webp`).
5. **Skip "No Photography Allowed" signs & restricted exhibits:**
   - Check every photo for signs, placards, or boards stating **"No Photography"**, **"No Pictures Allowed"**, **"No Photos"**, or similar photography restrictions.
   - Automatically exclude those photos (and any clearly restricted exhibit or area covered by that notice) by omitting them from the rename manifest and running Step C with `--manifest-only` so they are **not** copied into `places/<place-slug>/photos/` or added to `data.json`.
   - Record every excluded filename and the reason it was skipped for the final handoff summary.
6. **Flag real people for face blurring (Museum/Landmark Guardrail):**
   - Identify photos containing visible faces of **real people** (visitors, passersby, staff) and enable face blurring for those photos via `"blur_faces": true` in the manifest (or pass `--blur-faces` globally and set `"blur_faces": false` for exceptions).
   - **Never blur** mannequins, statues, painted portraits, murals, or historical archival photos in `archival/`.

### Step C — Image Compression & Privacy Scrubbing (`uv` + Pillow)
Create a temporary JSON rename manifest (or run per file) and execute:
```powershell
uv run scripts/optimize_images.py --input "inbox/<raw-place-folder>" --output "places/<place-slug>/photos" --manifest "<path-to-manifest.json>" --manifest-only --max-edge 1600 --quality 84 --json
```
*(Fallback command if needed: `uv run --with pillow --with opencv-python-headless scripts/optimize_images.py ...`)*

Manifest entries may be plain filename strings or per-image option objects to control face blurring:
```json
{
  "IMG_001.JPG": "p51-mustang-front.webp",
  "IMG_002.JPG": { "output": "hangar-wide.webp", "blur_faces": true },
  "IMG_003.JPG": { "output": "bronze-statue.webp", "blur_faces": false }
}
```
Pass `--blur-faces` to enable automatic face blurring by default for a run; any per-image `"blur_faces": true/false` value in the manifest overrides the CLI flag. Optional `"face_boxes": [[x, y, w, h]]` (normalized `0.0–1.0` or pixels) can also be supplied if visual inspection spots a real person's face missed by automatic detection.

The script automatically:
- Reads EXIF capture date prior to stripping metadata
- Applies `ImageOps.exif_transpose` so portrait phone photos remain upright
- **Strips all EXIF, GPS, and location metadata** for privacy
- Applies a clean Gaussian blur to detected faces whenever `--blur-faces` or manifest `"blur_faces": true` is enabled
- Resizes to a maximum of **1600px on the longest edge** (never upscales smaller images)
- Encodes to **WebP at quality 82–85** (default 84)
- Reports total bytes before/after, total space saved, and which images had faces blurred

Remove any temporary manifest file from the workspace after running (or store temporary manifests outside the repo in scratch space).

### Step D — Web Research & Archival Media
For recognizable exhibits, historical artifacts, landmarks, or machines:
1. Run web research to verify technical specs, enrich the backstory, and add **2–3 genuinely interesting or lesser-known facts**.
2. Where historically relevant (WWII aircraft, armor, ships, historic buildings, classic machinery), search for a **public-domain or Wikimedia Commons archival photo** depicting the subject in its original era.
3. Download valid archival images to a temporary location, optimize them with `scripts/optimize_images.py` into `places/<place-slug>/archival/` (lowercase-hyphenated `.webp`, **without** `--blur-faces` so historical archival photos are never altered), and record `caption`, `year`, `source`, and `sourceUrl` in `data.json`.
4. If no reliable public-domain archival image is found, omit the `archival` field cleanly — never leave broken or unverified URLs.

### Step E — Write `data.json` & Append to `places/index.json`

#### `places/index.json` Schema
```json
{
  "places": [
    {
      "slug": "place-slug",
      "title": "Place Title",
      "location": "City, State / Country",
      "visitDate": "YYYY-MM-DD",
      "categories": ["Museums", "Aviation"],
      "summary": "One-to-two sentence overview shown on the home card.",
      "coverImage": "places/place-slug/photos/cover-shot.webp",
      "itemCount": 6,
      "photoCount": 18
    }
  ]
}
```

#### `places/<place-slug>/data.json` Schema
```json
{
  "slug": "place-slug",
  "title": "Place Title",
  "location": "City, State / Country",
  "visitDate": "YYYY-MM-DD",
  "visitDateDisplay": "Month DD, YYYY",
  "categories": ["Museums", "Aviation"],
  "summary": "Short hero overview of the place and visit.",
  "coverImage": "photos/cover-shot.webp",
  "items": [
    {
      "id": "object-slug",
      "title": "Object or Exhibit Name",
      "subtitle": "Short descriptor (e.g., WWII Fighter Aircraft)",
      "category": "Aircraft",
      "era": "1944",
      "photos": [
        {
          "src": "photos/object-front.webp",
          "alt": "Descriptive alt text",
          "caption": "Optional caption for this angle."
        }
      ],
      "specs": [
        { "label": "Spec Name", "value": "Spec Value" }
      ],
      "story": "Readable narrative blending info-board transcription and verified context.",
      "funFacts": [
        "Interesting lesser-known fact 1.",
        "Interesting lesser-known fact 2."
      ],
      "infoBoards": [
        {
          "src": "photos/object-plaque.webp",
          "alt": "Original info board for Object Name",
          "caption": "Exhibit plaque"
        }
      ],
      "archival": {
        "src": "archival/object-1944.webp",
        "caption": "Historical context caption.",
        "year": "1944",
        "source": "Wikimedia Commons (Public Domain)",
        "sourceUrl": "https://commons.wikimedia.org/wiki/File:..."
      }
    }
  ],
  "atmosphere": [
    {
      "src": "photos/venue-wide.webp",
      "alt": "Wide view of the venue",
      "caption": "General venue atmosphere."
    }
  ]
}
```

---

## 4. Verification & Handoff Checklist
Before finishing every run:
1. **Verify image paths:** Confirm every `src` and `coverImage` in `places/index.json` and `places/<place-slug>/data.json` resolves to an existing `.webp` file on disk with zero broken links.
2. **Verify JSON validity:** Parse `places/index.json` and `places/<place-slug>/data.json` to ensure valid JSON.
3. **Verify `.gitignore`:** Confirm `.gitignore` exists at the root and explicitly ignores `inbox/` (without running `git` CLI commands).
4. **Report concise summary to the user:**
   - Number of raw photos compressed via `uv`, original vs. compressed total size, and total size saved
   - Exact breakdown of how photos were grouped into entries (plus Atmosphere & Highlights) so misgrouped angles can be spotted quickly
   - **Skipped Photos:** List every excluded filename and the reason it was skipped (e.g., "No Photography" notice, restricted exhibit/area, or blurry duplicate)
   - **Face-Blurred Photos:** List which output photos had faces blurred (and how many faces) so they can be quickly spot-checked before committing in GitHub Desktop
   - Confirmation that the folder is ready to review, commit, and push in **GitHub Desktop**
