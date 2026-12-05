import os
import re
import xlsxwriter

from django.db import transaction, IntegrityError
from django.db.models import Q
from django.http import HttpResponse
from django.contrib.auth.hashers import make_password

from submission.models import Submission
from utils.api import APIView, validate_serializer
from utils.shortcuts import rand_str

from audit.models import AuditKind, record as audit
from ..decorators import super_admin_required, admin_role_required
from ..tfa import reset_tfa
from ..models import AdminType, User, UserProfile
from ..profiles import PROFILES, Capability, get_profile, profile_for_legacy
from ..serializers import EditUserSerializer, UserAdminSerializer, GenerateUserSerializer
from ..serializers import ImportUserSeralizer, CreateUserSerializer


def resolve_profile_key(data):
    """Profile key from a create/edit payload: `profile`, or the legacy admin_type + copy_paste_enabled."""
    if data.get("profile"):
        return data["profile"]
    if data.get("admin_type"):
        return profile_for_legacy(data["admin_type"], data.get("copy_paste_enabled", True))
    return None


class UserAdminAPI(APIView):
    @validate_serializer(ImportUserSeralizer)
    @super_admin_required
    def post(self, request):
        """
        Import User
        """
        data = request.data["users"]

        user_list = []
        for user_data in data:
            if len(user_data) != 4 or len(user_data[0]) > 32:
                return self.error(f"Error occurred while processing data '{user_data}'")
            user_list.append(User(username=user_data[0], password=make_password(user_data[1]), email=user_data[2]))

        try:
            with transaction.atomic():
                ret = User.objects.bulk_create(user_list)
                UserProfile.objects.bulk_create([UserProfile(user=ret[i], real_name=data[i][3]) for i in range(len(ret))])
            return self.success()
        except IntegrityError as e:
            # Extract detail from exception message
            #    duplicate key value violates unique constraint "user_username_key"
            #    DETAIL:  Key (username)=(root11) already exists.
            return self.error(str(e).split("\n")[1])

    @validate_serializer(EditUserSerializer)
    @super_admin_required
    def put(self, request):
        """
        Edit user api
        """
        data = request.data
        try:
            user = User.objects.get(id=data["id"])
        except User.DoesNotExist:
            return self.error("User does not exist")
        if User.objects.filter(username=data["username"].lower()).exclude(id=user.id).exists():
            return self.error("Username already exists")
        if User.objects.filter(email=data["email"].lower()).exclude(id=user.id).exists():
            return self.error("Email already exists")

        pre_username = user.username
        user.username = data["username"].lower()
        user.email = data["email"].lower()
        profile_key = resolve_profile_key(data)
        if not profile_key:
            return self.error("profile is required")
        user.set_profile(profile_key, problem_permission=data["problem_permission"])
        user.is_disabled = data["is_disabled"]

        if data["password"]:
            user.set_password(data["password"])

        if data["open_api"]:
            # Avoid reset user appkey after saving changes
            if not user.open_api:
                user.open_api_appkey = rand_str()
        else:
            user.open_api_appkey = None
        user.open_api = data["open_api"]

        # An admin can only turn 2FA off (reset), never on: upstream turned it on with a
        # random secret nobody knew, which locked the user out.
        tfa_reset = user.two_factor_auth and not data["two_factor_auth"]
        if tfa_reset:
            reset_tfa(user)

        user.save()
        if tfa_reset:
            audit(request, AuditKind.TFA_RESET, {"user_id": user.id, "username": user.username})
        if pre_username != user.username:
            Submission.objects.filter(username=pre_username).update(username=user.username)

        UserProfile.objects.filter(user=user).update(real_name=data["real_name"])
        return self.success(UserAdminSerializer(user).data)

    @admin_role_required
    def get(self, request):
        """
        User list api / Get user by id.
        Professors (Admin) only see regular users; super admins see everyone.
        """
        visible = User.objects.all()
        if not request.user.is_super_admin():
            visible = visible.filter(admin_type=AdminType.REGULAR_USER)

        user_id = request.GET.get("id")
        if user_id:
            try:
                user = visible.get(id=user_id)
            except User.DoesNotExist:
                return self.error("User does not exist")
            return self.success(UserAdminSerializer(user).data)

        user = visible.order_by("-create_time")

        keyword = request.GET.get("keyword", None)
        if keyword:
            user = user.filter(Q(username__icontains=keyword) |
                               Q(userprofile__real_name__icontains=keyword) |
                               Q(email__icontains=keyword))
        return self.success(self.paginate_data(request, user, UserAdminSerializer))

    @super_admin_required
    def delete(self, request):
        id = request.GET.get("id")
        if not id:
            return self.error("Invalid Parameter, id is required")
        ids = id.split(",")
        if str(request.user.id) in ids:
            return self.error("Current user can not be deleted")
        User.objects.filter(id__in=ids).delete()
        return self.success()


class GenerateUserAPI(APIView):
    @super_admin_required
    def get(self, request):
        """
        download users excel
        """
        file_id = request.GET.get("file_id")
        if not file_id:
            return self.error("Invalid Parameter, file_id is required")
        if not re.match(r"^[a-zA-Z0-9]+$", file_id):
            return self.error("Illegal file_id")
        file_path = f"/tmp/{file_id}.xlsx"
        if not os.path.isfile(file_path):
            return self.error("File does not exist")
        with open(file_path, "rb") as f:
            raw_data = f.read()
        os.remove(file_path)
        response = HttpResponse(raw_data)
        response["Content-Disposition"] = "attachment; filename=users.xlsx"
        response["Content-Type"] = "application/xlsx"
        return response

    @validate_serializer(GenerateUserSerializer)
    @super_admin_required
    def post(self, request):
        """
        Generate User
        """
        data = request.data
        number_max_length = max(len(str(data["number_from"])), len(str(data["number_to"])))
        if number_max_length + len(data["prefix"]) + len(data["suffix"]) > 32:
            return self.error("Username should not more than 32 characters")
        if data["number_from"] > data["number_to"]:
            return self.error("Start number must be lower than end number")

        file_id = rand_str(8)
        filename = f"/tmp/{file_id}.xlsx"
        workbook = xlsxwriter.Workbook(filename)
        worksheet = workbook.add_worksheet()
        worksheet.set_column("A:B", 20)
        worksheet.write("A1", "Username")
        worksheet.write("B1", "Password")
        i = 1

        user_list = []
        for number in range(data["number_from"], data["number_to"] + 1):
            raw_password = rand_str(data["password_length"])
            user = User(username=f"{data['prefix']}{number}{data['suffix']}", password=make_password(raw_password))
            user.raw_password = raw_password
            user_list.append(user)

        try:
            with transaction.atomic():

                ret = User.objects.bulk_create(user_list)
                UserProfile.objects.bulk_create([UserProfile(user=user) for user in ret])
                for item in user_list:
                    worksheet.write_string(i, 0, item.username)
                    worksheet.write_string(i, 1, item.raw_password)
                    i += 1
                workbook.close()
                return self.success({"file_id": file_id})
        except IntegrityError as e:
            # Extract detail from exception message
            #    duplicate key value violates unique constraint "user_username_key"
            #    DETAIL:  Key (username)=(root11) already exists.
            return self.error(str(e).split("\n")[1])


class CreateUserAPI(APIView):
    @validate_serializer(CreateUserSerializer)
    @admin_role_required
    def post(self, request):
        """
        Create one user. Super admins (Admin in the UI) can create any type;
        professors (Admin) can only create regular users (student / competitor).
        """
        data = request.data
        profile_key = resolve_profile_key(data)
        if not profile_key:
            return self.error("profile is required")
        creator = request.user.get_profile()
        if not (creator.has_capability(Capability.CREATE_USERS) and profile_key in creator.can_create):
            return self.error(f"{creator.label} users cannot create {get_profile(profile_key).label} users")

        username = data["username"].lower()
        email = data["email"].lower()
        if User.objects.filter(username=username).exists():
            return self.error("Username already exists")
        if User.objects.filter(email=email).exists():
            return self.error("Email already exists")

        try:
            with transaction.atomic():
                user = User(username=username, email=email, password=make_password(data["password"]))
                user.set_profile(profile_key, problem_permission=data["problem_permission"])
                user.save()
                UserProfile.objects.create(user=user, real_name=data["real_name"])
        except IntegrityError:
            return self.error("Username or email already exists")
        return self.success(UserAdminSerializer(user).data)


class ResetTFAAPI(APIView):
    @admin_role_required
    def post(self, request):
        """
        Reset a user's 2FA (lost phone): the user logs in with the password and sets it up
        again. Super admins: anyone but themselves; professors: regular users only
        (their group's students once groups exist). Logs the user out everywhere.
        """
        try:
            user = User.objects.get(id=request.data.get("id"))
        except (User.DoesNotExist, ValueError, TypeError):
            return self.error("User does not exist")
        if user.id == request.user.id:
            return self.error("You cannot reset your own 2FA")
        if not request.user.is_super_admin() and user.admin_type != AdminType.REGULAR_USER:
            return self.error("User does not exist")
        reset_tfa(user)
        user.save()
        audit(request, AuditKind.TFA_RESET, {"user_id": user.id, "username": user.username})
        return self.success()


class ProfileListAPI(APIView):
    @admin_role_required
    def get(self, request):
        """
        User profiles from account/profiles.py, so the admin UI never hard-codes them.
        `creatable` lists the profile keys the current user may create.
        """
        creator = request.user.get_profile()
        creatable = sorted(creator.can_create) if creator.has_capability(Capability.CREATE_USERS) else []
        return self.success({"profiles": [p.to_dict() for p in PROFILES.values()], "creatable": creatable})
