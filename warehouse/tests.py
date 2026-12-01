import os
from datetime import datetime, time, timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from config.testutils import ApiTestCase
from warehouse.models import Pallet, Shuttle


def payload(**overrides):
    data = {"pallet_number": "PLT-001", "barcode": "BC-0001", "product_name": "Rice bags", "quantity": 10, "location": "B2"}
    data.update(overrides)
    return data


class MapTests(ApiTestCase):
    def test_every_role_sees_25_cells_with_a1_as_transfer(self):
        for user in (self.admin, self.auditor, self.tech):
            r = self.login(user).get("/api/warehouse/map/")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(len(r.data["cells"]), 25)
            a1 = next(c for c in r.data["cells"] if c["code"] == "A1")
            self.assertEqual((a1["type"], a1["occupied"]), ("transfer", False))
            self.assertEqual(r.data["summary"], {"total_storage": 24, "occupied": 0, "free": 24})

    def test_map_requires_login(self):
        self.assertEqual(APIClient().get("/api/warehouse/map/").status_code, 401)

    def test_occupied_cell_carries_pallet_details(self):
        self.login(self.tech).post("/api/pallets/load/", payload(), format="json")
        r = self.login(self.auditor).get("/api/warehouse/map/")
        cell = next(c for c in r.data["cells"] if c["code"] == "B2")
        self.assertTrue(cell["occupied"])
        self.assertEqual(cell["pallet"]["pallet_number"], "PLT-001")
        self.assertEqual(cell["pallet"]["loaded_by"], "tech1")
        self.assertEqual(r.data["summary"]["occupied"], 1)


class LoadTests(ApiTestCase):
    def test_technician_and_admin_can_load(self):
        r = self.login(self.tech).post("/api/pallets/load/", payload(), format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual((r.data["location"], r.data["status"]), ("B2", "stored"))
        r = self.login(self.admin).post("/api/pallets/load/", payload(pallet_number="P2", barcode="BC-0002", location="C3"), format="json")
        self.assertEqual(r.status_code, 201)

    def test_auditor_and_anonymous_cannot_load(self):
        self.assertEqual(self.login(self.auditor).post("/api/pallets/load/", payload(), format="json").status_code, 403)
        self.assertEqual(APIClient().post("/api/pallets/load/", payload(), format="json").status_code, 401)
        self.assertEqual(Pallet.objects.count(), 0)

    def test_input_is_normalised(self):
        r = self.login(self.tech).post("/api/pallets/load/", payload(pallet_number="plt-9", barcode="bc-0009", location=" c4 "), format="json")
        self.assertEqual((r.data["pallet_number"], r.data["barcode"], r.data["location"]), ("PLT-9", "BC-0009", "C4"))

    def test_bad_input_is_rejected_with_field_errors(self):
        tech = self.login(self.tech)
        cases = {
            "location": ["A1", "F1", "B6", "B", "", "B2; DROP"],
            "quantity": [0, -5, "abc", 100001, 2.5, None],
            "pallet_number": ["", "has space", "x" * 33, "-lead"],
            "barcode": ["abc", "bad barcode!", "x" * 49],
            "product_name": ["", "   ", "x" * 101],
        }
        for field, values in cases.items():
            for value in values:
                r = tech.post("/api/pallets/load/", payload(**{field: value}), format="json")
                self.assertEqual(r.status_code, 400, f"{field}={value!r}")
                self.assertEqual(r.data["code"], "validation_error")
                self.assertIn(field, r.data["fields"], f"{field}={value!r}")
        self.assertEqual(Pallet.objects.count(), 0)

    def test_missing_fields_and_non_object_body(self):
        tech = self.login(self.tech)
        r = tech.post("/api/pallets/load/", {}, format="json")
        self.assertEqual(set(r.data["fields"]), {"pallet_number", "barcode", "product_name", "quantity", "location"})
        self.assertEqual(tech.post("/api/pallets/load/", [1, 2], format="json").status_code, 400)

    def test_a1_gets_a_clear_message(self):
        r = self.login(self.tech).post("/api/pallets/load/", payload(location="A1"), format="json")
        self.assertIn("transfer point", r.data["fields"]["location"][0])

    def test_occupied_location_conflicts(self):
        tech = self.login(self.tech)
        tech.post("/api/pallets/load/", payload(), format="json")
        r = tech.post("/api/pallets/load/", payload(pallet_number="P2", barcode="BC-0002"), format="json")
        self.assertEqual((r.status_code, r.data["code"]), (409, "location_occupied"))
        self.assertEqual(Pallet.objects.count(), 1)

    def test_duplicate_pallet_number_or_barcode_conflicts(self):
        tech = self.login(self.tech)
        tech.post("/api/pallets/load/", payload(), format="json")
        r = tech.post("/api/pallets/load/", payload(barcode="BC-0002", location="C3"), format="json")
        self.assertEqual((r.status_code, r.data["code"]), (409, "duplicate_pallet_number"))
        r = tech.post("/api/pallets/load/", payload(pallet_number="P2", location="C3"), format="json")
        self.assertEqual((r.status_code, r.data["code"]), (409, "duplicate_barcode"))

    def test_database_blocks_two_stored_pallets_in_one_location(self):
        Pallet.objects.create(pallet_number="P1", barcode="BC-0001", product_name="x", quantity=1, location="B2")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pallet.objects.create(pallet_number="P2", barcode="BC-0002", product_name="x", quantity=1, location="B2")


class UnloadTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.tech_client = self.login(self.tech)
        self.tech_client.post("/api/pallets/load/", payload(), format="json")

    def test_unload_frees_the_location_and_keeps_history(self):
        r = self.tech_client.post("/api/locations/B2/unload/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data["status"], r.data["unloaded_by"]), ("unloaded", "tech1"))
        cell = next(c for c in self.tech_client.get("/api/warehouse/map/").data["cells"] if c["code"] == "B2")
        self.assertFalse(cell["occupied"])
        self.assertEqual(Pallet.objects.count(), 1)  # kept, marked unloaded

    def test_unloading_an_empty_location_conflicts(self):
        self.tech_client.post("/api/locations/B2/unload/")
        r = self.tech_client.post("/api/locations/B2/unload/")  # e.g. a double click
        self.assertEqual((r.status_code, r.data["code"]), (409, "location_empty"))
        self.assertEqual(self.tech_client.post("/api/locations/C3/unload/").status_code, 409)

    def test_invalid_locations(self):
        for code in ("A1", "Z9", "b", "B22"):
            r = self.tech_client.post(f"/api/locations/{code}/unload/")
            self.assertEqual((r.status_code, r.data["code"]), (400, "invalid_location"), code)

    def test_lowercase_code_works(self):
        self.assertEqual(self.tech_client.post("/api/locations/b2/unload/").status_code, 200)

    def test_auditor_and_anonymous_cannot_unload(self):
        self.assertEqual(self.login(self.auditor).post("/api/locations/B2/unload/").status_code, 403)
        self.assertEqual(APIClient().post("/api/locations/B2/unload/").status_code, 401)
        self.assertEqual(Pallet.objects.get().status, "stored")

    def test_location_and_pallet_number_can_be_reused_after_unload(self):
        self.tech_client.post("/api/locations/B2/unload/")
        again = self.tech_client.post("/api/pallets/load/", payload(), format="json")
        self.assertEqual(again.status_code, 201)

    def test_get_not_allowed_on_unload(self):
        self.assertEqual(self.tech_client.get("/api/locations/B2/unload/").status_code, 405)


class PalletReadTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        tech = self.login(self.tech)
        tech.post("/api/pallets/load/", payload(), format="json")
        tech.post("/api/pallets/load/", payload(pallet_number="P2", barcode="BC-0002", location="C3", product_name="Tiles"), format="json")
        tech.post("/api/locations/C3/unload/")

    def test_list_filters_and_search(self):
        client = self.login(self.auditor)
        self.assertEqual(len(client.get("/api/pallets/").data), 1)
        self.assertEqual(len(client.get("/api/pallets/?status=all").data), 2)
        self.assertEqual(client.get("/api/pallets/?status=unloaded").data[0]["pallet_number"], "P2")
        self.assertEqual(len(client.get("/api/pallets/?status=all&search=tiles").data), 1)
        self.assertEqual(client.get("/api/pallets/?status=bogus").status_code, 400)
        self.assertEqual(client.get("/api/pallets/?limit=abc").status_code, 400)

    def test_detail_and_404(self):
        pallet = Pallet.objects.get(pallet_number="PLT-001")
        client = self.login(self.auditor)
        self.assertEqual(client.get(f"/api/pallets/{pallet.id}/").data["barcode"], "BC-0001")
        r = client.get("/api/pallets/99999/")
        self.assertEqual((r.status_code, r.data["code"]), (404, "not_found"))


class ShuttleTests(ApiTestCase):
    def test_404_when_missing_then_all_roles_can_read(self):
        self.assertEqual(self.login(self.tech).get("/api/shuttle/").status_code, 404)
        Shuttle.objects.create(identifier="SHUTTLE-01", status="idle", battery_percent=87)
        for user in (self.admin, self.auditor, self.tech):
            r = self.login(user).get("/api/shuttle/")
            self.assertEqual((r.data["identifier"], r.data["status"], r.data["battery_percent"]), ("SHUTTLE-01", "idle", 87))
        self.assertEqual(APIClient().get("/api/shuttle/").status_code, 401)

    def test_battery_over_100_is_refused_by_the_database(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Shuttle.objects.create(identifier="S2", battery_percent=101)


class DashboardTests(ApiTestCase):
    def test_roles(self):
        self.assertEqual(self.login(self.auditor).get("/api/dashboard/").status_code, 200)
        self.assertEqual(self.login(self.admin).get("/api/dashboard/").status_code, 200)
        self.assertEqual(self.login(self.tech).get("/api/dashboard/").status_code, 403)
        self.assertEqual(APIClient().get("/api/dashboard/").status_code, 401)

    def test_stats_match_the_live_state_and_today_is_the_last_point(self):
        tech = self.login(self.tech)
        tech.post("/api/pallets/load/", payload(quantity=10), format="json")
        tech.post("/api/pallets/load/", payload(pallet_number="P2", barcode="BC-0002", location="C3", quantity=5), format="json")
        tech.post("/api/locations/C3/unload/")
        data = self.login(self.auditor).get("/api/dashboard/").data
        self.assertEqual((data["stats"]["occupied"], data["stats"]["free"], data["stats"]["total_quantity"]), (1, 23, 10))
        self.assertEqual((data["stats"]["loaded_today"], data["stats"]["unloaded_today"]), (2, 1))
        self.assertEqual(len(data["history"]), 7)
        self.assertEqual(data["history"][-1]["occupied"], data["stats"]["occupied"])
        self.assertEqual([p["location"] for p in data["pallets"]], ["B2"])
        self.assertEqual(data["recent_activity"][0]["action"], "unload")

    def test_history_is_an_end_of_day_snapshot(self):
        today = timezone.localdate()

        def at(days_ago, hour):
            return timezone.make_aware(datetime.combine(today - timedelta(days=days_ago), time(hour, 0)))

        Pallet.objects.create(pallet_number="H1", barcode="HIST-1", product_name="x", quantity=1, location="B2",
                              status="unloaded", loaded_at=at(3, 10), unloaded_at=at(1, 10))
        Pallet.objects.create(pallet_number="H2", barcode="HIST-2", product_name="x", quantity=1, location="C3",
                              status="stored", loaded_at=at(2, 9))
        data = self.login(self.auditor).get("/api/dashboard/").data["history"]
        self.assertEqual([d["date"] for d in data], [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)])
        self.assertEqual([d["occupied"] for d in data], [0, 0, 0, 1, 2, 1, 1])
        self.assertEqual([d["free"] for d in data], [24, 24, 24, 23, 22, 23, 23])
        self.assertEqual([d["loaded"] for d in data], [0, 0, 0, 1, 1, 0, 0])
        self.assertEqual([d["unloaded"] for d in data], [0, 0, 0, 0, 0, 1, 0])


class HealthTests(TestCase):
    def test_health_needs_no_login(self):
        r = APIClient().get("/health/")
        self.assertEqual((r.status_code, r.json()), (200, {"status": "ok"}))


ENV = {
    "EVAL_ADMIN_USERNAME": "demo_admin", "EVAL_ADMIN_PASSWORD": "admin-pass-12345",
    "EVAL_AUDITOR_USERNAME": "demo_auditor", "EVAL_AUDITOR_PASSWORD": "auditor-pass-12345",
    "EVAL_TECHNICIAN_USERNAME": "demo_technician", "EVAL_TECHNICIAN_PASSWORD": "tech-pass-12345",
}


def seed(*args):
    call_command("seed_demo", *args, stdout=StringIO())


class SeedTests(TestCase):
    def login_status(self, username, password):
        return APIClient().post("/api/auth/login/", {"username": username, "password": password}, format="json").status_code

    @patch.dict(os.environ, ENV)
    def test_creates_accounts_and_data_and_is_idempotent(self):
        seed()
        counts = (User.objects.count(), Pallet.objects.count(), Shuttle.objects.count())
        self.assertEqual(counts, (3, 22, 1))
        seed()
        self.assertEqual((User.objects.count(), Pallet.objects.count(), Shuttle.objects.count()), counts)
        self.assertEqual(self.login_status("demo_admin", "admin-pass-12345"), 200)
        self.assertEqual(User.objects.get(username="demo_auditor").role, "auditor")
        self.assertEqual(Pallet.objects.filter(status="stored").count(), 8)

    @patch.dict(os.environ, ENV)
    def test_rerun_with_new_password_updates_it(self):
        seed()
        with patch.dict(os.environ, {"EVAL_ADMIN_PASSWORD": "another-admin-pass-1"}):
            seed()
        self.assertEqual(self.login_status("demo_admin", "another-admin-pass-1"), 200)
        self.assertEqual(self.login_status("demo_admin", "admin-pass-12345"), 401)

    @patch.dict(os.environ, ENV)
    def test_seeded_history_ends_at_live_count_and_varies(self):
        seed()
        auditor = APIClient()
        token = auditor.post("/api/auth/login/", {"username": "demo_auditor", "password": "auditor-pass-12345"}, format="json").data["token"]
        auditor.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        data = auditor.get("/api/dashboard/").data
        self.assertEqual(data["history"][-1]["occupied"], data["stats"]["occupied"])
        self.assertEqual(data["stats"]["occupied"], 8)
        self.assertGreater(len({d["occupied"] for d in data["history"]}), 1)

    @patch.dict(os.environ, ENV)
    def test_reset_touches_only_demo_pallets(self):
        seed()
        real = Pallet.objects.create(pallet_number="REAL-1", barcode="REAL-0001", product_name="Real", quantity=3, location="E5")
        seed("--reset-demo-data")
        self.assertTrue(Pallet.objects.filter(pk=real.pk).exists())
        self.assertEqual(Pallet.objects.filter(barcode__startswith="DEMO-").count(), 22)
        self.assertFalse(Pallet.objects.filter(barcode__startswith="DEMO-", location="E5", status="stored").exists())

    def test_without_env_passwords_it_generates_them(self):
        with patch.dict(os.environ, {}, clear=False):
            for key in ENV:
                os.environ.pop(key, None)
            out = StringIO()
            call_command("seed_demo", stdout=out)
        self.assertIn("generated one", out.getvalue())
        self.assertEqual(User.objects.count(), 3)
