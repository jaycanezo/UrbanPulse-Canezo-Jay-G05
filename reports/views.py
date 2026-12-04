import csv

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from accounts.mixins import RoleRequiredMixin
from accounts.models import CustomUser

from .analytics import build_lgu_analytics
from .forms import (
    AdminReportRerouteForm,
    AdminStatusUpdateForm,
    AnalyticsFilterForm,
    HazardReportForm,
    ReportFilterForm,
)
from .models import HazardReport, PowerUpVote, ReportAttachment, TicketStatusHistory
from .routing import can_admin_manage_report, get_user_department, scope_reports_for_admin


def _filter_report_queryset(queryset, params):
    """Apply barangay, category, status, and ordering filters from query parameters."""
    barangay_id = params.get("barangay")
    category_id = params.get("category")
    status = params.get("status")
    sort = params.get("sort") or "votes"

    if barangay_id and barangay_id.isdigit():
        queryset = queryset.filter(barangay_id=int(barangay_id))
    if category_id and category_id.isdigit():
        queryset = queryset.filter(category_id=int(category_id))
    if status and status in HazardReport.Status.values:
        queryset = queryset.filter(status=status)

    if sort == "newest":
        return queryset.order_by("-created_at")
    return queryset.order_by("-vote_count", "-created_at")


class CommunityReportListView(RoleRequiredMixin, ListView):
    """Citizen view of community hazard reports and personal submissions."""

    allowed_role = CustomUser.Role.CITIZEN
    template_name = "reports/report_list.html"
    context_object_name = "reports"
    paginate_by = 15

    def get_queryset(self):
        qs = (
            HazardReport.objects.select_related("user", "barangay", "category", "category__department")
            .prefetch_related("attachments")
            .annotate(vote_count=Count("votes", distinct=True))
        )
        if self.request.GET.get("scope") == "mine":
            qs = qs.filter(user=self.request.user)
        else:
            qs = qs.exclude(status=HazardReport.Status.CANCELLED)
        return _filter_report_queryset(qs, self.request.GET)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_form"] = ReportFilterForm(self.request.GET or None)
        context["scope"] = self.request.GET.get("scope", "all")
        context["voted_report_ids"] = set(
            PowerUpVote.objects.filter(user=self.request.user).values_list("report_id", flat=True)
        )
        params = self.request.GET.copy()
        params.pop("page", None)
        context["filter_query"] = params.urlencode()
        return context


class HazardReportCreateView(RoleRequiredMixin, CreateView):
    """Allows a Citizen to submit a new hazard report with an optional photo."""

    allowed_role = CustomUser.Role.CITIZEN
    model = HazardReport
    form_class = HazardReportForm
    template_name = "reports/report_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        with transaction.atomic():
            form.instance.user = self.request.user
            form.instance.status = HazardReport.Status.PENDING
            self.object = form.save()
            photo = form.cleaned_data.get("photo")
            if photo:
                ReportAttachment.objects.create(report=self.object, file_url=photo)
        messages.success(
            self.request,
            f"Hazard report #{self.object.report_id} submitted for LGU review.",
        )
        return redirect(self.get_success_url())

    def form_invalid(self, form):
        messages.error(self.request, "Please fix the highlighted fields before submitting.")
        return super().form_invalid(form)

    def get_success_url(self):
        return reverse("report_detail", kwargs={"pk": self.object.pk})


class HazardReportDetailView(LoginRequiredMixin, DetailView):
    """Displays full ticket details, photo attachments, and audit timeline."""

    model = HazardReport
    template_name = "reports/report_detail.html"
    context_object_name = "report"

    def get_queryset(self):
        return (
            HazardReport.objects.select_related("user", "barangay", "category", "category__department")
            .prefetch_related("attachments", "status_history__changed_by")
            .annotate(vote_count=Count("votes", distinct=True))
        )

    def get_object(self, queryset=None):
        obj = super().get_object(queryset=queryset)
        if (
            obj.status == HazardReport.Status.CANCELLED
            and not self.request.user.is_lgu_admin
            and obj.user_id != self.request.user.pk
        ):
            raise PermissionDenied("You do not have permission to view this cancelled report.")
        return obj

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["has_voted"] = PowerUpVote.objects.filter(
            user=self.request.user, report=self.object
        ).exists()
        context["is_owner"] = self.object.user_id == self.request.user.pk
        context["can_admin_manage"] = can_admin_manage_report(self.request.user, self.object)
        return context


class _OwnedCitizenReportMixin(RoleRequiredMixin):
    """Ensures only the owning Citizen can modify or remove their report."""

    allowed_role = CustomUser.Role.CITIZEN

    def get_owned_report(self, pk):
        report = get_object_or_404(HazardReport, pk=pk)
        if report.user_id != self.request.user.pk:
            raise PermissionDenied("You can only modify your own hazard reports.")
        return report


class HazardReportUpdateView(_OwnedCitizenReportMixin, UpdateView):
    """Allows the owning Citizen to edit a report while its status is PENDING (BR-07)."""

    model = HazardReport
    form_class = HazardReportForm
    template_name = "reports/report_form.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not self.test_func():
            return self.handle_no_permission()
        self.object = self.get_owned_report(kwargs["pk"])
        if not self.object.is_pending:
            messages.error(
                request,
                "Only PENDING hazard reports can be edited once LGU review begins.",
            )
            return redirect("report_detail", pk=self.object.pk)
        return super().dispatch(request, *args, **kwargs)

    def get_object(self, queryset=None):
        return self.object

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        with transaction.atomic():
            self.object = form.save()
            photo = form.cleaned_data.get("photo")
            if photo:
                ReportAttachment.objects.create(report=self.object, file_url=photo)
        messages.success(self.request, f"Hazard report #{self.object.report_id} updated.")
        return redirect("report_detail", pk=self.object.pk)

    def form_invalid(self, form):
        messages.error(self.request, "Could not save changes. Please review the form errors.")
        return super().form_invalid(form)


class HazardReportCancelView(_OwnedCitizenReportMixin, View):
    """Cancels an owner's PENDING report and records a status history entry (BR-07)."""

    def post(self, request, pk, *args, **kwargs):
        report = self.get_owned_report(pk)
        if not report.is_pending:
            messages.error(request, "Only PENDING hazard reports can be cancelled.")
            return redirect("report_detail", pk=report.pk)

        with transaction.atomic():
            old_status = report.status
            report.status = HazardReport.Status.CANCELLED
            report.save(update_fields=["status", "updated_at"])
            TicketStatusHistory.objects.create(
                report=report,
                changed_by=request.user,
                old_status=old_status,
                new_status=HazardReport.Status.CANCELLED,
                remarks="Cancelled by citizen reporter.",
            )
        messages.info(request, f"Hazard report #{report.report_id} has been cancelled.")
        return redirect("report_detail", pk=report.pk)


class HazardReportDeleteView(_OwnedCitizenReportMixin, DeleteView):
    """Allows the owning Citizen to delete a PENDING or CANCELLED report."""

    model = HazardReport
    template_name = "reports/report_confirm_delete.html"
    context_object_name = "report"
    success_url = reverse_lazy("report_list")

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not self.test_func():
            return self.handle_no_permission()
        self.object = self.get_owned_report(kwargs["pk"])
        if not self.object.can_citizen_delete:
            messages.error(
                request,
                "Active or resolved reports under LGU action cannot be deleted.",
            )
            return redirect("report_detail", pk=self.object.pk)
        return super().dispatch(request, *args, **kwargs)

    def get_object(self, queryset=None):
        return self.object

    def form_valid(self, form):
        report_id = self.object.report_id
        with transaction.atomic():
            response = super().form_valid(form)
        messages.success(self.request, f"Hazard report #{report_id} deleted.")
        return response


class PowerUpVoteToggleView(RoleRequiredMixin, View):
    """Toggles a citizen's unique power-up vote on an active hazard report (BR-05)."""

    allowed_role = CustomUser.Role.CITIZEN

    def post(self, request, pk, *args, **kwargs):
        report = get_object_or_404(HazardReport, pk=pk)
        if not report.can_receive_votes:
            messages.error(
                request,
                "Voting is closed for resolved or cancelled hazard reports.",
            )
            return redirect("report_detail", pk=report.pk)

        with transaction.atomic():
            vote, created = PowerUpVote.objects.get_or_create(
                user=request.user,
                report=report,
            )
            if not created:
                vote.delete()
                messages.info(request, f"Removed power-up vote from report #{report.report_id}.")
            else:
                messages.success(request, f"Powered up report #{report.report_id}!")

        next_url = request.POST.get("next")
        if next_url and url_has_allowed_host_and_scheme(
            url=next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(next_url)
        return redirect("report_detail", pk=report.pk)


class DispatchQueueView(RoleRequiredMixin, ListView):
    """LGU Admin queue prioritizing unresolved hazard reports scoped by assigned department."""

    allowed_role = CustomUser.Role.ADMIN
    template_name = "reports/dispatch_queue.html"
    context_object_name = "reports"
    paginate_by = 15

    def get_queryset(self):
        assigned_department = get_user_department(self.request.user)
        qs = (
            HazardReport.objects.select_related(
                "user", "barangay", "category", "category__department"
            )
            .annotate(
                vote_count=Count("votes", distinct=True),
                is_open=Case(
                    When(
                        status__in=[
                            HazardReport.Status.PENDING,
                            HazardReport.Status.REVIEW,
                            HazardReport.Status.SCHEDULED,
                        ],
                        then=Value(0),
                    ),
                    default=Value(1),
                    output_field=IntegerField(),
                ),
            )
        )
        qs = scope_reports_for_admin(qs, self.request.user)

        params = self.request.GET
        barangay_id = params.get("barangay")
        category_id = params.get("category")
        department_id = params.get("department")
        status = params.get("status")
        query = (params.get("q") or "").strip()

        if barangay_id and barangay_id.isdigit():
            qs = qs.filter(barangay_id=int(barangay_id))
        if category_id and category_id.isdigit():
            qs = qs.filter(category_id=int(category_id))
        if assigned_department is None and department_id and department_id.isdigit():
            qs = qs.filter(category__department_id=int(department_id))
        if status and status in HazardReport.Status.values:
            qs = qs.filter(status=status)
        if query:
            qs = qs.filter(
                Q(landmark_desc__icontains=query)
                | Q(barangay__name__icontains=query)
                | Q(category__name__icontains=query)
                | Q(category__department__code__icontains=query)
                | Q(category__department__name__icontains=query)
            )

        sort = params.get("sort")
        if sort == "newest":
            return qs.order_by("-created_at")
        return qs.order_by("is_open", "-vote_count", "created_at")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        assigned_department = get_user_department(self.request.user)
        context["assigned_department"] = assigned_department
        context["filter_form"] = ReportFilterForm(
            self.request.GET or None,
            department_scope=assigned_department,
            include_department_filter=(assigned_department is None),
        )
        context["search_query"] = (self.request.GET.get("q") or "").strip()
        params = self.request.GET.copy()
        params.pop("page", None)
        context["filter_query"] = params.urlencode()
        return context


class _DepartmentReportAccessMixin(RoleRequiredMixin):
    """Shared report loader enforcing department-based dispatch isolation."""

    allowed_role = CustomUser.Role.ADMIN

    def _get_authorized_report(self, request, pk):
        report = get_object_or_404(
            HazardReport.objects.select_related(
                "user", "barangay", "category", "category__department"
            )
            .prefetch_related("attachments", "status_history__changed_by")
            .annotate(vote_count=Count("votes", distinct=True)),
            pk=pk,
        )
        if not can_admin_manage_report(request.user, report):
            raise PermissionDenied(
                "This hazard report is routed to another LGU department."
            )
        return report


class AdminReportResolveView(_DepartmentReportAccessMixin, View):
    """LGU Admin workspace to review, update, and resolve a hazard ticket (BR-08)."""

    template_name = "reports/dispatch_resolve.html"

    def _render_workspace(self, request, report, status_form=None, reroute_form=None):
        return render(
            request,
            self.template_name,
            {
                "report": report,
                "form": status_form or AdminStatusUpdateForm(current_status=report.status),
                "reroute_form": reroute_form
                or AdminReportRerouteForm(
                    current_category=report.category,
                    current_status=report.status,
                ),
                "assigned_department": get_user_department(request.user),
            },
        )

    def get(self, request, pk, *args, **kwargs):
        report = self._get_authorized_report(request, pk)
        return self._render_workspace(request, report)

    def post(self, request, pk, *args, **kwargs):
        report = self._get_authorized_report(request, pk)
        form = AdminStatusUpdateForm(request.POST, current_status=report.status)
        if not form.is_valid():
            messages.error(request, "Please fix the errors in the status update form.")
            return self._render_workspace(request, report, status_form=form)

        new_status = form.cleaned_data["new_status"]
        remarks = form.cleaned_data["remarks"]
        with transaction.atomic():
            old_status = report.status
            report.status = new_status
            report.save(update_fields=["status", "updated_at"])
            TicketStatusHistory.objects.create(
                report=report,
                changed_by=request.user,
                old_status=old_status,
                new_status=new_status,
                remarks=remarks or None,
            )

        messages.success(
            request,
            f"Report #{report.report_id} updated from {old_status} to {report.get_status_display()}.",
        )
        return redirect("dispatch_resolve", pk=report.pk)


class AdminReportRerouteView(_DepartmentReportAccessMixin, View):
    """Allows authorized LGU staff to reclassify and reroute a misfiled hazard report."""

    template_name = "reports/dispatch_resolve.html"

    def post(self, request, pk, *args, **kwargs):
        report = self._get_authorized_report(request, pk)
        reroute_form = AdminReportRerouteForm(
            request.POST,
            current_category=report.category,
            current_status=report.status,
        )
        if not reroute_form.is_valid():
            messages.error(request, "Please fix the errors in the reroute form.")
            return render(
                request,
                self.template_name,
                {
                    "report": report,
                    "form": AdminStatusUpdateForm(current_status=report.status),
                    "reroute_form": reroute_form,
                    "assigned_department": get_user_department(request.user),
                },
            )

        old_category = report.category
        old_dept = old_category.department_short
        new_category = reroute_form.cleaned_data["new_category"]
        new_dept = new_category.department_short
        reason = reroute_form.cleaned_data["reroute_remarks"]

        with transaction.atomic():
            report.category = new_category
            report.save(update_fields=["category", "updated_at"])
            TicketStatusHistory.objects.create(
                report=report,
                changed_by=request.user,
                old_status=report.status,
                new_status=report.status,
                remarks=(
                    f"Rerouted from {old_category.name} ({old_dept}) "
                    f"to {new_category.name} ({new_dept}): {reason}"
                ),
            )

        messages.success(
            request,
            f"Report #{report.report_id} rerouted to {new_category.name} ({new_dept}).",
        )
        if can_admin_manage_report(request.user, report):
            return redirect("dispatch_resolve", pk=report.pk)
        return redirect("dispatch_queue")


class LGUAnalyticsView(RoleRequiredMixin, View):
    """Multi-table LGU analytical summary dashboard with CSV export."""

    allowed_role = CustomUser.Role.ADMIN
    template_name = "reports/analytics.html"

    def _export_csv(self, analytics: dict) -> HttpResponse:
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="urbanpulse-lgu-analytics.csv"'
        writer = csv.writer(response)

        summary = analytics["summary"]
        writer.writerow(["Urban Pulse — LGU Analytical Summary Report"])
        writer.writerow(
            [
                "Scope",
                str(analytics["assigned_department"])
                if analytics["assigned_department"]
                else "All Departments (Citywide)",
            ]
        )
        writer.writerow([])

        writer.writerow(["Overall Summary"])
        writer.writerow(
            [
                "Total Tickets",
                "Active Backlog",
                "Resolved Tickets",
                "Cancelled Tickets",
                "Resolution Rate (%)",
                "Avg Resolution Turnaround",
                "Total Power-Up Votes",
            ]
        )
        writer.writerow(
            [
                summary["total_tickets"],
                summary["active_tickets"],
                summary["resolved_tickets"],
                summary["cancelled_tickets"],
                summary["resolution_rate"],
                summary["avg_turnaround_display"],
                summary["total_votes"],
            ]
        )
        writer.writerow([])

        writer.writerow(["Department Performance"])
        writer.writerow(
            [
                "Code",
                "Department",
                "Total Tickets",
                "Open",
                "Resolved",
                "Resolution Rate (%)",
                "Avg Turnaround",
                "Power-Ups",
            ]
        )
        for row in analytics["by_department"]:
            writer.writerow(
                [
                    row["code"],
                    row["name"],
                    row["total"],
                    row["open_count"],
                    row["resolved_count"],
                    row["resolution_rate"],
                    row["avg_turnaround_display"],
                    row["vote_count"],
                ]
            )
        writer.writerow([])

        writer.writerow(["Hazard Frequency per Category"])
        writer.writerow(
            [
                "Category",
                "Department",
                "Total Tickets",
                "Share (%)",
                "Open",
                "Resolved",
                "Resolution Rate (%)",
                "Avg Turnaround",
                "Power-Ups",
            ]
        )
        for row in analytics["by_category"]:
            writer.writerow(
                [
                    row["name"],
                    row["department_code"],
                    row["total"],
                    row["freq_pct"],
                    row["open_count"],
                    row["resolved_count"],
                    row["resolution_rate"],
                    row["avg_turnaround_display"],
                    row["vote_count"],
                ]
            )
        writer.writerow([])

        writer.writerow(["Hazard Frequency per Barangay"])
        writer.writerow(
            [
                "Barangay",
                "District",
                "Total Tickets",
                "Share (%)",
                "Open",
                "Resolved",
                "Resolution Rate (%)",
                "Avg Turnaround",
                "Power-Ups",
            ]
        )
        for row in analytics["by_barangay"]:
            writer.writerow(
                [
                    row["name"],
                    row["district_code"],
                    row["total"],
                    row["freq_pct"],
                    row["open_count"],
                    row["resolved_count"],
                    row["resolution_rate"],
                    row["avg_turnaround_display"],
                    row["vote_count"],
                ]
            )
        return response

    def get(self, request, *args, **kwargs):
        analytics = build_lgu_analytics(request.user, request.GET)
        if request.GET.get("export") == "csv":
            return self._export_csv(analytics)

        assigned_department = analytics["assigned_department"]
        filter_form = AnalyticsFilterForm(
            request.GET or None,
            department_scope=assigned_department,
            include_department_filter=(assigned_department is None),
        )
        params = request.GET.copy()
        params.pop("export", None)
        export_query = params.urlencode()

        return render(
            request,
            self.template_name,
            {
                **analytics,
                "filter_form": filter_form,
                "export_query": export_query,
            },
        )
