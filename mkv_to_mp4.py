#!/usr/bin/env python3
"""
MKV to MP4 converter.
- Attempts remux first (stream copy, near-instant, no size increase).
- Falls back to re-encoding with H.264 + AAC (CRF 22) if streams are incompatible.
"""

import subprocess
import sys
import os
import json
from pathlib import Path


def get_video_info(input_path: str) -> dict:
    cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_streams", "-show_format", input_path
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return {}
    return json.loads(result.stdout)


def is_mp4_compatible(info: dict) -> bool:
    """Returns True if all streams can be remuxed into MP4 without re-encoding."""
    streams = info.get("streams", [])
    compatible_video = {"h264", "hevc", "vp9"}
    compatible_audio = {"aac", "mp3", "ac3"}

    video_ok = False
    audio_ok = True  # No audio track is fine

    for stream in streams:
        codec_type = stream.get("codec_type")
        codec_name = stream.get("codec_name", "")

        if codec_type == "video":
            video_ok = codec_name in compatible_video
        elif codec_type == "audio":
            audio_ok = codec_name in compatible_audio

    return video_ok and audio_ok


def print_file_info(input_path: str, output_path: str):
    input_size = os.path.getsize(input_path) / (1024 * 1024)
    output_size = os.path.getsize(output_path) / (1024 * 1024)
    ratio = (output_size / input_size) * 100
    print(f"  Input:  {input_size:.1f} MB")
    print(f"  Output: {output_size:.1f} MB ({ratio:.1f}% of input)")


def convert_copy(input_path: str, output_path: str) -> bool:
    """Remux without re-encoding (instant, no quality loss, same file size)."""
    cmd = [
        "ffmpeg", "-y", "-i", input_path,
        "-c", "copy",
        "-movflags", "+faststart",
        output_path
    ]
    print("  Mode: remux (no re-encoding)")
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode == 0


def convert_reencode(input_path: str, output_path: str, crf: int = 22) -> bool:
    """Re-encode to H.264 + AAC preserving original resolution."""
    cmd = [
        "ffmpeg", "-y", "-i", input_path,
        "-c:v", "libx264",
        "-crf", str(crf),
        "-preset", "medium",
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",  # Ensures even dimensions required by H.264
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        output_path
    ]
    print(f"  Mode: re-encode (CRF {crf}, H.264 + AAC)")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  Error: {result.stderr[-500:]}")
    return result.returncode == 0


def convert(input_path: str, output_dir: str = None, force_reencode: bool = False, crf: int = 22):
    input_path = str(Path(input_path).resolve())

    if not os.path.isfile(input_path):
        print(f"[ERROR] File not found: {input_path}")
        return False

    if not input_path.lower().endswith(".mkv"):
        print(f"[SKIP] Not an MKV file: {input_path}")
        return False

    input_name = Path(input_path).stem
    out_dir = output_dir or str(Path(input_path).parent)
    output_path = os.path.join(out_dir, f"{input_name}.mp4")

    if os.path.exists(output_path):
        print(f"[SKIP] Already exists: {output_path}")
        return True

    print(f"\n[Converting] {Path(input_path).name}")

    info = get_video_info(input_path)
    streams = info.get("streams", [])
    for s in streams:
        if s.get("codec_type") == "video":
            w = s.get("width", "?")
            h = s.get("height", "?")
            codec = s.get("codec_name", "?")
            print(f"  Video: {codec} {w}x{h}")
        elif s.get("codec_type") == "audio":
            codec = s.get("codec_name", "?")
            print(f"  Audio: {codec}")

    os.makedirs(out_dir, exist_ok=True)

    # Try remux first — fastest path, no quality loss, no size increase
    success = False
    if not force_reencode and is_mp4_compatible(info):
        success = convert_copy(input_path, output_path)
        if not success:
            print("  Remux failed, falling back to re-encoding...")

    if not success:
        success = convert_reencode(input_path, output_path, crf=crf)

    if success:
        print_file_info(input_path, output_path)
        print(f"  [OK] -> {output_path}")
    else:
        print(f"  [ERROR] Conversion failed")
        if os.path.exists(output_path):
            os.remove(output_path)

    return success


def convert_directory(input_dir: str, output_dir: str = None, force_reencode: bool = False, crf: int = 22):
    mkv_files = list(Path(input_dir).rglob("*.mkv"))
    if not mkv_files:
        print(f"No MKV files found in: {input_dir}")
        return

    print(f"Found {len(mkv_files)} MKV file(s)")
    ok = 0
    for f in mkv_files:
        if convert(str(f), output_dir, force_reencode, crf):
            ok += 1

    print(f"\nDone: {ok}/{len(mkv_files)} converted successfully")


def check_ffmpeg():
    result = subprocess.run(["ffmpeg", "-version"], capture_output=True)
    if result.returncode != 0:
        print("ERROR: ffmpeg is not installed.")
        print("  sudo apt install ffmpeg   (Ubuntu/Debian)")
        print("  brew install ffmpeg       (macOS)")
        sys.exit(1)


def print_usage():
    print("""
Usage:
  python mkv_to_mp4.py <file.mkv>
  python mkv_to_mp4.py <file.mkv> -o <output_directory>
  python mkv_to_mp4.py <directory/>         Convert all MKV files in a folder
  python mkv_to_mp4.py <file.mkv> --reencode
  python mkv_to_mp4.py <file.mkv> --crf 20

Options:
  -o <dir>       Output directory (default: same as input)
  --reencode     Force re-encoding even if streams are already compatible
  --crf <n>      CRF quality for re-encoding (0-51, default: 22)
                   18 = high quality, larger file
                   22 = balanced (default)
                   28 = smaller file, lower quality
""")


if __name__ == "__main__":
    check_ffmpeg()

    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print_usage()
        sys.exit(0)

    input_target = sys.argv[1]
    output_dir = None
    force_reencode = "--reencode" in sys.argv
    crf = 22

    if "-o" in sys.argv:
        idx = sys.argv.index("-o")
        output_dir = sys.argv[idx + 1]

    if "--crf" in sys.argv:
        idx = sys.argv.index("--crf")
        try:
            crf = int(sys.argv[idx + 1])
            if not (0 <= crf <= 51):
                raise ValueError
        except (ValueError, IndexError):
            print("ERROR: --crf must be a number between 0 and 51")
            sys.exit(1)

    if os.path.isdir(input_target):
        convert_directory(input_target, output_dir, force_reencode, crf)
    else:
        convert(input_target, output_dir, force_reencode, crf)
