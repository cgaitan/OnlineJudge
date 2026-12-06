"""
Groups (roadmap GRP-1), problem banks (GRP-2/3) and the import target (GRP-4).

Each rule of "who sees what" has its test here or in account/test_security.py.
"""
import io
import json
import os
import zipfile
from copy import deepcopy
from datetime import timedelta

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from account.access import can_manage_problem, is_group_member, is_group_professor, visible_submissions
from account.models import Capability, ProblemPermission
from audit.models import AuditEvent, AuditKind
from contest.models import Contest
from group.models import Group, GroupMembership, GroupRole
from problem.models import Problem
from submission.models import Submission
from utils.api.tests import APITestCase
from utils.constants import ContestRuleType


PROBLEM = {"_id": "P1", "title": "t", "description": "<p>d</p>", "input_description": "i",
           "output_description": "o", "time_limit": 1000, "memory_limit": 256, "difficulty": "Low",
           "visible": True, "languages": ["C++"], "template": {}, "samples": [{"input": "1", "output": "1"}],
           "spj": False, "test_case_id": "x", "test_case_score": [], "rule_type": "ACM", "hint": "", "source": ""}

IMPORT_PROBLEM = {
    "display_id": "IMP1", "title": "Import", "description": {"format": "html", "value": "<p>d</p>"},
    "input_description": {"format": "html", "value": "i"}, "output_description": {"format": "html", "value": "o"},
    "hint": {"format": "html", "value": ""}, "time_limit": 1000, "memory_limit": 256,
    "samples": [{"input": "1", "output": "1"}], "template": {}, "spj": None, "rule_type": "ACM",
    "source": "", "answers": [], "tags": ["t1"],
    "test_case_score": [{"input_name": "1.in", "output_name": "1.out", "score": 100}],
}


class GroupFixture(APITestCase):
    """Group A (prof_a, students s1 and s2), group B (prof_b, student s3), a removed student."""

    def remove_member(self, group, user):
        # DELETE reads its parameters from the query string
        url = self.reverse("group_member_admin_api")
        return self.client.delete(f"{url}?group_id={group.id}&user_id={user.id}")

    def setUp(self):
        self.root = self.create_super_admin("root", "root", login=False)
        self.prof_a = self.create_admin("prof_a", "pass", login=False)
        self.prof_b = self.create_admin("prof_b", "pass", login=False)
        self.prof_all = self.create_admin("prof_all", "pass", login=False)
        self.prof_all.problem_permission = ProblemPermission.ALL
        self.prof_all.save()
        self.s1 = self.create_user("s1", "pass", login=False)
        self.s2 = self.create_user("s2", "pass", login=False)
        self.s3 = self.create_user("s3", "pass", login=False)

        self.group_a = Group.objects.create(name="A", created_by=self.prof_a)
        GroupMembership.objects.create(group=self.group_a, user=self.prof_a, role=GroupRole.PROFESSOR)
        GroupMembership.objects.create(group=self.group_a, user=self.s1, role=GroupRole.STUDENT)
        GroupMembership.objects.create(group=self.group_a, user=self.s2, role=GroupRole.STUDENT)
        self.group_b = Group.objects.create(name="B", created_by=self.prof_b)
        GroupMembership.objects.create(group=self.group_b, user=self.prof_b, role=GroupRole.PROFESSOR)
        GroupMembership.objects.create(group=self.group_b, user=self.s3, role=GroupRole.STUDENT)

        self.public_problem = Problem.objects.create(created_by=self.prof_a, **PROBLEM)
        self.sub_s1 = Submission.objects.create(user_id=self.s1.id, username="s1", code="c1",
                                                language="C++", problem=self.public_problem)
        self.sub_s3 = Submission.objects.create(user_id=self.s3.id, username="s3", code="c3",
                                                language="C++", problem=self.public_problem)

    def login(self, username, verified=True):
        self.client.logout()
        self.client.login(username=username, password="root" if username == "root" else "pass")
        self.mark_tfa_verified(verified)


class GroupMembershipRulesTest(GroupFixture):
    def test_student_sees_only_groups_they_belong_to(self):
        self.login("s1")
        resp = self.client.get(self.reverse("my_groups_api"))
        self.assertSuccess(resp)
        self.assertEqual([g["name"] for g in resp.data["data"]], ["A"])

    def test_professor_sees_only_own_groups_in_admin_list(self):
        self.login("prof_b")
        resp = self.client.get(self.reverse("group_admin_api"))
        self.assertSuccess(resp)
        self.assertEqual([g["name"] for g in resp.data["data"]["results"]], ["B"])

    def test_professor_cannot_open_another_professors_group(self):
        self.login("prof_b")
        resp = self.client.get(self.reverse("group_admin_api"), data={"id": self.group_a.id})
        self.assertFailed(resp, "Group does not exist")

    def test_regular_user_cannot_use_admin_group_api(self):
        self.login("s1")
        resp = self.client.get(self.reverse("group_admin_api"))
        self.assertFailed(resp)

    def test_only_manage_groups_profile_can_create_group(self):
        self.assertTrue(self.prof_a.has_capability(Capability.MANAGE_GROUPS))
        self.login("prof_a")
        resp = self.client.post(self.reverse("group_admin_api"), data={"name": "New", "term": "2026-2"})
        self.assertSuccess(resp)
        new_group = Group.objects.get(name="New")
        self.assertTrue(is_group_professor(self.prof_a, new_group.id))

    def test_add_student_by_username(self):
        self.login("prof_a")
        resp = self.client.post(self.reverse("group_member_admin_api"),
                                data={"group_id": self.group_a.id, "role": "student",
                                      "usernames": ["s3", "nobody"]}, format="json")
        self.assertSuccess(resp)
        self.assertEqual(resp.data["data"]["added"], ["s3"])
        self.assertEqual(resp.data["data"]["not_found"], ["nobody"])
        self.assertTrue(is_group_member(self.s3, self.group_a.id))

    def test_student_role_refuses_professor_account(self):
        self.login("prof_a")
        resp = self.client.post(self.reverse("group_member_admin_api"),
                                data={"group_id": self.group_a.id, "role": "student",
                                      "usernames": ["prof_b"]}, format="json")
        self.assertSuccess(resp)
        self.assertEqual(resp.data["data"]["rejected"], ["prof_b"])
        self.assertFalse(GroupMembership.objects.filter(group=self.group_a, user=self.prof_b).exists())

    def test_removed_student_keeps_history_for_professor_only(self):
        self.login("prof_a")
        resp = self.remove_member(self.group_a, self.s1)
        self.assertSuccess(resp)
        # the submission is not deleted, the professor still sees it
        self.assertTrue(Submission.objects.filter(id=self.sub_s1.id).exists())
        resp = self.client.get(self.reverse("submission_api"), data={"id": self.sub_s1.id})
        self.assertSuccess(resp)
        # the removed student loses the group and the submission is only theirs
        self.login("s1")
        self.assertEqual(self.client.get(self.reverse("my_groups_api")).data["data"], [])
        self.assertFalse(is_group_member(self.s1, self.group_a.id))

    def test_last_professor_cannot_be_removed(self):
        self.login("prof_a")
        resp = self.remove_member(self.group_a, self.prof_a)
        self.assertFailed(resp, "A group needs at least one professor")

    def test_member_changes_are_audited_with_ids_only(self):
        self.login("prof_a")
        self.remove_member(self.group_a, self.s2)
        event = AuditEvent.objects.filter(kind=AuditKind.GROUP_CHANGED).latest("create_time")
        self.assertEqual(event.data["user_id"], self.s2.id)
        self.assertNotIn("s2", str(event.data))


class GroupSubmissionRulesTest(GroupFixture):
    def test_professor_sees_practice_submission_of_own_student(self):
        self.login("prof_a")
        resp = self.client.get(self.reverse("submission_api"), data={"id": self.sub_s1.id})
        self.assertSuccess(resp)
        self.assertEqual(resp.data["data"]["code"], "c1")

    def test_professor_does_not_see_student_of_other_group(self):
        self.login("prof_a")
        resp = self.client.get(self.reverse("submission_api"), data={"id": self.sub_s3.id})
        self.assertFailed(resp, "No permission for this submission")

    def test_professor_does_not_see_group_submission_of_contest(self):
        now = timezone.now()
        contest = Contest.objects.create(title="c", description="d", real_time_rank=True, password=None,
                                         rule_type=ContestRuleType.ACM, start_time=now - timedelta(hours=1),
                                         end_time=now + timedelta(hours=1), created_by=self.prof_b,
                                         allowed_ip_ranges=[])
        contest_sub = Submission.objects.create(user_id=self.s1.id, username="s1", code="cc", language="C++",
                                                problem=self.public_problem, contest=contest)
        self.assertFalse(visible_submissions(self.prof_a).filter(id=contest_sub.id).exists())

    def test_group_submission_list_only_for_own_group(self):
        self.login("prof_a")
        resp = self.client.get(self.reverse("group_submissions_admin_api"),
                               data={"group_id": self.group_a.id, "limit": 10})
        self.assertSuccess(resp)
        self.assertEqual([r["username"] for r in resp.data["data"]["results"]], ["s1"])
        resp = self.client.get(self.reverse("group_submissions_admin_api"),
                               data={"group_id": self.group_b.id, "limit": 10})
        self.assertFailed(resp, "Group does not exist")
        self.assertTrue(AuditEvent.objects.filter(kind=AuditKind.GROUP_SUBMISSIONS_VIEWED).exists())


class GroupRankTest(GroupFixture):
    def setUp(self):
        super().setUp()
        for user, accepted in ((self.s1, 3), (self.s2, 5), (self.s3, 9)):
            profile = user.userprofile
            profile.submission_number = 10
            profile.accepted_number = accepted
            profile.save()

    def test_rank_lists_only_members_of_the_group(self):
        self.login("s1")
        resp = self.client.get(self.reverse("group_rank_api"), data={"group_id": self.group_a.id, "rule": "ACM"})
        self.assertSuccess(resp)
        self.assertEqual([r["user"]["username"] for r in resp.data["data"]["results"]], ["s2", "s1"])

    def test_non_member_cannot_see_group_rank(self):
        self.login("s1")
        resp = self.client.get(self.reverse("group_rank_api"), data={"group_id": self.group_b.id, "rule": "ACM"})
        self.assertFailed(resp, "Group does not exist")

    def test_global_rank_endpoint_is_gone(self):
        from django.urls import NoReverseMatch
        with self.assertRaises(NoReverseMatch):
            self.reverse("user_rank_api")


class ProblemBankRulesTest(GroupFixture):
    def make_bank_problem(self, group, owner):
        data = deepcopy(PROBLEM)
        data["_id"] = "BANK1"
        return Problem.objects.create(created_by=owner, group=group, **data)

    def test_bank_problem_manageable_only_by_group_professors(self):
        bank = self.make_bank_problem(self.group_a, self.prof_a)
        self.assertTrue(can_manage_problem(self.prof_a, bank))
        self.assertFalse(can_manage_problem(self.prof_b, bank))
        self.assertFalse(can_manage_problem(self.prof_all, bank))
        self.assertFalse(can_manage_problem(self.s1, bank))

    def test_admin_list_of_group_bank_only_for_its_professors(self):
        self.make_bank_problem(self.group_a, self.prof_a)
        self.login("prof_a")
        resp = self.client.get(self.reverse("problem_admin_api"), data={"bank": f"group:{self.group_a.id}"})
        self.assertSuccess(resp)
        self.assertEqual(resp.data["data"]["total"], 1)
        self.login("prof_b")
        resp = self.client.get(self.reverse("problem_admin_api"), data={"bank": f"group:{self.group_a.id}"})
        self.assertFailed(resp, "Group does not exist")

    def test_public_list_excludes_group_banks(self):
        self.make_bank_problem(self.group_a, self.prof_a)
        self.login("prof_a")
        resp = self.client.get(self.reverse("problem_admin_api"), data={"limit": 50})
        self.assertSuccess(resp)
        self.assertEqual([p["_id"] for p in resp.data["data"]["results"]], ["P1"])

    def test_student_cannot_see_bank_problem_in_public_list(self):
        self.make_bank_problem(self.group_a, self.prof_a)
        self.public_problem.visible = True
        self.public_problem.save()
        self.login("s1")
        resp = self.client.get(self.reverse("problem_api"), data={"limit": 50})
        self.assertSuccess(resp)
        self.assertEqual([p["_id"] for p in resp.data["data"]["results"]], ["P1"])
        resp = self.client.get(self.reverse("problem_api"), data={"problem_id": "BANK1"})
        self.assertFailed(resp, "Problem does not exist")

    def test_copy_public_problem_into_own_bank(self):
        self.login("prof_a")
        resp = self.client.post(self.reverse("copy_problem_to_bank_api"),
                                data={"id": self.public_problem.id, "display_id": "COPY1",
                                      "group_id": self.group_a.id}, format="json")
        self.assertSuccess(resp)
        copy = Problem.objects.get(_id="COPY1")
        self.assertEqual(copy.group_id, self.group_a.id)
        self.assertEqual(copy.test_case_id, self.public_problem.test_case_id)
        self.assertIsNone(copy.contest_id)

    def test_cannot_copy_into_bank_of_another_group(self):
        self.login("prof_a")
        resp = self.client.post(self.reverse("copy_problem_to_bank_api"),
                                data={"id": self.public_problem.id, "display_id": "COPY2",
                                      "group_id": self.group_b.id}, format="json")
        self.assertFailed(resp, "Group does not exist")

    def test_bank_problem_cannot_go_to_public_repository(self):
        bank = self.make_bank_problem(self.group_a, self.prof_a)
        self.login("prof_a")
        resp = self.client.post(self.reverse("copy_problem_to_bank_api"),
                                data={"id": bank.id, "display_id": "PUB1"}, format="json")
        self.assertFailed(resp, "A group bank problem cannot be published to the public repository here")

    def test_edit_keeps_bank(self):
        bank = self.make_bank_problem(self.group_a, self.prof_a)
        self.login("prof_a")
        payload = {"id": bank.id, "_id": "BANK1", "title": "renamed", "description": "<p>d</p>",
                   "input_description": "i", "output_description": "o", "samples": [{"input": "1", "output": "1"}],
                   "test_case_id": "x", "test_case_score": [], "time_limit": 1000, "memory_limit": 256,
                   "languages": ["C++"], "template": {}, "rule_type": "ACM",
                   "io_mode": {"io_mode": "Standard IO", "input": "input.txt", "output": "output.txt"},
                   "spj": False, "spj_language": None, "spj_code": None, "spj_compile_ok": False,
                   "visible": True, "difficulty": "Low", "tags": ["t"], "hint": "", "source": "",
                   "share_submission": False, "group_id": None}
        resp = self.client.put(self.reverse("problem_admin_api"), data=payload, format="json")
        self.assertSuccess(resp)
        bank.refresh_from_db()
        self.assertEqual(bank.group_id, self.group_a.id)
        self.assertEqual(bank.title, "renamed")


class ImportIntoBankTest(GroupFixture):
    def make_zip(self, problems):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for index, info in enumerate(problems, start=1):
                zf.writestr(f"{index}/problem.json", json.dumps(info))
                zf.writestr(f"{index}/testcase/1.in", "1 1\n")
                zf.writestr(f"{index}/testcase/1.out", "2\n")
        buf.seek(0)
        return SimpleUploadedFile("problems.zip", buf.read(), content_type="application/zip")

    def import_zip(self, problems, bank="public"):
        os.makedirs(settings.TEST_CASE_DIR, exist_ok=True)
        return self.client.post(self.reverse("import_problem_api"),
                                data={"file": self.make_zip(problems), "bank": bank}, format="multipart")

    def test_import_into_group_bank(self):
        self.login("prof_a")
        resp = self.import_zip([IMPORT_PROBLEM], bank=f"group:{self.group_a.id}")
        self.assertSuccess(resp)
        self.assertEqual(Problem.objects.get(_id="IMP1").group_id, self.group_a.id)

    def test_import_into_bank_of_other_group_refused(self):
        self.login("prof_a")
        resp = self.import_zip([IMPORT_PROBLEM], bank=f"group:{self.group_b.id}")
        self.assertFailed(resp, "Group does not exist")
        self.assertFalse(Problem.objects.filter(_id="IMP1").exists())

    def test_duplicate_display_id_is_an_error_not_a_crash(self):
        self.login("prof_a")
        self.assertSuccess(self.import_zip([IMPORT_PROBLEM]))
        resp = self.import_zip([IMPORT_PROBLEM])
        self.assertFailed(resp)
        self.assertIn("already exists", resp.data["data"])

    def test_invalid_problem_rolls_back_the_whole_zip(self):
        self.login("prof_a")
        bad = deepcopy(IMPORT_PROBLEM)
        bad["display_id"] = "IMP2"
        bad["description"] = {"format": "markdown", "value": "# no"}
        resp = self.import_zip([IMPORT_PROBLEM, bad])
        self.assertFailed(resp)
        self.assertIn("markdown is not supported", resp.data["data"])
        self.assertFalse(Problem.objects.filter(_id="IMP1").exists())

    def test_blank_template_parts_are_allowed(self):
        self.login("prof_a")
        info = deepcopy(IMPORT_PROBLEM)
        info["display_id"] = "IMP3"
        info["template"] = {"C++": {"prepend": "", "template": "int main(){}", "append": ""}}
        self.assertSuccess(self.import_zip([info]))
        self.assertTrue(Problem.objects.filter(_id="IMP3").exists())


class PruneSafetyTest(GroupFixture):
    def test_copies_share_test_case_folder_and_prune_sees_them(self):
        from conf.views import TestCasePruneAPI
        os.makedirs(settings.TEST_CASE_DIR, exist_ok=True)
        copy = Problem.objects.create(created_by=self.prof_a, group=self.group_a,
                                      **dict(PROBLEM, _id="SHARED", test_case_id="shared-folder-abcdefghijklmnop"))
        self.assertNotIn("shared-folder-abcdefghijklmnop", TestCasePruneAPI.get_orphan_ids())
        self.assertIsNotNone(copy.id)
