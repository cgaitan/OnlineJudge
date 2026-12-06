import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from wsgiref.util import FileWrapper

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.http import StreamingHttpResponse, FileResponse

from account.access import can_copy_problem, can_manage_contest, is_group_professor
from account.decorators import problem_permission_required, ensure_created_by
from audit.models import AuditKind, record as audit
from contest.models import Contest, ContestStatus
from fps.parser import FPSHelper, FPSParser
from judge.dispatcher import SPJCompiler
from options.options import SysOptions
from submission.models import Submission, JudgeStatus
from utils.api import APIView, CSRFExemptAPIView, validate_serializer, APIError
from utils.constants import Difficulty
from utils.shortcuts import rand_str, natural_sort_key
from utils.tasks import delete_files
from ..models import Problem, ProblemRuleType, ProblemTag
from ..serializers import (CreateContestProblemSerializer, CompileSPJSerializer,
                           CreateProblemSerializer, EditProblemSerializer, EditContestProblemSerializer,
                           ProblemAdminSerializer, TestCaseUploadForm, ContestProblemMakePublicSerializer,
                           AddContestProblemSerializer, ExportProblemSerializer,
                           ExportProblemRequestSerialzier, UploadProblemForm, ImportProblemSerializer,
                           FPSProblemSerializer, CopyProblemToBankSerializer)
from ..utils import TEMPLATE_BASE, build_problem_template


class ImportProblemError(Exception):
    """A problem of an import ZIP is invalid; the whole import is rolled back."""


def bank_from_param(value):
    """
    Parse a bank selector: None or "public" = public repository, "group:<id>" = a group bank.
    Returns (group_id or None, error or None).
    """
    if value in (None, "", "public"):
        return None, None
    if value.startswith("group:") and value[6:].isdigit():
        return int(value[6:]), None
    return None, "Invalid bank"


class TestCaseZipProcessor(object):
    def process_zip(self, uploaded_zip_file, spj, dir=""):
        try:
            zip_file = zipfile.ZipFile(uploaded_zip_file, "r")
        except zipfile.BadZipFile:
            raise APIError("Bad zip file")
        name_list = zip_file.namelist()
        test_case_list = self.filter_name_list(name_list, spj=spj, dir=dir)
        if not test_case_list:
            raise APIError("Empty file")

        test_case_id = rand_str()
        test_case_dir = os.path.join(settings.TEST_CASE_DIR, test_case_id)
        os.mkdir(test_case_dir)
        os.chmod(test_case_dir, 0o710)

        size_cache = {}
        md5_cache = {}

        for item in test_case_list:
            with open(os.path.join(test_case_dir, item), "wb") as f:
                content = zip_file.read(f"{dir}{item}").replace(b"\r\n", b"\n")
                size_cache[item] = len(content)
                if item.endswith(".out"):
                    md5_cache[item] = hashlib.md5(content.rstrip()).hexdigest()
                f.write(content)
        test_case_info = {"spj": spj, "test_cases": {}}

        info = []

        if spj:
            for index, item in enumerate(test_case_list):
                data = {"input_name": item, "input_size": size_cache[item]}
                info.append(data)
                test_case_info["test_cases"][str(index + 1)] = data
        else:
            # ["1.in", "1.out", "2.in", "2.out"] => [("1.in", "1.out"), ("2.in", "2.out")]
            test_case_list = zip(*[test_case_list[i::2] for i in range(2)])
            for index, item in enumerate(test_case_list):
                data = {"stripped_output_md5": md5_cache[item[1]],
                        "input_size": size_cache[item[0]],
                        "output_size": size_cache[item[1]],
                        "input_name": item[0],
                        "output_name": item[1]}
                info.append(data)
                test_case_info["test_cases"][str(index + 1)] = data

        with open(os.path.join(test_case_dir, "info"), "w", encoding="utf-8") as f:
            f.write(json.dumps(test_case_info, indent=4))

        for item in os.listdir(test_case_dir):
            os.chmod(os.path.join(test_case_dir, item), 0o640)

        return info, test_case_id

    def filter_name_list(self, name_list, spj, dir=""):
        ret = []
        prefix = 1
        if spj:
            while True:
                in_name = f"{prefix}.in"
                if f"{dir}{in_name}" in name_list:
                    ret.append(in_name)
                    prefix += 1
                    continue
                else:
                    return sorted(ret, key=natural_sort_key)
        else:
            while True:
                in_name = f"{prefix}.in"
                out_name = f"{prefix}.out"
                if f"{dir}{in_name}" in name_list and f"{dir}{out_name}" in name_list:
                    ret.append(in_name)
                    ret.append(out_name)
                    prefix += 1
                    continue
                else:
                    return sorted(ret, key=natural_sort_key)


class TestCaseAPI(CSRFExemptAPIView, TestCaseZipProcessor):
    request_parsers = ()

    def get(self, request):
        problem_id = request.GET.get("problem_id")
        if not problem_id:
            return self.error("Parameter error, problem_id is required")
        try:
            problem = Problem.objects.get(id=problem_id)
        except Problem.DoesNotExist:
            return self.error("Problem does not exists")

        if problem.contest:
            ensure_created_by(problem.contest, request.user)
        else:
            ensure_created_by(problem, request.user)

        test_case_dir = os.path.join(settings.TEST_CASE_DIR, problem.test_case_id)
        if not os.path.isdir(test_case_dir):
            return self.error("Test case does not exists")
        name_list = self.filter_name_list(os.listdir(test_case_dir), problem.spj)
        name_list.append("info")
        file_name = os.path.join(test_case_dir, problem.test_case_id + ".zip")
        with zipfile.ZipFile(file_name, "w") as file:
            for test_case in name_list:
                file.write(f"{test_case_dir}/{test_case}", test_case)
        response = StreamingHttpResponse(FileWrapper(open(file_name, "rb")),
                                         content_type="application/octet-stream")

        response["Content-Disposition"] = f"attachment; filename=problem_{problem.id}_test_cases.zip"
        response["Content-Length"] = os.path.getsize(file_name)
        audit(request, AuditKind.TEST_CASE_DOWNLOADED, {"problem_id": problem.id, "contest_id": problem.contest_id})
        return response

    def post(self, request):
        form = TestCaseUploadForm(request.POST, request.FILES)
        if form.is_valid():
            spj = form.cleaned_data["spj"] == "true"
            file = form.cleaned_data["file"]
        else:
            return self.error("Upload failed")
        zip_file = f"/tmp/{rand_str()}.zip"
        with open(zip_file, "wb") as f:
            for chunk in file:
                f.write(chunk)
        info, test_case_id = self.process_zip(zip_file, spj=spj)
        os.remove(zip_file)
        return self.success({"id": test_case_id, "info": info, "spj": spj})


class CompileSPJAPI(APIView):
    @validate_serializer(CompileSPJSerializer)
    def post(self, request):
        data = request.data
        spj_version = rand_str(8)
        error = SPJCompiler(data["spj_code"], spj_version, data["spj_language"]).compile_spj()
        if error:
            return self.error(error)
        else:
            return self.success()


class ProblemBase(APIView):
    def common_checks(self, request):
        data = request.data
        if data["spj"]:
            if not data["spj_language"] or not data["spj_code"]:
                return "Invalid spj"
            if not data["spj_compile_ok"]:
                return "SPJ code must be compiled successfully"
            data["spj_version"] = hashlib.md5(
                (data["spj_language"] + ":" + data["spj_code"]).encode("utf-8")).hexdigest()
        else:
            data["spj_language"] = None
            data["spj_code"] = None
        if data["rule_type"] == ProblemRuleType.OI:
            total_score = 0
            for item in data["test_case_score"]:
                if item["score"] <= 0:
                    return "Invalid score"
                else:
                    total_score += item["score"]
            data["total_score"] = total_score
        data["languages"] = list(data["languages"])


class ProblemAPI(ProblemBase):
    @problem_permission_required
    @validate_serializer(CreateProblemSerializer)
    def post(self, request):
        data = request.data
        _id = data["_id"]
        if not _id:
            return self.error("Display ID is required")
        group_id = data.get("group_id")
        if group_id is not None and not is_group_professor(request.user, group_id):
            return self.error("Group does not exist")
        if Problem.objects.filter(_id=_id, contest_id__isnull=True, group_id=group_id).exists():
            return self.error("Display ID already exists")

        error_info = self.common_checks(request)
        if error_info:
            return self.error(error_info)

        # todo check filename and score info
        tags = data.pop("tags")
        data["created_by"] = request.user
        problem = Problem.objects.create(**data)

        for item in tags:
            try:
                tag = ProblemTag.objects.get(name=item)
            except ProblemTag.DoesNotExist:
                tag = ProblemTag.objects.create(name=item)
            problem.tags.add(tag)
        return self.success(ProblemAdminSerializer(problem).data)

    @problem_permission_required
    def get(self, request):
        problem_id = request.GET.get("id")
        rule_type = request.GET.get("rule_type")
        user = request.user
        if problem_id:
            try:
                problem = Problem.objects.get(id=problem_id)
                ensure_created_by(problem, request.user)
                return self.success(ProblemAdminSerializer(problem).data)
            except Problem.DoesNotExist:
                return self.error("Problem does not exist")

        # bank=public (default) or bank=group:<id> (GRP-3)
        group_id, error = bank_from_param(request.GET.get("bank"))
        if error:
            return self.error(error)
        if group_id is not None:
            if not is_group_professor(user, group_id):
                return self.error("Group does not exist")
            problems = Problem.objects.filter(contest_id__isnull=True, group_id=group_id).order_by("-create_time")
        else:
            problems = Problem.objects.filter(contest_id__isnull=True, group_id__isnull=True).order_by("-create_time")
            if request.GET.get("for_copy") and user.is_admin_role():
                # Source list for "add to activity" / "copy to bank": every visible public
                # problem, the same rule as can_copy_problem (account/access.py)
                problems = problems.filter(visible=True)
            elif not user.can_mgmt_all_problem():
                problems = problems.filter(created_by=user)
        if rule_type:
            if rule_type not in ProblemRuleType.choices():
                return self.error("Invalid rule_type")
            else:
                problems = problems.filter(rule_type=rule_type)

        keyword = request.GET.get("keyword", "").strip()
        if keyword:
            problems = problems.filter(Q(title__icontains=keyword) | Q(_id__icontains=keyword))
        return self.success(self.paginate_data(request, problems, ProblemAdminSerializer))

    @problem_permission_required
    @validate_serializer(EditProblemSerializer)
    def put(self, request):
        data = request.data
        problem_id = data.pop("id")
        # The bank of a problem never changes on edit (use copy to move a problem)
        data.pop("group_id", None)

        try:
            problem = Problem.objects.get(id=problem_id)
            ensure_created_by(problem, request.user)
        except Problem.DoesNotExist:
            return self.error("Problem does not exist")

        _id = data["_id"]
        if not _id:
            return self.error("Display ID is required")
        if Problem.objects.exclude(id=problem_id).filter(_id=_id, contest_id__isnull=True,
                                                         group_id=problem.group_id).exists():
            return self.error("Display ID already exists")

        error_info = self.common_checks(request)
        if error_info:
            return self.error(error_info)
        # todo check filename and score info
        tags = data.pop("tags")
        data["languages"] = list(data["languages"])

        for k, v in data.items():
            setattr(problem, k, v)
        problem.save()

        problem.tags.remove(*problem.tags.all())
        for tag in tags:
            try:
                tag = ProblemTag.objects.get(name=tag)
            except ProblemTag.DoesNotExist:
                tag = ProblemTag.objects.create(name=tag)
            problem.tags.add(tag)

        return self.success()

    @problem_permission_required
    def delete(self, request):
        id = request.GET.get("id")
        if not id:
            return self.error("Invalid parameter, id is required")
        try:
            problem = Problem.objects.get(id=id, contest_id__isnull=True)
        except Problem.DoesNotExist:
            return self.error("Problem does not exists")
        ensure_created_by(problem, request.user)
        # d = os.path.join(settings.TEST_CASE_DIR, problem.test_case_id)
        # if os.path.isdir(d):
        #     shutil.rmtree(d, ignore_errors=True)
        problem.delete()
        return self.success()


class ContestProblemAPI(ProblemBase):
    @validate_serializer(CreateContestProblemSerializer)
    def post(self, request):
        data = request.data
        # Contest problems never belong to a group bank
        data.pop("group_id", None)
        try:
            contest = Contest.objects.get(id=data.pop("contest_id"))
            ensure_created_by(contest, request.user)
        except Contest.DoesNotExist:
            return self.error("Contest does not exist")

        if data["rule_type"] != contest.rule_type:
            return self.error("Invalid rule type")

        _id = data["_id"]
        if not _id:
            return self.error("Display ID is required")

        if Problem.objects.filter(_id=_id, contest=contest).exists():
            return self.error("Duplicate Display id")

        error_info = self.common_checks(request)
        if error_info:
            return self.error(error_info)

        # todo check filename and score info
        data["contest"] = contest
        tags = data.pop("tags")
        data["created_by"] = request.user
        problem = Problem.objects.create(**data)

        for item in tags:
            try:
                tag = ProblemTag.objects.get(name=item)
            except ProblemTag.DoesNotExist:
                tag = ProblemTag.objects.create(name=item)
            problem.tags.add(tag)
        return self.success(ProblemAdminSerializer(problem).data)

    def get(self, request):
        problem_id = request.GET.get("id")
        contest_id = request.GET.get("contest_id")
        user = request.user
        if problem_id:
            try:
                problem = Problem.objects.get(id=problem_id)
                ensure_created_by(problem.contest, user)
            except Problem.DoesNotExist:
                return self.error("Problem does not exist")
            return self.success(ProblemAdminSerializer(problem).data)

        if not contest_id:
            return self.error("Contest id is required")
        try:
            contest = Contest.objects.get(id=contest_id)
            ensure_created_by(contest, user)
        except Contest.DoesNotExist:
            return self.error("Contest does not exist")
        problems = Problem.objects.filter(contest=contest).order_by("-create_time")
        if user.is_admin():
            problems = problems.filter(contest__created_by=user)
        keyword = request.GET.get("keyword")
        if keyword:
            problems = problems.filter(title__contains=keyword)
        return self.success(self.paginate_data(request, problems, ProblemAdminSerializer))

    @validate_serializer(EditContestProblemSerializer)
    def put(self, request):
        data = request.data
        user = request.user
        data.pop("group_id", None)

        try:
            contest = Contest.objects.get(id=data.pop("contest_id"))
            ensure_created_by(contest, user)
        except Contest.DoesNotExist:
            return self.error("Contest does not exist")

        if data["rule_type"] != contest.rule_type:
            return self.error("Invalid rule type")

        problem_id = data.pop("id")

        try:
            problem = Problem.objects.get(id=problem_id, contest=contest)
        except Problem.DoesNotExist:
            return self.error("Problem does not exist")

        _id = data["_id"]
        if not _id:
            return self.error("Display ID is required")
        if Problem.objects.exclude(id=problem_id).filter(_id=_id, contest=contest).exists():
            return self.error("Display ID already exists")

        error_info = self.common_checks(request)
        if error_info:
            return self.error(error_info)
        # todo check filename and score info
        tags = data.pop("tags")
        data["languages"] = list(data["languages"])

        for k, v in data.items():
            setattr(problem, k, v)
        problem.save()

        problem.tags.remove(*problem.tags.all())
        for tag in tags:
            try:
                tag = ProblemTag.objects.get(name=tag)
            except ProblemTag.DoesNotExist:
                tag = ProblemTag.objects.create(name=tag)
            problem.tags.add(tag)
        return self.success()

    def delete(self, request):
        id = request.GET.get("id")
        if not id:
            return self.error("Invalid parameter, id is required")
        try:
            problem = Problem.objects.get(id=id, contest_id__isnull=False)
        except Problem.DoesNotExist:
            return self.error("Problem does not exists")
        ensure_created_by(problem.contest, request.user)
        if Submission.objects.filter(problem=problem).exists():
            return self.error("Can't delete the problem as it has submissions")
        # d = os.path.join(settings.TEST_CASE_DIR, problem.test_case_id)
        # if os.path.isdir(d):
        #    shutil.rmtree(d, ignore_errors=True)
        problem.delete()
        return self.success()


class MakeContestProblemPublicAPIView(APIView):
    @validate_serializer(ContestProblemMakePublicSerializer)
    @problem_permission_required
    def post(self, request):
        data = request.data
        display_id = data.get("display_id")
        if Problem.objects.filter(_id=display_id, contest_id__isnull=True).exists():
            return self.error("Duplicate display ID")

        try:
            problem = Problem.objects.select_related("contest").get(id=data["id"])
        except Problem.DoesNotExist:
            return self.error("Problem does not exist")
        # Only the admins of the contest may publish its problems (before: any professor)
        if not can_copy_problem(request.user, problem):
            return self.error("Problem does not exist")

        if not problem.contest or problem.is_public:
            return self.error("Already be a public problem")
        audit(request, AuditKind.PROBLEM_COPIED, {"problem_id": problem.id, "to": "public"})
        problem.is_public = True
        problem.save()
        # https://docs.djangoproject.com/en/1.11/topics/db/queries/#copying-model-instances
        tags = problem.tags.all()
        problem.pk = None
        problem.contest = None
        problem._id = display_id
        problem.visible = False
        problem.submission_number = problem.accepted_number = 0
        problem.statistic_info = {}
        problem.save()
        problem.tags.set(tags)
        return self.success()


class CopyProblemToBankAPI(APIView):
    """
    Copy a problem to the public repository (group_id null) or to a group bank (GRP-2/3).
    The copy keeps the test_case_id folder of the source: test cases are shared, so
    editing a copy must upload a new folder (it does), and PruneTestCase counts every
    problem that references a folder. A copy never changes the source.
    """

    @validate_serializer(CopyProblemToBankSerializer)
    @problem_permission_required
    def post(self, request):
        data = request.data
        group_id = data.get("group_id")
        if group_id is not None and not is_group_professor(request.user, group_id):
            return self.error("Group does not exist")
        display_id = data["display_id"]
        try:
            problem = Problem.objects.select_related("contest").get(id=data["id"])
        except Problem.DoesNotExist:
            return self.error("Problem does not exist")
        if not can_copy_problem(request.user, problem):
            return self.error("Problem does not exist")
        # Activity problems (contest) never go to a bank here; they have their own paths
        if problem.contest_id is not None:
            return self.error("Activity problems cannot be copied to a bank")
        if problem.group_id is not None and problem.group_id == group_id:
            return self.error("Already in this bank")
        if problem.group_id is None and group_id is None:
            return self.error("Already be a public problem")
        if problem.group_id is not None and group_id is None:
            return self.error("A group bank problem cannot be published to the public repository here")
        if Problem.objects.filter(_id=display_id, contest_id__isnull=True, group_id=group_id).exists():
            return self.error("Duplicate display ID")

        audit(request, AuditKind.PROBLEM_COPIED, {"problem_id": problem.id, "to_group": group_id,
                                                  "from_contest": problem.contest_id})
        tags = list(problem.tags.all())
        problem.pk = None
        problem.contest = None
        problem.group_id = group_id
        problem._id = display_id
        problem.is_public = group_id is None
        problem.visible = False
        problem.submission_number = problem.accepted_number = 0
        problem.statistic_info = {}
        problem.save()
        problem.tags.set(tags)
        return self.success({"id": problem.id})


class AddContestProblemAPI(APIView):
    @validate_serializer(AddContestProblemSerializer)
    def post(self, request):
        data = request.data
        try:
            contest = Contest.objects.get(id=data["contest_id"])
            problem = Problem.objects.select_related("contest").get(id=data["problem_id"])
        except (Contest.DoesNotExist, Problem.DoesNotExist):
            return self.error("Contest or Problem does not exist")
        # Before: no check at all, so any professor could copy any problem (including
        # another professor's exam problem and its test cases) into any contest.
        if not can_manage_contest(request.user, contest) or not can_copy_problem(request.user, problem):
            return self.error("Contest or Problem does not exist")
        # A problem of another rule type would be scored with the wrong rules in this activity
        # (the edit path refuses it too: "Invalid rule type")
        if problem.rule_type != contest.rule_type:
            return self.error("Problem type (%s) does not match the activity type (%s)" % (problem.rule_type, contest.rule_type))
        audit(request, AuditKind.PROBLEM_COPIED, {"problem_id": problem.id, "to_contest": contest.id})

        if contest.status == ContestStatus.CONTEST_ENDED:
            return self.error("Contest has ended")
        if Problem.objects.filter(contest=contest, _id=data["display_id"]).exists():
            return self.error("Duplicate display id in this contest")

        tags = problem.tags.all()
        problem.pk = None
        problem.contest = contest
        problem.group = None
        problem.is_public = True
        problem.visible = True
        problem._id = request.data["display_id"]
        problem.submission_number = problem.accepted_number = 0
        problem.statistic_info = {}
        problem.save()
        problem.tags.set(tags)
        return self.success()


class ExportProblemAPI(APIView):
    def choose_answers(self, user, problem):
        ret = []
        for item in problem.languages:
            submission = Submission.objects.filter(problem=problem,
                                                   user_id=user.id,
                                                   language=item,
                                                   result=JudgeStatus.ACCEPTED).order_by("-create_time").first()
            if submission:
                ret.append({"language": submission.language, "code": submission.code})
        return ret

    def process_one_problem(self, zip_file, user, problem, index):
        info = ExportProblemSerializer(problem).data
        info["answers"] = self.choose_answers(user, problem=problem)
        compression = zipfile.ZIP_DEFLATED
        zip_file.writestr(zinfo_or_arcname=f"{index}/problem.json",
                          data=json.dumps(info, indent=4),
                          compress_type=compression)
        problem_test_case_dir = os.path.join(settings.TEST_CASE_DIR, problem.test_case_id)
        with open(os.path.join(problem_test_case_dir, "info")) as f:
            info = json.load(f)
        for k, v in info["test_cases"].items():
            zip_file.write(filename=os.path.join(problem_test_case_dir, v["input_name"]),
                           arcname=f"{index}/testcase/{v['input_name']}",
                           compress_type=compression)
            if not info["spj"]:
                zip_file.write(filename=os.path.join(problem_test_case_dir, v["output_name"]),
                               arcname=f"{index}/testcase/{v['output_name']}",
                               compress_type=compression)

    @validate_serializer(ExportProblemRequestSerialzier)
    def get(self, request):
        problems = Problem.objects.filter(id__in=request.data["problem_id"])
        for problem in problems:
            if problem.contest:
                ensure_created_by(problem.contest, request.user)
            else:
                ensure_created_by(problem, request.user)
        audit(request, AuditKind.PROBLEM_EXPORTED, {"problem_ids": [p.id for p in problems]})
        path = f"/tmp/{rand_str()}.zip"
        with zipfile.ZipFile(path, "w") as zip_file:
            for index, problem in enumerate(problems):
                self.process_one_problem(zip_file=zip_file, user=request.user, problem=problem, index=index + 1)
        delete_files.send_with_options(args=(path,), delay=300_000)
        resp = FileResponse(open(path, "rb"))
        resp["Content-Type"] = "application/zip"
        resp["Content-Disposition"] = "attachment;filename=problem-export.zip"
        return resp


class ImportProblemAPI(CSRFExemptAPIView, TestCaseZipProcessor):
    """
    Import a QDUOJ ZIP (format: .ai/projects/PROBLEM_PACKAGE.md) into the public
    repository or into a group bank (form field ``bank``: "public" or "group:<id>").

    The whole ZIP is one transaction: one invalid problem rolls back every problem
    and removes the test case folders it created. Errors are returned, never raised
    as 500s (roadmap GRP-4).
    """
    request_parsers = ()

    def post(self, request):
        form = UploadProblemForm(request.POST, request.FILES)
        if not form.is_valid():
            return self.error("Upload failed")
        group_id, error = bank_from_param(request.POST.get("bank"))
        if error:
            return self.error(error)
        if group_id is not None and not is_group_professor(request.user, group_id):
            return self.error("Group does not exist")

        tmp_file = f"/tmp/{rand_str()}.zip"
        created_dirs = []
        try:
            with open(tmp_file, "wb") as f:
                for chunk in form.cleaned_data["file"]:
                    f.write(chunk)
            with zipfile.ZipFile(tmp_file, "r") as zip_file:
                count = sum(1 for item in zip_file.namelist() if "/problem.json" in item)
                try:
                    with transaction.atomic():
                        for index in range(1, count + 1):
                            self._import_one(request.user, tmp_file, zip_file, index, group_id, created_dirs)
                except ImportProblemError as e:
                    self._remove_test_cases(created_dirs)
                    return self.error(str(e))
                except APIError as e:
                    self._remove_test_cases(created_dirs)
                    return self.error(e.msg)
        except zipfile.BadZipFile:
            return self.error("Bad zip file")
        finally:
            if os.path.exists(tmp_file):
                os.remove(tmp_file)
        return self.success({"import_count": count})

    @staticmethod
    def _remove_test_cases(test_case_ids):
        for test_case_id in test_case_ids:
            shutil.rmtree(os.path.join(settings.TEST_CASE_DIR, test_case_id), ignore_errors=True)

    def _import_one(self, user, tmp_file, zip_file, index, group_id, created_dirs):
        try:
            with zip_file.open(f"{index}/problem.json") as f:
                raw = json.load(f)
        except KeyError:
            raise ImportProblemError(f"Folder {index}/ has no problem.json. Number the folders 1, 2, ... without gaps")
        except ValueError:
            raise ImportProblemError(f"{index}/problem.json is not valid JSON")

        serializer = ImportProblemSerializer(data=raw)
        if not serializer.is_valid():
            raise ImportProblemError(f"Invalid problem format in folder {index}: {serializer.errors}")
        info = serializer.data

        for field in ("description", "input_description", "output_description", "hint"):
            if info[field]["format"] != "html":
                raise ImportProblemError(f"Folder {index}: {field} must use format html (markdown is not supported)")
        for language in info["template"].keys():
            if language not in SysOptions.language_names:
                raise ImportProblemError(f"Unsupported language {language}")

        display_id = info["display_id"][:24]
        if Problem.objects.filter(_id=display_id, contest_id__isnull=True, group_id=group_id).exists():
            raise ImportProblemError(f"Display ID {display_id} already exists in the target bank (folder {index})")

        for k, v in info["template"].items():
            info["template"][k] = build_problem_template(v["prepend"], v["template"], v["append"])

        spj = info["spj"] is not None
        rule_type = info["rule_type"]
        # OI is disabled for now: an OI problem is loaded as ACM
        rule_type = ProblemRuleType.ACM
        test_case_score = info["test_case_score"] or []

        # process test case
        _, test_case_id = self.process_zip(tmp_file, spj=spj, dir=f"{index}/testcase/")
        created_dirs.append(test_case_id)

        problem_obj = Problem.objects.create(_id=display_id,
                                             title=info["title"],
                                             description=info["description"]["value"],
                                             input_description=info["input_description"]["value"],
                                             output_description=info["output_description"]["value"],
                                             hint=info["hint"]["value"],
                                             test_case_score=test_case_score,
                                             time_limit=info["time_limit"],
                                             memory_limit=info["memory_limit"],
                                             samples=info["samples"],
                                             template=info["template"],
                                             rule_type=rule_type,
                                             source=info["source"],
                                             spj=spj,
                                             spj_code=info["spj"]["code"] if spj else None,
                                             spj_language=info["spj"]["language"] if spj else None,
                                             spj_version=rand_str(8) if spj else "",
                                             languages=SysOptions.language_names,
                                             created_by=user,
                                             group_id=group_id,
                                             visible=False,
                                             difficulty=Difficulty.MID,
                                             total_score=sum(item["score"] for item in test_case_score)
                                             if rule_type == ProblemRuleType.OI else 0,
                                             test_case_id=test_case_id
                                             )
        for tag_name in info["tags"]:
            tag_obj, _ = ProblemTag.objects.get_or_create(name=tag_name)
            problem_obj.tags.add(tag_obj)


class FPSProblemImport(CSRFExemptAPIView):
    request_parsers = ()

    def _create_problem(self, problem_data, creator):
        if problem_data["time_limit"]["unit"] == "ms":
            time_limit = problem_data["time_limit"]["value"]
        else:
            time_limit = problem_data["time_limit"]["value"] * 1000
        template = {}
        prepend = {}
        append = {}
        for t in problem_data["prepend"]:
            prepend[t["language"]] = t["code"]
        for t in problem_data["append"]:
            append[t["language"]] = t["code"]
        for t in problem_data["template"]:
            our_lang = lang = t["language"]
            if lang == "Python":
                our_lang = "Python3"
            template[our_lang] = TEMPLATE_BASE.format(prepend.get(lang, ""), t["code"], append.get(lang, ""))
        spj = problem_data["spj"] is not None
        Problem.objects.create(_id=f"fps-{rand_str(4)}",
                               title=problem_data["title"],
                               description=problem_data["description"],
                               input_description=problem_data["input"],
                               output_description=problem_data["output"],
                               hint=problem_data["hint"],
                               test_case_score=problem_data["test_case_score"],
                               time_limit=time_limit,
                               memory_limit=problem_data["memory_limit"]["value"],
                               samples=problem_data["samples"],
                               template=template,
                               rule_type=ProblemRuleType.ACM,
                               source=problem_data.get("source", ""),
                               spj=spj,
                               spj_code=problem_data["spj"]["code"] if spj else None,
                               spj_language=problem_data["spj"]["language"] if spj else None,
                               spj_version=rand_str(8) if spj else "",
                               visible=False,
                               languages=SysOptions.language_names,
                               created_by=creator,
                               difficulty=Difficulty.MID,
                               test_case_id=problem_data["test_case_id"])

    def post(self, request):
        form = UploadProblemForm(request.POST, request.FILES)
        if form.is_valid():
            file = form.cleaned_data["file"]
            with tempfile.NamedTemporaryFile("wb") as tf:
                for chunk in file.chunks(4096):
                    tf.file.write(chunk)

                tf.file.flush()
                os.fsync(tf.file)

                problems = FPSParser(tf.name).parse()
        else:
            return self.error("Parse upload file error")

        helper = FPSHelper()
        with transaction.atomic():
            for _problem in problems:
                test_case_id = rand_str()
                test_case_dir = os.path.join(settings.TEST_CASE_DIR, test_case_id)
                os.mkdir(test_case_dir)
                score = []
                for item in helper.save_test_case(_problem, test_case_dir)["test_cases"].values():
                    score.append({"score": 0, "input_name": item["input_name"],
                                  "output_name": item.get("output_name")})
                problem_data = helper.save_image(_problem, settings.UPLOAD_DIR, settings.UPLOAD_PREFIX)
                s = FPSProblemSerializer(data=problem_data)
                if not s.is_valid():
                    return self.error(f"Parse FPS file error: {s.errors}")
                problem_data = s.data
                problem_data["test_case_id"] = test_case_id
                problem_data["test_case_score"] = score
                self._create_problem(problem_data, request.user)
        return self.success({"import_count": len(problems)})
