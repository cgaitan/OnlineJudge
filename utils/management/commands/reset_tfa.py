from django.core.management.base import BaseCommand

from account.models import User
from account.tfa import reset_tfa
from audit.models import AuditKind, record


class Command(BaseCommand):
    """
    Reset a user's two-factor authentication from the server (e.g. the only admin lost
    their phone). In the all-in-one image: ``docker exec -it oj oj-manage reset_tfa root``.
    """
    help = "Turn off 2FA for a user so they can set it up again at the next login"

    def add_arguments(self, parser):
        parser.add_argument("username", type=str)

    def handle(self, *args, **options):
        try:
            user = User.objects.get(username=options["username"])
        except User.DoesNotExist:
            self.stdout.write(self.style.ERROR(f"User {options['username']} does not exist"))
            exit(1)
        reset_tfa(user)
        user.save()
        record(None, AuditKind.TFA_RESET, {"user_id": user.id, "username": user.username, "by": "manage.py"})
        self.stdout.write(self.style.SUCCESS(f"2FA reset for {user.username}; they must set it up again"))
