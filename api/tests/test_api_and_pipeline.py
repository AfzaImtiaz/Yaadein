"""End-to-end tests for Yaadein FastAPI routes and multi-agent pipeline."""
import base64
import json
import zipfile
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks
from PIL import Image, ImageDraw

import app.main as main_mod
import app.pipeline as pipeline_mod
from app.agents import chaser, concierge, curator, dedup, librarian, storyteller
from app.agents.photo_utils import compute_dhash, hamming_distance


class FakeDocSnapshot:
    def __init__(self, doc_id: str, data: dict | None, ref=None):
        self.id = doc_id
        self._data = data
        self.reference = ref

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> dict | None:
        return dict(self._data) if self._data is not None else None


class FakeDocRef:
    def __init__(self, store: dict, path: str, doc_id: str):
        self._store = store
        self._path = path
        self.id = doc_id

    def _bucket(self) -> dict:
        return self._store.setdefault(self._path, {})

    def get(self) -> FakeDocSnapshot:
        return FakeDocSnapshot(self.id, self._bucket().get(self.id), ref=self)

    def set(self, data: dict) -> None:
        self._bucket()[self.id] = _resolve_sentinels(data)

    def create(self, data: dict) -> None:
        from google.api_core.exceptions import AlreadyExists

        if self.id in self._bucket():
            raise AlreadyExists("Already exists")
        self._bucket()[self.id] = _resolve_sentinels(data)

    def update(self, patch: dict) -> None:
        cur = self._bucket().get(self.id)
        if cur is None:
            raise KeyError(self.id)
        for k, v in patch.items():
            if "." in k:
                head, tail = k.split(".", 1)
                cur.setdefault(head, {})[tail] = v
            elif type(v).__name__ == "Increment":
                cur[k] = int(cur.get(k) or 0) + v.value
            elif type(v).__name__ == "ArrayUnion":
                arr = list(cur.get(k) or [])
                for item in v.values:
                    if item not in arr:
                        arr.append(item)
                cur[k] = arr
            else:
                cur[k] = _resolve_sentinels(v)

    def delete(self) -> None:
        self._bucket().pop(self.id, None)

    def collection(self, name: str):
        return FakeCollectionRef(self._store, f"{self._path}/{self.id}/{name}")


class FakeQuery:
    def __init__(self, docs: list[FakeDocSnapshot]):
        self._docs = docs

    def limit(self, n: int):
        return FakeQuery(self._docs[:n])

    def select(self, _fields):
        return self

    def get(self):
        return self._docs

    def stream(self):
        return iter(self._docs)


class FakeCollectionRef:
    def __init__(self, store: dict, path: str):
        self._store = store
        self._path = path

    def document(self, doc_id: str | None = None) -> FakeDocRef:
        if doc_id is None:
            bucket = self._store.setdefault(self._path, {})
            doc_id = f"doc_{len(bucket) + 1}"
        return FakeDocRef(self._store, self._path, doc_id)

    def add(self, data: dict):
        ref = self.document()
        ref.set(data)
        return (None, ref)

    def where(self, field: str, op: str, value):
        bucket = self._store.get(self._path, {})
        matched = []
        for did, d in bucket.items():
            if op == "==" and d.get(field) == value:
                matched.append(FakeDocSnapshot(did, d, ref=FakeDocRef(self._store, self._path, did)))
            elif op == "array_contains" and value in (d.get(field) or []):
                matched.append(FakeDocSnapshot(did, d, ref=FakeDocRef(self._store, self._path, did)))
        return FakeQuery(matched)

    def select(self, _fields):
        return self

    def limit(self, n: int):
        return FakeQuery(list(self.stream())[:n])

    def stream(self):
        bucket = self._store.get(self._path, {})
        return iter([
            FakeDocSnapshot(did, d, ref=FakeDocRef(self._store, self._path, did))
            for did, d in list(bucket.items())
        ])


class FakeDB:
    def __init__(self):
        self.store: dict = {}

    def collection(self, name: str) -> FakeCollectionRef:
        return FakeCollectionRef(self.store, name)


def _resolve_sentinels(obj):
    if isinstance(obj, dict):
        return {k: _resolve_sentinels(v) for k, v in obj.items()}
    if type(obj).__name__ == "Sentinel":
        return "2026-12-04T12:00:00Z"
    return obj


def _make_jpeg_b64(color: tuple[int, int, int], shape: str = "box") -> str:
    img = Image.new("RGB", (64, 64), color=color)
    draw = ImageDraw.Draw(img)
    if shape == "box":
        draw.rectangle([10, 10, 50, 50], fill=(255, 255, 255))
    else:
        draw.ellipse([12, 12, 52, 52], fill=(20, 20, 20))
    buf = BytesIO()
    img.save(buf, format="JPEG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.fixture
def fake_env(monkeypatch):
    db = FakeDB()
    monkeypatch.setenv("ALLOW_DEV_AUTH", "true")
    for mod in (main_mod, pipeline_mod, curator, dedup, storyteller, librarian, chaser, concierge):
        if hasattr(mod, "get_db"):
            monkeypatch.setattr(mod, "get_db", lambda: db)

    call_counter = {"curate": 0}

    class FakeModels:
        def generate_content(self, model, contents, config):
            schema = config.response_schema
            name = getattr(schema, "__name__", "")
            if name == "CuratedPhoto":
                call_counter["curate"] += 1
                is_receipt = call_counter["curate"] == 4
                return SimpleNamespace(
                    text=json.dumps({
                        "tags": ["receipt"] if is_receipt else ["mountain", "sunset"],
                        "scene": "hotel receipt" if is_receipt else "lake sunset",
                        "people_count": 0 if is_receipt else 2,
                        "quality": 0.7 if is_receipt else 0.9,
                        "is_blurry": False,
                        "sensitive": {
                            "flag": is_receipt,
                            "type": "receipt" if is_receipt else "none",
                        },
                        "caption_en": "Hotel bill receipt" if is_receipt else "Sunset over the mountain lake",
                        "caption_ur": "Hotel ka bill" if is_receipt else "Pahadi jheel par ghuroob",
                        "caption_ur_script": "ہوٹل کا بل" if is_receipt else "پہاڑی جھیل پر غروب آفتاب",
                        "alt_text": "Paper receipt" if is_receipt else "Two friends at a mountain lake at sunset.",
                    })
                )
            if name == "KeeperChoice":
                ids = [c.split("Photo ID: ")[1] for c in contents if isinstance(c, str) and c.startswith("Photo ID: ")]
                return SimpleNamespace(
                    text=json.dumps({"keeper_id": ids[0], "reason": "Sharpest focus and best framing"})
                )
            if name == "StoryOutput":
                raw = contents[0].split("Timeline JSON:\n")[1]
                items = json.loads(raw)
                pids = [x["photoId"] for x in items]
                return SimpleNamespace(
                    text=json.dumps({
                        "trip_summary": "A memorable Hunza road trip with friends.",
                        "trip_summary_ur": "Doston ke sath Hunza ka ek yaadgar safar.",
                        "cover_photo_id": pids[0],
                        "highlight_photo_ids": pids[:10],
                        "chapters": [{
                            "title": "Chapter 1: Hunza Lake",
                            "title_ur": "Baab 1: Hunza Jheel",
                            "summary": "Golden hour by the water.",
                            "photo_ids": pids,
                        }],
                    })
                )
            if name == "LibrarianAnswer":
                raw = contents[0].split("Catalog JSON:\n")[1]
                items = json.loads(raw)
                pids = [x["photoId"] for x in items]
                return SimpleNamespace(
                    text=json.dumps({
                        "answer": "Here are the sunset photos by the lake.",
                        "photo_ids": pids,
                    })
                )
            if name == "NudgeBatch":
                raw = contents[0].split("Friends JSON:\n")[1]
                friends = json.loads(raw)
                nudges = [
                    {
                        "uid": f["uid"],
                        "message_en": f"Hey {f['name']}, drop your trip photos!",
                        "message_roman_ur": f"Yaar {f['name']}, apni photos bhi daal do!",
                        "message_ur": f"{f['name']} اپنی تصاویر شامل کریں۔",
                    }
                    for f in friends
                ]
                return SimpleNamespace(text=json.dumps({"nudges": nudges}))
            raise AssertionError(f"Unexpected schema {name}")

    fake_client = SimpleNamespace(models=FakeModels())
    for mod in (curator, dedup, storyteller, librarian, chaser):
        monkeypatch.setattr(mod, "get_genai_client", lambda: (fake_client, "gemini-2.5-flash", "vertexai"))

    return db


def test_full_trip_lifecycle(fake_env):
    # 1. Health
    health = main_mod.health()
    assert health["ok"] is True

    # 2. Owner creates trip
    created = main_mod.create_trip(
        main_mod.CreateTrip(name="Hunza Trip", ownerName="Ali", startDate="2026-11-12", endDate="2026-11-15"),
        uid="ali_uid",
    )
    trip_id = created["tripId"]
    join_code = created["joinCode"]

    # 3. Friends join by code and by tripId
    joined_sara = main_mod.join_trip_by_code(
        main_mod.JoinTrip(name="Sara", joinCode=join_code),
        uid="sara_uid",
    )
    assert joined_sara["tripId"] == trip_id

    joined_bilal = main_mod.join_trip(
        trip_id,
        main_mod.JoinTrip(name="Bilal", joinCode=join_code),
        uid="bilal_uid",
    )
    assert joined_bilal["tripId"] == trip_id

    # 4. Register 2 near-duplicate photos + 1 distinct photo + 1 sensitive receipt
    b64_dup = _make_jpeg_b64((30, 100, 180), "box")
    b64_other = _make_jpeg_b64((200, 90, 40), "ellipse")
    b64_receipt = _make_jpeg_b64((240, 240, 240), "box")
    h_dup = compute_dhash(base64.b64decode(b64_dup))
    h_other = compute_dhash(base64.b64decode(b64_other))
    h_receipt = "ffffffff00000000"
    assert hamming_distance(h_dup, h_dup) == 0

    for pid, uid, b64, h in [
        ("p1", "ali_uid", b64_dup, h_dup),
        ("p2", "sara_uid", b64_dup, h_dup),
        ("p3", "ali_uid", b64_other, h_other),
        ("p4", "sara_uid", b64_receipt, h_receipt),
    ]:
        res = main_mod.register_photo(
            trip_id,
            main_mod.RegisterPhoto(
                photoId=pid,
                thumbB64=b64,
                takenAt="2026-11-12T17:30:00Z",
                hash=h,
                fileName=f"{pid}.jpg",
            ),
            uid=uid,
        )
        assert res["ok"] is True

    # 5. Run agent pipeline synchronously
    proc = main_mod.process(trip_id, BackgroundTasks(), sync=True, uid="ali_uid")
    assert proc["status"] == "completed"

    # 6. Fetch trip detail & verify Curator sensitive hold + Dedup + Storyteller + AgentLog
    detail_owner = main_mod.get_trip_detail(trip_id, uid="ali_uid")
    assert detail_owner["trip"]["status"] == "ready"
    assert len(detail_owner["chapters"]) == 1
    assert len(detail_owner["agentLog"]) >= 4

    hidden_dups = [p for p in detail_owner["photos"] if p["flags"].get("duplicateOf")]
    sensitive_items = [p for p in detail_owner["photos"] if p["flags"].get("sensitive")]
    assert len(hidden_dups) == 1
    assert len(sensitive_items) == 1
    assert sensitive_items[0]["flags"]["sensitiveType"] == "receipt"

    # Privacy check: Bilal (non-owner, non-uploader) must NOT receive unreviewed sensitive thumbnail
    detail_bilal = main_mod.get_trip_detail(trip_id, uid="bilal_uid")
    bilal_receipt = next(p for p in detail_bilal["photos"] if p["id"] == sensitive_items[0]["id"])
    assert bilal_receipt["thumbB64"] is None

    # 7. Human-in-the-loop review: restore duplicate, approve sensitive hold
    dup_id = hidden_dups[0]["id"]
    assert main_mod.review(trip_id, main_mod.Review(photoId=dup_id, action="restore"), uid="ali_uid")["ok"]
    assert main_mod.review(
        trip_id,
        main_mod.Review(photoId=sensitive_items[0]["id"], action="approve"),
        uid="ali_uid",
    )["ok"]

    # 8. Ask Librarian
    asked = main_mod.ask_album(trip_id, main_mod.AskRequest(question="sunset at the lake"), uid="sara_uid")
    assert len(asked["photoIds"]) == 3

    # 9. Chaser nudges (Bilal uploaded 0 photos)
    nudges_res = main_mod.get_nudges(
        trip_id,
        main_mod.NudgeRequest(joinUrl=f"https://yaadein.app/?code={join_code}"),
        uid="ali_uid",
    )
    nudges = nudges_res["nudges"]
    assert len(nudges) == 1
    assert nudges[0]["name"] == "Bilal"
    assert "wa.me" in nudges[0]["whatsappUrlRomanUr"]

    # 10. Export ZIP
    export_resp = main_mod.export_trip(trip_id, uid="sara_uid")
    zip_bytes = export_resp.body
    with zipfile.ZipFile(BytesIO(zip_bytes)) as zf:
        names = zf.namelist()
        assert "trip-story.txt" in names
        assert any(n.startswith("photos/") for n in names)

    # 11. List my trips
    my_trips = main_mod.list_my_trips(uid="ali_uid")
    assert len(my_trips["trips"]) == 1
    assert my_trips["trips"][0]["photoCount"] == 4

    # 12. Filename pre-hold detection for ID card / receipt goes straight to human review
    pre_id = main_mod.register_photo(
        trip_id,
        main_mod.RegisterPhoto(
            photoId="p_cnic",
            thumbB64=b64_other,
            takenAt="2026-11-12T18:00:00Z",
            hash="1111222233334444",
            fileName="ali_cnic_front.jpg",
        ),
        uid="sara_uid",
    )
    assert pre_id["heldForReview"] is True
    assert pre_id["sensitiveType"] == "id_card"

    # Non-owner non-uploader cannot see pre-held photo pixels
    detail_bilal_2 = main_mod.get_trip_detail(trip_id, uid="bilal_uid")
    bilal_cnic = next(p for p in detail_bilal_2["photos"] if p["id"] == "p_cnic")
    assert bilal_cnic["thumbB64"] is None

    # 13. Curator metadata safeguard catches receipt/ID card even if Gemini sets sensitive.flag=False
    curated_id_card = curator.CuratedPhoto(
        tags=["id card", "document"],
        scene="national id card",
        people_count=1,
        quality=0.8,
        is_blurry=False,
        sensitive=curator.SensitivePhotoFlag(flag=False, type="none"),
        caption_en="Close-up of a national ID card",
        caption_ur="Shanakhti card ki tasveer",
        caption_ur_script="شناختی کارڈ کی تصویر",
        alt_text="A national identity card on a table.",
    )
    flagged, ftype = curator._resolve_sensitive_flag(curated_id_card, {})
    assert flagged is True
    assert ftype == "id_card"

    # 14. Profile files endpoint & removing files from profile
    sara_profile = main_mod.list_my_photos(uid="sara_uid")
    sara_ids = {p["id"] for p in sara_profile["photos"]}
    assert {"p2", "p4", "p_cnic"}.issubset(sara_ids)
    assert "p1" not in sara_ids

    # Bilal cannot delete Sara's file
    with pytest.raises(Exception) as exc_info:
        main_mod.delete_photo(trip_id, "p_cnic", uid="bilal_uid")
    assert getattr(exc_info.value, "status_code", None) == 403

    # Sara removes her pre-held CNIC from her profile
    del_res = main_mod.delete_photo(trip_id, "p_cnic", uid="sara_uid")
    assert del_res["ok"] is True

    sara_profile_after = main_mod.list_my_photos(uid="sara_uid")
    assert "p_cnic" not in {p["id"] for p in sara_profile_after["photos"]}

    # Owner removes p1 (a chapter photo), verify chapter + cover + photoCount stay consistent
    assert main_mod.delete_photo(trip_id, "p1", uid="ali_uid")["ok"] is True
    detail_after_del = main_mod.get_trip_detail(trip_id, uid="ali_uid")
    remaining_ids = {p["id"] for p in detail_after_del["photos"]}
    assert "p1" not in remaining_ids
    assert detail_after_del["trip"]["coverPhotoId"] != "p1"
    ali_member = next(m for m in detail_after_del["members"] if m["id"] == "ali_uid")
    assert ali_member["photoCount"] == 1
