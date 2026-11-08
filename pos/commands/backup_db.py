import sqlite3
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Make a safe, checked copy of the SQLite database in the backups folder."

    def add_arguments(self, parser):
        parser.add_argument(
            "--keep",
            type=int,
            default=30,
            help="How many backups to keep (default 30). Older ones are deleted.",
        )

    def handle(self, *args, **options):
        db = settings.DATABASES["default"]
        if db["ENGINE"] != "django.db.backends.sqlite3":
            raise CommandError("This command only backs up SQLite databases.")

        source = Path(db["NAME"])
        if not source.exists():
            raise CommandError(f"Database file not found: {source}")

        folder = Path(settings.BASE_DIR) / "backups"
        folder.mkdir(exist_ok=True)

        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        target = folder / f"db_{stamp}.sqlite3"

        # SQLite's own backup method makes a consistent copy even while the site is running.
        src = sqlite3.connect(source)
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

        # Check that the copy is healthy before trusting it.
        check = sqlite3.connect(target)
        try:
            result = check.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            check.close()
        if result != "ok":
            target.unlink(missing_ok=True)
            raise CommandError(f"Backup failed its integrity check: {result}")

        # Keep only the newest backups.
        backups = sorted(folder.glob("db_*.sqlite3"))
        keep = max(options["keep"], 1)
        for old in backups[:-keep]:
            old.unlink()

        size_kb = target.stat().st_size // 1024
        self.stdout.write(self.style.SUCCESS(f"Backup saved: {target} ({size_kb} KB)"))