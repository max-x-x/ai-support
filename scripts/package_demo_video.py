"""Encode one continuous take; only model waiting may be sped up, with a caption."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "artifacts/submission"
OUT = ROOT / "outputs/submission-2026-11-27"
PUBLIC = ROOT / "frontend/public/submission"


def probe(path):
    return json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration,size:stream=codec_name,codec_type,width,height",
                "-of",
                "json",
                str(path),
            ]
        )
    )


def timestamp(seconds, separator):
    ms = max(0, int(seconds * 1000))
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    seconds, ms = divmod(ms, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{ms:03d}"


def main():
    recording = json.loads((SOURCE / "recording.json").read_text())
    if not recording["completed"]:
        raise SystemExit("Only a complete continuous take can be published")
    raw = Path(recording["raw"])
    if not raw.is_relative_to(SOURCE):
        raise SystemExit("Recording must be inside this project's artifact directory")
    duration = float(probe(raw)["format"]["duration"])
    wait_start, wait_end = (recording["marks"][i]["seconds"] for i in (1, 2))
    factor = 2 if duration > 180 else 1
    saved = (wait_end - wait_start) * (1 - 1 / factor)
    expected_duration = duration - saved
    if expected_duration > 180:
        raise SystemExit(
            "Even with model waiting sped up the take exceeds three minutes"
        )

    def mapped(seconds):
        return seconds - min(max(seconds - wait_start, 0), wait_end - wait_start) * (
            1 - 1 / factor
        )

    video_filter = []
    if factor != 1:
        video_filter = [
            "-vf",
            f"setpts=if(lt(T\\,{wait_start})\\,PTS\\,if(lt(T\\,{wait_end})\\,({wait_start}+(T-{wait_start})/{factor})/TB\\,(T-{saved})/TB))",
        ]
    OUT.mkdir(parents=True, exist_ok=True)
    srt, vtt = [], ["WEBVTT\n"]
    for index, mark in enumerate(recording["marks"]):
        end = (
            recording["marks"][index + 1]["seconds"]
            if index + 1 < len(recording["marks"])
            else duration
        )
        text = mark["text"] + (
            ". Ожидание модели ускорено ×2" if index == 1 and factor == 2 else ""
        )
        caption = "\n".join(textwrap.wrap(text, width=68))
        start, end = mapped(mark["seconds"]), mapped(end)
        srt.append(
            f"{index + 1}\n{timestamp(start, ',')} --> {timestamp(end, ',')}\n{caption}\n"
        )
        vtt.append(f"{timestamp(start, '.')} --> {timestamp(end, '.')}\n{caption}\n")
    (OUT / "demo.srt").write_text("\n".join(srt))
    (OUT / "demo.vtt").write_text("\n".join(vtt))
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(raw),
            "-i",
            str(OUT / "demo.srt"),
            "-map",
            "0:v:0",
            "-map",
            "1:0",
            *video_filter,
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:s",
            "mov_text",
            "-metadata:s:s:0",
            "language=rus",
            "-map_metadata",
            "-1",
            "-metadata",
            "title=AI Support — Softline Store",
            "-movflags",
            "+faststart",
            str(OUT / "demo.mp4"),
        ],
        check=True,
    )
    encoded = probe(OUT / "demo.mp4")
    if abs(float(encoded["format"]["duration"]) - expected_duration) > 0.15:
        raise SystemExit("Encoded video timing changed unexpectedly")
    poster_time = recording["marks"][2]["seconds"] + 2
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            str(poster_time),
            "-i",
            str(raw),
            "-frames:v",
            "1",
            str(OUT / "poster.png"),
        ],
        check=True,
    )
    for name in ("demo.mp4", "demo.vtt", "poster.png"):
        shutil.copy2(OUT / name, PUBLIC / name)
    (SOURCE / "video-verification.json").write_text(
        json.dumps(
            {
                "raw_duration": duration,
                "encoded": encoded,
                "continuous": True,
                "wait_speed": factor,
                "wait_interval_raw": [wait_start, wait_end],
                "cuts": 0,
                "synthetic_scenario": True,
            },
            indent=2,
        )
    )
    print(
        json.dumps(
            {"duration": duration, "bytes": encoded["format"]["size"], "cuts": 0}
        )
    )


if __name__ == "__main__":
    main()
