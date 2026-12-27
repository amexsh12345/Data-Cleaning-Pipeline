"""Create only self-authored geometric images, silent audio and optional silent video."""

from pathlib import Path
import shutil
import subprocess
import wave


def main():
    from PIL import Image, ImageDraw

    root = Path(__file__).resolve().parents[1] / "examples" / "assets"
    root.mkdir(exist_ok=True)
    image = Image.new("RGB", (128, 128), "white")
    draw = ImageDraw.Draw(image)
    for y in range(0, 128, 16):
        for x in range(0, 128, 16):
            if (x + y) // 16 % 2:
                draw.rectangle((x, y, x + 15, y + 15), fill="black")
    image.save(root / "checker.png")
    with wave.open(str(root / "silence.wav"), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\0\0" * 16000)
    if shutil.which("ffmpeg"):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=128x128:r=10",
                "-t",
                "1",
                "-an",
                str(root / "silent.mp4"),
            ],
            check=True,
        )


if __name__ == "__main__":
    main()
