"""Typeset captured CLI frames without inventing output. Requires Pillow."""

import json
import sys
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def render(source, target):
    records = json.loads(source.read_text("utf8"))
    font = ImageFont.truetype(sys.argv[3], 20)
    small = ImageFont.truetype(sys.argv[3], 16)
    frames = []
    durations = []
    indexes = [0, 1, 2, 3, 10, 11, 12, 14, 15, 16]
    for n, i in enumerate(indexes, 1):
        record = records[i]
        image = Image.new("RGB", (1100, 550), "#0e1725")
        canvas = ImageDraw.Draw(image)
        canvas.rectangle((0, 0, 1100, 54), fill="#1d2c41")
        canvas.text((26, 16), "RefShell   /   Offline demo", font=font, fill="#e8f3ff")
        canvas.text((994, 18), f"{n:02d} / {len(indexes)}", font=small, fill="#9db7d3")
        command = "$ " + record["command"]
        rows = [(command, "#79ecd4")]
        for line in record["output"].expandtabs(4).splitlines():
            rows.extend(
                (part, "#d9e3f1")
                for part in (textwrap.wrap(line, width=88, replace_whitespace=False) or [""])
            )
        if len(rows) > 14:
            raise ValueError(f"Frame too tall for {command}")
        for row, (line, color) in enumerate(rows):
            if canvas.textlength(line, font=font) > 1046:
                raise ValueError("Frame too wide")
            canvas.text((26, 80 + row * 28), line, font=font, fill=color)
        canvas.text(
            (26, 506),
            "Local Git fixture    /    Temporary paths shortened",
            font=small,
            fill="#a8bdd9",
        )
        canvas.text(
            (980, 506),
            f"Exit {record['code']}",
            font=small,
            fill="#ffcb85" if record["code"] else "#79ecd4",
        )
        frames.append(image)
        durations.append(2200 + min(4000, len(rows) * 350))
    frames[0].save(target, save_all=True, append_images=frames[1:], duration=durations, loop=0)
    with Image.open(target) as result:
        assert result.n_frames == len(indexes)
        print(result.size, result.n_frames, target.stat().st_size)


if __name__ == "__main__":
    render(Path(sys.argv[1]), Path(sys.argv[2]))
