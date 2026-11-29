import csv
import io
import json
from urllib.parse import quote

from backend.capture.fixtures import ControlledScenario


class ArchiveTests(ControlledScenario):
    def test_p3_archive_sources_scope_and_history(self):
        session = self.create_session(2, 60)
        sid = session["id"]
        query = f"?session_id={sid}&group_id={self.g1}"
        path = "/transcripts" + query
        self.assertEqual(self.expect(self.owner, "GET", path, 200)["archive_status"], "not_imported")
        self.clock = 2
        self.expect(self.owner, "GET", f"/sessions/{sid}", 200)
        late, late_id = self.student("fictional.late", self.g1)
        self.clock = 12
        self.expect(self.owner, "POST", f"/sessions/{sid}/end", 200, {})
        empty = self.expect(self.owner, "GET", path, 200)
        self.assertEqual(empty["items"], [])
        self.assertFalse(empty["media_available"])
        self.expect(self.s1, "GET", path, 403)
        self.expect(self.other, "GET", path, 403)

        key = "访谈者一"
        payload = {"session_id": sid, "group_id": self.g1, "source": "manual", "segments": [
            {"speaker_key": key, "start_ms": 250, "end_ms": 2500, "text": "虚构访谈的原记录"},
            {"speaker_key": "Observer", "start_ms": 2500, "end_ms": 4500, "text": "=fictional"},
        ]}
        headers = {"Idempotency-Key": "fictional-transcript-import"}
        self.expect(self.other, "POST", "/transcripts/import", 403, payload, headers=headers)
        self.expect(self.owner, "POST", "/transcripts/import", 400, payload | {"source": "asr"}, headers=headers)
        outside = payload | {"segments": [payload["segments"][0] | {"end_ms": 11_000}]}
        self.expect(self.owner, "POST", "/transcripts/import", 400, outside, headers=headers)
        imported = self.expect(self.owner, "POST", "/transcripts/import", 201, payload, headers=headers)
        self.assertEqual(self.expect(self.owner, "POST", "/transcripts/import", 201, payload, headers=headers),
                         imported)
        self.expect(self.owner, "POST", "/transcripts/import", 409, payload | {"source": "sample"}, headers=headers)
        segment = imported["segments"][0]
        self.assertEqual(segment["source"], "manual")
        self.assertIsNone(segment["student_id"])
        self.assertEqual(self.expect(self.owner, "GET", path + "&q=fictional", 200)["total"], 1)
        self.assertEqual(self.expect(self.owner, "GET", path + "&q=missing", 200)["archive_status"], "available")
        self.assertEqual(self.expect(self.owner, "GET", path + "&speaker_key=" + quote(key), 200)["total"], 1)
        self.assertEqual(self.expect(self.owner, "GET", path + "&limit=1&offset=1", 200)["total"], 2)

        candidate_path = f"/transcripts/speaker-candidates/{sid}/{self.g1}"
        self.assertEqual([item["id"] for item in self.expect(self.owner, "GET", candidate_path, 200)["items"]],
                         [self.s1_id])
        self.expect(late, "GET", candidate_path, 403)
        link = f"/transcripts/speaker-links/{sid}/{self.g1}/{quote(key)}"
        self.expect(self.owner, "PUT", link, 404, {"student_id": self.s2_id})
        self.expect(self.owner, "PUT", link, 404, {"student_id": late_id})
        self.expect(self.owner, "PUT", f"/transcripts/speaker-links/{sid}/{self.g2}/{quote(key)}", 404,
                    {"student_id": self.s2_id})
        first = self.expect(self.owner, "PUT", link, 200, {"student_id": self.s1_id, "revision": 0})["speaker_link"]
        self.assertEqual(first["student_id"], self.s1_id)
        self.expect(self.owner, "PUT", link, 409, {"student_id": None, "revision": 0})
        self.expect(self.owner, "PUT", link, 200, {"student_id": None, "revision": 1})
        links = self.expect(self.owner, "GET", link.rsplit("/", 1)[0], 200)["items"]
        self.assertEqual(len(links), 2)
        changes = self.expect(self.owner, "GET", link + "/history", 200)["items"]
        self.assertEqual([(x["previous_student_id"], x["student_id"]) for x in changes],
                         [(None, self.s1_id), (self.s1_id, None)])

        segment_path = f"/transcripts/{segment['id']}"
        edited = self.expect(self.owner, "PATCH", segment_path, 200,
                             {"text": "虚构访谈的校对", "start_ms": 300, "revision": 1})["segment"]
        self.assertEqual((edited["revision"], edited["start_ms"]), (2, 300))
        self.expect(self.owner, "PATCH", segment_path, 409, {"text": "过期修改", "revision": 1})
        self.expect(self.other, "GET", segment_path + "/history", 403)
        revisions = self.expect(self.owner, "GET", segment_path + "/history", 200)["items"]
        self.assertEqual((revisions[1]["previous"]["text"], revisions[1]["current"]["text"]),
                         (segment["text"], edited["text"]))
        self.assertEqual(revisions[1]["changed_by"], self.owner_id)
        self.assertEqual(revisions[1]["changed_at"], self.at(12))

        export = "/transcripts/export" + query
        status, headers, raw = self.raw(self.owner, "GET", export + "&format=json")
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertEqual(json.loads(raw)["segments"][0]["text"], edited["text"])
        status, _, raw = self.raw(self.owner, "GET", export + "&format=csv")
        self.assertEqual(status, 200)
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
        self.assertEqual(rows[1]["text"], "'=fictional")
        self.assertEqual(rows[0]["source"], "manual")
        self.expect(self.other, "GET", export + "&format=json", 403)

        second = self.create_session(12, 90)
        self.clock = 15
        sample = self.expect(self.owner, "POST", "/transcripts/import", 201, payload | {
            "session_id": second["id"], "source": "sample", "segments": payload["segments"][:1],
        }, headers={"Idempotency-Key": "fictional-sample"})["segments"][0]
        self.assertEqual(sample["source"], "sample")
        self.assertIsNone(sample["student_id"])
        second_link = f"/transcripts/speaker-links/{second['id']}/{self.g1}/{quote(key)}"
        self.expect(self.owner, "PUT", second_link, 200, {"student_id": late_id})
        self.assertIsNone(next(x for x in self.expect(self.owner, "GET", path, 200)["items"]
                               if x["speaker_key"] == key)["student_id"])
