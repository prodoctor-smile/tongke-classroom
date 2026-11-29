"""Independent coordinator review. Uses fictional fixtures and isolated E: data."""
import json
import unittest
from backend.learning.test_learning import LearningTests

class CoordinatorReview(LearningTests):
    def test_stale_rubric_assessment_publish(self):
        task = self.task()
        path = f"/assessments/{task['id']}/{self.s1_id}"
        grade = {
            "rubric_version_id": task["rubric_version_id"],
            "scores": [{"dimension_id": task["rubric"]["dimensions"][0]["id"], "score": 8}],
            "comment": "Fictional review fixture",
        }
        self.expect(self.owner, "PUT", path, 200, grade)
        changed = self.expect(self.owner, "PATCH", f"/tasks/{task['id']}", 200, {
            "rubric": {"dimensions": [{"name": "New criterion", "max_score": 5}]},
        })["task"]
        self.expect(self.owner, "POST", f"/tasks/{task['id']}/publish", 200, {})
        status, result = self.owner.request("POST", path + "/publish", {})
        visible = self.expect(self.s1, "GET", f"/assessments?task_id={task['id']}", 200)["items"]
        print("STALE_RUBRIC_OBSERVATION " + json.dumps({
            "publish_status": status,
            "current_rubric": changed["rubric_version_id"],
            "current_max_score": 5,
            "student_visible": visible,
        }), flush=True)
        self.assertEqual(status, 409, "Must reject publishing scores bound to the replaced rubric")

    def test_student_selection_discovery_observation(self):
        teachers_status, _ = self.s1.request("GET", f"/classes/{self.class_id}/teachers")
        members_status, _ = self.s1.request("GET", f"/classes/{self.class_id}/students?group_id={self.g1}")
        task = self.published()
        student_task = self.expect(self.s1, "GET", f"/tasks/{task['id']}", 200)["task"]
        print("STUDENT_DISCOVERY_OBSERVATION " + json.dumps({
            "class_teacher_directory_status": teachers_status,
            "own_group_directory_status": members_status,
            "task_has_teacher_names": "teachers" in student_task,
            "task_has_group_members": "members" in student_task,
        }), flush=True)
        self.assertEqual(teachers_status, 403)
        self.assertEqual(members_status, 403)

    def test_invalid_grade_dimensions_and_scores_rejected(self):
        task = self.published()
        path = f"/assessments/{task['id']}/{self.s1_id}"
        item = {"dimension_id": task["rubric"]["dimensions"][0]["id"], "score": 8}
        body = {"rubric_version_id": task["rubric_version_id"], "scores": [item], "comment": ""}
        for items in ([], [item, item], [dict(item, score=-1)], [dict(item, score=11)],
                      [dict(item, score=True)], [dict(item, score="8")]):
            self.expect(self.owner, "PUT", path, 400, dict(body, scores=items))
        self.assertEqual(self.expect(self.s1, "GET", f"/assessments?task_id={task['id']}", 200)["items"], [])

if __name__ == "__main__":
    names = (
        "test_stale_rubric_assessment_publish",
        "test_student_selection_discovery_observation",
        "test_invalid_grade_dimensions_and_scores_rejected",
    )
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.TestSuite(CoordinatorReview(name) for name in names))
    raise SystemExit(not result.wasSuccessful())
