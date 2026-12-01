"""Create demo accounts, the shuttle and reproducible sample pallets.

Safe to run again and again:
  * accounts are created or updated (never duplicated)
  * the shuttle is created only if none exists
  * demo pallets are created only if none exist; only pallets whose barcode starts with
    "DEMO-" are ever touched. Real data is never deleted.
  * `--reset-demo-data` deletes ONLY those DEMO- pallets and regenerates them.
"""
import os
import random
import secrets
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from warehouse.layout import STORAGE_LOCATIONS
from warehouse.models import Pallet, Shuttle

DEMO_PREFIX = "DEMO-"
RANDOM_SEED = 20261130  # fixed -> the same pattern of sample history every time
CURRENTLY_STORED = 8
HISTORICAL = 14

ACCOUNTS = [
    (User.Role.ADMIN, "ADMIN", "demo_admin"),
    (User.Role.AUDITOR, "AUDITOR", "demo_auditor"),
    (User.Role.TECHNICIAN, "TECHNICIAN", "demo_technician"),
]
PRODUCTS = [
    "Copper wire spool", "Rice bags 25kg", "LED panel lights", "Engine oil drums",
    "Cotton fabric rolls", "Steel brackets", "Packaged tea cartons", "Ceramic tiles",
    "Cable ties (bulk)", "Paint buckets", "Safety helmets", "Solar inverters",
]


class Command(BaseCommand):
    help = "Seed demo accounts, the shuttle and sample warehouse history (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset-demo-data",
            action="store_true",
            help="Delete ONLY pallets with a DEMO- barcode and regenerate them.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        self.seed_accounts()
        self.seed_shuttle()
        self.seed_pallets(reset=options["reset_demo_data"])

    def seed_accounts(self):
        for role, env_key, default_name in ACCOUNTS:
            username = os.environ.get(f"EVAL_{env_key}_USERNAME") or default_name
            password = os.environ.get(f"EVAL_{env_key}_PASSWORD")
            user = User.objects.filter(username=username).first()
            if user is None:
                generated = not password
                password = password or secrets.token_urlsafe(18)
                User.objects.create_user(username=username, password=password, role=role)
                self.stdout.write(f"created {role} account '{username}'")
                if generated:
                    self.stdout.write(
                        f"  no EVAL_{env_key}_PASSWORD set - generated one: {password}\n"
                        f"  (set EVAL_{env_key}_PASSWORD and re-run to choose your own)"
                    )
            else:
                user.role, user.is_active = role, True
                if password:
                    user.set_password(password)
                user.save()
                self.stdout.write(f"updated {role} account '{username}'")

    def seed_shuttle(self):
        if not Shuttle.objects.exists():
            Shuttle.objects.create(identifier="SHUTTLE-01", status=Shuttle.Status.IDLE, battery_percent=87)
            self.stdout.write("created shuttle SHUTTLE-01")

    def seed_pallets(self, reset):
        demo = Pallet.objects.filter(barcode__startswith=DEMO_PREFIX)
        if demo.exists() and not reset:
            self.stdout.write("demo pallets already present - leaving them as they are")
            return
        if reset:
            deleted, _ = demo.delete()
            self.stdout.write(f"deleted {deleted} demo pallets")

        rng = random.Random(RANDOM_SEED)
        now = timezone.now()
        technician = User.objects.filter(role=User.Role.TECHNICIAN).order_by("id").first()
        taken = set(Pallet.objects.filter(status=Pallet.Status.STORED).values_list("location", flat=True))
        free = [code for code in STORAGE_LOCATIONS if code not in taken]
        serial = 0

        def ids():
            nonlocal serial
            serial += 1
            return f"PLT-D{serial:03d}", f"{DEMO_PREFIX}{serial:04d}"

        rows = []
        # Pallets that are in the warehouse right now (loaded 1-6 days ago).
        for location in rng.sample(free, min(CURRENTLY_STORED, len(free))):
            number, barcode = ids()
            rows.append(Pallet(
                pallet_number=number, barcode=barcode, product_name=rng.choice(PRODUCTS),
                quantity=rng.randint(5, 500), location=location, status=Pallet.Status.STORED,
                loaded_at=now - timedelta(days=rng.randint(1, 6), hours=rng.randint(0, 20), minutes=rng.randint(0, 59)),
                loaded_by=technician,
            ))
        # Pallets that came and went during the last week (this is what shapes the chart).
        for _ in range(HISTORICAL):
            number, barcode = ids()
            loaded = now - timedelta(days=rng.randint(2, 6), hours=rng.randint(0, 20))
            unloaded = min(loaded + timedelta(hours=rng.randint(5, 70)), now - timedelta(hours=1))
            rows.append(Pallet(
                pallet_number=number, barcode=barcode, product_name=rng.choice(PRODUCTS),
                quantity=rng.randint(5, 500), location=rng.choice(STORAGE_LOCATIONS),
                status=Pallet.Status.UNLOADED, loaded_at=loaded, loaded_by=technician,
                unloaded_at=unloaded, unloaded_by=technician,
            ))
        Pallet.objects.bulk_create(rows)
        self.stdout.write(f"created {len(rows)} demo pallets ({CURRENTLY_STORED} stored, {HISTORICAL} historical)")
