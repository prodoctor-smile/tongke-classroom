"""Regression checks from the T02 implementation review."""
import json
import unittest

from backend.core.test_foundation import Client
from backend.learning.test_learning import LearningTests


class ReviewTests(LearningTests):
    def test_replaced_rubric_cannot_publish_or_leak_legacy_grades(self):
        task = self.task()
        path = f"/assessments/{task['id']}/{self.s1_id}"
        grade = {"rubric_version_id": task["rubric_version_id"],
                 "scores": [{"dimension_id": task["rubric"]["dimensions"][0]["id"], "score": 8}],
                 "comment": "OLD-RUBRIC"}
        self.expect(self.owner, "PUT", path, 200, grade)
        changed = self.expect(self.owner, "PATCH", f"/tasks/{task['id']}", 200, {
            "rubric": {"dimensions": [{"name": "New criterion", "max_score": 5}]}})["task"]
        self.expect(self.owner, "POST", f"/tasks/{task['id']}/publish", 200, {})
        self.expect(self.owner, "POST", path + "/publish", 409, {}, code="CONFLICT")
        self.assertEqual(self.expect(self.s1, "GET", f"/assessments?task_id={task['id']}", 200)["items"], [])
        # Represent a published row left by the previous implementation.
        from backend.core.app import create_app
        app = create_app(self.data_dir, secure_cookie=False)
        with app.database.transaction(write=True) as db:
            value = json.loads(db.execute("SELECT payload FROM learning_assessments WHERE task_id=?",
                                          (task["id"],)).fetchone()[0])
            value.update(status="published", published_at="2026-11-23T00:00:00.000Z")
            db.execute("UPDATE learning_assessments SET payload=? WHERE task_id=?",
                       (json.dumps(value), task["id"]))
        self.expect(self.owner, "POST", path + "/publish", 409, {})
        self.assertEqual(self.expect(self.s1, "GET", f"/assessments?student_id={self.s1_id}", 200)["items"], [])
        report = f"/reports?class_id={self.class_id}&task_id={task['id']}"
        self.assertEqual(self.expect(self.owner, "GET", report, 200)["report"]["assessments"], [])
        self.assertNotIn(b"OLD-RUBRIC", self.raw(self.owner, "GET", report.replace("/reports?", "/reports/export?"))[2])
        grade.update(rubric_version_id=changed["rubric_version_id"],
                     scores=[{"dimension_id": changed["rubric"]["dimensions"][0]["id"], "score": 4}],
                     comment="NEW-RUBRIC")
        self.expect(self.owner, "PUT", path, 200, grade)
        # Publication also checks persisted dimensions, rather than trusting a version ID alone.
        with app.database.transaction(write=True) as db:
            value = json.loads(db.execute("SELECT payload FROM learning_assessments WHERE task_id=?",
                                          (task["id"],)).fetchone()[0])
            value["scores"][0]["score"] = 6
            db.execute("UPDATE learning_assessments SET payload=? WHERE task_id=?",
                       (json.dumps(value), task["id"]))
        self.expect(self.owner, "POST", path + "/publish", 409, {})
        self.expect(self.owner, "PUT", path, 200, grade)
        published = self.expect(self.owner, "POST", path + "/publish", 200, {})["assessment"]
        self.assertEqual(self.expect(self.owner, "POST", path + "/publish", 200, {})["assessment"], published)
        visible = self.expect(self.s1, "GET", f"/assessments?task_id={task['id']}", 200)["items"]
        self.assertEqual((visible[0]["total_score"], visible[0]["rubric_version_id"]),
                         (4, changed["rubric_version_id"]))

    def test_student_candidates_are_usable_and_scoped(self):
        task = self.published(groups=[self.g1])
        collaborators = f"/tasks/{task['id']}/collaborators"
        recipients = f"/feedback/recipients?class_id={self.class_id}"
        teachers = self.expect(self.s1, "GET", recipients, 200)
        self.assertEqual({item["id"] for item in teachers["items"]}, {self.owner_id, self.other_id})
        self.assertTrue(all(set(item) == {"id", "display_name"} for item in teachers["items"]))
        members = self.expect(self.s1, "GET", collaborators, 200)
        self.assertEqual(members["items"], [{"id": self.s3_id, "display_name": "s3"}])
        self.assertEqual(self.expect(self.s1, "GET", recipients + "&limit=1&offset=1", 200)["total"], 2)
        self.expect(self.s2, "GET", collaborators, 404)
        self.expect(self.s1, "GET", collaborators + f"?group_id={self.g2}", 400)
        self.expect(Client(self.port), "GET", collaborators, 401)
        self.expect(Client(self.port), "GET", recipients, 401)
        self.expect(self.owner, "GET", recipients, 403)
        self.expect(self.owner, "GET", collaborators, 403)
        self.expect(self.s1, "GET", f"/classes/{self.class_id}/teachers", 403)
        self.expect(self.s1, "GET", f"/classes/{self.class_id}/students?group_id={self.g1}", 403)
        outside = self.make_class(self.other, "Outside")
        self.expect(self.s1, "GET", f"/feedback/recipients?class_id={outside}", 404)
        self.expect(self.admin, "PATCH", f"/admin/teachers/{self.other_id}", 200, {"active": False})
        active_teachers = self.expect(self.s1, "GET", recipients, 200)["items"]
        self.assertEqual([item["id"] for item in active_teachers], [self.owner_id])
        self.expect(self.s1, "POST", "/feedback", 201, {
            "class_id": self.class_id, "text": "Please follow up", "sharing": "selected_teachers",
            "recipient_teacher_ids": [active_teachers[0]["id"]]})
        body = self.submission_body(task)
        body["contributions"] = [{"collaborator_ids": [members["items"][0]["id"]],
                                  "stage": "design", "text": "Joint research", "file_id": None,
                                  "occurred_at": "2026-11-23T00:00:00Z"}]
        self.expect(self.s1, "POST", "/submissions", 201, body,
                    headers={"Idempotency-Key": "candidate-flow"})


if __name__ == "__main__":
    names = ("test_replaced_rubric_cannot_publish_or_leak_legacy_grades",
             "test_student_candidates_are_usable_and_scoped")
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(ReviewTests(name) for name in names))
    raise SystemExit(not result.wasSuccessful())
