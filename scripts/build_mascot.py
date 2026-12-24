"""Cut the pictures of the interface out of the mascot of the README.

Run it again when ``docs/assets/snail-mascot.gif`` changes. Needs Pillow.
"""

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "snail" / "api" / "static"
CROP = (52, 10, 378, 252)
PICTURES = {"calm": [0], "reading": [5], "eating": [1, 2, 3, 4, 5, 6, 7, 8, 9], "happy": [12]}


def main() -> None:
    with Image.open(ROOT / "docs" / "assets" / "snail-mascot.gif") as gif:
        frames = []
        for index in range(getattr(gif, "n_frames", 1)):
            gif.seek(index)
            frames.append(gif.convert("RGBA").crop(CROP))
    for name, chosen in PICTURES.items():
        first, *others = [frames[index] for index in chosen]
        options = {"save_all": True, "append_images": others, "duration": 400, "loop": 0}
        first.save(
            STATIC / f"snail-{name}.webp", quality=88, method=6, **(options if others else {})
        )
    left, top, right, bottom = frames[0].getbbox() or (0, 0, 1, 1)
    side = max(right - left, bottom - top)
    icon = Image.new("RGBA", (side, side))
    icon.paste(frames[0].crop((left, top, right, bottom)),
               ((side - right + left) // 2, (side - bottom + top) // 2))
    icon.resize((64, 64), Image.Resampling.LANCZOS).save(STATIC / "snail-icon.png")


if __name__ == "__main__":
    main()
