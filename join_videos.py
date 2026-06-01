#!/usr/bin/env python3
"""
Join multiple videos of different formats (MP4, MKV, etc.) into a single MP4.
- If all videos share the same codec and resolution: normalizes timestamps and remuxes (no re-encoding).
- Otherwise: re-encodes with H.264 + AAC, normalizing resolution and FPS across all inputs.
"""

import subprocess
import sys
import os
import json
import tempfile
from pathlib import Path


SUPPORTED_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".ts"}


# ─── Utilities ────────────────────────────────────────────────────────────────

def run(cmd: list, capture=True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=capture, text=True)


def check_ffmpeg():
    if run(["ffmpeg", "-version"]).returncode != 0:
        print("ERROR: ffmpeg is not installed.")
        print("  sudo apt install ffmpeg   (Ubuntu/Debian)")
        print("  brew install ffmpeg       (macOS)")
        sys.exit(1)


def file_mb(path: str) -> float:
    return os.path.getsize(path) / (1024 * 1024)


def probe(path: str) -> dict:
    r = run([
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_streams", "-show_format", path
    ])
    if r.returncode != 0:
        return {}
    return json.loads(r.stdout)


def get_stream(info: dict, codec_type: str) -> dict:
    for s in info.get("streams", []):
        if s.get("codec_type") == codec_type:
            return s
    return {}


def parse_fps(fps_str: str) -> float:
    """Parses '30000/1001' or '30' into a float."""
    try:
        if "/" in fps_str:
            a, b = fps_str.split("/")
            return round(int(a) / int(b), 3)
        return float(fps_str)
    except Exception:
        return 0.0


def video_info(path: str) -> dict:
    info = probe(path)
    v = get_stream(info, "video")
    a = get_stream(info, "audio")
    fps_raw = v.get("r_frame_rate") or v.get("avg_frame_rate", "0/1")
    return {
        "path": path,
        "v_codec": v.get("codec_name", ""),
        "a_codec": a.get("codec_name", ""),
        "width": v.get("width", 0),
        "height": v.get("height", 0),
        "fps": parse_fps(fps_raw),
        "fps_raw": fps_raw,
        "duration": float(info.get("format", {}).get("duration", 0)),
        "size_mb": file_mb(path),
        "has_audio": bool(a),
    }


def print_table(infos: list):
    print(f"\n{'#':<4} {'File':<35} {'Video':<8} {'Audio':<8} {'Resolution':<12} {'FPS':<7} {'MB':<6}")
    print("-" * 85)
    for i, v in enumerate(infos, 1):
        res = f"{v['width']}x{v['height']}"
        name = Path(v['path']).name[:34]
        print(f"{i:<4} {name:<35} {v['v_codec']:<8} {v['a_codec']:<8} {res:<12} {v['fps']:<7.2f} {v['size_mb']:<6.1f}")
    print()


# ─── Compatibility check ──────────────────────────────────────────────────────

def are_compatible(infos: list) -> tuple[bool, str]:
    """Returns (compatible, reason_if_not)."""
    first = infos[0]
    mp4_safe_video = {"h264", "hevc"}
    mp4_safe_audio = {"aac", "mp3", "ac3"}

    for v in infos:
        if v["v_codec"] not in mp4_safe_video:
            return False, f"video codec '{v['v_codec']}' is not MP4-compatible without re-encoding"
        if v["has_audio"] and v["a_codec"] not in mp4_safe_audio:
            return False, f"audio codec '{v['a_codec']}' is not MP4-compatible without re-encoding"
        if (v["width"], v["height"]) != (first["width"], first["height"]):
            return False, f"mismatched resolutions: {first['width']}x{first['height']} vs {v['width']}x{v['height']}"
        if abs(v["fps"] - first["fps"]) > 0.1:
            return False, f"mismatched FPS: {first['fps']} vs {v['fps']}"

    return True, ""


# ─── Strategy 1: concat demuxer (no re-encoding) ─────────────────────────────

def normalize_timestamps(path: str, tmp_dir: str, idx: int) -> str | None:
    """
    Remuxes a file to a temp MP4 resetting all timestamps to zero.
    MKV and MP4 files use different timebases; skipping this step causes
    'Non-monotonous DTS' warnings and silently drops packets from some inputs.
    """
    out = os.path.join(tmp_dir, f"part_{idx:04d}.mp4")
    cmd = [
        "ffmpeg", "-y", "-i", path,
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        "-movflags", "+faststart",
        out
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return out if r.returncode == 0 else None


def join_copy(infos: list, output: str) -> bool:
    """
    Joins videos without re-encoding in two steps:
    1. Normalize timestamps of each file into a temp MP4.
    2. Concatenate the normalized files with the concat demuxer.
    """
    print("  Mode: concat without re-encoding (normalizing timestamps first)")
    with tempfile.TemporaryDirectory() as tmp_dir:
        normalized = []
        for i, v in enumerate(infos):
            name = Path(v["path"]).name
            print(f"    [{i+1}/{len(infos)}] Normalizing {name}...")
            tmp = normalize_timestamps(v["path"], tmp_dir, i)
            if tmp is None:
                print(f"    Failed to normalize {name}, aborting copy mode.")
                return False
            normalized.append(tmp)

        list_file = os.path.join(tmp_dir, "filelist.txt")
        with open(list_file, "w") as f:
            for p in normalized:
                safe = p.replace("'", "'\\''")
                f.write(f"file '{safe}'\n")

        cmd = [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0",
            "-i", list_file,
            "-c", "copy",
            "-movflags", "+faststart",
            output
        ]
        result = subprocess.run(cmd, capture_output=False, text=True)
        return result.returncode == 0


# ─── Strategy 2: filter_complex (re-encode, normalize everything) ─────────────

def choose_target_resolution(infos: list, res_override: str = None) -> tuple[int, int]:
    """Uses the highest resolution among inputs, or a user-specified one."""
    if res_override:
        w, h = res_override.lower().split("x")
        return int(w), int(h)
    sorted_by_res = sorted(infos, key=lambda v: v["width"] * v["height"], reverse=True)
    return sorted_by_res[0]["width"], sorted_by_res[0]["height"]


def choose_target_fps(infos: list) -> float:
    """Uses the highest FPS among inputs."""
    return max(v["fps"] for v in infos)


def join_reencode(infos: list, output: str, crf: int = 22, res_override: str = None) -> bool:
    """Joins videos using filter_complex, normalizing resolution and FPS."""
    tw, th = choose_target_resolution(infos, res_override)
    tfps = choose_target_fps(infos)

    # H.264 requires even dimensions
    tw = tw if tw % 2 == 0 else tw - 1
    th = th if th % 2 == 0 else th - 1

    print(f"  Mode: re-encode  |  Target resolution: {tw}x{th}  |  FPS: {tfps}  |  CRF: {crf}")

    n = len(infos)
    has_audio = any(v["has_audio"] for v in infos)

    inputs = []
    for v in infos:
        inputs += ["-i", v["path"]]

    filter_parts = []
    v_labels = []
    a_labels = []

    for i, v in enumerate(infos):
        vf = (
            f"[{i}:v]"
            f"scale={tw}:{th}:force_original_aspect_ratio=decrease,"
            f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:black,"
            f"fps={tfps},"
            f"setsar=1"
            f"[v{i}]"
        )
        filter_parts.append(vf)
        v_labels.append(f"[v{i}]")

        if has_audio:
            if v["has_audio"]:
                filter_parts.append(f"[{i}:a]aresample=44100[a{i}]")
            else:
                # Generate silence for inputs that have no audio track
                filter_parts.append(
                    f"aevalsrc=0:c=stereo:r=44100:d={v['duration']:.3f}[a{i}]"
                )
            a_labels.append(f"[a{i}]")

    concat_input = "".join(v_labels) + "".join(a_labels)
    n_audio = 1 if has_audio else 0
    filter_parts.append(f"{concat_input}concat=n={n}:v=1:a={n_audio}[outv]{'[outa]' if has_audio else ''}")

    filter_complex = ";".join(filter_parts)

    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", filter_complex,
        "-map", "[outv]",
    ]
    if has_audio:
        cmd += ["-map", "[outa]"]
    cmd += [
        "-c:v", "libx264",
        "-crf", str(crf),
        "-preset", "medium",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        output
    ]

    result = run(cmd, capture=False)
    return result.returncode == 0


# ─── Main ─────────────────────────────────────────────────────────────────────

def join_videos(
    files: list[str],
    output: str,
    force_reencode: bool = False,
    crf: int = 22,
    res_override: str = None,
):
    valid = []
    for f in files:
        p = Path(f)
        if not p.is_file():
            print(f"[SKIP] Not found: {f}")
            continue
        if p.suffix.lower() not in SUPPORTED_EXTS:
            print(f"[SKIP] Unsupported format: {f}")
            continue
        valid.append(str(p.resolve()))

    if len(valid) < 2:
        print("At least 2 valid video files are required.")
        sys.exit(1)

    print(f"\nAnalyzing {len(valid)} video(s)...")
    infos = [video_info(f) for f in valid]
    print_table(infos)

    total_input_mb = sum(v["size_mb"] for v in infos)
    print(f"Total input size: {total_input_mb:.1f} MB")

    os.makedirs(Path(output).parent, exist_ok=True)

    compatible, reason = are_compatible(infos)

    if not force_reencode and compatible:
        print(f"\nAll videos are compatible -> joining without re-encoding")
        success = join_copy(infos, output)
        if not success:
            print("  Direct concat failed, falling back to re-encoding...")
            success = join_reencode(infos, output, crf, res_override)
    else:
        if not compatible:
            print(f"\nIncompatible videos ({reason})")
        print("Re-encoding and normalizing...")
        success = join_reencode(infos, output, crf, res_override)

    if success and os.path.exists(output):
        out_mb = file_mb(output)
        ratio = (out_mb / total_input_mb) * 100

        total_input_dur = sum(v["duration"] for v in infos)
        out_info = probe(output)
        out_dur = float(out_info.get("format", {}).get("duration", 0))
        dur_ratio = (out_dur / total_input_dur * 100) if total_input_dur > 0 else 0

        print(f"\n[OK] Output file: {output}")
        print(f"     Input total:  {total_input_mb:.1f} MB  |  {total_input_dur/60:.1f} min")
        print(f"     Output:       {out_mb:.1f} MB ({ratio:.1f}%)  |  {out_dur/60:.1f} min ({dur_ratio:.0f}% of expected duration)")

        if dur_ratio < 90:
            print(f"\n  [WARNING] Output duration is only {dur_ratio:.0f}% of expected.")
            print(f"            Some segments may have been dropped. Try running with --reencode.")
    else:
        print("\n[ERROR] Join failed.")
        if os.path.exists(output):
            os.remove(output)
        sys.exit(1)


def collect_from_dir(directory: str) -> list[str]:
    """Returns all supported video files in a directory, sorted by filename."""
    files = sorted(
        p for p in Path(directory).iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS
    )
    return [str(f) for f in files]


def print_usage():
    print("""
Usage:
  python join_videos.py video1.mkv video2.mp4 video3.mkv -o output.mp4
  python join_videos.py /folder/with/videos/ -o output.mp4
  python join_videos.py v1.mkv v2.mp4 -o out.mp4 --reencode
  python join_videos.py v1.mkv v2.mp4 -o out.mp4 --crf 20
  python join_videos.py v1.mkv v2.mp4 -o out.mp4 --res 1920x1080

Options:
  -o <file>         Output file path (required)
  --reencode        Force re-encoding even if streams are compatible
  --crf <n>         CRF quality (0-51, default: 22)
                      18 = high quality, larger file
                      22 = balanced (default)
                      28 = smaller file, lower quality
  --res <WxH>       Output resolution (e.g. 1920x1080). Default: highest among inputs
""")


if __name__ == "__main__":
    check_ffmpeg()

    args = sys.argv[1:]

    if not args or args[0] in ("-h", "--help"):
        print_usage()
        sys.exit(0)

    output = None
    force_reencode = "--reencode" in args
    crf = 22
    res_override = None
    input_args = []

    i = 0
    while i < len(args):
        a = args[i]
        if a == "-o":
            i += 1
            output = args[i]
        elif a == "--crf":
            i += 1
            try:
                crf = int(args[i])
                if not (0 <= crf <= 51):
                    raise ValueError
            except (ValueError, IndexError):
                print("ERROR: --crf must be a number between 0 and 51")
                sys.exit(1)
        elif a == "--res":
            i += 1
            res_override = args[i]
        elif a == "--reencode":
            pass
        else:
            input_args.append(a)
        i += 1

    if not output:
        print("ERROR: output file required. Use -o <file.mp4>")
        print_usage()
        sys.exit(1)

    if not input_args:
        print("ERROR: no input files provided.")
        print_usage()
        sys.exit(1)

    if len(input_args) == 1 and os.path.isdir(input_args[0]):
        files = collect_from_dir(input_args[0])
        if not files:
            print(f"No supported video files found in: {input_args[0]}")
            sys.exit(1)
        print(f"Directory: {input_args[0]}")
        print(f"Found {len(files)} video(s):")
        for f in files:
            print(f"  {Path(f).name}")
    else:
        files = input_args

    join_videos(files, output, force_reencode, crf, res_override)
