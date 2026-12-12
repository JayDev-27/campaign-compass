"""Independent OCR and optical measurements on source pixels, cached by content."""

import hashlib, subprocess, io, json
from functools import lru_cache
from PIL import Image, ImageStat
import imageio_ffmpeg
from archive import DATA, BASE, Archive, read_csv
from vision import clearance

INDEX = BASE / "optical.jsonl"


@lru_cache(None)
def engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


@lru_cache(None)
def source(path):
    return hashlib.sha256((DATA / path).read_bytes()).hexdigest()


def read_image(path, sec):
    if sec is None:
        im = Image.open(DATA / path).convert("RGB")
    else:
        data = subprocess.check_output(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-loglevel",
                "error",
                "-ss",
                str(sec),
                "-i",
                str(DATA / path),
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-vcodec",
                "png",
                "-",
            ]
        )
        if not data:
            return {}
        im = Image.open(io.BytesIO(data)).convert("RGB")
    im.thumbnail((1050, 1150))
    w, h = im.size
    mean = ImageStat.Stat(im.crop((w * 0.25, h * 0.4, w * 0.75, h * 0.65))).mean
    words, _ = engine()(im, use_cls=False)
    return dict(
        sec=sec,
        rgb=[round(x, 1) for x in mean],
        text=" ".join(t for _, t, p in words or [] if p > 0.75),
    )


class Optical:
    def __init__(self):
        self.cache = (
            {
                x["key"]: x["frames"]
                for x in map(json.loads, INDEX.read_text().splitlines())
            }
            if INDEX.exists()
            else {}
        )

    def scan(self, r):
        out = []
        for path in r["media_path"].splitlines():
            times = [None]
            if path.endswith(".mp4"):
                a, b = r["window"] or (0, 3500)
                times = [
                    round((a + (b - a) * f) / 1000, 3) for f in (0.08, 0.34, 0.62, 0.89)
                ]
            key = source(path) + str(times)
            if key not in self.cache:
                self.cache[key] = [x for t in times if (x := read_image(path, t))]
                with INDEX.open("a") as f:
                    print(json.dumps(dict(key=key, frames=self.cache[key])), file=f)
            out.extend(self.cache[key])
        return out


if __name__ == "__main__":
    db = Archive()
    scanner = Optical()
    seen = set()
    for q in read_csv(DATA / "marketing_requests.csv"):
        rows = db.retrieve(q)
        if (
            clearance(q, rows)
            or "storefront image" in q["question"]
            or "per arm" in q["question"]
            or "new still" in q["question"]
        ):
            for r in rows:
                key = r["media_path"], r["window"]
                if r["eligible"] and key not in seen:
                    seen.add(key)
                    print(r["ad_id"], scanner.scan(r), flush=True)
