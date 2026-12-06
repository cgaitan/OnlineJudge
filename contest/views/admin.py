import copy
import os
import zipfile

import dateutil.parser
from django.db.models import Q
from django.http import FileResponse
from django.utils.timezone import now
from utils.ip_ranges import parse_ip_range

from account.access import is_contest_participant, manageable_groups, professor_group_ids
from account.single_session import reset_sessions
from account.decorators import check_contest_permission, ensure_created_by
from account.models import User
from audit.models import AuditKind, record as audit
from group.models import GroupMembership, GroupRole
from problem.models import Problem
from submission.models import Submission, JudgeStatus
from utils.api import APIView, validate_serializer
from utils.cache import cache
from utils.constants import CacheKey
from utils.shortcuts import rand_str
from utils.tasks import delete_files
from ..activity import hash_code, new_codes, problem_order, sheet_html
from ..kinds import ActivityKind, get_kind
from ..models import Contest, ContestAnnouncement, ACMContestRank, ActivityParticipant
from ..serializers import (ContestAnnouncementSerializer, ContestAdminSerializer,
                           CreateConetestSeriaizer, CreateContestAnnouncementSerializer,
                           EditConetestSeriaizer, EditContestAnnouncementSerializer,
                           ACMContesHelperSerializer, )


def pop_activity_fields(data, user):
    """
    Pop the activity fields from ``data`` (ROADMAP ACT-1, ACT-2, ACT-5). Returns
    ``(error, fields, groups)``: ``fields`` holds the model values that were sent, and
    ``groups`` the Group objects (None when the client did not send the list). Only groups
    the user manages can be attached.
    """
    fields = {}
    kind = data.pop("kind", None)
    if kind is not None:
        fields["kind"] = kind
    group_ids = data.pop("participant_group_ids", None)
    shuffle = data.pop("shuffle_problems", None)
    if shuffle is not None:
        fields["shuffle_problems"] = shuffle
    team_mode = data.pop("team_mode", None)
    if team_mode is not None:
        fields["team_mode"] = team_mode
    show_failed_case = data.pop("show_failed_case", None)
    if show_failed_case is not None:
        fields["show_failed_case"] = show_failed_case
    if "freeze_minutes" in data:
        # 0 or null: no freeze
        fields["freeze_minutes"] = data.pop("freeze_minutes") or None
    groups = None
    if group_ids is not None:
        wanted = set(group_ids)
        groups = list(manageable_groups(user).filter(id__in=wanted))
        if len(groups) != len(wanted):
            return "Group does not exist", None, None
    return None, fields, groups


def check_freeze(freeze_minutes, start_time, end_time):
    """The freeze must start after the activity starts (task 0011)."""
    if not freeze_minutes:
        return None
    if freeze_minutes >= (end_time - start_time).total_seconds() / 60:
        return "The freeze must start after the activity starts"
    return None


class ContestAPI(APIView):
    @validate_serializer(CreateConetestSeriaizer)
    def post(self, request):
        data = request.data
        data["start_time"] = dateutil.parser.parse(data["start_time"])
        data["end_time"] = dateutil.parser.parse(data["end_time"])
        data["created_by"] = request.user
        if data["end_time"] <= data["start_time"]:
            return self.error("Start time must occur earlier than end time")
        if data.get("password") and data["password"] == "":
            data["password"] = None
        for ip_range in data["allowed_ip_ranges"]:
            try:
                parse_ip_range(ip_range)
            except ValueError:
                return self.error(f"{ip_range} is not a valid IP range (CIDR, first-last or one IP)")
        error, fields, groups = pop_activity_fields(data, request.user)
        if error:
            return self.error(error)
        kind = get_kind(fields.get("kind", ActivityKind.CONTEST))
        if kind.requires_groups and not groups:
            return self.error("Workshops and exams need at least one group")
        if kind.requires_access_code:
            data["password"] = None
        if not kind.allows_shuffle:
            fields["shuffle_problems"] = False
        if not kind.allows_teams:
            fields["team_mode"] = False
        error = check_freeze(fields.get("freeze_minutes"), data["start_time"], data["end_time"])
        if error:
            return self.error(error)
        data.update(fields)
        contest = Contest.objects.create(**data)
        if groups is not None:
            contest.participant_groups.set(groups)
        return self.success(ContestAdminSerializer(contest).data)

    @validate_serializer(EditConetestSeriaizer)
    def put(self, request):
        data = request.data
        try:
            contest = Contest.objects.get(id=data.pop("id"))
            ensure_created_by(contest, request.user)
        except Contest.DoesNotExist:
            return self.error("Contest does not exist")
        data["start_time"] = dateutil.parser.parse(data["start_time"])
        data["end_time"] = dateutil.parser.parse(data["end_time"])
        if data["end_time"] <= data["start_time"]:
            return self.error("Start time must occur earlier than end time")
        if not data["password"]:
            data["password"] = None
        for ip_range in data["allowed_ip_ranges"]:
            try:
                parse_ip_range(ip_range)
            except ValueError:
                return self.error(f"{ip_range} is not a valid IP range (CIDR, first-last or one IP)")
        error, fields, groups = pop_activity_fields(data, request.user)
        if error:
            return self.error(error)
        kind = get_kind(fields.get("kind", contest.kind))
        has_groups = bool(groups) if groups is not None else contest.participant_groups.exists()
        if kind.requires_groups and not has_groups:
            return self.error("Workshops and exams need at least one group")
        if kind.requires_access_code:
            data["password"] = None
        if "shuffle_problems" in fields and not kind.allows_shuffle:
            fields["shuffle_problems"] = False
        if "team_mode" in fields and not kind.allows_teams:
            fields["team_mode"] = False
        if "freeze_minutes" in fields:
            error = check_freeze(fields["freeze_minutes"], data["start_time"], data["end_time"])
            if error:
                return self.error(error)
        if "team_mode" in fields and fields["team_mode"] != contest.team_mode:
            # Scoreboard rows change between individual and team mode
            cache.delete(f"{CacheKey.contest_rank_cache}:{contest.id}")
        if not contest.real_time_rank and data.get("real_time_rank"):
            cache_key = f"{CacheKey.contest_rank_cache}:{contest.id}"
            cache.delete(cache_key)

        data.update(fields)
        for k, v in data.items():
            setattr(contest, k, v)
        contest.save()
        if groups is not None:
            contest.participant_groups.set(groups)
        return self.success(ContestAdminSerializer(contest).data)

    def get(self, request):
        contest_id = request.GET.get("id")
        if contest_id:
            try:
                contest = Contest.objects.get(id=contest_id)
                ensure_created_by(contest, request.user)
                return self.success(ContestAdminSerializer(contest).data)
            except Contest.DoesNotExist:
                return self.error("Contest does not exist")

        contests = Contest.objects.all().order_by("-create_time")
        if request.user.is_admin():
            # Creator, or a professor of one of the activity's groups (ROADMAP ACT-2)
            contests = contests.filter(Q(created_by=request.user) |
                                       Q(participant_groups__in=professor_group_ids(request.user))).distinct()

        keyword = request.GET.get("keyword")
        if keyword:
            contests = contests.filter(title__contains=keyword)
        return self.success(self.paginate_data(request, contests, ContestAdminSerializer))


class ContestAnnouncementAPI(APIView):
    @validate_serializer(CreateContestAnnouncementSerializer)
    def post(self, request):
        """
        Create one contest_announcement.
        """
        data = request.data
        try:
            contest = Contest.objects.get(id=data.pop("contest_id"))
            ensure_created_by(contest, request.user)
            data["contest"] = contest
            data["created_by"] = request.user
        except Contest.DoesNotExist:
            return self.error("Contest does not exist")
        announcement = ContestAnnouncement.objects.create(**data)
        return self.success(ContestAnnouncementSerializer(announcement).data)

    @validate_serializer(EditContestAnnouncementSerializer)
    def put(self, request):
        """
        update contest_announcement
        """
        data = request.data
        try:
            contest_announcement = ContestAnnouncement.objects.get(id=data.pop("id"))
            ensure_created_by(contest_announcement, request.user)
        except ContestAnnouncement.DoesNotExist:
            return self.error("Contest announcement does not exist")
        for k, v in data.items():
            setattr(contest_announcement, k, v)
        contest_announcement.save()
        return self.success()

    def delete(self, request):
        """
        Delete one contest_announcement.
        """
        contest_announcement_id = request.GET.get("id")
        if contest_announcement_id:
            if request.user.is_admin():
                ContestAnnouncement.objects.filter(id=contest_announcement_id,
                                                   contest__created_by=request.user).delete()
            else:
                ContestAnnouncement.objects.filter(id=contest_announcement_id).delete()
        return self.success()

    def get(self, request):
        """
        Get one contest_announcement or contest_announcement list.
        """
        contest_announcement_id = request.GET.get("id")
        if contest_announcement_id:
            try:
                contest_announcement = ContestAnnouncement.objects.get(id=contest_announcement_id)
                ensure_created_by(contest_announcement, request.user)
                return self.success(ContestAnnouncementSerializer(contest_announcement).data)
            except ContestAnnouncement.DoesNotExist:
                return self.error("Contest announcement does not exist")

        contest_id = request.GET.get("contest_id")
        if not contest_id:
            return self.error("Parameter error")
        contest_announcements = ContestAnnouncement.objects.filter(contest_id=contest_id)
        if request.user.is_admin():
            contest_announcements = contest_announcements.filter(created_by=request.user)
        keyword = request.GET.get("keyword")
        if keyword:
            contest_announcements = contest_announcements.filter(title__contains=keyword)
        return self.success(ContestAnnouncementSerializer(contest_announcements, many=True).data)


class ACMContestHelper(APIView):
    @check_contest_permission(check_type="ranks")
    def get(self, request):
        ranks = ACMContestRank.objects.filter(contest=self.contest, accepted_number__gt=0) \
            .values("id", "user__username", "user__userprofile__real_name", "submission_info")
        results = []
        for rank in ranks:
            for problem_id, info in rank["submission_info"].items():
                if info["is_ac"]:
                    results.append({
                        "id": rank["id"],
                        "username": rank["user__username"],
                        "real_name": rank["user__userprofile__real_name"],
                        "problem_id": problem_id,
                        "ac_info": info,
                        "checked": info.get("checked", False)
                    })
        results.sort(key=lambda x: -x["ac_info"]["ac_time"])
        return self.success(results)

    @check_contest_permission(check_type="ranks")
    @validate_serializer(ACMContesHelperSerializer)
    def put(self, request):
        data = request.data
        try:
            rank = ACMContestRank.objects.get(pk=data["rank_id"])
        except ACMContestRank.DoesNotExist:
            return self.error("Rank id does not exist")
        problem_rank_status = rank.submission_info.get(data["problem_id"])
        if not problem_rank_status:
            return self.error("Problem id does not exist")
        problem_rank_status["checked"] = data["checked"]
        rank.save(update_fields=("submission_info",))
        return self.success()


class DownloadContestSubmissions(APIView):
    def _dump_submissions(self, contest, exclude_admin=True):
        problem_ids = contest.problem_set.all().values_list("id", "_id")
        id2display_id = {k[0]: k[1] for k in problem_ids}
        ac_map = {k[0]: False for k in problem_ids}
        submissions = Submission.objects.filter(contest=contest, result=JudgeStatus.ACCEPTED).order_by("-create_time")
        user_ids = submissions.values_list("user_id", flat=True)
        users = User.objects.filter(id__in=user_ids)
        path = f"/tmp/{rand_str()}.zip"
        with zipfile.ZipFile(path, "w") as zip_file:
            for user in users:
                if user.is_admin_role() and exclude_admin:
                    continue
                user_ac_map = copy.deepcopy(ac_map)
                user_submissions = submissions.filter(user_id=user.id)
                for submission in user_submissions:
                    problem_id = submission.problem_id
                    if user_ac_map[problem_id]:
                        continue
                    file_name = f"{user.username}_{id2display_id[submission.problem_id]}.txt"
                    compression = zipfile.ZIP_DEFLATED
                    zip_file.writestr(zinfo_or_arcname=f"{file_name}",
                                      data=submission.code,
                                      compress_type=compression)
                    user_ac_map[problem_id] = True
        return path

    def get(self, request):
        contest_id = request.GET.get("contest_id")
        if not contest_id:
            return self.error("Parameter error")
        try:
            contest = Contest.objects.get(id=contest_id)
            ensure_created_by(contest, request.user)
        except Contest.DoesNotExist:
            return self.error("Contest does not exist")

        exclude_admin = request.GET.get("exclude_admin") == "1"
        audit(request, AuditKind.CONTEST_SUBMISSIONS_DOWNLOADED, {"contest_id": contest.id})
        zip_path = self._dump_submissions(contest, exclude_admin)
        delete_files.send_with_options(args=(zip_path,), delay=300_000)
        resp = FileResponse(open(zip_path, "rb"))
        resp["Content-Type"] = "application/zip"
        resp["Content-Disposition"] = f"attachment;filename={os.path.basename(zip_path)}"
        return resp


class ActivityPrintSheetsAPI(APIView):
    """
    Exam sheets (ROADMAP ACT-6, ACT-6b). For every active student of the exam's groups:
    a new access code and three new result codes, stored as hashes, and one printable page
    with the statements in that student's order. Printing again replaces the codes, so the
    previous sheets stop working. The plain codes are only in this response.
    """

    def post(self, request):
        try:
            contest = Contest.objects.get(id=request.data.get("contest_id"))
        except Contest.DoesNotExist:
            return self.error("Contest does not exist")
        ensure_created_by(contest, request.user)
        if not contest.kind_info.requires_access_code:
            return self.error("Only exams have printed sheets")

        memberships = GroupMembership.objects.filter(group__in=contest.participant_groups.all(),
                                                     role=GroupRole.STUDENT, is_active=True,
                                                     user__is_disabled=False).select_related("user")
        students = {m.user_id: m.user for m in memberships}
        problems = list(Problem.objects.filter(contest=contest, visible=True))
        participants = []
        for user in sorted(students.values(), key=lambda u: u.username):
            access_code, result_codes = new_codes()
            ActivityParticipant.objects.update_or_create(
                contest=contest, user=user,
                defaults={"access_code_hash": hash_code(access_code),
                          "result_code_hashes": [hash_code(c) for c in result_codes],
                          "printed_at": now()})
            participants.append((user, access_code, result_codes, problem_order(contest, user, problems)))
        audit(request, AuditKind.ACTIVITY_SHEETS_PRINTED, {"contest_id": contest.id, "count": len(participants)})
        return self.success({"html": sheet_html(contest, participants), "count": len(participants)})


class ActivitySessionResetAPI(APIView):
    """
    The activity's admins close a student's sessions (roadmap OPS-3), so the student can
    log in again from another computer or team. Only students who take part in the activity.
    """

    def post(self, request):
        try:
            contest = Contest.objects.get(id=request.data.get("contest_id"), visible=True)
        except (Contest.DoesNotExist, ValueError, TypeError):
            return self.error("Contest does not exist")
        if not request.user.is_contest_admin(contest):
            return self.error("Contest does not exist")
        username = (request.data.get("username") or "").strip().lower()
        try:
            target = User.objects.get(username=username)
        except User.DoesNotExist:
            return self.error("User does not exist")
        if not is_contest_participant(target, contest) or target.is_contest_admin(contest):
            return self.error(f"{username} does not take part in this activity as a student")
        closed = reset_sessions(target)
        audit(request, AuditKind.SESSION_RESET, {"contest_id": contest.id, "target_id": target.id,
                                                 "count": closed})
        return self.success({"closed": closed})


class ActivityIpReportAPI(APIView):
    """
    Submissions by IP for one activity (roadmap OPS-4). One row per IP: the students who
    sent from it and how many submissions. An IP used by two or more students is flagged.
    ``download_csv=1`` returns the same rows as CSV. Only the activity's admins.
    """

    def get(self, request):
        try:
            contest = Contest.objects.get(id=request.GET.get("contest_id"))
        except (Contest.DoesNotExist, ValueError, TypeError):
            return self.error("Contest does not exist")
        if not request.user.is_contest_admin(contest):
            return self.error("Contest does not exist")
        rows = build_ip_report(contest)
        audit(request, AuditKind.ACTIVITY_IP_REPORT, {"contest_id": contest.id, "rows": len(rows),
                                                      "csv": bool(request.GET.get("download_csv"))})
        if request.GET.get("download_csv"):
            return ip_report_csv(contest, rows)
        return self.success(rows)


def build_ip_report(contest):
    per_ip = {}
    submissions = Submission.objects.filter(contest_id=contest.id, ip__isnull=False)\
        .values_list("ip", "user_id", "username")
    for ip, user_id, username in submissions:
        entry = per_ip.setdefault(ip, {"ip": ip, "submissions": 0, "users": {}})
        entry["submissions"] += 1
        entry["users"][user_id] = username
    rows = []
    for entry in per_ip.values():
        usernames = sorted(entry["users"].values())
        rows.append({
            "ip": entry["ip"],
            "submissions": entry["submissions"],
            "user_count": len(usernames),
            "users": usernames,
            "flagged": len(usernames) > 1,
        })
    rows.sort(key=lambda r: (-r["user_count"], -r["submissions"], r["ip"]))
    return rows


def ip_report_csv(contest, rows):
    import csv
    from django.http import HttpResponse
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f"attachment; filename=activity-{contest.id}-ip-report.csv"
    writer = csv.writer(response)
    writer.writerow(["IP", "Submissions", "Students", "Flagged", "Usernames"])
    for row in rows:
        writer.writerow([row["ip"], row["submissions"], row["user_count"],
                         "yes" if row["flagged"] else "no", ";".join(row["users"])])
    return response
