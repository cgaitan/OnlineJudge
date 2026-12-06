"""
One connection per user (roadmap OPS-3): during an exam a second login is refused while
the first session is active; after the exam (or outside it) the login closes the other
sessions, and their browsers are told why. Login IPs are audited (OPS-4).
"""
from datetime import timedelta
from importlib import import_module

from django.conf import settings
from django.utils import timezone
from rest_framework.test import APIClient

from audit.models import AuditEvent, AuditKind
from contest.activity import hash_code
from contest.models import ActivityParticipant
from contest.test_activities import ActivityFixture
from account.single_session import SESSION_BUSY, SESSION_REPLACED

SessionStore = import_module(settings.SESSION_ENGINE).SessionStore


class SingleSessionTest(ActivityFixture):
    def setUp(self):
        super().setUp()
        # s3 has no 2FA, so a login is a plain username and password
        self.exam_student = self.s3
        ActivityParticipant.objects.create(contest=self.exam, user=self.exam_student,
                                           access_code_hash=hash_code("ABCDEFGH"),
                                           result_code_hashes=[])
        self.login_url = self.reverse("user_login_api")
        self.profile_url = self.reverse("user_profile_api")

    def login_with(self, client, username):
        return client.post(self.login_url, data={"username": username, "password": "pass"}, format="json")

    def make_other_session(self, username):
        """A second browser logged in as ``username``; its session is registered on the next request."""
        other = APIClient()
        self.assertSuccess(self.login_with(other, username))
        other.get(self.profile_url)
        return other

    def age_session(self, client, minutes):
        key = client.cookies[settings.SESSION_COOKIE_NAME].value
        store = SessionStore(key)
        store["last_activity"] = timezone.now() - timedelta(minutes=minutes)
        store.save()

    def test_exam_refuses_a_second_login_while_the_first_is_active(self):
        other = self.make_other_session("s3")
        self.assertIsNotNone(other.cookies.get(settings.SESSION_COOKIE_NAME))
        resp = self.login_with(APIClient(), "s3")
        self.assertFailed(resp)
        self.assertEqual(resp.data["error"], SESSION_BUSY)
        self.assertTrue(AuditEvent.objects.filter(kind=AuditKind.SESSION_REFUSED).exists())
        # The first browser is still logged in
        self.assertTrue(other.get(self.profile_url).data["data"]["user"])

    def test_exam_allows_a_login_once_the_old_session_is_idle(self):
        other = self.make_other_session("s3")
        self.age_session(other, minutes=10)
        new = APIClient()
        self.assertSuccess(self.login_with(new, "s3"))
        # The old browser is closed and told why
        resp = other.get(self.profile_url)
        self.assertEqual(resp.data["error"], SESSION_REPLACED)

    def test_login_outside_an_exam_keeps_other_sessions(self):
        # "plain" is in no activity, so its logins never close each other
        self.create_user("plain", "pass", login=False, tfa=False)
        first = self.make_other_session("plain")
        self.assertSuccess(self.login_with(APIClient(), "plain"))
        self.assertTrue(first.get(self.profile_url).data["data"]["user"])

    def test_login_ip_is_audited(self):
        self.create_user("plain", "pass", login=False, tfa=False)
        APIClient().post(self.login_url, data={"username": "plain", "password": "pass"}, format="json",
                         HTTP_X_REAL_IP="203.0.113.7")
        event = AuditEvent.objects.filter(kind=AuditKind.LOGIN, username="plain").order_by("-create_time").first()
        self.assertIsNotNone(event)
        self.assertEqual(event.ip, "203.0.113.7")
