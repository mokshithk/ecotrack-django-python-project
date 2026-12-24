import csv
import io
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import ActivityLog, Department, Organization, UserProfile


class ActivityLogModelTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="North Grid", industry="Energy")
        self.dept = Department.objects.create(
            name="Operations",
            location="HQ",
            organization=self.org,
        )

    def test_auto_calculates_emissions_for_all_categories(self):
        cases = [
            ("Electricity", 100, 85.0),
            ("Water", 20, 6.0),
            ("Petrol", 5, 11.55),
            ("Diesel", 10, 26.8),
            ("Travel", 50, 9.0),
        ]
        for category, quantity, expected in cases:
            log = ActivityLog.objects.create(
                department=self.dept,
                category=category,
                quantity=quantity,
                activity_date=date(2026, 6, 1),
            )
            self.assertAlmostEqual(log.emissions_amount, expected, places=4)

    def test_unknown_category_defaults_to_zero(self):
        log = ActivityLog.objects.create(
            department=self.dept,
            category="Unknown",
            quantity=42,
            activity_date=date(2026, 6, 1),
        )
        self.assertEqual(log.emissions_amount, 0.0)


class EcoTrackWorkspaceTestsMixin:
    def setUp(self):
        self.org_a = Organization.objects.create(name="Solaris Corp", industry="Tech")
        self.org_b = Organization.objects.create(name="Other Corp", industry="Retail")

        self.admin_user = User.objects.create_user(
            username="admin_a",
            email="admin@solaris.test",
            password="OldPassword!99",
        )
        UserProfile.objects.create(
            user=self.admin_user,
            organization=self.org_a,
            role="ADMIN",
        )

        self.ops_manager = User.objects.create_user(
            username="ops_mgr",
            email="ops@solaris.test",
            password="OpsPassword!99",
        )
        self.fleet_manager = User.objects.create_user(
            username="fleet_mgr",
            email="fleet@solaris.test",
            password="FleetPassword!99",
        )

        self.dept_ops = Department.objects.create(
            name="Operations",
            location="Bengaluru",
            organization=self.org_a,
            managed_by=self.ops_manager,
        )
        self.dept_fleet = Department.objects.create(
            name="Fleet",
            location="Mumbai",
            organization=self.org_a,
            managed_by=self.fleet_manager,
        )
        self.dept_external = Department.objects.create(
            name="External Div",
            location="Pune",
            organization=self.org_b,
        )

        base = date(2026, 5, 1)
        # 14 Operations logs
        for i in range(14):
            ActivityLog.objects.create(
                department=self.dept_ops,
                logged_by=self.ops_manager,
                category="Electricity" if i % 2 == 0 else "Water",
                quantity=10 + i,
                activity_date=base + timedelta(days=i),
            )
        # 3 Fleet logs
        for i in range(3):
            ActivityLog.objects.create(
                department=self.dept_fleet,
                logged_by=self.fleet_manager,
                category="Diesel",
                quantity=10,
                activity_date=date(2026, 6, 1 + i),
            )
        # 1 External org log
        ActivityLog.objects.create(
            department=self.dept_external,
            category="Petrol",
            quantity=100,
            activity_date=date(2026, 6, 10),
        )


class ActivityLogsViewTests(EcoTrackWorkspaceTestsMixin, TestCase):
    def test_requires_login(self):
        response = self.client.get(reverse("admin_activity_logs"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_admin_pagination_and_org_isolation(self):
        self.client.force_login(self.admin_user)
        page1 = self.client.get(reverse("admin_activity_logs"))
        self.assertEqual(page1.status_code, 200)
        self.assertEqual(page1.context["filtered_count"], 17)
        self.assertEqual(len(page1.context["logs"]), 15)
        self.assertNotContains(page1, "External Div")

        page2 = self.client.get(reverse("admin_activity_logs"), {"page": 2})
        self.assertEqual(page2.status_code, 200)
        self.assertEqual(len(page2.context["logs"]), 2)

    def test_admin_filters_narrow_results(self):
        self.client.force_login(self.admin_user)
        resp = self.client.get(
            reverse("admin_activity_logs"),
            {
                "dept_id": self.dept_ops.id,
                "category": "Electricity",
                "start_date": "2026-05-03",
                "end_date": "2026-05-09",
                "q": "ops_mgr",
            },
        )
        self.assertEqual(resp.status_code, 200)
        # Days offset 2, 4, 6, 8 (May 3, 5, 7, 9) are Electricity
        self.assertEqual(resp.context["filtered_count"], 4)
        self.assertIn("category=Electricity", resp.context["filter_qs"])

    def test_admin_cannot_view_other_org_department_logs(self):
        self.client.force_login(self.admin_user)
        resp = self.client.get(
            reverse("admin_activity_logs"),
            {"dept_id": self.dept_external.id},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["filtered_count"], 0)

    def test_manager_isolated_to_own_department(self):
        self.client.force_login(self.ops_manager)
        resp = self.client.get(
            reverse("manager_activity_logs"),
            {"dept_id": self.dept_fleet.id},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["filtered_count"], 14)
        for log in resp.context["logs"]:
            self.assertEqual(log.department_id, self.dept_ops.id)


class ExportCsvTests(EcoTrackWorkspaceTestsMixin, TestCase):
    def _parse_csv(self, response):
        text = response.content.decode("utf-8")
        rows = list(csv.reader(io.StringIO(text)))
        data_rows = rows[4:-1]
        footer = rows[-1]
        return data_rows, footer

    def test_manager_export_isolated_to_own_department(self):
        self.client.force_login(self.ops_manager)
        resp = self.client.get(
            reverse("export_csv"),
            {"dept_id": self.dept_fleet.id},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "text/csv")

        data_rows, footer = self._parse_csv(resp)
        self.assertEqual(len(data_rows), 14)
        self.assertTrue(all(row[1] == "Operations" for row in data_rows))
        expected_total = round(
            sum(ActivityLog.objects.filter(department=self.dept_ops).values_list("emissions_amount", flat=True)),
            4,
        )
        self.assertAlmostEqual(float(footer[5]), expected_total, places=4)

    def test_admin_export_applies_filters_and_updates_total(self):
        self.client.force_login(self.admin_user)
        resp = self.client.get(
            reverse("export_csv"),
            {
                "dept_id": self.dept_fleet.id,
                "category": "Diesel",
                "start_date": "2026-06-02",
                "end_date": "2026-06-03",
                "q": "fleet_mgr",
            },
        )
        self.assertEqual(resp.status_code, 200)
        data_rows, footer = self._parse_csv(resp)
        self.assertEqual(len(data_rows), 2)
        self.assertTrue(all(row[1] == "Fleet" and row[2] == "Diesel" for row in data_rows))
        self.assertAlmostEqual(float(footer[5]), 53.6, places=4)

    def test_invalid_date_filter_is_ignored(self):
        self.client.force_login(self.admin_user)
        resp = self.client.get(
            reverse("export_csv"),
            {"start_date": "not-a-date", "end_date": "2026-99-99"},
        )
        self.assertEqual(resp.status_code, 200)
        data_rows, _ = self._parse_csv(resp)
        self.assertEqual(len(data_rows), 17)


class AccountSettingsTests(EcoTrackWorkspaceTestsMixin, TestCase):
    def test_admin_and_manager_can_view_account_page(self):
        self.client.force_login(self.admin_user)
        admin_resp = self.client.get(reverse("account_settings"))
        self.assertEqual(admin_resp.status_code, 200)
        self.assertContains(admin_resp, "Organization Admin")
        self.assertContains(admin_resp, "Solaris Corp")

        self.client.force_login(self.ops_manager)
        mgr_resp = self.client.get(reverse("account_settings"))
        self.assertEqual(mgr_resp.status_code, 200)
        self.assertContains(mgr_resp, "Department Manager")
        self.assertContains(mgr_resp, "Operations")

    def test_password_change_updates_password_and_keeps_session(self):
        self.client.force_login(self.ops_manager)
        resp = self.client.post(
            reverse("account_settings"),
            {
                "old_password": "OpsPassword!99",
                "new_password1": "NewSecure!2027",
                "new_password2": "NewSecure!2027",
            },
        )
        self.assertRedirects(resp, reverse("account_settings"))

        self.ops_manager.refresh_from_db()
        self.assertTrue(self.ops_manager.check_password("NewSecure!2027"))

        follow_up = self.client.get(reverse("account_settings"))
        self.assertEqual(follow_up.status_code, 200)

    def test_password_change_rejects_wrong_old_password(self):
        self.client.force_login(self.admin_user)
        resp = self.client.post(
            reverse("account_settings"),
            {
                "old_password": "WrongPassword!00",
                "new_password1": "NewSecure!2027",
                "new_password2": "NewSecure!2027",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context["form"].errors)
        self.admin_user.refresh_from_db()
        self.assertTrue(self.admin_user.check_password("OldPassword!99"))
