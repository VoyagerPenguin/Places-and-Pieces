# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pillow",
# ]
# ///
"""
Places & Pieces — Automated Image Optimizer

Reads EXIF capture dates, fixes EXIF orientation, strips all GPS/EXIF metadata
for privacy, resizes images to at most 1600px on the longest edge (never
upscaling), and converts them to crisp WebP files (quality 82-85).

Run via uv:
    uv run scripts/optimize_images.py --help
    uv run --with pillow scripts/optimize_images.py --help
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image, ImageOps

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


def optimize_image(
    src: Path,
    dst: Path,
    max_edge: int,
    quality: int,
) -> dict[str, Any]:
    """
    Transpose via EXIF orientation, strip all EXIF/GPS metadata, resize down to
    max_edge (never upscaling), and encode as WebP.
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
    }


def load_manifest(manifest_path: Path) -> dict[str, str]:
    """Load a JSON object mapping source filenames to target WebP filenames."""
    with manifest_path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("Manifest JSON must be an object mapping source filename -> target filename.")
    return {str(k): str(v) for k, v in data.items()}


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
            "target filenames (e.g., {\"IMG_001.JPG\": \"p51-mustang-front.webp\"})."
        ),
    )
    parser.add_argument(
        "--manifest-only",
        action="store_true",
        help="When --manifest is provided, only process files explicitly listed in the manifest.",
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

    manifest: dict[str, str] = {}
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

        if single_file_output:
            dst = args.output
        else:
            raw_target = manifest.get(src.name, src.name)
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

        res = optimize_image(src, dst, max_edge=args.max_edge, quality=args.quality)
        results.append(res)

    total_in = sum(r["input_bytes"] for r in results)
    total_out = sum(r["output_bytes"] for r in results)
    total_saved = total_in - total_out
    total_saved_pct = (total_saved / total_in * 100.0) if total_in > 0 else 0.0
    dates = sorted({r["date_only"] for r in results if r["date_only"]})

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
        for r in results:
            ow, oh = r["original_dimensions"]
            nw, nh = r["output_dimensions"]
            print(
                f"  - {r['source']} -> {r['output']} "
                f"({ow}x{oh} -> {nw}x{nh}, "
                f"{format_bytes(r['input_bytes'])} -> {format_bytes(r['output_bytes'])})"
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
