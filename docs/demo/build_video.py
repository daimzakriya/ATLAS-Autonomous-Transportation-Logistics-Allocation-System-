"""Assembles the RoadOS demo video from rendered slides and recorded clips, with burned-in captions.

Usage: python docs/demo/build_video.py <workdir> <storyboard.json> <out.mp4>

<workdir> holds slides/*.png and clips/<name>/{frames.txt,*.jpg} (from render_slides.mjs and the recorders).
The storyboard is a list of segments:
  {"slides": [["04_system_1", 2.5], ...], "captions": [[start, end, "text"], ...]}
  {"clip": "b_control_tower", "start": 0, "end": 22, "speed": 1.0, "captions": [...], "phone": false}
Every segment is encoded to the same format (1920x1080, 30 fps, H.264) and joined with short fades.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

W, H, FPS = 1920, 1080, 30
XF = 0.45  # crossfade between build steps of a slide
FADE = 0.35  # fade from/to black at segment edges

ASS_HEAD = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Segoe UI Semibold,38,&H00FFFFFF,&H00FFFFFF,&H20141A2A,&H00000000,0,0,0,0,100,100,0,0,3,18,0,2,160,160,46,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ts(t: float) -> str:
    h, rem = divmod(max(t, 0), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def ass_file(path: Path, captions: list) -> Path | None:
    if not captions:
        return None
    lines = [ASS_HEAD]
    for start, end, text in captions:
        body = text.replace("\n", "\\N")
        lines.append(f"Dialogue: 0,{ts(start)},{ts(end)},Cap,,0,0,0,,{{\\fad(200,200)}}{body}\n")
    path.write_text("".join(lines), encoding="utf-8")
    return path


def sub_filter(ass: Path | None) -> str:
    if not ass:
        return ""
    p = str(ass).replace("\\", "/").replace(":", "\\:")
    return f",subtitles='{p}'"


def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-3000:])
        raise SystemExit(f"ffmpeg failed: {' '.join(cmd[:6])} ...")


ENC = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS), "-an"]


def slides_segment(work: Path, seg: dict, out: Path, i: int) -> float:
    items = seg["slides"]
    total = sum(d for _, d in items) - XF * (len(items) - 1)
    cmd = ["ffmpeg", "-y", "-hide_banner"]
    for name, dur in items:
        cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-framerate", str(FPS), "-i", str(work / "slides" / f"{name}.png")]
    chain, last, offset = [], "0:v", 0.0
    for k in range(1, len(items)):
        offset += items[k - 1][1] - XF
        chain.append(f"[{last}][{k}:v]xfade=transition=fade:duration={XF}:offset={offset:.3f}[x{k}]")
        last = f"x{k}"
    ass = ass_file(work / f"seg{i:02d}.ass", seg.get("captions", []))
    tail = f"fps={FPS},format=yuv420p,fade=t=in:d={FADE},fade=t=out:st={total - FADE:.3f}:d={FADE}{sub_filter(ass)}"
    if chain:
        fc = ";".join(chain) + f";[{last}]{tail}[v]"
    else:
        fc = f"[0:v]{tail}[v]"
    run(cmd + ["-filter_complex", fc, "-map", "[v]", "-t", f"{total:.3f}", *ENC, str(out)])
    return total


def clip_segment(work: Path, seg: dict, out: Path, i: int) -> float:
    d = work / "clips" / seg["clip"]
    raw = work / f"raw_{seg['clip']}.mp4"
    ready = work / "clips" / f"{seg['clip']}.mp4"  # already a video (screen recording or rendered stills)
    if ready.exists():
        raw = ready
    elif not raw.exists():
        # Screencast frames arrive at irregular times, often < 1/30 s apart; ffmpeg's concat demuxer rounds each image
        # up to a minimum duration, which stretches busy passages. Snap frames onto a 1/30 s grid instead: each output
        # slot shows the latest frame captured before it.
        entries, files = [], []
        for line in (d / "frames.txt").read_text().splitlines():
            if line.startswith("file "):
                files.append(line[6:-1])
            elif line.startswith("duration "):
                entries.append((files[-1], float(line.split()[1])))
        seq = d / "seq30"
        shutil.rmtree(seq, ignore_errors=True)
        seq.mkdir()
        slots, t = 0, 0.0
        for name, dur in entries:
            t += dur
            for _ in range(round(t * FPS) - slots):  # one numbered image per 1/30 s slot (hard links, no copies)
                slots += 1
                os.link(d / name, seq / f"{slots:06d}.jpg")
        run(["ffmpeg", "-y", "-hide_banner", "-framerate", str(FPS), "-i", str(seq / "%06d.jpg"),
             "-vf", f"scale=trunc(iw/2)*2:trunc(ih/2)*2,fps={FPS},format=yuv420p", "-fps_mode", "cfr", "-c:v", "libx264", "-crf", "16", "-preset", "fast", str(raw)])
    start, end, speed = seg.get("start", 0), seg.get("end"), seg.get("speed", 1.0)
    trim = ["-ss", f"{start:.3f}"] + (["-to", f"{end:.3f}"] if end else [])
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(raw)],
                               capture_output=True, text=True).stdout.strip())
    length = ((end or dur) - start) / speed
    ass = ass_file(work / f"seg{i:02d}.ass", seg.get("captions", []))
    if seg.get("phone"):
        bg = work / "slides" / f"{seg.get('bg', 'phone_bg')}.png"
        # Screen area of the phone drawn on the phone_bg slide: x 1300, y 60, 432 x 960.
        fc = (f"[1:v]setpts=(PTS-STARTPTS)/{speed},scale=432:960[ph];"
              f"[0:v][ph]overlay=x=1300:y=60,fps={FPS},format=yuv420p,"
              f"fade=t=in:d={FADE},fade=t=out:st={length - FADE:.3f}:d={FADE}{sub_filter(ass)}[v]")
        run(["ffmpeg", "-y", "-hide_banner", "-loop", "1", "-framerate", str(FPS), "-t", f"{length:.3f}", "-i", str(bg),
             *trim, "-i", str(raw), "-filter_complex", fc, "-map", "[v]", "-t", f"{length:.3f}", *ENC, str(out)])
    else:
        vf = (f"setpts=(PTS-STARTPTS)/{speed},scale={W}:{H}:force_original_aspect_ratio=decrease,"
              f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=0x0b1220,fps={FPS},format=yuv420p,"
              f"fade=t=in:d={FADE},fade=t=out:st={length - FADE:.3f}:d={FADE}{sub_filter(ass)}")
        run(["ffmpeg", "-y", "-hide_banner", *trim, "-i", str(raw), "-vf", vf, "-t", f"{length:.3f}", *ENC, str(out)])
    return length


def main() -> None:
    work, board, final = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    segs = json.loads(board.read_text(encoding="utf-8"))
    parts, total = [], 0.0
    for i, seg in enumerate(segs):
        if "clip" in seg and not ((work / "clips" / seg["clip"] / "frames.txt").exists()
                                  or (work / "clips" / f"{seg['clip']}.mp4").exists()):
            print(f"  {i:02d} {seg['clip']:<22} (missing, skipped)")
            continue
        out = work / f"seg{i:02d}.mp4"
        dur = slides_segment(work, seg, out, i) if "slides" in seg else clip_segment(work, seg, out, i)
        print(f"  {i:02d} {seg.get('clip') or seg['slides'][0][0]:<22} {dur:6.1f}s  (at {total // 60:.0f}:{total % 60:04.1f})")
        total += dur
        parts.append(out)
    lst = work / "parts.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    run(["ffmpeg", "-y", "-hide_banner", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy",
         "-movflags", "+faststart", str(final)])
    print(f"{final}  {total // 60:.0f}:{total % 60:04.1f}")


if __name__ == "__main__":
    main()
