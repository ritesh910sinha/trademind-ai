import getpass
import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify

from audit.services import record_audit
from tenancy.models import Role, Tenant, TenantMembership


class Command(BaseCommand):
    help = (
        "Create a tenant and its owner user. The password comes from TRADEMIND_OWNER_PASSWORD "
        "or an interactive prompt; it is never accepted on the command line."
    )

    def add_arguments(self, parser):
        parser.add_argument("--name", required=True)
        parser.add_argument("--slug")
        parser.add_argument("--owner-email", required=True)

    def handle(self, *args, **options):
        slug = options["slug"] or slugify(options["name"])
        if not slug:
            raise CommandError("Could not derive a slug; pass --slug.")
        if Tenant.objects.filter(slug=slug).exists():
            raise CommandError(f"Tenant '{slug}' already exists.")

        User = get_user_model()
        email = options["owner_email"]
        user = User.objects.filter(email=email.strip().lower()).first()
        if user is None:
            password = os.environ.get("TRADEMIND_OWNER_PASSWORD") or self._prompt_password()
            user = User.objects.create_user(email=email, password=password)
            self.stdout.write(f"Created user {user.email}")

        with transaction.atomic():
            tenant = Tenant.objects.create(name=options["name"], slug=slug)
            TenantMembership.objects.create(tenant=tenant, user=user, role=Role.OWNER)
            record_audit("tenant.created", tenant=tenant, subject=tenant, metadata={"owner_id": str(user.id)})

        self.stdout.write(self.style.SUCCESS(f"Tenant '{tenant.slug}' created with owner {user.email} ({tenant.id})"))

    def _prompt_password(self) -> str:
        first = getpass.getpass("Owner password: ")
        if not first or first != getpass.getpass("Repeat password: "):
            raise CommandError("Passwords were empty or did not match.")
        return first
