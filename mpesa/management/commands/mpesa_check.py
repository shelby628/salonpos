from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from mpesa.client import MpesaError, get_access_token


class Command(BaseCommand):
    help = "Check that the M-Pesa settings in .env work."

    def handle(self, *args, **options):
        self.stdout.write(f"Environment: {settings.MPESA_ENV}")
        self.stdout.write(f"Shortcode: {settings.MPESA_SHORTCODE or '(not set)'}")
        for name in ("MPESA_PASSKEY", "MPESA_CALLBACK_SECRET"):
            state = "set" if getattr(settings, name) else "MISSING"
            self.stdout.write(f"{name}: {state}")

        try:
            token, expires = get_access_token()
        except MpesaError as error:
            raise CommandError(str(error))

        self.stdout.write(
            self.style.SUCCESS(
                f"Keys work. Token received (valid for about {expires} seconds)."
            )
        )