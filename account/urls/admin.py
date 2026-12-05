from django.conf.urls import url

from ..views.admin import UserAdminAPI, GenerateUserAPI, CreateUserAPI, ProfileListAPI, ResetTFAAPI

urlpatterns = [
    url(r"^user/?$", UserAdminAPI.as_view(), name="user_admin_api"),
    url(r"^generate_user/?$", GenerateUserAPI.as_view(), name="generate_user_api"),
    url(r"^create_user/?$", CreateUserAPI.as_view(), name="create_user_api"),
    url(r"^profiles/?$", ProfileListAPI.as_view(), name="profile_list_api"),
    url(r"^reset_tfa/?$", ResetTFAAPI.as_view(), name="reset_tfa_api"),
]
