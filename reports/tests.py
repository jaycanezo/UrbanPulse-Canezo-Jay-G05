from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import urllib.error

from django.contrib.auth import get_user_model
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from urbanpulse.storage import SupabaseStorage

from .models import (
    Barangay,
    Department,
    HazardCategory,
    HazardReport,
    PowerUpVote,
    ReportAttachment,
    TicketStatusHistory,
)

User = get_user_model()


class CoreFeatureHardeningTests(TestCase):
    def setUp(self):
        self.citizen_a = User.objects.create_user(
            username="citizen_a",
            email="citizena@example.com",
            password="StrongPassword123!",
            first_name="Ana",
            last_name="Reyes",
            barangay="Lahug",
            role=User.Role.CITIZEN,
        )
        self.citizen_b = User.objects.create_user(
            username="citizen_b",
            email="citizenb@example.com",
            password="StrongPassword123!",
            first_name="Ben",
            last_name="Cruz",
            barangay="Mabolo",
            role=User.Role.CITIZEN,
        )
        self.admin = User.objects.create_user(
            username="lgu_admin",
            email="admin@lgu.gov.ph",
            password="StrongPassword123!",
            first_name="Maria",
            last_name="Santos",
            department="City Engineering",
            role=User.Role.ADMIN,
        )
        self.barangay = Barangay.objects.first()
        self.category = HazardCategory.objects.first()

    def _create_sample_report(self, user=None, status=HazardReport.Status.PENDING, desc=None):
        return HazardReport.objects.create(
            user=user or self.citizen_a,
            barangay=self.barangay,
            category=self.category,
            landmark_desc=desc or "Broken drainage grate beside Lahug Elementary School",
            status=status,
        )

    def test_lookup_seed_data_exists(self):
        self.assertGreaterEqual(Barangay.objects.count(), 12)
        self.assertGreaterEqual(HazardCategory.objects.count(), 7)

    def test_create_report_valid_with_photo(self):
        self.client.force_login(self.citizen_a)
        photo = SimpleUploadedFile("pothole.png", b"\x89PNG\r\n\x1a\nfake", content_type="image/png")

        with TemporaryDirectory() as tmpdir, override_settings(
            MEDIA_ROOT=tmpdir,
            STORAGES={
                "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
                "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
            },
        ):
            response = self.client.post(
                reverse("report_create"),
                {
                    "barangay": self.barangay.pk,
                    "category": self.category.pk,
                    "landmark_desc": "Corner Salinas Drive near JY Square, deep pothole",
                    "photo": photo,
                },
                follow=True,
            )
            report = HazardReport.objects.get(user=self.citizen_a)
            self.assertRedirects(response, reverse("report_detail", kwargs={"pk": report.pk}))
            self.assertEqual(report.status, HazardReport.Status.PENDING)
            self.assertEqual(report.attachments.count(), 1)
            self.assertContains(response, f"Hazard report #{report.report_id} submitted")

    def test_create_report_invalid_inputs_rejected(self):
        self.client.force_login(self.citizen_a)

        # Short description & angle brackets rejected server-side
        res_short = self.client.post(
            reverse("report_create"),
            {
                "barangay": self.barangay.pk,
                "category": self.category.pk,
                "landmark_desc": "Short",
            },
        )
        self.assertEqual(res_short.status_code, 200)
        self.assertContains(res_short, "between 10 and 1000 characters")

        res_html = self.client.post(
            reverse("report_create"),
            {
                "barangay": self.barangay.pk,
                "category": self.category.pk,
                "landmark_desc": "<script>bad()</script>",
            },
        )
        self.assertEqual(res_html.status_code, 200)
        self.assertContains(res_html, "Angle brackets")

        # Non-image and oversized photo rejected
        bad_file = SimpleUploadedFile("doc.txt", b"not an image", content_type="text/plain")
        res_ext = self.client.post(
            reverse("report_create"),
            {
                "barangay": self.barangay.pk,
                "category": self.category.pk,
                "landmark_desc": "Valid landmark near main barangay hall",
                "photo": bad_file,
            },
        )
        self.assertEqual(res_ext.status_code, 200)

        oversized = SimpleUploadedFile(
            "huge.png", b"0" * (5 * 1024 * 1024 + 5), content_type="image/png"
        )
        res_big = self.client.post(
            reverse("report_create"),
            {
                "barangay": self.barangay.pk,
                "category": self.category.pk,
                "landmark_desc": "Valid landmark near main barangay hall",
                "photo": oversized,
            },
        )
        self.assertEqual(res_big.status_code, 200)
        self.assertContains(res_big, "5 MB or smaller")
        self.assertEqual(HazardReport.objects.count(), 0)

    def test_create_report_prevents_duplicate_pending_submission(self):
        self.client.force_login(self.citizen_a)
        desc = "Deep pothole right in front of Barangay Hall gate"
        self._create_sample_report(user=self.citizen_a, desc=desc)

        res_dup = self.client.post(
            reverse("report_create"),
            {
                "barangay": self.barangay.pk,
                "category": self.category.pk,
                "landmark_desc": f"  {desc.upper()}  ",
            },
        )
        self.assertEqual(res_dup.status_code, 200)
        self.assertContains(res_dup, "identical pending hazard report")
        self.assertEqual(HazardReport.objects.count(), 1)

    def test_report_views_require_login(self):
        report = self._create_sample_report()
        protected_routes = [
            reverse("report_list"),
            reverse("report_create"),
            reverse("report_detail", kwargs={"pk": report.pk}),
            reverse("report_update", kwargs={"pk": report.pk}),
            reverse("report_cancel", kwargs={"pk": report.pk}),
            reverse("report_delete", kwargs={"pk": report.pk}),
            reverse("report_vote", kwargs={"pk": report.pk}),
            reverse("dispatch_queue"),
            reverse("dispatch_resolve", kwargs={"pk": report.pk}),
        ]
        for url in protected_routes:
            response = self.client.get(url)
            self.assertRedirects(response, f"{reverse('login')}?next={url}")

    def test_citizen_cannot_edit_cancel_delete_or_view_cancelled_other_users_report(self):
        report = self._create_sample_report(user=self.citizen_a)
        self.client.force_login(self.citizen_b)

        self.assertEqual(
            self.client.get(reverse("report_update", kwargs={"pk": report.pk})).status_code, 403
        )
        self.assertEqual(
            self.client.post(reverse("report_cancel", kwargs={"pk": report.pk})).status_code, 403
        )
        self.assertEqual(
            self.client.post(reverse("report_delete", kwargs={"pk": report.pk})).status_code, 403
        )

        # Cancelled report is hidden from public community feed and blocked on detail for other citizens
        report.status = HazardReport.Status.CANCELLED
        report.save(update_fields=["status"])
        res_feed = self.client.get(reverse("report_list"))
        self.assertNotContains(res_feed, f"#{report.report_id}")
        self.assertEqual(
            self.client.get(reverse("report_detail", kwargs={"pk": report.pk})).status_code, 403
        )

    def test_citizen_cannot_edit_cancel_or_delete_non_pending_report(self):
        report = self._create_sample_report(
            user=self.citizen_a, status=HazardReport.Status.REVIEW
        )
        self.client.force_login(self.citizen_a)

        res_edit = self.client.get(reverse("report_update", kwargs={"pk": report.pk}))
        self.assertRedirects(res_edit, reverse("report_detail", kwargs={"pk": report.pk}))

        res_cancel = self.client.post(reverse("report_cancel", kwargs={"pk": report.pk}))
        self.assertRedirects(res_cancel, reverse("report_detail", kwargs={"pk": report.pk}))

        res_del = self.client.get(reverse("report_delete", kwargs={"pk": report.pk}))
        self.assertRedirects(res_del, reverse("report_detail", kwargs={"pk": report.pk}))

    def test_citizen_cancel_and_delete_with_confirmation(self):
        report = self._create_sample_report(user=self.citizen_a)
        self.client.force_login(self.citizen_a)

        # Cancel PENDING -> CANCELLED + audit log
        res_cancel = self.client.post(
            reverse("report_cancel", kwargs={"pk": report.pk}), follow=True
        )
        self.assertRedirects(res_cancel, reverse("report_detail", kwargs={"pk": report.pk}))
        report.refresh_from_db()
        self.assertEqual(report.status, HazardReport.Status.CANCELLED)
        self.assertTrue(
            TicketStatusHistory.objects.filter(
                report=report, new_status=HazardReport.Status.CANCELLED
            ).exists()
        )

        # GET delete asks for confirmation instead of deleting
        res_confirm = self.client.get(reverse("report_delete", kwargs={"pk": report.pk}))
        self.assertEqual(res_confirm.status_code, 200)
        self.assertContains(res_confirm, f"Delete Hazard Report #{report.report_id}?")
        self.assertTrue(HazardReport.objects.filter(pk=report.pk).exists())

        # POST delete removes record and redirects
        res_delete = self.client.post(
            reverse("report_delete", kwargs={"pk": report.pk}), follow=True
        )
        self.assertRedirects(res_delete, reverse("report_list"))
        self.assertFalse(HazardReport.objects.filter(pk=report.pk).exists())

    def test_state_changing_endpoints_reject_get_requests(self):
        report = self._create_sample_report(user=self.citizen_a)
        self.client.force_login(self.citizen_a)

        self.assertEqual(
            self.client.get(reverse("report_cancel", kwargs={"pk": report.pk})).status_code, 405
        )
        self.assertEqual(
            self.client.get(reverse("report_vote", kwargs={"pk": report.pk})).status_code, 405
        )

    @override_settings(DEBUG=False)
    def test_invalid_report_ids_and_urls_return_404(self):
        self.client.force_login(self.citizen_a)

        for bad_url in (
            "/reports/999999/",
            "/reports/999999/edit/",
            "/reports/abc/",
            "/nonexistent-page/",
        ):
            res = self.client.get(bad_url)
            self.assertEqual(res.status_code, 404)
            self.assertContains(res, "Page Not Found", status_code=404)

        self.client.force_login(self.admin)
        res_dispatch_404 = self.client.get("/reports/dispatch/999999/")
        self.assertEqual(res_dispatch_404.status_code, 404)

    def test_malformed_filter_query_params_do_not_crash(self):
        self._create_sample_report(user=self.citizen_a)
        self.client.force_login(self.citizen_a)

        res_citizen = self.client.get(
            reverse("report_list"),
            {"barangay": "abc", "category": "-5", "status": "BOGUS", "sort": "invalid"},
        )
        self.assertEqual(res_citizen.status_code, 200)

        self.client.force_login(self.admin)
        res_admin = self.client.get(
            reverse("dispatch_queue"),
            {"barangay": "xyz", "category": "none", "status": "FAKE", "q": "<script>"},
        )
        self.assertEqual(res_admin.status_code, 200)

    def test_power_up_vote_unique_toggle_closed_blocked_and_open_redirect_safe(self):
        report = self._create_sample_report(user=self.citizen_a)
        self.client.force_login(self.citizen_b)

        # Open redirect attempt in next must fall back to report_detail
        res_vote = self.client.post(
            reverse("report_vote", kwargs={"pk": report.pk}),
            {"next": "https://evil.example.com/phish"},
        )
        self.assertRedirects(res_vote, reverse("report_detail", kwargs={"pk": report.pk}))
        self.assertEqual(PowerUpVote.objects.filter(report=report, user=self.citizen_b).count(), 1)

        # Toggle off
        self.client.post(reverse("report_vote", kwargs={"pk": report.pk}))
        self.assertEqual(PowerUpVote.objects.filter(report=report, user=self.citizen_b).count(), 0)

        # Voting blocked when RESOLVED
        report.status = HazardReport.Status.RESOLVED
        report.save(update_fields=["status"])
        self.client.post(reverse("report_vote", kwargs={"pk": report.pk}))
        self.assertEqual(PowerUpVote.objects.filter(report=report).count(), 0)

    def test_user_deletion_preserves_reports_anonymously_and_cascades_votes(self):
        report = self._create_sample_report(user=self.citizen_a)
        self.client.force_login(self.citizen_b)
        self.client.post(reverse("report_vote", kwargs={"pk": report.pk}))
        self.assertEqual(PowerUpVote.objects.filter(report=report).count(), 1)

        self.citizen_b.delete()
        self.assertEqual(PowerUpVote.objects.filter(report=report).count(), 0)

        self.citizen_a.delete()
        report.refresh_from_db()
        self.assertIsNone(report.user)

    def test_admin_dispatch_blocked_for_citizens_and_citizen_create_blocked_for_admins(self):
        report = self._create_sample_report(user=self.citizen_a)

        self.client.force_login(self.citizen_a)
        self.assertEqual(self.client.get(reverse("dispatch_queue")).status_code, 403)
        self.assertEqual(
            self.client.get(reverse("dispatch_resolve", kwargs={"pk": report.pk})).status_code,
            403,
        )

        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("report_create")).status_code, 403)

    def test_admin_resolve_ticket_audit_trail_validation_and_cancelled_lock(self):
        report = self._create_sample_report(user=self.citizen_a)
        self.client.force_login(self.admin)

        # Reject no-op same status
        res_noop = self.client.post(
            reverse("dispatch_resolve", kwargs={"pk": report.pk}),
            {"new_status": HazardReport.Status.PENDING, "remarks": ""},
        )
        self.assertContains(res_noop, "Please choose a different status than the current one.")

        # Reject RESOLVED without remarks
        res_no_remarks = self.client.post(
            reverse("dispatch_resolve", kwargs={"pk": report.pk}),
            {"new_status": HazardReport.Status.RESOLVED, "remarks": ""},
        )
        self.assertContains(
            res_no_remarks,
            "Please provide resolution or cancellation remarks for citizen transparency.",
        )

        # Reject angle brackets in remarks
        res_bad_remarks = self.client.post(
            reverse("dispatch_resolve", kwargs={"pk": report.pk}),
            {"new_status": HazardReport.Status.REVIEW, "remarks": "<script>x</script>"},
        )
        self.assertContains(res_bad_remarks, "Angle brackets")

        # Valid transitions PENDING -> REVIEW -> RESOLVED
        self.client.post(
            reverse("dispatch_resolve", kwargs={"pk": report.pk}),
            {"new_status": HazardReport.Status.REVIEW, "remarks": "Assigned inspection team."},
        )
        self.client.post(
            reverse("dispatch_resolve", kwargs={"pk": report.pk}),
            {
                "new_status": HazardReport.Status.RESOLVED,
                "remarks": "Asphalt patched and road reopened to traffic.",
            },
        )
        report.refresh_from_db()
        self.assertEqual(report.status, HazardReport.Status.RESOLVED)
        history = list(report.status_history.all())
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0].old_status, HazardReport.Status.REVIEW)
        self.assertEqual(history[0].new_status, HazardReport.Status.RESOLVED)
        self.assertEqual(history[0].changed_by, self.admin)

        # Cancelled tickets cannot be modified by admin
        cancelled_report = self._create_sample_report(
            user=self.citizen_b,
            status=HazardReport.Status.CANCELLED,
            desc="Duplicate streetlight report already withdrawn",
        )
        res_locked = self.client.post(
            reverse("dispatch_resolve", kwargs={"pk": cancelled_report.pk}),
            {"new_status": HazardReport.Status.REVIEW, "remarks": "Trying to reopen"},
        )
        self.assertContains(res_locked, "Cancelled tickets are closed and cannot be updated.")

    def test_custom_500_template_renders_without_context(self):
        rendered = render_to_string("500.html", {})
        self.assertIn("Something Went Wrong", rendered)
        self.assertIn('href="/"', rendered)


class DepartmentRoutingAndRerouteTests(TestCase):
    def setUp(self):
        self.citizen = User.objects.create_user(
            username="cebu_citizen",
            email="cebu.citizen@example.com",
            password="StrongPassword123!",
            first_name="Carlo",
            last_name="Reyes",
            barangay="Lahug",
            role=User.Role.CITIZEN,
        )
        self.depw_staff = User.objects.create_user(
            username="staff_depw",
            email="depw@cebucity.gov.ph",
            password="StrongPassword123!",
            first_name="Engr",
            last_name="Navarro",
            department="DEPW",
            role=User.Role.ADMIN,
        )
        self.dps_staff = User.objects.create_user(
            username="staff_dps",
            email="dps@cebucity.gov.ph",
            password="StrongPassword123!",
            first_name="Liza",
            last_name="Gomez",
            department="DPS",
            role=User.Role.ADMIN,
        )
        self.ccenro_staff = User.objects.create_user(
            username="staff_ccenro",
            email="ccenro@cebucity.gov.ph",
            password="StrongPassword123!",
            first_name="Rico",
            last_name="Bautista",
            department="CCENRO",
            role=User.Role.ADMIN,
        )
        self.ccto_staff = User.objects.create_user(
            username="staff_ccto",
            email="ccto@cebucity.gov.ph",
            password="StrongPassword123!",
            first_name="Dante",
            last_name="Lim",
            department="CCTO",
            role=User.Role.ADMIN,
        )
        self.citywide_admin = User.objects.create_user(
            username="citywide_ops",
            email="ops@cebucity.gov.ph",
            password="StrongPassword123!",
            first_name="Elena",
            last_name="Villanueva",
            department="",
            role=User.Role.ADMIN,
        )
        self.barangay = Barangay.objects.get(name="Lahug")
        self.cat_pothole = HazardCategory.objects.get(name="Pothole / Road Damage")
        self.cat_manhole = HazardCategory.objects.get(name="Open Manhole / Utility Hazard")
        self.cat_streetlight = HazardCategory.objects.get(name="Broken Streetlight")
        self.cat_traffic = HazardCategory.objects.get(name="Traffic Signal Malfunction")
        self.cat_garbage = HazardCategory.objects.get(name="Garbage / Illegal Dumping")
        self.cat_others = HazardCategory.objects.get(name="Others")

    def test_cebu_city_departments_and_categories_seeded(self):
        codes = set(Department.objects.values_list("code", flat=True))
        self.assertEqual(codes, {"DEPW", "DPS", "CCTO", "CCENRO"})
        self.assertEqual(self.cat_pothole.department.code, "DEPW")
        self.assertEqual(self.cat_manhole.department.code, "DPS")
        self.assertEqual(self.cat_streetlight.department.code, "DPS")
        self.assertEqual(self.cat_traffic.department.code, "CCTO")
        self.assertEqual(self.cat_garbage.department.code, "CCENRO")
        self.assertIsNone(self.cat_others.department)

        # Citizen report form lists 'Others' at the bottom of the dropdown
        self.client.force_login(self.citizen)
        res = self.client.get(reverse("report_create"))
        categories = list(res.context["form"].fields["category"].queryset)
        self.assertEqual(categories[-1].name, "Others")

    def test_department_dispatch_queue_and_admin_panel_scoping(self):
        r_depw = HazardReport.objects.create(
            user=self.citizen,
            barangay=self.barangay,
            category=self.cat_pothole,
            landmark_desc="Deep pothole near IT Park main entrance",
        )
        r_dps = HazardReport.objects.create(
            user=self.citizen,
            barangay=self.barangay,
            category=self.cat_manhole,
            landmark_desc="Uncovered manhole along Salinas Drive",
        )
        r_ccenro = HazardReport.objects.create(
            user=self.citizen,
            barangay=self.barangay,
            category=self.cat_garbage,
            landmark_desc="Uncollected garbage pile near public market corner",
        )
        r_others = HazardReport.objects.create(
            user=self.citizen,
            barangay=self.barangay,
            category=self.cat_others,
            landmark_desc="Unusual loose metal fencing beside pedestrian overpass",
        )

        # DPS staff sees Open Manhole (DPS) + Others, NOT Pothole (DEPW) or Garbage (CCENRO)
        self.client.force_login(self.dps_staff)
        q_dps = self.client.get(reverse("dispatch_queue"))
        ids_dps = {r.pk for r in q_dps.context["reports"]}
        self.assertEqual(ids_dps, {r_dps.pk, r_others.pk})
        panel_dps = self.client.get(reverse("admin_panel"))
        self.assertEqual(panel_dps.context["total_reports"], 2)

        # CCENRO staff sees Garbage (CCENRO) + Others
        self.client.force_login(self.ccenro_staff)
        q_ccenro = self.client.get(reverse("dispatch_queue"))
        ids_ccenro = {r.pk for r in q_ccenro.context["reports"]}
        self.assertEqual(ids_ccenro, {r_ccenro.pk, r_others.pk})

        # Cross-department resolve/reroute returns 403
        self.assertEqual(
            self.client.get(reverse("dispatch_resolve", kwargs={"pk": r_depw.pk})).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse("dispatch_reroute", kwargs={"pk": r_dps.pk}),
                {
                    "new_category": self.cat_garbage.pk,
                    "reroute_remarks": "Trying unauthorized reroute",
                },
            ).status_code,
            403,
        )

        # Citywide admin sees all 4 reports and can filter by department
        self.client.force_login(self.citywide_admin)
        q_all = self.client.get(reverse("dispatch_queue"))
        self.assertEqual({r.pk for r in q_all.context["reports"]}, {r_depw.pk, r_dps.pk, r_ccenro.pk, r_others.pk})
        depw_dept = Department.objects.get(code="DEPW")
        q_depw_filter = self.client.get(reverse("dispatch_queue"), {"department": depw_dept.pk})
        self.assertEqual({r.pk for r in q_depw_filter.context["reports"]}, {r_depw.pk})

    def test_department_reroute_transfers_ownership_and_logs_audit_trail(self):
        # Citizen mistakenly files an open manhole under Pothole / Road Damage (DEPW)
        report = HazardReport.objects.create(
            user=self.citizen,
            barangay=self.barangay,
            category=self.cat_pothole,
            landmark_desc="Open manhole cover missing beside sidewalk",
        )

        # Citizen blocked (403) and GET rejected (405)
        self.client.force_login(self.citizen)
        self.assertEqual(
            self.client.post(
                reverse("dispatch_reroute", kwargs={"pk": report.pk}),
                {"new_category": self.cat_manhole.pk, "reroute_remarks": "Citizen attempt"},
            ).status_code,
            403,
        )

        self.client.force_login(self.depw_staff)
        self.assertEqual(
            self.client.get(reverse("dispatch_reroute", kwargs={"pk": report.pk})).status_code,
            405,
        )

        # Validation rejects same category or missing reason
        res_same = self.client.post(
            reverse("dispatch_reroute", kwargs={"pk": report.pk}),
            {"new_category": self.cat_pothole.pk, "reroute_remarks": "Same category"},
        )
        self.assertEqual(res_same.status_code, 200)
        self.assertContains(res_same, "Please select a different hazard category")

        res_no_reason = self.client.post(
            reverse("dispatch_reroute", kwargs={"pk": report.pk}),
            {"new_category": self.cat_manhole.pk, "reroute_remarks": ""},
        )
        self.assertEqual(res_no_reason.status_code, 200)
        self.assertContains(res_no_reason, "This field is required")

        # Valid reroute from DEPW -> DPS transfers ownership and redirects DEPW to queue
        res_ok = self.client.post(
            reverse("dispatch_reroute", kwargs={"pk": report.pk}),
            {
                "new_category": self.cat_manhole.pk,
                "reroute_remarks": "Actual issue is an uncovered manhole handled by DPS.",
            },
            follow=True,
        )
        self.assertRedirects(res_ok, reverse("dispatch_queue"))
        report.refresh_from_db()
        self.assertEqual(report.category_id, self.cat_manhole.pk)

        # Audit log recorded cleanly
        log = report.status_history.first()
        self.assertIsNotNone(log)
        self.assertEqual(log.changed_by, self.depw_staff)
        self.assertIn("Pothole / Road Damage (DEPW)", log.remarks)
        self.assertIn("Open Manhole / Utility Hazard (DPS)", log.remarks)

        # DEPW can no longer access ticket (403); DPS can now access and manage it (200)
        self.assertEqual(
            self.client.get(reverse("dispatch_resolve", kwargs={"pk": report.pk})).status_code,
            403,
        )
        self.client.force_login(self.dps_staff)
        res_dps = self.client.get(reverse("dispatch_resolve", kwargs={"pk": report.pk}))
        self.assertEqual(res_dps.status_code, 200)
        self.assertContains(res_dps, "Rerouted")

        # Resolved tickets cannot be rerouted
        report.status = HazardReport.Status.RESOLVED
        report.save(update_fields=["status"])
        res_closed = self.client.post(
            reverse("dispatch_reroute", kwargs={"pk": report.pk}),
            {
                "new_category": self.cat_traffic.pk,
                "reroute_remarks": "Attempting reroute after resolution",
            },
        )
        self.assertContains(res_closed, "Resolved or cancelled tickets are closed and cannot be rerouted.")

    def test_others_ticket_visible_to_all_and_reroutable(self):
        others_report = HazardReport.objects.create(
            user=self.citizen,
            barangay=self.barangay,
            category=self.cat_others,
            landmark_desc="Overflowing garbage near drainage canal",
        )
        self.client.force_login(self.ccto_staff)
        res = self.client.post(
            reverse("dispatch_reroute", kwargs={"pk": others_report.pk}),
            {
                "new_category": self.cat_garbage.pk,
                "reroute_remarks": "Sanitation concern; assigning to CCENRO.",
            },
        )
        self.assertRedirects(res, reverse("dispatch_queue"))
        others_report.refresh_from_db()
        self.assertEqual(others_report.category_id, self.cat_garbage.pk)


class LGUAnalyticsTests(TestCase):
    def setUp(self):
        self.citizen = User.objects.create_user(
            username="analytics_citizen",
            email="analytics.citizen@example.com",
            password="StrongPassword123!",
            first_name="Nora",
            last_name="Tan",
            barangay="Lahug",
            role=User.Role.CITIZEN,
        )
        self.depw_staff = User.objects.create_user(
            username="analytics_depw",
            email="analytics.depw@cebucity.gov.ph",
            password="StrongPassword123!",
            first_name="Engr",
            last_name="Ramos",
            department="DEPW",
            role=User.Role.ADMIN,
        )
        self.citywide_admin = User.objects.create_user(
            username="analytics_ops",
            email="analytics.ops@cebucity.gov.ph",
            password="StrongPassword123!",
            first_name="Sofia",
            last_name="Diaz",
            department="",
            role=User.Role.ADMIN,
        )
        self.brgy_lahug = Barangay.objects.get(name="Lahug")
        self.brgy_mabolo = Barangay.objects.get(name="Mabolo")
        self.cat_pothole = HazardCategory.objects.get(name="Pothole / Road Damage")
        self.cat_streetlight = HazardCategory.objects.get(name="Broken Streetlight")
        self.cat_others = HazardCategory.objects.get(name="Others")

    def test_analytics_access_control(self):
        url = reverse("lgu_analytics")
        self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

        self.client.force_login(self.citizen)
        self.assertEqual(self.client.get(url).status_code, 403)

        self.client.force_login(self.citywide_admin)
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Analytical Summary Reports")

    def test_analytics_multi_table_volumes_turnaround_scoping_and_csv(self):
        now = timezone.now()

        # Report 1 (DEPW, Lahug, RESOLVED in 10 hours, 1 vote)
        r1 = HazardReport.objects.create(
            user=self.citizen,
            barangay=self.brgy_lahug,
            category=self.cat_pothole,
            landmark_desc="Pothole along Gorordo Avenue near crossing",
            status=HazardReport.Status.RESOLVED,
        )
        HazardReport.objects.filter(pk=r1.pk).update(created_at=now - timedelta(hours=20))
        log1 = TicketStatusHistory.objects.create(
            report=r1,
            changed_by=self.depw_staff,
            old_status=HazardReport.Status.SCHEDULED,
            new_status=HazardReport.Status.RESOLVED,
            remarks="Asphalt patched cleanly.",
        )
        TicketStatusHistory.objects.filter(pk=log1.pk).update(changed_at=now - timedelta(hours=10))
        PowerUpVote.objects.create(user=self.citizen, report=r1)

        # Report 2 (DPS, Mabolo, RESOLVED in 20 hours)
        r2 = HazardReport.objects.create(
            user=self.citizen,
            barangay=self.brgy_mabolo,
            category=self.cat_streetlight,
            landmark_desc="Streetlamp flickering near Mabolo Church",
            status=HazardReport.Status.RESOLVED,
        )
        HazardReport.objects.filter(pk=r2.pk).update(created_at=now - timedelta(hours=30))
        log2 = TicketStatusHistory.objects.create(
            report=r2,
            changed_by=self.citywide_admin,
            old_status=HazardReport.Status.REVIEW,
            new_status=HazardReport.Status.RESOLVED,
            remarks="LED lamp replaced by DPS.",
        )
        TicketStatusHistory.objects.filter(pk=log2.pk).update(changed_at=now - timedelta(hours=10))

        # Report 3 (Others, Lahug, PENDING)
        HazardReport.objects.create(
            user=self.citizen,
            barangay=self.brgy_lahug,
            category=self.cat_others,
            landmark_desc="Loose signage pole beside Lahug waiting shed",
            status=HazardReport.Status.PENDING,
        )

        # Citywide Admin sees all 3 reports; average turnaround = (10 + 20) / 2 = 15.0 hrs
        self.client.force_login(self.citywide_admin)
        res = self.client.get(reverse("lgu_analytics"))
        self.assertEqual(res.status_code, 200)
        summary = res.context["summary"]
        self.assertEqual(summary["total_tickets"], 3)
        self.assertEqual(summary["resolved_tickets"], 2)
        self.assertEqual(summary["active_tickets"], 1)
        self.assertEqual(summary["total_votes"], 1)
        self.assertAlmostEqual(summary["avg_turnaround_hours"], 15.0, places=1)
        self.assertEqual(summary["avg_turnaround_display"], "15.0 hrs")
        self.assertEqual(summary["top_barangay"], "Lahug")

        # Verify Barangay frequency ordering (Lahug: 2, Mabolo: 1)
        by_barangay = res.context["by_barangay"]
        self.assertEqual(by_barangay[0]["name"], "Lahug")
        self.assertEqual(by_barangay[0]["total"], 2)
        self.assertEqual(by_barangay[0]["avg_turnaround_display"], "10.0 hrs")
        self.assertEqual(by_barangay[1]["name"], "Mabolo")
        self.assertEqual(by_barangay[1]["total"], 1)
        self.assertEqual(by_barangay[1]["avg_turnaround_display"], "20.0 hrs")

        # Malformed filter params do not crash
        res_bad = self.client.get(
            reverse("lgu_analytics"),
            {"period": "invalid", "barangay": "abc", "category": "-9", "department": "zzz"},
        )
        self.assertEqual(res_bad.status_code, 200)

        # CSV export downloads cleanly with accurate rows
        res_csv = self.client.get(reverse("lgu_analytics"), {"export": "csv"})
        self.assertEqual(res_csv.status_code, 200)
        self.assertIn("text/csv", res_csv["Content-Type"])
        csv_body = res_csv.content.decode("utf-8")
        self.assertIn("Urban Pulse", csv_body)
        self.assertIn("15.0 hrs", csv_body)
        self.assertIn("Lahug", csv_body)

        # DEPW-scoped staff only sees DEPW + Others (2 reports, avg turnaround = 10.0 hrs)
        self.client.force_login(self.depw_staff)
        res_depw = self.client.get(reverse("lgu_analytics"))
        self.assertEqual(res_depw.status_code, 200)
        self.assertEqual(res_depw.context["summary"]["total_tickets"], 2)
        self.assertEqual(res_depw.context["summary"]["resolved_tickets"], 1)
        self.assertEqual(res_depw.context["summary"]["avg_turnaround_display"], "10.0 hrs")


class _MockHTTPResponse:
    def __init__(self, status=200, body=b"", headers=None):
        self.status = status
        self._body = body
        self.headers = headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class SupabaseStorageMediaTests(TestCase):
    def setUp(self):
        self.storage = SupabaseStorage(
            supabase_url="https://demo-project.supabase.co",
            supabase_key="test-secret-key",
            bucket_name="urbanpulse-media",
        )
        self.citizen = User.objects.create_user(
            username="cloud_citizen",
            email="cloud.citizen@example.com",
            password="StrongPassword123!",
            first_name="Marco",
            last_name="Silva",
            barangay="Lahug",
            role=User.Role.CITIZEN,
        )
        self.barangay = Barangay.objects.get(name="Lahug")
        self.category = HazardCategory.objects.get(name="Pothole / Road Damage")

    def test_storage_key_normalization_max_length_and_traversal_protection(self):
        with self.assertRaises(SuspiciousFileOperation):
            self.storage._normalize_name("../secret.png")

        unique_name = self.storage.get_available_name(r"profile_photos\My Avatar (1).PNG", max_length=100)
        self.assertTrue(unique_name.startswith("profile_photos/My_Avatar_1_"))
        self.assertTrue(unique_name.endswith(".png"))
        self.assertLessEqual(len(unique_name), 100)

        long_name = self.storage.get_available_name("profile_photos/" + ("a" * 120) + ".jpg", max_length=100)
        self.assertLessEqual(len(long_name), 100)
        self.assertTrue(long_name.endswith(".jpg"))

    @patch("urbanpulse.storage.urllib.request.urlopen")
    def test_storage_save_url_exists_open_and_delete(self, mock_urlopen):
        captured_requests = []

        def fake_urlopen(req, timeout=30):
            captured_requests.append(req)
            if req.get_method() == "GET":
                return _MockHTTPResponse(status=200, body=b"\x89PNGdata")
            if req.get_method() == "HEAD" and "missing" in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
            if req.get_method() == "DELETE" and "missing" in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
            return _MockHTTPResponse(status=200, body=b"{}", headers={"Content-Length": "8"})

        mock_urlopen.side_effect = fake_urlopen

        uploaded = SimpleUploadedFile("road.png", b"\x89PNGdata", content_type="image/png")
        saved_key = self.storage.save("report_attachments/road.png", uploaded)
        self.assertTrue(saved_key.startswith("report_attachments/road_"))

        upload_req = captured_requests[0]
        self.assertEqual(upload_req.get_method(), "POST")
        self.assertEqual(
            upload_req.full_url,
            f"https://demo-project.supabase.co/storage/v1/object/urbanpulse-media/{saved_key}",
        )
        self.assertEqual(upload_req.get_header("Authorization"), "Bearer test-secret-key")
        self.assertEqual(upload_req.get_header("Apikey"), "test-secret-key")
        self.assertEqual(upload_req.get_header("X-upsert"), "true")

        # Modern sb_secret_ keys authenticate via apikey header without Bearer JWT header
        modern_storage = SupabaseStorage(
            supabase_url="https://demo-project.supabase.co",
            supabase_key="sb_secret_demo123",
            bucket_name="urbanpulse-media",
        )
        modern_headers = modern_storage._auth_headers()
        self.assertEqual(modern_headers, {"apikey": "sb_secret_demo123"})

        self.assertEqual(
            self.storage.url(saved_key),
            f"https://demo-project.supabase.co/storage/v1/object/public/urbanpulse-media/{saved_key}",
        )
        self.assertTrue(self.storage.exists(saved_key))
        self.assertFalse(self.storage.exists("report_attachments/missing.png"))
        self.assertEqual(self.storage.open(saved_key).read(), b"\x89PNGdata")
        self.storage.delete(saved_key)
        self.storage.delete("report_attachments/missing.png")

    @override_settings(
        SUPABASE_URL="https://demo-project.supabase.co",
        SUPABASE_KEY="test-secret-key",
        SUPABASE_STORAGE_BUCKET="urbanpulse-media",
        STORAGES={
            "default": {"BACKEND": "urbanpulse.storage.SupabaseStorage"},
            "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
        },
    )
    @patch("urbanpulse.storage.urllib.request.urlopen")
    def test_profile_photo_and_report_attachment_upload_to_supabase(self, mock_urlopen):
        mock_urlopen.return_value = _MockHTTPResponse(status=200, body=b"{}")
        self.client.force_login(self.citizen)

        # 1. Profile photo upload renders public Supabase URL
        avatar = SimpleUploadedFile("avatar.png", b"\x89PNG\r\n\x1a\navatar", content_type="image/png")
        res_profile = self.client.post(
            reverse("profile_edit"),
            {
                "first_name": "Marco",
                "last_name": "Silva",
                "email": "cloud.citizen@example.com",
                "contact_number": "09171234567",
                "barangay": "Lahug",
                "profile_photo": avatar,
            },
            follow=True,
        )
        self.citizen.refresh_from_db()
        self.assertTrue(
            self.citizen.profile_photo.url.startswith(
                "https://demo-project.supabase.co/storage/v1/object/public/urbanpulse-media/profile_photos/"
            )
        )
        self.assertContains(res_profile, self.citizen.profile_photo.url)

        # 2. Hazard report attachment upload renders public Supabase URL
        evidence = SimpleUploadedFile("crack.png", b"\x89PNG\r\n\x1a\ncrack", content_type="image/png")
        res_report = self.client.post(
            reverse("report_create"),
            {
                "barangay": self.barangay.pk,
                "category": self.category.pk,
                "landmark_desc": "Large asphalt crack beside Lahug Barangay Hall",
                "photo": evidence,
            },
            follow=True,
        )
        att = ReportAttachment.objects.get(report__user=self.citizen)
        self.assertTrue(
            att.file_url.url.startswith(
                "https://demo-project.supabase.co/storage/v1/object/public/urbanpulse-media/report_attachments/"
            )
        )
        self.assertContains(res_report, att.file_url.url)
        self.assertEqual(mock_urlopen.call_count, 2)

    @patch("urbanpulse.storage.urllib.request.urlopen")
    def test_migrate_media_to_supabase_command(self, mock_urlopen):
        def fake_urlopen(req, timeout=30):
            if req.get_method() == "HEAD":
                raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
            return _MockHTTPResponse(status=200, body=b"{}")

        mock_urlopen.side_effect = fake_urlopen

        with TemporaryDirectory() as tmpdir:
            media_dir = Path(tmpdir)
            (media_dir / "profile_photos").mkdir(parents=True)
            (media_dir / "report_attachments").mkdir(parents=True)
            (media_dir / "profile_photos" / "marco.png").write_bytes(b"\x89PNGavatar")
            (media_dir / "report_attachments" / "hazard.png").write_bytes(b"\x89PNGhazard")

            User.objects.filter(pk=self.citizen.pk).update(profile_photo="profile_photos/marco.png")
            report = HazardReport.objects.create(
                user=self.citizen,
                barangay=self.barangay,
                category=self.category,
                landmark_desc="Local attachment waiting for cloud migration",
            )
            ReportAttachment.objects.create(report=report, file_url="report_attachments/hazard.png")

            with override_settings(
                MEDIA_ROOT=media_dir,
                SUPABASE_URL="https://demo-project.supabase.co",
                SUPABASE_KEY="test-secret-key",
                SUPABASE_STORAGE_BUCKET="urbanpulse-media",
            ):
                dry_out = StringIO()
                call_command("migrate_media_to_supabase", "--dry-run", stdout=dry_out)
                self.assertIn("[DRY RUN]", dry_out.getvalue())
                self.assertEqual(mock_urlopen.call_count, 0)

                live_out = StringIO()
                call_command("migrate_media_to_supabase", stdout=live_out)
                self.assertIn("2 uploaded, 0 skipped, 0 missing locally.", live_out.getvalue())
                post_calls = [
                    call.args[0]
                    for call in mock_urlopen.call_args_list
                    if call.args[0].get_method() == "POST"
                ]
                self.assertEqual(len(post_calls), 2)

    def test_seed_demo_data_command_is_idempotent(self):
        out1 = StringIO()
        call_command("seed_demo_data", stdout=out1)
        self.assertIn("7 new account(s), 8 new report(s)", out1.getvalue())

        # Running a second time creates zero duplicates
        out2 = StringIO()
        call_command("seed_demo_data", stdout=out2)
        self.assertIn("0 new account(s), 0 new report(s)", out2.getvalue())

        self.assertTrue(User.objects.filter(username="citizen_demo", role=User.Role.CITIZEN).exists())
        self.assertTrue(User.objects.filter(username="lgu_admin", role=User.Role.ADMIN).exists())
        self.assertTrue(User.objects.filter(username="staff_depw", department="DEPW").exists())
        self.assertTrue(User.objects.filter(username="staff_dps", department="DPS").exists())
        self.assertTrue(User.objects.filter(username="staff_ccto", department="CCTO").exists())
        self.assertTrue(User.objects.filter(username="staff_ccenro", department="CCENRO").exists())
        self.assertEqual(HazardReport.objects.count(), 8)
