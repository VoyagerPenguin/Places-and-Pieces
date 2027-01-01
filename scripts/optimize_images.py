# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pillow",
#     "opencv-python-headless",
# ]
# ///
"""
Places & Pieces — Automated Image Optimizer

Reads EXIF capture dates, fixes EXIF orientation, strips all GPS/EXIF metadata
for privacy, optionally blurs detected faces of real people (via --blur-faces
or per-image manifest settings), resizes images to at most 1600px on the
longest edge (never upscaling), and converts them to crisp WebP files
(quality 82-85).

Run via uv:
    uv run scripts/optimize_images.py --help
    uv run --with pillow --with opencv-python-headless scripts/optimize_images.py --help
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image, ImageOps

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")

try:
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover - resolved automatically via PEP 723 / uv
    cv2 = None
    np = None

SUPPORTED_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
}

EXIF_IFD_TAG = 0x8769
TAG_DATETIME_ORIGINAL = 36867
TAG_DATETIME_DIGITIZED = 36868
TAG_DATETIME = 306


def slugify_stem(name: str) -> str:
    """Convert an arbitrary filename stem into a clean lowercase-hyphenated slug."""
    stem = Path(name).stem.lower()
    stem = re.sub(r"[^a-z0-9]+", "-", stem)
    stem = re.sub(r"-{2,}", "-", stem).strip("-")
    return stem or "photo"


def normalize_target_filename(name: str) -> str:
    """Ensure target filename is lowercase-hyphenated and ends with .webp."""
    return f"{slugify_stem(name)}.webp"


def parse_exif_date(raw_value: Any) -> str | None:
    """Parse EXIF timestamp string ('YYYY:MM:DD HH:MM:SS') into ISO-8601."""
    if not raw_value:
        return None
    text = str(raw_value).strip().rstrip("\x00")
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d"):
        try:
            dt = datetime.strptime(text[:19], fmt)
            return dt.strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            continue
    return None


def extract_exif_date_taken(img: Image.Image) -> str | None:
    """Extract original capture timestamp from EXIF before metadata is stripped."""
    try:
        exif = img.getexif()
    except Exception:
        return None

    if not exif:
        return None

    # Check EXIF Sub-IFD first (where DateTimeOriginal usually resides)
    try:
        sub_ifd = exif.get_ifd(EXIF_IFD_TAG)
    except Exception:
        sub_ifd = {}

    candidates = [
        sub_ifd.get(TAG_DATETIME_ORIGINAL),
        sub_ifd.get(TAG_DATETIME_DIGITIZED),
        exif.get(TAG_DATETIME_ORIGINAL),
        exif.get(TAG_DATETIME_DIGITIZED),
        exif.get(TAG_DATETIME),
    ]
    for candidate in candidates:
        parsed = parse_exif_date(candidate)
        if parsed:
            return parsed
    return None


def has_gps_metadata(img: Image.Image) -> bool:
    """Check whether source image contains GPS EXIF tags."""
    try:
        exif = img.getexif()
        if not exif:
            return False
        gps_ifd = exif.get_ifd(ExifTags.IFD.GPSInfo)
        return bool(gps_ifd)
    except Exception:
        return False


def format_bytes(num_bytes: int) -> str:
    """Return a human-readable byte size string."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if abs(size) < 1024.0 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{num_bytes} B"


def collect_images(input_path: Path) -> list[Path]:
    """Gather supported image files from a single file or directory."""
    if input_path.is_file():
        return [input_path]
    if not input_path.is_dir():
        raise FileNotFoundError(f"Input path does not exist: {input_path}")

    files = [
        p
        for p in sorted(input_path.iterdir(), key=lambda x: x.name.lower())
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    return files


def scan_image(src: Path) -> dict[str, Any]:
    """Inspect a single image without modifying or writing files."""
    input_bytes = src.stat().st_size
    with Image.open(src) as raw_img:
        date_taken = extract_exif_date_taken(raw_img)
        had_gps = has_gps_metadata(raw_img)
        oriented = ImageOps.exif_transpose(raw_img)
        width, height = oriented.size

    return {
        "source": src.name,
        "source_path": str(src),
        "input_bytes": input_bytes,
        "width": width,
        "height": height,
        "date_taken": date_taken,
        "date_only": date_taken[:10] if date_taken else None,
        "had_gps": had_gps,
    }


def _merge_boxes(boxes: list[tuple[int, int, int, int]], iou_thresh: float = 0.25) -> list[tuple[int, int, int, int]]:
    """Merge overlapping or nested (x, y, w, h) face detections into unique regions."""
    if not boxes:
        return []
    # Sort largest area first so secondary/partial detections merge cleanly into primary ones
    sorted_boxes = sorted(boxes, key=lambda b: b[2] * b[3], reverse=True)
    merged: list[tuple[int, int, int, int]] = []

    for bx, by, bw, bh in sorted_boxes:
        bx2, by2 = bx + bw, by + bh
        b_area = max(1, bw * bh)
        matched = False
        for i, (mx, my, mw, mh) in enumerate(merged):
            mx2, my2 = mx + mw, my + mh
            ix1, iy1 = max(bx, mx), max(by, my)
            ix2, iy2 = min(bx2, mx2), min(by2, my2)
            iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
            inter = iw * ih
            if inter <= 0:
                continue
            m_area = max(1, mw * mh)
            union = b_area + m_area - inter
            iou = inter / union
            contain = inter / min(b_area, m_area)
            if iou >= iou_thresh or contain >= 0.55:
                nx1, ny1 = min(bx, mx), min(by, my)
                nx2, ny2 = max(bx2, mx2), max(by2, my2)
                merged[i] = (nx1, ny1, nx2 - nx1, ny2 - ny1)
                matched = True
                break
        if not matched:
            merged.append((bx, by, bw, bh))
    return merged


YUNET_MODEL_NAME = "face_detection_yunet_2023mar.onnx"
YUNET_MODEL_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_detection_yunet/face_detection_yunet_2023mar.onnx"
)
YUNET_CACHE_PATH = Path.home() / ".cache" / "places-and-pieces" / YUNET_MODEL_NAME


def _ensure_yunet_model() -> Path | None:
    """Return local path to OpenCV's official YuNet ONNX face detector, caching it outside the repo."""
    if YUNET_CACHE_PATH.is_file() and YUNET_CACHE_PATH.stat().st_size > 100_000:
        return YUNET_CACHE_PATH
    try:
        YUNET_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = YUNET_CACHE_PATH.with_suffix(".onnx.tmp")
        req = urllib.request.Request(
            YUNET_MODEL_URL,
            headers={"User-Agent": "PlacesAndPiecesOptimizer/1.0"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            tmp_path.write_bytes(resp.read())
        if tmp_path.stat().st_size > 100_000:
            tmp_path.replace(YUNET_CACHE_PATH)
            return YUNET_CACHE_PATH
        tmp_path.unlink(missing_ok=True)
    except Exception:
        return None
    return None


def _detect_faces_yunet(rgb_image: Any, score_threshold: float = 0.65) -> list[tuple[int, int, int, int]]:
    """Detect faces using OpenCV's built-in YuNet neural face detector (OpenCV 4.5.4+ and 5.x)."""
    if not hasattr(cv2, "FaceDetectorYN"):
        return []
    model_path = _ensure_yunet_model()
    if model_path is None:
        return []

    bgr = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2BGR)
    img_h, img_w = bgr.shape[:2]
    detector = cv2.FaceDetectorYN.create(
        str(model_path),
        "",
        (img_w, img_h),
        score_threshold=score_threshold,
        nms_threshold=0.3,
        top_k=500,
    )
    _, faces = detector.detect(bgr)
    if faces is None or len(faces) == 0:
        return []

    boxes: list[tuple[int, int, int, int]] = []
    for face in faces:
        x, y, w, h = (int(round(float(v))) for v in face[:4])
        x = max(0, x)
        y = max(0, y)
        w = min(img_w - x, w)
        h = min(img_h - y, h)
        if w >= 12 and h >= 12:
            boxes.append((x, y, w, h))
    return _merge_boxes(boxes)


def _detect_faces_haar(rgb_image: Any) -> list[tuple[int, int, int, int]]:
    """Fallback Haar-cascade detector for OpenCV 4.x environments when offline."""
    if not hasattr(cv2, "CascadeClassifier"):
        return []
    cascade_dir = Path(cv2.data.haarcascades)
    frontal_cascades = []
    for name in ("haarcascade_frontalface_default.xml", "haarcascade_frontalface_alt2.xml"):
        path = cascade_dir / name
        if path.is_file():
            c = cv2.CascadeClassifier(str(path))
            if not c.empty():
                frontal_cascades.append(c)

    profile_path = cascade_dir / "haarcascade_profileface.xml"
    profile_cascade = (
        cv2.CascadeClassifier(str(profile_path)) if profile_path.is_file() else None
    )
    if profile_cascade is not None and profile_cascade.empty():
        profile_cascade = None

    gray = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2GRAY)
    gray = cv2.equalizeHist(gray)
    img_h, img_w = gray.shape[:2]
    min_dim = max(24, int(min(img_w, img_h) * 0.02))
    raw_boxes: list[tuple[int, int, int, int]] = []

    for cascade in frontal_cascades:
        found = cascade.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=(min_dim, min_dim),
        )
        for x, y, w, h in found:
            raw_boxes.append((int(x), int(y), int(w), int(h)))

    if profile_cascade is not None:
        for flipped in (False, True):
            probe = cv2.flip(gray, 1) if flipped else gray
            found = profile_cascade.detectMultiScale(
                probe,
                scaleFactor=1.1,
                minNeighbors=6,
                minSize=(min_dim, min_dim),
            )
            for x, y, w, h in found:
                fx = (img_w - int(x) - int(w)) if flipped else int(x)
                raw_boxes.append((fx, int(y), int(w), int(h)))

    return _merge_boxes(raw_boxes)


def detect_faces(rgb_image: Any) -> list[tuple[int, int, int, int]]:
    """Detect faces in an RGB numpy array via YuNet (OpenCV 4.5+/5.x), with OpenCV 4.x Haar fallback."""
    if cv2 is None:
        raise RuntimeError(
            "opencv-python-headless is required for --blur-faces. "
            "Run via `uv run scripts/optimize_images.py` or add `--with opencv-python-headless`."
        )
    if hasattr(cv2, "FaceDetectorYN"):
        model_path = _ensure_yunet_model()
        if model_path is not None:
            return _detect_faces_yunet(rgb_image)
    if hasattr(cv2, "CascadeClassifier"):
        return _detect_faces_haar(rgb_image)
    raise RuntimeError(
        f"Face detection model not available offline ({YUNET_CACHE_PATH}). "
        "Run once with network access to cache OpenCV's YuNet ONNX model, "
        "or supply explicit 'face_boxes' in the manifest."
    )


def normalize_manual_boxes(
    manual_boxes: list[list[float]] | None,
    img_w: int,
    img_h: int,
) -> list[tuple[int, int, int, int]]:
    """Convert optional manifest face_boxes ([x, y, w, h] in 0..1 normalized or pixels) to pixel boxes."""
    if not manual_boxes:
        return []
    result: list[tuple[int, int, int, int]] = []
    for box in manual_boxes:
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        x, y, w, h = (float(v) for v in box)
        # Treat all values <= 1.0 as normalized coordinates relative to image dimensions
        if max(x, y, w, h) <= 1.0:
            x, y, w, h = x * img_w, y * img_h, w * img_w, h * img_h
        x1 = max(0, int(round(x)))
        y1 = max(0, int(round(y)))
        bw = max(1, min(img_w - x1, int(round(w))))
        bh = max(1, min(img_h - y1, int(round(h))))
        if bw > 0 and bh > 0:
            result.append((x1, y1, bw, bh))
    return result


def apply_face_blur(
    img: Image.Image,
    auto_detect: bool = True,
    manual_boxes: list[list[float]] | None = None,
) -> tuple[Image.Image, int]:
    """
    Detect faces (when auto_detect=True) and/or include manual_boxes, then apply
    a clean feathered elliptical Gaussian blur to each region. Returns
    (processed_image, faces_blurred).
    """
    if cv2 is None or np is None:
        raise RuntimeError(
            "opencv-python-headless is required for face blurring. "
            "Run via `uv run scripts/optimize_images.py` or add `--with opencv-python-headless`."
        )

    has_alpha = img.mode == "RGBA"
    rgb_img = img.convert("RGB")
    arr = np.array(rgb_img)
    img_h, img_w = arr.shape[:2]

    detected = detect_faces(arr) if auto_detect else []
    manual = normalize_manual_boxes(manual_boxes, img_w, img_h)
    boxes = _merge_boxes(detected + manual)
    if not boxes:
        return img, 0

    output = arr.copy()
    for x, y, w, h in boxes:
        # Pad slightly so chin/forehead/hairline are cleanly covered
        pad_x = int(w * 0.14)
        pad_y = int(h * 0.18)
        x1 = max(0, x - pad_x)
        y1 = max(0, y - pad_y)
        x2 = min(img_w, x + w + pad_x)
        y2 = min(img_h, y + h + pad_y)

        roi = output[y1:y2, x1:x2]
        roi_h, roi_w = roi.shape[:2]
        if roi_w < 4 or roi_h < 4:
            continue

        # Strong odd Gaussian kernel scaled to face size for thorough anonymization
        k = max(31, int(max(roi_w, roi_h) * 0.45) | 1)
        if k % 2 == 0:
            k += 1
        blurred_roi = cv2.GaussianBlur(roi, (k, k), 0)
        blurred_roi = cv2.GaussianBlur(blurred_roi, (k, k), 0)

        # Feathered elliptical mask so blurred regions blend cleanly
        mask = np.zeros((roi_h, roi_w), dtype=np.float32)
        center = (roi_w // 2, roi_h // 2)
        axes = (max(1, int(roi_w * 0.46)), max(1, int(roi_h * 0.48)))
        cv2.ellipse(mask, center, axes, 0, 0, 360, 1.0, -1)
        feather = max(7, int(min(roi_w, roi_h) * 0.18) | 1)
        mask = cv2.GaussianBlur(mask, (feather, feather), 0)
        mask_3c = mask[:, :, None]

        blended = (blurred_roi.astype(np.float32) * mask_3c + roi.astype(np.float32) * (1.0 - mask_3c))
        output[y1:y2, x1:x2] = np.clip(blended, 0, 255).astype(np.uint8)

    result_img = Image.fromarray(output, mode="RGB")
    if has_alpha:
        result_img = result_img.convert("RGBA")
        result_img.putalpha(img.getchannel("A"))
    return result_img, len(boxes)


def optimize_image(
    src: Path,
    dst: Path,
    max_edge: int,
    quality: int,
    blur_faces: bool = False,
    face_boxes: list[list[float]] | None = None,
) -> dict[str, Any]:
    """
    Transpose via EXIF orientation, strip all EXIF/GPS metadata, resize down to
    max_edge (never upscaling), optionally blur detected faces, and encode as WebP.
    """
    input_bytes = src.stat().st_size

    with Image.open(src) as raw_img:
        date_taken = extract_exif_date_taken(raw_img)
        had_gps = has_gps_metadata(raw_img)

        img = ImageOps.exif_transpose(raw_img)
        orig_w, orig_h = img.size

        # Convert color mode cleanly for WebP while discarding ancillary metadata
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            clean_img = img.convert("RGBA")
        else:
            clean_img = img.convert("RGB")

        # Resize only if larger than max_edge (never upscale)
        if max(orig_w, orig_h) > max_edge:
            clean_img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)

        out_w, out_h = clean_img.size

        faces_blurred = 0
        if blur_faces or face_boxes:
            clean_img, faces_blurred = apply_face_blur(
                clean_img,
                auto_detect=blur_faces,
                manual_boxes=face_boxes,
            )

        # Copy raw pixel bytes into a fresh Image instance so zero EXIF/GPS/XMP persists
        stripped = Image.frombytes(clean_img.mode, clean_img.size, clean_img.tobytes())

        dst.parent.mkdir(parents=True, exist_ok=True)
        stripped.save(
            dst,
            format="WEBP",
            quality=quality,
            method=6,
        )

    output_bytes = dst.stat().st_size
    saved_bytes = input_bytes - output_bytes
    saved_pct = (saved_bytes / input_bytes * 100.0) if input_bytes > 0 else 0.0

    return {
        "source": src.name,
        "output": dst.name,
        "output_path": str(dst),
        "original_dimensions": [orig_w, orig_h],
        "output_dimensions": [out_w, out_h],
        "input_bytes": input_bytes,
        "output_bytes": output_bytes,
        "saved_bytes": saved_bytes,
        "saved_percent": round(saved_pct, 1),
        "date_taken": date_taken,
        "date_only": date_taken[:10] if date_taken else None,
        "gps_stripped": had_gps,
        "blur_faces_enabled": bool(blur_faces or face_boxes),
        "faces_blurred": faces_blurred,
    }


def load_manifest(manifest_path: Path) -> dict[str, dict[str, Any]]:
    """
    Load a JSON object mapping source filenames to either:
      - a target filename string: {"IMG_001.JPG": "p51-mustang-front.webp"}
      - or an options object:
        {"IMG_002.JPG": {"output": "hangar-wide.webp", "blur_faces": true}}
        (optional "face_boxes": [[x, y, w, h], ...] for manual regions)
    """
    with manifest_path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("Manifest JSON must be an object mapping source filename -> target filename or options object.")

    normalized: dict[str, dict[str, Any]] = {}
    for k, v in data.items():
        key = str(k)
        if isinstance(v, str):
            normalized[key] = {"output": v, "blur_faces": None, "face_boxes": None}
        elif isinstance(v, dict):
            output_name = v.get("output") or v.get("target") or key
            blur_val = v.get("blur_faces")
            if blur_val is not None and not isinstance(blur_val, bool):
                raise ValueError(f"Manifest entry for {key}: 'blur_faces' must be a boolean.")
            face_boxes = v.get("face_boxes")
            if face_boxes is not None and not isinstance(face_boxes, list):
                raise ValueError(f"Manifest entry for {key}: 'face_boxes' must be a list of [x, y, w, h] boxes.")
            normalized[key] = {
                "output": str(output_name),
                "blur_faces": blur_val,
                "face_boxes": face_boxes,
            }
        else:
            raise ValueError(f"Manifest entry for {key} must be a string or an object.")
    return normalized


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="optimize_images.py",
        description=(
            "Optimize raw travel photos for Places & Pieces: reads EXIF dates, "
            "fixes orientation, strips GPS/EXIF metadata, resizes to <=1600px "
            "without upscaling, and saves crisp WebP files."
        ),
    )
    parser.add_argument(
        "-i",
        "--input",
        required=True,
        type=Path,
        help="Path to a single raw image file or a folder inside inbox/.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help=(
            "Output directory (e.g., places/<slug>/photos) or output .webp file "
            "(when --input is a single file). Required unless --scan-only is set."
        ),
    )
    parser.add_argument(
        "-m",
        "--manifest",
        type=Path,
        help=(
            "Optional JSON file mapping raw filenames to descriptive lowercase-hyphenated "
            "target filenames or per-image options objects "
            "(e.g., {\"IMG_001.JPG\": \"p51-mustang-front.webp\", "
            "\"IMG_002.JPG\": {\"output\": \"hangar-wide.webp\", \"blur_faces\": true}})."
        ),
    )
    parser.add_argument(
        "--manifest-only",
        action="store_true",
        help="When --manifest is provided, only process files explicitly listed in the manifest.",
    )
    parser.add_argument(
        "--blur-faces",
        action="store_true",
        help=(
            "Apply Gaussian blur to detected faces before saving WebP output. "
            "Per-image manifest entries with '\"blur_faces\": true/false' override this flag."
        ),
    )
    parser.add_argument(
        "--max-edge",
        type=int,
        default=1600,
        help="Maximum pixel length on the longest edge (default: 1600; never upscales).",
    )
    parser.add_argument(
        "--quality",
        type=int,
        default=84,
        help="WebP encoding quality from 1 to 100 (default: 84, recommended 82-85).",
    )
    parser.add_argument(
        "--scan-only",
        action="store_true",
        help="Inspect input images and EXIF dates without writing any output files.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit a structured JSON summary to stdout.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not (1 <= args.quality <= 100):
        parser.error("--quality must be between 1 and 100.")
    if args.max_edge < 64:
        parser.error("--max-edge must be at least 64 pixels.")
    if not args.scan_only and not args.output:
        parser.error("--output is required unless --scan-only is specified.")

    try:
        images = collect_images(args.input)
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if not images:
        print(f"No supported images found in {args.input}", file=sys.stderr)
        return 1

    manifest: dict[str, dict[str, Any]] = {}
    if args.manifest:
        try:
            manifest = load_manifest(args.manifest)
        except Exception as exc:
            print(f"Error reading manifest {args.manifest}: {exc}", file=sys.stderr)
            return 1

    if args.scan_only:
        records = [scan_image(p) for p in images]
        dates = sorted({r["date_only"] for r in records if r["date_only"]})
        total_bytes = sum(r["input_bytes"] for r in records)
        report = {
            "mode": "scan",
            "input": str(args.input),
            "count": len(records),
            "total_input_bytes": total_bytes,
            "detected_dates": dates,
            "earliest_date": dates[0] if dates else None,
            "latest_date": dates[-1] if dates else None,
            "files": records,
        }
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"Scanned {len(records)} image(s) ({format_bytes(total_bytes)})")
            if dates:
                print(f"Detected EXIF date(s): {', '.join(dates)}")
            for rec in records:
                gps_flag = " [GPS]" if rec["had_gps"] else ""
                dt = rec["date_taken"] or "no EXIF date"
                print(
                    f"  - {rec['source']}: {rec['width']}x{rec['height']}, "
                    f"{format_bytes(rec['input_bytes'])}, {dt}{gps_flag}"
                )
        return 0

    results: list[dict[str, Any]] = []
    used_names: set[str] = set()
    single_file_output = args.input.is_file() and args.output.suffix.lower() == ".webp"

    for src in images:
        if manifest and args.manifest_only and src.name not in manifest:
            continue

        entry = manifest.get(src.name)
        entry_blur = entry["blur_faces"] if entry is not None else None
        should_blur = args.blur_faces if entry_blur is None else entry_blur
        face_boxes = entry["face_boxes"] if entry is not None else None

        if single_file_output:
            dst = args.output
        else:
            raw_target = entry["output"] if entry is not None else src.name
            target_name = normalize_target_filename(raw_target)
            # Avoid accidental filename collisions inside the same run
            if target_name in used_names:
                stem = Path(target_name).stem
                counter = 2
                while f"{stem}-{counter}.webp" in used_names:
                    counter += 1
                target_name = f"{stem}-{counter}.webp"
            used_names.add(target_name)
            dst = args.output / target_name

        res = optimize_image(
            src,
            dst,
            max_edge=args.max_edge,
            quality=args.quality,
            blur_faces=should_blur,
            face_boxes=face_boxes,
        )
        results.append(res)

    total_in = sum(r["input_bytes"] for r in results)
    total_out = sum(r["output_bytes"] for r in results)
    total_saved = total_in - total_out
    total_saved_pct = (total_saved / total_in * 100.0) if total_in > 0 else 0.0
    dates = sorted({r["date_only"] for r in results if r["date_only"]})
    total_faces_blurred = sum(r["faces_blurred"] for r in results)
    blurred_files = [
        {"source": r["source"], "output": r["output"], "faces_blurred": r["faces_blurred"]}
        for r in results
        if r["faces_blurred"] > 0
    ]

    summary = {
        "mode": "optimize",
        "count": len(results),
        "total_input_bytes": total_in,
        "total_output_bytes": total_out,
        "total_saved_bytes": total_saved,
        "total_saved_percent": round(total_saved_pct, 1),
        "detected_dates": dates,
        "earliest_date": dates[0] if dates else None,
        "latest_date": dates[-1] if dates else None,
        "faces_blurred_count": total_faces_blurred,
        "blurred_files": blurred_files,
        "files": results,
    }

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(
            f"Optimized {len(results)} image(s): "
            f"{format_bytes(total_in)} -> {format_bytes(total_out)} "
            f"(saved {format_bytes(total_saved)}, {total_saved_pct:.1f}%)"
        )
        if dates:
            print(f"Detected EXIF visit date(s): {', '.join(dates)}")
        if blurred_files:
            print(
                f"Blurred {total_faces_blurred} face(s) across {len(blurred_files)} image(s): "
                + ", ".join(f"{b['output']} ({b['faces_blurred']})" for b in blurred_files)
            )
        for r in results:
            ow, oh = r["original_dimensions"]
            nw, nh = r["output_dimensions"]
            blur_note = f", {r['faces_blurred']} face(s) blurred" if r["faces_blurred"] else ""
            print(
                f"  - {r['source']} -> {r['output']} "
                f"({ow}x{oh} -> {nw}x{nh}, "
                f"{format_bytes(r['input_bytes'])} -> {format_bytes(r['output_bytes'])}{blur_note})"
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
