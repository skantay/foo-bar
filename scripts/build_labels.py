"""Собирает data/labels.json из open_labels.xlsx и каталога типов (Miro), склеивая дубликаты файлов."""
import hashlib
import json
import re
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VIDEOS = ROOT / "open" / "videos"

# Каталог из Miro (с поправками из docs/law/catalog_review.md): видео -> [(секунда, тип)]
CATALOG = {
    "X-1": [(22, "cash_returned_outside_procedure")],
    "X-2": [(10, "client_no_id_check")],
    "X-4": [(57, "cash_not_secured_before_next_client")],
    "X-47": [(68, "count_without_machine")],
    "X-11": [(18, "key_left_in_safe")],
    "X-13": [(47, "count_without_machine")],
    "X-15": [(15, "valuables_left_unattended")],
    "X-17": [(7, "collector_no_id_check")],
    "X-18": [(20, "outsider_in_room")],
    "X-20": [(5, "safe_open_during_work")],
    "X-22": [(14, "key_left_in_safe")],
    "X-24": [(8, "valuables_left_unattended")],
    "X-26": [(9, "valuables_left_unattended")],
    "X-28": [(7, "workstation_unlocked")],
    "X-30": [(13, "outsider_in_room")],
    "X-32": [(5, "door_left_open")],
    "X-33": [(6, "door_left_open"), (10, "outsider_in_room")],
    "X-34": [(13, "client_left_before_count")],
    "X-38": [(33, "cash_not_secured_before_next_client")],
    "X-40": [(17, "personal_items")],
    "X-44": [(16, "count_without_machine")],
    "X-46": [(11, "food_drink")],
}


def norm_id(name: str) -> str:
    return "X-" + re.search(r"\d+", name).group()


def parse_seconds(text: str) -> int:
    nums = [int(n) for n in re.findall(r"\d+", text)]
    return nums[0] * 60 + nums[1] if "минут" in text else nums[0]


def read_xlsx(path: Path) -> list[dict]:
    xml = zipfile.ZipFile(path).read("xl/worksheets/sheet1.xml").decode()
    rows = []
    for _, body in re.findall(r'<row r="(\d+)">(.*?)</row>', xml)[1:]:
        cells = dict(re.findall(r'<c r="([A-Z])\d+"[^>]*>(?:<is><t>(.*?)</t></is>)?', body))
        rows.append({"id": norm_id(cells["A"]), "time": cells.get("B") or None, "label": cells["C"]})
    return rows


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True)
    info = json.loads(out.stdout)
    s = info["streams"][0]
    num, den = map(int, s["r_frame_rate"].split("/"))
    return {"width": s["width"], "height": s["height"], "fps": num / den, "duration": float(info["format"]["duration"])}


def main():
    files = {norm_id(p.stem): p for p in VIDEOS.glob("*.mov")}
    by_hash: dict[str, dict] = {}
    for row in read_xlsx(ROOT / "open" / "open_labels.xlsx"):
        path = files[row["id"]]
        digest = hashlib.md5(path.read_bytes()).hexdigest()
        entry = by_hash.setdefault(digest, {"id": row["id"], "file": str(path.relative_to(ROOT)), "aliases": [],
                                            "events": [], **probe(path)})
        if entry["id"] != row["id"]:
            entry["aliases"].append(row["id"])
        if row["label"] == "нарушение":
            label_sec = parse_seconds(row["time"])
            catalog = dict((t, typ) for t, typ in CATALOG.get(row["id"], []))
            typ = catalog.get(label_sec, "unknown")
            entry["events"].append({"t": label_sec, "type": typ, "source": row["id"]})
            # доп. события из каталога, которых нет в xlsx (например, посторонний в X-33)
            for t, extra in CATALOG.get(row["id"], []):
                if t != label_sec:
                    entry["events"].append({"t": t, "type": extra, "source": row["id"], "extra": True})
    videos = sorted(by_hash.values(), key=lambda v: int(v["id"][2:]))
    for v in videos:
        v["verdict"] = "violation" if v["events"] else "no_violation"
        v["events"].sort(key=lambda e: e["t"])
    out = ROOT / "data" / "labels.json"
    out.write_text(json.dumps(videos, ensure_ascii=False, indent=1))
    n_pos = sum(v["verdict"] == "violation" for v in videos)
    print(f"{len(videos)} уникальных видео: {n_pos} с нарушением, {len(videos) - n_pos} без; -> {out}")
    for v in videos:
        if v["aliases"] or any(e["type"] == "unknown" for e in v["events"]):
            print(v["id"], v["aliases"], v["events"])


if __name__ == "__main__":
    main()
