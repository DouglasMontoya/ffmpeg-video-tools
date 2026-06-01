# ffmpeg-video-tools

A collection of Python scripts for converting and joining videos using FFmpeg. Designed to be fast, simple, and size-efficient — remuxing streams when possible instead of re-encoding.

## Features

- **`mkv_to_mp4.py`** — Convert MKV files to MP4, preserving resolution and quality
- **`join_videos.py`** — Merge multiple videos (MP4, MKV, and others) into a single MP4

Both scripts are smart about re-encoding: if the video streams are already compatible with the output format, they just **remux** (change the container without touching the data), which is near-instant and produces no quality loss or size increase.

---

## Requirements

- Python 3.10 or higher
- FFmpeg (must be available in your system PATH)

### Installing FFmpeg

**Ubuntu / Debian:**
```bash
sudo apt install ffmpeg
```

**macOS (Homebrew):**
```bash
brew install ffmpeg
```

**Windows:**
Download from [https://ffmpeg.org/download.html](https://ffmpeg.org/download.html) and add the `bin/` folder to your PATH.

---

## Installation

Clone the repository:

```bash
git clone https://github.com/YOUR_USERNAME/ffmpeg-video-tools.git
cd ffmpeg-video-tools
```

No additional Python packages are required — only the standard library.

---

## Usage

### `mkv_to_mp4.py` — Convert MKV to MP4

```bash
# Convert a single file
python mkv_to_mp4.py video.mkv

# Convert and save to a specific directory
python mkv_to_mp4.py video.mkv -o /path/to/output/

# Convert all MKV files in a folder
python mkv_to_mp4.py /folder/with/videos/

# Force re-encoding (even if streams are compatible)
python mkv_to_mp4.py video.mkv --reencode

# Set encoding quality (CRF value)
python mkv_to_mp4.py video.mkv --crf 20
```

**Options:**

| Option | Description |
|--------|-------------|
| `-o <dir>` | Output directory (default: same as input file) |
| `--reencode` | Force re-encoding even if streams are already compatible |
| `--crf <n>` | CRF quality for re-encoding: `18` = high quality, `22` = balanced (default), `28` = smaller size |

**How it works:**

| Source codec | Strategy | Speed | Output size |
|---|---|---|---|
| H.264 or HEVC + AAC/MP3 | Remux only (no re-encode) | Near-instant | Same as input |
| Any other codec | Re-encode to H.264 + AAC | Slower | Depends on CRF |

---

### `join_videos.py` — Join multiple videos into one

```bash
# Join specific files (in the order listed)
python join_videos.py part1.mkv part2.mp4 part3.mkv -o output.mp4

# Join all videos in a folder (sorted by filename)
python join_videos.py /folder/with/videos/ -o output.mp4

# Force re-encoding
python join_videos.py v1.mkv v2.mp4 -o output.mp4 --reencode

# Set encoding quality
python join_videos.py v1.mkv v2.mp4 -o output.mp4 --crf 20

# Force a specific output resolution
python join_videos.py v1.mkv v2.mp4 -o output.mp4 --res 1920x1080
```

**Options:**

| Option | Description |
|--------|-------------|
| `-o <file>` | Output file path (required) |
| `--reencode` | Force re-encoding |
| `--crf <n>` | CRF quality: `18` = high, `22` = balanced (default), `28` = smaller |
| `--res <WxH>` | Output resolution (e.g. `1920x1080`). Default: highest resolution among inputs |

**How it works:**

| Situation | Strategy | Speed | Output size |
|---|---|---|---|
| All videos have the same codec and resolution | Normalize timestamps + remux | Fast | ~same as sum of inputs |
| Different codecs, resolutions, or FPS | Re-encode and normalize to H.264 + AAC | Slower | Depends on CRF |

When re-encoding with mixed resolutions, all clips are scaled to the largest resolution, with black bars added if needed to preserve each clip's aspect ratio.

**Supported input formats:** `.mp4`, `.mkv`, `.avi`, `.mov`, `.webm`, `.flv`, `.ts`

---

## Why is it so fast?

Most GUI video converters always re-encode, which means decompressing every single frame, processing it, and compressing it again. For a 2-hour video at 25 fps, that's ~180,000 frames processed individually — slow by nature.

These scripts detect when re-encoding is unnecessary and simply **remux**: move the raw video and audio data from one container format to another. The file size stays the same, quality is identical, and the operation is limited only by disk speed.

Re-encoding only happens when it's actually required (incompatible codecs, different resolutions, etc.).

---

## License

MIT License — see [LICENSE](LICENSE) for details.
