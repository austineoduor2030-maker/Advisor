import os

from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Delete ALL tables in the PostgreSQL database so migrations can rebuild them. Needs RESET_DB=1."

    def handle(self, *args, **opts):
        if os.environ.get("RESET_DB") != "1":
            raise CommandError("Set RESET_DB=1 to confirm. This deletes every table and all data.")
        if connection.vendor != "postgresql":
            raise CommandError("Only for PostgreSQL.")
        with connection.cursor() as cur:
            cur.execute("DROP SCHEMA public CASCADE")
            cur.execute("CREATE SCHEMA public")
        self.stdout.write(self.style.WARNING("Database wiped. Migrations will rebuild it."))
