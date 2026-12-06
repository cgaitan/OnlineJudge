from django.contrib.auth.models import AbstractBaseUser
from django.conf import settings
from django.db import models
from utils.models import JSONField

# AdminType lives in profiles.py; re-exported here because the whole code base imports it from models
from .profiles import AdminType, Capability, DEFAULT_PROFILE, get_profile, profile_for_legacy  # noqa: F401


class ProblemPermission(object):
    NONE = "None"
    OWN = "Own"
    ALL = "All"


class UserManager(models.Manager):
    use_in_migrations = True

    def get_by_natural_key(self, username):
        return self.get(**{f"{self.model.USERNAME_FIELD}__iexact": username})


class User(AbstractBaseUser):
    username = models.TextField(unique=True)
    email = models.TextField(null=True)
    create_time = models.DateTimeField(auto_now_add=True, null=True)
    # Key of account.profiles.PROFILES; the source of truth for what the user is.
    # admin_type and copy_paste_enabled are derived from it (see set_profile / save).
    profile = models.TextField(default=DEFAULT_PROFILE)
    # Permission tier (AdminType), kept because upstream code checks it everywhere
    admin_type = models.TextField(default=AdminType.REGULAR_USER)
    problem_permission = models.TextField(default=ProblemPermission.NONE)
    reset_password_token = models.TextField(null=True)
    reset_password_token_expire_time = models.DateTimeField(null=True)
    # SSO auth token
    auth_token = models.TextField(null=True)
    two_factor_auth = models.BooleanField(default=False)
    tfa_token = models.TextField(null=True)
    # Hashed one-time recovery codes (account/tfa.py)
    tfa_recovery_codes = JSONField(default=list)
    session_keys = JSONField(default=list)
    # open api key
    open_api = models.BooleanField(default=False)
    open_api_appkey = models.TextField(null=True)
    is_disabled = models.BooleanField(default=False)
    # Mirror of Capability.COPY_PASTE for the frontend code editor; derived from the profile on save
    copy_paste_enabled = models.BooleanField(default=True)

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = []

    objects = UserManager()

    def get_profile(self):
        return get_profile(self.profile)

    def has_capability(self, capability):
        return self.get_profile().has_capability(capability)

    def set_profile(self, key, problem_permission=None):
        """
        Assign a profile and the fields derived from it. ``problem_permission`` only
        matters for profiles on the ADMIN tier (professors choose Own or All).
        """
        profile = get_profile(key)
        self.profile = profile.key
        self.admin_type = profile.admin_type
        if profile.admin_type == AdminType.SUPER_ADMIN:
            self.problem_permission = ProblemPermission.ALL
        elif profile.admin_type == AdminType.ADMIN:
            self.problem_permission = problem_permission or ProblemPermission.OWN
        else:
            self.problem_permission = ProblemPermission.NONE
        self.copy_paste_enabled = profile.has_capability(Capability.COPY_PASTE)

    def save(self, *args, **kwargs):
        # Code that still sets admin_type directly (inituser, upstream paths, tests) gets the matching profile
        if self.get_profile().admin_type != self.admin_type:
            self.profile = profile_for_legacy(self.admin_type, self.copy_paste_enabled)
        self.copy_paste_enabled = self.get_profile().has_capability(Capability.COPY_PASTE)
        super().save(*args, **kwargs)

    def is_admin(self):
        return self.admin_type == AdminType.ADMIN

    def is_super_admin(self):
        return self.admin_type == AdminType.SUPER_ADMIN

    def is_admin_role(self):
        return self.admin_type in [AdminType.ADMIN, AdminType.SUPER_ADMIN]

    def can_mgmt_all_problem(self):
        return self.problem_permission == ProblemPermission.ALL

    def is_contest_admin(self, contest):
        """
        The creator, the super admin, and the professors of the activity's participant
        groups (ROADMAP ACT-2). Account rules live in account/access.py.
        """
        if not self.is_authenticated:
            return False
        if contest.created_by_id == self.id or self.admin_type == AdminType.SUPER_ADMIN:
            return True
        from account.access import is_contest_professor
        return is_contest_professor(self, contest)

    class Meta:
        db_table = "user"


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    # acm_problems_status examples:
    # {
    #     "problems": {
    #         "1": {
    #             "status": JudgeStatus.ACCEPTED,
    #             "_id": "1000"
    #         }
    #     },
    #     "contest_problems": {
    #         "1": {
    #             "status": JudgeStatus.ACCEPTED,
    #             "_id": "1000"
    #         }
    #     }
    # }
    acm_problems_status = JSONField(default=dict)
    # like acm_problems_status, merely add "score" field
    oi_problems_status = JSONField(default=dict)

    real_name = models.TextField(null=True)
    avatar = models.TextField(default=f"{settings.AVATAR_URI_PREFIX}/default.png")
    blog = models.URLField(null=True)
    mood = models.TextField(null=True)
    github = models.TextField(null=True)
    school = models.TextField(null=True)
    major = models.TextField(null=True)
    language = models.TextField(null=True)
    # for ACM
    accepted_number = models.IntegerField(default=0)
    # for OI
    total_score = models.BigIntegerField(default=0)
    submission_number = models.IntegerField(default=0)

    def add_accepted_problem_number(self):
        self.accepted_number = models.F("accepted_number") + 1
        self.save()

    def add_submission_number(self):
        self.submission_number = models.F("submission_number") + 1
        self.save()

    # 计算总分时， 应先减掉上次该题所得分数， 然后再加上本次所得分数
    def add_score(self, this_time_score, last_time_score=None):
        last_time_score = last_time_score or 0
        self.total_score = models.F("total_score") - last_time_score + this_time_score
        self.save()

    class Meta:
        db_table = "user_profile"
