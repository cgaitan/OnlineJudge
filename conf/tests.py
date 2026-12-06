import hashlib
import os
import shutil
import tempfile
from unittest import mock

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from options.options import SysOptions
from utils.api.tests import APITestCase
from .models import JudgeServer

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"0" * 64
JPG_BYTES = b"\xff\xd8\xff" + b"0" * 64
WEBP_BYTES = b"RIFF\x00\x00\x00\x00WEBP" + b"0" * 64


class BrandingAPITest(APITestCase):
    """Task 0012: the admin uploads the logo (light, dark) and the favicon; only real raster images."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = override_settings(BRANDING_UPLOAD_DIR=self.tmp)
        patcher.enable()
        self.addCleanup(patcher.disable)
        self.url = self.reverse("branding_admin_api")
        self.create_super_admin()

    def upload(self, kind, name, content):
        # multipart, as the browser sends it (the API test client defaults to JSON)
        return self.client.post(self.url, data={"kind": kind, "image": SimpleUploadedFile(name, content)},
                                format="multipart")

    def files(self):
        return os.listdir(self.tmp)

    def test_upload_logo_and_see_it_in_the_public_config(self):
        self.assertSuccess(self.upload("logo_light", "school.png", PNG_BYTES))
        path = SysOptions.brand_logo_light
        self.assertTrue(path.startswith("/public/branding/") and path.endswith(".png"), path)
        self.assertEqual(len(self.files()), 1)
        resp = self.client.get(self.reverse("website_info_api"))
        self.assertEqual(resp.data["data"]["brand_logo_light"], path)

    def test_webp_and_jpg_are_accepted_for_the_dark_logo_and_favicon(self):
        self.assertSuccess(self.upload("logo_dark", "dark.webp", WEBP_BYTES))
        self.assertSuccess(self.upload("favicon", "icon.jpg", JPG_BYTES))
        self.assertTrue(SysOptions.brand_logo_dark.endswith(".webp"))
        self.assertTrue(SysOptions.brand_favicon.endswith(".jpg"))

    def test_refuses_svg_and_content_that_does_not_match_the_extension(self):
        self.assertFailed(self.upload("logo_light", "logo.svg", b"<svg onload=alert(1)></svg>"))
        self.assertFailed(self.upload("logo_light", "logo.png", JPG_BYTES))
        self.assertFailed(self.upload("logo_light", "logo.webp", PNG_BYTES))
        self.assertEqual(SysOptions.brand_logo_light, "")
        self.assertEqual(self.files(), [])

    def test_refuses_a_file_over_512_kb_and_unknown_kinds(self):
        self.assertFailed(self.upload("logo_light", "big.png", PNG_BYTES + b"0" * (512 * 1024)))
        self.assertFailed(self.upload("banner", "logo.png", PNG_BYTES))
        self.assertEqual(self.files(), [])

    def test_replacing_removes_the_old_file(self):
        self.assertSuccess(self.upload("logo_light", "a.png", PNG_BYTES))
        first = SysOptions.brand_logo_light
        self.assertSuccess(self.upload("logo_light", "b.png", PNG_BYTES))
        self.assertNotEqual(SysOptions.brand_logo_light, first)
        self.assertEqual(len(self.files()), 1)

    def test_reset_removes_the_file_and_the_path(self):
        self.assertSuccess(self.upload("favicon", "icon.png", PNG_BYTES))
        self.assertSuccess(self.client.delete(self.url + "?kind=favicon"))
        self.assertEqual(SysOptions.brand_favicon, "")
        self.assertEqual(self.files(), [])

    def test_only_the_super_admin_uploads(self):
        self.client.logout()
        self.create_user("student1", "pass")
        self.assertFailed(self.upload("logo_light", "logo.png", PNG_BYTES))
        self.assertEqual(SysOptions.brand_logo_light, "")

    def test_the_powered_by_line_can_be_hidden(self):
        resp = self.client.post(self.reverse("website_config_api"), data={
            "website_base_url": "http://test.com", "website_name": "Escuela", "website_name_shortcut": "EscuelaOJ",
            "website_footer": "<p>Algoritmos</p>", "allow_register": True, "submission_list_show_all": False,
            "brand_show_powered_by": False})
        self.assertSuccess(resp)
        self.assertFalse(SysOptions.brand_show_powered_by)
        self.assertFalse(self.client.get(self.reverse("website_info_api")).data["data"]["brand_show_powered_by"])


class SMTPConfigTest(APITestCase):
    def setUp(self):
        self.user = self.create_super_admin()
        self.url = self.reverse("smtp_admin_api")
        self.password = "testtest"

    def test_create_smtp_config(self):
        data = {"server": "smtp.test.com", "email": "test@test.com", "port": 465,
                "tls": True, "password": self.password}
        resp = self.client.post(self.url, data=data)
        self.assertSuccess(resp)
        self.assertTrue("password" not in resp.data)
        return resp

    def test_edit_without_password(self):
        self.test_create_smtp_config()
        data = {"server": "smtp1.test.com", "email": "test2@test.com", "port": 465,
                "tls": True}
        resp = self.client.put(self.url, data=data)
        self.assertSuccess(resp)

    def test_edit_without_password1(self):
        self.test_create_smtp_config()
        data = {"server": "smtp.test.com", "email": "test@test.com", "port": 465,
                "tls": True, "password": ""}
        resp = self.client.put(self.url, data=data)
        self.assertSuccess(resp)

    def test_edit_with_password(self):
        self.test_create_smtp_config()
        data = {"server": "smtp1.test.com", "email": "test2@test.com", "port": 465,
                "tls": True, "password": "newpassword"}
        resp = self.client.put(self.url, data=data)
        self.assertSuccess(resp)

    @mock.patch("conf.views.send_email")
    def test_test_smtp(self, mocked_send_email):
        url = self.reverse("smtp_test_api")
        self.test_create_smtp_config()
        resp = self.client.post(url, data={"email": "test@test.com"})
        self.assertSuccess(resp)
        mocked_send_email.assert_called_once()


class WebsiteConfigAPITest(APITestCase):
    def test_create_website_config(self):
        self.create_super_admin()
        url = self.reverse("website_config_api")
        data = {"website_base_url": "http://test.com", "website_name": "test name",
                "website_name_shortcut": "test oj", "website_footer": "<a>test</a>",
                "allow_register": True, "submission_list_show_all": False}
        resp = self.client.post(url, data=data)
        self.assertSuccess(resp)

    def test_edit_website_config(self):
        self.create_super_admin()
        url = self.reverse("website_config_api")
        data = {"website_base_url": "http://test.com", "website_name": "test name",
                "website_name_shortcut": "test oj", "website_footer": "<img onerror=alert(1) src=#>",
                "allow_register": True, "submission_list_show_all": False}
        resp = self.client.post(url, data=data)
        self.assertSuccess(resp)
        self.assertEqual(SysOptions.website_footer, '<img src="#" />')

    def test_get_website_config(self):
        # do not need to login
        url = self.reverse("website_info_api")
        resp = self.client.get(url)
        self.assertSuccess(resp)


class JudgeServerHeartbeatTest(APITestCase):
    def setUp(self):
        self.url = self.reverse("judge_server_heartbeat_api")
        self.data = {"hostname": "testhostname", "judger_version": "1.0.4", "cpu_core": 4,
                     "cpu": 90.5, "memory": 80.3, "action": "heartbeat", "service_url": "http://127.0.0.1"}
        self.token = "test"
        self.hashed_token = hashlib.sha256(self.token.encode("utf-8")).hexdigest()
        SysOptions.judge_server_token = self.token
        self.headers = {"HTTP_X_JUDGE_SERVER_TOKEN": self.hashed_token, settings.IP_HEADER: "1.2.3.4"}

    def test_new_heartbeat(self):
        resp = self.client.post(self.url, data=self.data, **self.headers)
        self.assertSuccess(resp)
        server = JudgeServer.objects.first()
        self.assertEqual(server.ip, "127.0.0.1")

    def test_update_heartbeat(self):
        self.test_new_heartbeat()
        data = self.data
        data["judger_version"] = "2.0.0"
        resp = self.client.post(self.url, data=data, **self.headers)
        self.assertSuccess(resp)
        self.assertEqual(JudgeServer.objects.get(hostname=self.data["hostname"]).judger_version, data["judger_version"])


class JudgeServerAPITest(APITestCase):
    def setUp(self):
        self.server = JudgeServer.objects.create(**{"hostname": "testhostname", "judger_version": "1.0.4",
                                                    "cpu_core": 4, "cpu_usage": 90.5, "memory_usage": 80.3,
                                                    "last_heartbeat": timezone.now()})
        self.url = self.reverse("judge_server_api")
        self.create_super_admin()

    def test_get_judge_server(self):
        resp = self.client.get(self.url)
        self.assertSuccess(resp)
        self.assertEqual(len(resp.data["data"]["servers"]), 1)

    def test_delete_judge_server(self):
        resp = self.client.delete(self.url + "?hostname=testhostname")
        self.assertSuccess(resp)
        self.assertFalse(JudgeServer.objects.filter(hostname="testhostname").exists())

    def test_disabled_judge_server(self):
        resp = self.client.put(self.url, data={"is_disabled": True, "id": self.server.id})
        self.assertSuccess(resp)
        self.assertTrue(JudgeServer.objects.get(id=self.server.id).is_disabled)


class LanguageListAPITest(APITestCase):
    def test_get_languages(self):
        resp = self.client.get(self.reverse("language_list_api"))
        self.assertSuccess(resp)


class TestCasePruneAPITest(APITestCase):
    def setUp(self):
        self.url = self.reverse("prune_test_case_api")
        self.create_super_admin()

    def test_get_isolated_test_case(self):
        resp = self.client.get(self.url)
        self.assertSuccess(resp)

    @mock.patch("conf.views.TestCasePruneAPI.delete_one")
    @mock.patch("conf.views.os.listdir")
    @mock.patch("conf.views.Problem")
    def test_delete_test_case(self, mocked_problem, mocked_listdir, mocked_delete_one):
        valid_id = "1172980672983b2b49820be3a741b109"
        mocked_problem.return_value = [valid_id, ]
        mocked_listdir.return_value = [valid_id, ".test", "aaa"]
        resp = self.client.delete(self.url)
        self.assertSuccess(resp)
        mocked_delete_one.assert_called_once_with(valid_id)


class ReleaseNoteAPITest(APITestCase):
    def setUp(self):
        self.url = self.reverse("get_release_notes_api")
        self.create_super_admin()
        self.latest_data = {"update": [
            {
                "version": "2099-12-25",
                "level": 1,
                "title": "Update at 2099-12-25",
                "details": ["test get", ]
            }
        ]}

    def test_get_versions(self):
        resp = self.client.get(self.url)
        self.assertSuccess(resp)


class DashboardInfoAPITest(APITestCase):
    def setUp(self):
        self.url = self.reverse("dashboard_info_api")
        self.create_admin()

    def test_get_info(self):
        resp = self.client.get(self.url)
        self.assertSuccess(resp)
        self.assertEqual(resp.data["data"]["user_count"], 1)


class LanguagePolicyAPITest(APITestCase):
    def _names(self):
        resp = self.client.get(self.reverse("language_list_api"))
        self.assertSuccess(resp)
        return [item["name"] for item in resp.data["data"]["languages"]]

    def test_anonymous_gets_every_language(self):
        self.assertIn("Golang", self._names())

    def test_competitor_gets_only_icpc_languages(self):
        self.create_user("competitor", "competitor")
        # Kotlin is an ICPC language since task 0011: competitors get it too
        self.assertEqual(sorted(self._names()), ["C", "C++", "Java", "Kotlin", "Python3"])

    def test_professor_gets_golang(self):
        self.create_admin()
        self.assertIn("Golang", self._names())
