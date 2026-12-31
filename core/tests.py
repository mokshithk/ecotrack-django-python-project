import csv
import io
from datetime import date, timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .forms import UserRegistrationForm
from .models import ActivityLog, CarbonGoal, DashboardActivity, Department, Organization, UserProfile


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
        expected = f"{reverse('login')}?next={reverse('admin_activity_logs')}"
        self.assertRedirects(response, expected, fetch_redirect_response=False)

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

    def test_profile_update_saves_name_and_email_without_changing_username(self):
        self.client.force_login(self.ops_manager)
        resp = self.client.post(
            reverse("account_settings"),
            {
                "action": "update_profile",
                "first_name": "  Arjun ",
                "last_name": " Rao ",
                "email": "arjun.rao@solaris.test",
            },
        )
        self.assertRedirects(resp, reverse("account_settings"))
        self.ops_manager.refresh_from_db()
        self.assertEqual(self.ops_manager.username, "ops_mgr")
        self.assertEqual(self.ops_manager.first_name, "Arjun")
        self.assertEqual(self.ops_manager.last_name, "Rao")
        self.assertEqual(self.ops_manager.email, "arjun.rao@solaris.test")

    def test_profile_update_rejects_duplicate_and_invalid_email(self):
        self.client.force_login(self.ops_manager)
        dup_resp = self.client.post(
            reverse("account_settings"),
            {
                "action": "update_profile",
                "first_name": "Ops",
                "last_name": "User",
                "email": "ADMIN@SOLARIS.TEST",
            },
        )
        self.assertEqual(dup_resp.status_code, 200)
        self.assertIn("email", dup_resp.context["profile_form"].errors)
        self.ops_manager.refresh_from_db()
        self.assertEqual(self.ops_manager.email, "ops@solaris.test")

        bad_resp = self.client.post(
            reverse("account_settings"),
            {
                "action": "update_profile",
                "first_name": "Ops",
                "last_name": "User",
                "email": "not-an-email",
            },
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.assertIn("email", bad_resp.context["profile_form"].errors)


class SecurityAndValidationTests(EcoTrackWorkspaceTestsMixin, TestCase):
    def test_login_respects_safe_next_and_blocks_external_host(self):
        target = reverse("admin_activity_logs")
        resp = self.client.post(
            reverse("login"),
            {
                "username": "admin_a",
                "password": "OldPassword!99",
                "next": target,
            },
        )
        self.assertRedirects(resp, target)

        self.client.logout()
        evil = self.client.post(
            reverse("login"),
            {
                "username": "admin_a",
                "password": "OldPassword!99",
                "next": "https://evil.example/phish",
            },
        )
        self.assertRedirects(evil, reverse("dashboard"))

    def test_manager_blocked_from_department_admin_views(self):
        self.client.force_login(self.ops_manager)
        edit_resp = self.client.get(reverse("edit_department", args=[self.dept_ops.id]))
        del_resp = self.client.get(reverse("delete_department", args=[self.dept_ops.id]))
        self.assertEqual(edit_resp.status_code, 302)
        self.assertEqual(del_resp.status_code, 302)

    def test_edit_and_delete_department_guards(self):
        self.client.force_login(self.admin_user)
        blank_resp = self.client.post(
            reverse("edit_department", args=[self.dept_ops.id]),
            {"name": "   ", "location": "HQ"},
        )
        self.assertEqual(blank_resp.status_code, 200)
        self.dept_ops.refresh_from_db()
        self.assertEqual(self.dept_ops.name, "Operations")

        del_resp = self.client.post(reverse("delete_department", args=[self.dept_fleet.id]))
        self.assertRedirects(del_resp, reverse("department_list"))
        self.assertFalse(Department.objects.filter(id=self.dept_fleet.id).exists())
        self.assertFalse(User.objects.filter(id=self.fleet_manager.id).exists())

    def test_non_numeric_dept_id_does_not_500(self):
        self.client.force_login(self.admin_user)
        an_resp = self.client.get(reverse("manager_analytics"), {"dept_id": "abc"})
        in_resp = self.client.get(reverse("eco_insights"), {"dept_id": "abc"})
        self.assertRedirects(an_resp, reverse("dashboard"))
        self.assertRedirects(in_resp, reverse("dashboard"))

    def test_activity_rejects_non_finite_and_invalid_dates(self):
        self.client.force_login(self.ops_manager)
        for bad_qty in ("nan", "inf", "-5"):
            resp = self.client.post(
                reverse("add_activity"),
                {"category": "Electricity", "quantity": bad_qty, "activity_date": "2026-06-15"},
            )
            self.assertEqual(resp.status_code, 200)

        bad_date = self.client.post(
            reverse("add_activity"),
            {"category": "Electricity", "quantity": "10", "activity_date": "2026-99-99"},
        )
        self.assertEqual(bad_date.status_code, 200)

        log = ActivityLog.objects.filter(department=self.dept_ops).first()
        bad_edit = self.client.post(
            reverse("edit_activity", args=[log.id]),
            {"category": "Electricity", "quantity": "nan", "activity_date": "bad-date"},
        )
        self.assertEqual(bad_edit.status_code, 200)

    def test_goal_tracking_rejects_bad_values_and_ids(self):
        self.client.force_login(self.admin_user)
        resp = self.client.post(
            reverse("goal_tracking"),
            {
                "action": "create",
                "title": "Bad Goal",
                "target_kg": "inf",
                "start_date": "bad-start",
                "end_date": "2026-12-31",
            },
        )
        self.assertRedirects(resp, reverse("goal_tracking"))
        self.assertFalse(CarbonGoal.objects.filter(title="Bad Goal").exists())

        del_bad = self.client.post(
            reverse("goal_tracking"),
            {"action": "delete", "goal_id": "abc"},
        )
        self.assertRedirects(del_bad, reverse("goal_tracking"))

    def test_registration_rejects_case_variant_duplicates(self):
        form = UserRegistrationForm(
            data={
                "first_name": "Admin",
                "last_name": "Two",
                "email": "ADMIN@SOLARIS.TEST",
                "username": "ADMIN_A",
                "password": "ValidPassword!1",
                "confirm_password": "ValidPassword!1",
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("username", form.errors)
        self.assertIn("email", form.errors)


class LoopholeHardeningTests(EcoTrackWorkspaceTestsMixin, TestCase):
    def test_script_json_escapes_closing_script_tag(self):
        payload = "</script><script>alert(1)</script>"
        Department.objects.create(
            name=payload,
            location="HQ",
            organization=self.org_a,
        )
        ActivityLog.objects.create(
            department=Department.objects.get(name=payload),
            logged_by=self.admin_user,
            category="Electricity",
            quantity=10,
            activity_date=date(2026, 6, 1),
        )
        self.client.force_login(self.admin_user)
        cache.set(f"strategic_report_org_{self.org_a.id}", "Cached report", timeout=60)
        resp = self.client.get(reverse("admin_analytics"))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, payload)
        self.assertContains(resp, "\\u003c/script\\u003e")

    def test_csv_export_neutralizes_formula_injection(self):
        formula_dept = Department.objects.create(
            name="=SUM(1+1)",
            location="HQ",
            organization=self.org_a,
        )
        ActivityLog.objects.create(
            department=formula_dept,
            logged_by=self.admin_user,
            category="Electricity",
            quantity=5,
            activity_date=date(2026, 6, 15),
        )
        self.client.force_login(self.admin_user)
        resp = self.client.get(reverse("export_csv"), {"dept_id": formula_dept.id})
        self.assertEqual(resp.status_code, 200)
        rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8"))))
        self.assertEqual(rows[4][1], "'=SUM(1+1)")

    def test_staff_user_blocked_from_admin_views(self):
        staff = User.objects.create_user(
            username="staff_user",
            email="staff@solaris.test",
            password="StaffPassword!99",
        )
        UserProfile.objects.create(
            user=staff,
            organization=self.org_a,
            role="STAFF",
        )
        self.client.force_login(staff)
        for name in ("dashboard", "admin_analytics", "goal_tracking"):
            resp = self.client.get(reverse(name))
            self.assertRedirects(resp, reverse("login"))

        post_resp = self.client.post(
            reverse("goal_tracking"),
            {
                "action": "create",
                "title": "Unauthorized Goal",
                "target_kg": "100",
                "start_date": "2026-06-01",
                "end_date": "2026-12-01",
            },
        )
        self.assertRedirects(post_resp, reverse("login"))
        self.assertFalse(CarbonGoal.objects.filter(title="Unauthorized Goal").exists())

    def test_manage_departments_rejects_invalid_email(self):
        self.client.force_login(self.admin_user)
        resp = self.client.post(
            reverse("department_list"),
            {
                "name": "Research",
                "location": "Delhi",
                "email": "not-an-email",
                "password": "ValidPassword!99",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Department.objects.filter(name="Research").exists())

    def test_activity_rejects_future_date(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        self.client.force_login(self.ops_manager)
        add_resp = self.client.post(
            reverse("add_activity"),
            {"category": "Electricity", "quantity": "10", "activity_date": tomorrow},
        )
        self.assertEqual(add_resp.status_code, 200)
        self.assertFalse(ActivityLog.objects.filter(activity_date=tomorrow).exists())

        log = ActivityLog.objects.filter(department=self.dept_ops).first()
        edit_resp = self.client.post(
            reverse("edit_activity", args=[log.id]),
            {"category": "Electricity", "quantity": "10", "activity_date": tomorrow},
        )
        self.assertEqual(edit_resp.status_code, 200)
        log.refresh_from_db()
        self.assertNotEqual(log.activity_date.isoformat(), tomorrow)

    def test_logout_requires_post(self):
        self.client.force_login(self.admin_user)
        get_resp = self.client.get(reverse("logout"))
        self.assertEqual(get_resp.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

        post_resp = self.client.post(reverse("logout"))
        self.assertRedirects(post_resp, reverse("landing_page"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_security_cookie_and_header_settings(self):
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertTrue(settings.CSRF_COOKIE_HTTPONLY)
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertEqual(settings.CSRF_COOKIE_SAMESITE, "Lax")
        self.assertTrue(settings.SECURE_CONTENT_TYPE_NOSNIFF)
        self.assertEqual(settings.X_FRAME_OPTIONS, "DENY")


class BulkCsvImportTests(EcoTrackWorkspaceTestsMixin, TestCase):
    def _upload(self, content, name="batch.csv"):
        if isinstance(content, str):
            content = content.encode("utf-8")
        return SimpleUploadedFile(name, content, content_type="text/csv")

    def test_template_download_and_manager_only_guard(self):
        self.client.force_login(self.admin_user)
        blocked = self.client.get(reverse("download_import_template"))
        self.assertRedirects(blocked, reverse("dashboard"))

        self.client.force_login(self.ops_manager)
        resp = self.client.get(reverse("download_import_template"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "text/csv")
        rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8"))))
        self.assertEqual(rows[0], ["date", "category", "quantity"])
        self.assertEqual(len(rows), 6)

    def test_valid_csv_imports_with_bom_and_logs_event(self):
        self.client.force_login(self.ops_manager)
        before_count = ActivityLog.objects.filter(department=self.dept_ops).count()
        csv_text = "\ufeffDate,Category,Quantity\n2026-06-10,electricity,100\n2026-06-11,Diesel,10\n\n"
        resp = self.client.post(
            reverse("import_activities"),
            {"csv_file": self._upload(csv_text)},
        )
        self.assertEqual(resp.status_code, 200)
        summary = resp.context["import_summary"]
        self.assertEqual(summary["imported_count"], 2)
        self.assertEqual(summary["skipped_count"], 0)
        self.assertAlmostEqual(summary["total_co2"], 111.8, places=2)
        self.assertEqual(
            ActivityLog.objects.filter(department=self.dept_ops).count(),
            before_count + 2,
        )
        self.assertTrue(DashboardActivity.objects.filter(organization=self.org_a).exists())

    def test_invalid_rows_reject_batch_unless_skip_enabled(self):
        self.client.force_login(self.ops_manager)
        before_count = ActivityLog.objects.filter(department=self.dept_ops).count()
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        csv_text = (
            "date,category,quantity\n"
            "2026-06-12,Water,20\n"
            f"{tomorrow},Petrol,5\n"
            "bad-date,Unknown,nan\n"
        )
        strict_resp = self.client.post(
            reverse("import_activities"),
            {"csv_file": self._upload(csv_text)},
        )
        self.assertEqual(strict_resp.status_code, 200)
        self.assertIsNone(strict_resp.context["import_summary"])
        self.assertEqual(len(strict_resp.context["row_errors"]), 2)
        self.assertEqual(
            ActivityLog.objects.filter(department=self.dept_ops).count(),
            before_count,
        )

        skip_resp = self.client.post(
            reverse("import_activities"),
            {"csv_file": self._upload(csv_text), "skip_invalid": "1"},
        )
        self.assertEqual(skip_resp.status_code, 200)
        summary = skip_resp.context["import_summary"]
        self.assertEqual(summary["imported_count"], 1)
        self.assertEqual(summary["skipped_count"], 2)
        self.assertAlmostEqual(summary["total_co2"], 6.0, places=2)
        self.assertEqual(
            ActivityLog.objects.filter(department=self.dept_ops).count(),
            before_count + 1,
        )

    def test_rejects_non_csv_and_missing_headers(self):
        self.client.force_login(self.ops_manager)
        wrong_ext = self.client.post(
            reverse("import_activities"),
            {"csv_file": self._upload("date,category,quantity\n", name="notes.txt")},
        )
        self.assertEqual(wrong_ext.status_code, 200)
        self.assertIsNone(wrong_ext.context["import_summary"])

        bad_header = self.client.post(
            reverse("import_activities"),
            {"csv_file": self._upload("day,type,amount\n2026-06-01,Water,10\n")},
        )
        self.assertEqual(bad_header.status_code, 200)
        self.assertIsNone(bad_header.context["import_summary"])

    def test_department_detail_includes_export_csv_link(self):
        self.client.force_login(self.admin_user)
        cache.set(f"dept_ai_insight_{self.dept_ops.id}", "Cached brief", timeout=60)
        resp = self.client.get(reverse("department_detail", args=[self.dept_ops.id]))
        self.assertEqual(resp.status_code, 200)
        expected_href = f"{reverse('export_csv')}?dept_id={self.dept_ops.id}"
        self.assertContains(resp, expected_href)


class GoalEditingAndAdminTests(EcoTrackWorkspaceTestsMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.goal_a = CarbonGoal.objects.create(
            organization=self.org_a,
            title="Q3 Cap",
            description="Initial notes",
            target_kg=500.0,
            start_date=date(2026, 7, 1),
            end_date=date(2026, 9, 30),
            status="ACTIVE",
        )
        self.goal_b = CarbonGoal.objects.create(
            organization=self.org_b,
            title="Other Org Cap",
            target_kg=250.0,
            start_date=date(2026, 7, 1),
            end_date=date(2026, 9, 30),
            status="ACTIVE",
        )

    def test_admin_can_edit_goal_and_log_event(self):
        self.client.force_login(self.admin_user)
        page = self.client.get(reverse("goal_tracking"))
        self.assertContains(page, "openGoalEditModal(this)")

        resp = self.client.post(
            reverse("goal_tracking"),
            {
                "action": "edit",
                "goal_id": self.goal_a.id,
                "title": "Q3 Revised Cap",
                "target_kg": "750.5",
                "start_date": "2026-07-01",
                "end_date": "2026-10-31",
                "description": "Updated scope",
            },
        )
        self.assertRedirects(resp, reverse("goal_tracking"))
        self.goal_a.refresh_from_db()
        self.assertEqual(self.goal_a.title, "Q3 Revised Cap")
        self.assertAlmostEqual(self.goal_a.target_kg, 750.5)
        self.assertEqual(self.goal_a.end_date, date(2026, 10, 31))
        self.assertEqual(self.goal_a.description, "Updated scope")
        self.assertTrue(
            DashboardActivity.objects.filter(
                organization=self.org_a,
                description__icontains="Q3 Revised Cap",
            ).exists()
        )

    def test_edit_goal_rejects_bad_values_and_other_org(self):
        self.client.force_login(self.admin_user)
        bad_resp = self.client.post(
            reverse("goal_tracking"),
            {
                "action": "edit",
                "goal_id": self.goal_a.id,
                "title": "Broken",
                "target_kg": "nan",
                "start_date": "2026-10-01",
                "end_date": "2026-09-01",
            },
        )
        self.assertRedirects(bad_resp, reverse("goal_tracking"))
        self.goal_a.refresh_from_db()
        self.assertEqual(self.goal_a.title, "Q3 Cap")

        cross_org = self.client.post(
            reverse("goal_tracking"),
            {
                "action": "edit",
                "goal_id": self.goal_b.id,
                "title": "Hijacked",
                "target_kg": "999",
                "start_date": "2026-07-01",
                "end_date": "2026-12-31",
            },
        )
        self.assertEqual(cross_org.status_code, 404)
        self.goal_b.refresh_from_db()
        self.assertEqual(self.goal_b.title, "Other Org Cap")

        bad_id = self.client.post(
            reverse("goal_tracking"),
            {"action": "edit", "goal_id": "abc"},
        )
        self.assertRedirects(bad_id, reverse("goal_tracking"))

    def test_models_registered_in_django_admin(self):
        from django.contrib import admin

        for model in (Organization, UserProfile, Department, ActivityLog, CarbonGoal, DashboardActivity):
            self.assertIn(model, admin.site._registry)
