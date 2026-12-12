"""Compare the actual delivered assets against the placement instruction."""

import base64, hashlib, io, json, subprocess, urllib.request, re
from functools import lru_cache
from PIL import Image
import imageio_ffmpeg
from archive import DATA, BASE, Archive, read_csv

MODEL = "qwen3.5:4b"
CACHE = BASE / "observations.jsonl"


def clearance(q, rows):
    match = re.search(
        r"Placement approval requires the shipped creative to use ([^.]+)",
        q["question"],
    )
    if match:
        return match[1]
    for r in rows:
        reason = r["limit"].get("reason", "")
        if re.search(
            r"hand[o]ff for both|placement sign-off|placement is for|participating shops|consideration page|Swipe inventory|mobile video clearance|Talent window|direct-booking flight|placement requires|paid unit accepts|approved presentation|pickup card must|only cleared render|caption-only placement",
            reason,
        ):
            return reason.replace(
                "Cross-check this unit against the same placement sign-off. ", ""
            )
    return ""


@lru_cache(None)
def frames(paths, window):
    images = []
    if paths.endswith(".mp4"):
        start, end = window or (0, 3500)
        for frac in (0.08, 0.34, 0.62, 0.89):
            sec = (start + (end - start) * frac) / 1000
            buf = subprocess.check_output(
                [
                    imageio_ffmpeg.get_ffmpeg_exe(),
                    "-loglevel",
                    "error",
                    "-ss",
                    str(sec),
                    "-i",
                    str(DATA / paths),
                    "-frames:v",
                    "1",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "png",
                    "-",
                ]
            )
            if buf:
                images.append(Image.open(io.BytesIO(buf)))
    else:
        images = [Image.open(DATA / p) for p in paths.splitlines()]
    if not images:
        return None
    width = 448 if len(images) == 1 else 256
    canvas = Image.new(
        "RGB", (width * min(4, len(images)), 400 * ((len(images) + 3) // 4)), "#333333"
    )
    for i, im in enumerate(images):
        im.thumbnail((width, 400))
        canvas.paste(
            im,
            (
                (i % 4) * width + (width - im.width) // 2,
                (i // 4) * 400 + (400 - im.height) // 2,
            ),
        )
    return canvas


def payload(rule, choices):
    prompt = (
        "You are checking advertising placement eligibility. Which row matches the signed requirement? Media rows are stacked top to bottom, video frames left to right. Pay attention to negations. Requirement: "
        + rule
    )
    ims = []
    for i, r in enumerate(choices):
        im = frames(r["media_path"], r["window"])
        kind = (
            "text only"
            if im is None
            else (
                f"video played {r['window']} milliseconds"
                if r["media_path"].endswith(".mp4")
                else f"{len(r['media_path'].splitlines())} still(s)"
            )
        )
        prompt += f"\nRow {i + 1}: {kind}. CTA {r['cta']}. Copy: {r['ad_copy']}"
        if im is not None:
            ims.append(im)
    prompt += "\nReturn JSON with row (integer, 1 or 2), cue1 and cue2 (describe the actual distinguishing visible detail or text of EACH row in under 16 words each)."
    message = {"role": "user", "content": prompt}
    if ims:
        combined = Image.new(
            "RGB", (max(im.width for im in ims), sum(im.height + 8 for im in ims))
        )
        y = 0
        for im in ims:
            combined.paste(im, (0, y))
            y += im.height + 8
        buf = io.BytesIO()
        combined.save(buf, "JPEG", quality=92)
        message["images"] = [base64.b64encode(buf.getvalue()).decode()]
    return dict(
        model=MODEL,
        messages=[message],
        think=False,
        stream=False,
        format="json",
        options=dict(temperature=0, seed=42, num_predict=180),
    )


def query(data):
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        json.dumps(data).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180) as response:
        res = json.load(response)
    return dict(
        answer=json.loads(res["message"]["content"]),
        input=res["prompt_eval_count"],
        output=res["eval_count"],
        model=res["model"],
    )


class Reviewer:
    def __init__(self):
        self.cache = (
            {r["digest"]: r for r in map(json.loads, CACHE.read_text().splitlines())}
            if CACHE.exists()
            else {}
        )
        self.by_source = {
            v["source_key"]: v for v in self.cache.values() if "source_key" in v
        }
        self.used = {}

    def inspect(self, q, rows):
        rule = clearance(q, rows)
        choices = list({r["ad_id"]: r for r in rows if r["eligible"]}.values())
        if not rule or len(choices) != 2 or "only cleared render" in rule:
            return {}
        data = payload(rule, choices)
        digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        # Different platform decoders can encode the same frame a little differently.
        # Verify original media bytes, prompt, clip boundaries and model settings.
        original = dict(
            data,
            messages=[
                dict(
                    data["messages"][0],
                    images=[
                        [
                            hashlib.sha256((DATA / path).read_bytes()).hexdigest()
                            for path in ad["media_path"].splitlines()
                        ]
                        for ad in choices
                    ],
                )
            ],
        )
        source_key = hashlib.sha256(
            json.dumps(original, sort_keys=True).encode()
        ).hexdigest()
        if digest not in self.cache and source_key in self.by_source:
            digest = self.by_source[source_key]["digest"]
        if digest not in self.cache:
            record = dict(digest=digest, source_key=source_key, **query(data))
            with CACHE.open("a") as f:
                print(json.dumps(record, ensure_ascii=False), file=f)
            self.cache[digest] = record
        self.cache[digest]["source_key"] = source_key
        self.used[digest] = self.cache[digest]
        answer = self.used[digest]["answer"]
        return dict(
            rule=rule, review=digest, ads=[r["ad_id"] for r in choices], **answer
        )


if __name__ == "__main__":
    db = Archive()
    reviewer = Reviewer()
    for q in read_csv(DATA / "marketing_requests.csv"):
        result = reviewer.inspect(q, db.retrieve(q))
        if result:
            print(q["case_id"], result, flush=True)
