from django.urls import reverse
from django.test.testcases import TestCase
from rest_framework.test import APIClient

from account.models import AdminType, ProblemPermission, User, UserProfile
from account.tfa import SESSION_KEY as TFA_SESSION_KEY
from utils.shortcuts import rand_str


class APITestCase(TestCase):
    client_class = APIClient

    def create_user(self, username, password, admin_type=AdminType.REGULAR_USER, login=True,
                    problem_permission=ProblemPermission.NONE, tfa=True):
        """
        ``tfa=True`` (default): the user has 2FA on and the test client's session counts as
        2FA-verified, like a real login with a code (account/tfa.py). Pass ``tfa=False``
        to test the "2FA not set up" paths.
        """
        user = User.objects.create(username=username, admin_type=admin_type, problem_permission=problem_permission)
        user.set_password(password)
        UserProfile.objects.create(user=user)
        if tfa:
            user.two_factor_auth = True
            user.tfa_token = rand_str()
        user.save()
        if login:
            self.client.login(username=username, password=password)
            if tfa:
                self.mark_tfa_verified()
        return user

    def mark_tfa_verified(self, verified=True):
        session = self.client.session
        session[TFA_SESSION_KEY] = verified
        session.save()

    def create_admin(self, username="admin", password="admin", login=True, tfa=True):
        return self.create_user(username=username, password=password, admin_type=AdminType.ADMIN,
                                problem_permission=ProblemPermission.OWN,
                                login=login, tfa=tfa)

    def create_super_admin(self, username="root", password="root", login=True, tfa=True):
        return self.create_user(username=username, password=password, admin_type=AdminType.SUPER_ADMIN,
                                problem_permission=ProblemPermission.ALL, login=login, tfa=tfa)

    def reverse(self, url_name, *args, **kwargs):
        return reverse(url_name, *args, **kwargs)

    def assertSuccess(self, response):
        if not response.data["error"] is None:
            raise AssertionError("response with errors, response: " + str(response.data))

    def assertFailed(self, response, msg=None):
        self.assertTrue(response.data["error"] is not None)
        if msg:
            self.assertEqual(response.data["data"], msg)
