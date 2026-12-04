from collections import defaultdict
from datetime import timedelta

from django.db.models import Count, OuterRef, Q, Subquery
from django.utils import timezone

from .models import HazardReport, PowerUpVote, TicketStatusHistory
from .routing import get_user_department, scope_reports_for_admin

OPEN_STATUSES = [
    HazardReport.Status.PENDING,
    HazardReport.Status.REVIEW,
    HazardReport.Status.SCHEDULED,
]

VALID_PERIOD_DAYS = {
    "7": 7,
    "30": 30,
    "90": 90,
}


def format_turnaround(hours: float | None) -> str:
    """Format an average turnaround duration in hours into a concise human-readable string."""
    if hours is None:
        return "—"
    if hours < 1.0:
        mins = int(round(hours * 60))
        if mins == 0 and hours > 0:
            return "< 1 min"
        return f"{mins} min" if mins == 1 else f"{mins} mins"
    if hours < 48.0:
        return f"{hours:.1f} hrs"
    return f"{hours / 24.0:.1f} days"


def _average_hours(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 2)


def build_lgu_analytics(user, params) -> dict:
    """Compute multi-table LGU analytics scoped to the user's department and active filters."""
    assigned_department = get_user_department(user)
    scoped = scope_reports_for_admin(HazardReport.objects.all(), user)

    period = (params.get("period") or "").strip()
    barangay_id = (params.get("barangay") or "").strip()
    category_id = (params.get("category") or "").strip()
    department_id = (params.get("department") or "").strip()

    if period in VALID_PERIOD_DAYS:
        cutoff = timezone.now() - timedelta(days=VALID_PERIOD_DAYS[period])
        scoped = scoped.filter(created_at__gte=cutoff)
    if barangay_id.isdigit():
        scoped = scoped.filter(barangay_id=int(barangay_id))
    if category_id.isdigit():
        scoped = scoped.filter(category_id=int(category_id))
    if assigned_department is None and department_id.isdigit():
        scoped = scoped.filter(category__department_id=int(department_id))

    # 1. Overall ticket volume & status breakdown
    totals = scoped.aggregate(
        total=Count("report_id"),
        pending=Count("report_id", filter=Q(status=HazardReport.Status.PENDING)),
        review=Count("report_id", filter=Q(status=HazardReport.Status.REVIEW)),
        scheduled=Count("report_id", filter=Q(status=HazardReport.Status.SCHEDULED)),
        resolved=Count("report_id", filter=Q(status=HazardReport.Status.RESOLVED)),
        cancelled=Count("report_id", filter=Q(status=HazardReport.Status.CANCELLED)),
    )
    total_tickets = totals["total"] or 0
    active_tickets = (totals["pending"] or 0) + (totals["review"] or 0) + (totals["scheduled"] or 0)
    resolved_tickets = totals["resolved"] or 0
    cancelled_tickets = totals["cancelled"] or 0
    resolution_rate = round((resolved_tickets / total_tickets) * 100, 1) if total_tickets else 0.0
    total_votes = PowerUpVote.objects.filter(report__in=scoped).count()

    status_breakdown = []
    for code, label in HazardReport.Status.choices:
        key = code.lower()
        count = totals.get(key, 0) or 0
        pct = round((count / total_tickets) * 100, 1) if total_tickets else 0.0
        status_breakdown.append(
            {
                "code": code,
                "slug": key,
                "label": label,
                "count": count,
                "pct": pct,
            }
        )

    # 2. Multi-table resolution turnaround computation (HazardReport + TicketStatusHistory)
    resolved_ts_subquery = (
        TicketStatusHistory.objects.filter(
            report=OuterRef("pk"),
            new_status=HazardReport.Status.RESOLVED,
        )
        .order_by("-changed_at", "-log_id")
        .values("changed_at")[:1]
    )
    resolved_rows = (
        scoped.filter(status=HazardReport.Status.RESOLVED)
        .annotate(resolved_at=Subquery(resolved_ts_subquery))
        .values_list(
            "barangay_id",
            "category_id",
            "category__department_id",
            "created_at",
            "updated_at",
            "resolved_at",
        )
    )

    overall_hours: list[float] = []
    hours_by_barangay: dict[int, list[float]] = defaultdict(list)
    hours_by_category: dict[int, list[float]] = defaultdict(list)
    hours_by_department: dict[int | None, list[float]] = defaultdict(list)

    for brgy_id, cat_id, dept_id, created_at, updated_at, resolved_at in resolved_rows:
        end_ts = resolved_at or updated_at
        if created_at and end_ts:
            delta_hours = max(0.0, (end_ts - created_at).total_seconds() / 3600.0)
            overall_hours.append(delta_hours)
            hours_by_barangay[brgy_id].append(delta_hours)
            hours_by_category[cat_id].append(delta_hours)
            hours_by_department[dept_id].append(delta_hours)

    avg_turnaround_hours = _average_hours(overall_hours)

    # 3. Hazard frequency & turnaround per Category
    raw_categories = list(
        scoped.values(
            "category_id",
            "category__name",
            "category__department__code",
            "category__department__name",
        )
        .annotate(
            total=Count("report_id", distinct=True),
            open_count=Count("report_id", filter=Q(status__in=OPEN_STATUSES), distinct=True),
            resolved_count=Count(
                "report_id", filter=Q(status=HazardReport.Status.RESOLVED), distinct=True
            ),
            cancelled_count=Count(
                "report_id", filter=Q(status=HazardReport.Status.CANCELLED), distinct=True
            ),
            vote_count=Count("votes", distinct=True),
        )
        .order_by("-total", "-vote_count", "category__name")
    )
    max_cat_total = max((row["total"] for row in raw_categories), default=0)
    by_category = []
    for row in raw_categories:
        cat_avg = _average_hours(hours_by_category.get(row["category_id"], []))
        row_total = row["total"]
        by_category.append(
            {
                "category_id": row["category_id"],
                "name": row["category__name"],
                "department_code": row["category__department__code"] or "All Depts",
                "department_name": row["category__department__name"] or "Shared Triage (Others)",
                "total": row_total,
                "open_count": row["open_count"],
                "resolved_count": row["resolved_count"],
                "cancelled_count": row["cancelled_count"],
                "vote_count": row["vote_count"],
                "resolution_rate": round((row["resolved_count"] / row_total) * 100, 1)
                if row_total
                else 0.0,
                "freq_pct": round((row_total / total_tickets) * 100, 1) if total_tickets else 0.0,
                "bar_pct": round((row_total / max_cat_total) * 100, 1) if max_cat_total else 0.0,
                "avg_turnaround_hours": cat_avg,
                "avg_turnaround_display": format_turnaround(cat_avg),
            }
        )

    # 4. Hazard frequency & turnaround per Barangay
    raw_barangays = list(
        scoped.values("barangay_id", "barangay__name", "barangay__district_code")
        .annotate(
            total=Count("report_id", distinct=True),
            open_count=Count("report_id", filter=Q(status__in=OPEN_STATUSES), distinct=True),
            resolved_count=Count(
                "report_id", filter=Q(status=HazardReport.Status.RESOLVED), distinct=True
            ),
            cancelled_count=Count(
                "report_id", filter=Q(status=HazardReport.Status.CANCELLED), distinct=True
            ),
            vote_count=Count("votes", distinct=True),
        )
        .order_by("-total", "-vote_count", "barangay__name")
    )
    max_brgy_total = max((row["total"] for row in raw_barangays), default=0)
    by_barangay = []
    for row in raw_barangays:
        brgy_avg = _average_hours(hours_by_barangay.get(row["barangay_id"], []))
        row_total = row["total"]
        by_barangay.append(
            {
                "barangay_id": row["barangay_id"],
                "name": row["barangay__name"],
                "district_code": row["barangay__district_code"] or "CEBU",
                "total": row_total,
                "open_count": row["open_count"],
                "resolved_count": row["resolved_count"],
                "cancelled_count": row["cancelled_count"],
                "vote_count": row["vote_count"],
                "resolution_rate": round((row["resolved_count"] / row_total) * 100, 1)
                if row_total
                else 0.0,
                "freq_pct": round((row_total / total_tickets) * 100, 1) if total_tickets else 0.0,
                "bar_pct": round((row_total / max_brgy_total) * 100, 1) if max_brgy_total else 0.0,
                "avg_turnaround_hours": brgy_avg,
                "avg_turnaround_display": format_turnaround(brgy_avg),
            }
        )

    # 5. Performance breakdown per LGU Department
    raw_departments = list(
        scoped.values(
            "category__department_id",
            "category__department__code",
            "category__department__name",
        )
        .annotate(
            total=Count("report_id", distinct=True),
            open_count=Count("report_id", filter=Q(status__in=OPEN_STATUSES), distinct=True),
            resolved_count=Count(
                "report_id", filter=Q(status=HazardReport.Status.RESOLVED), distinct=True
            ),
            vote_count=Count("votes", distinct=True),
        )
        .order_by("-total", "category__department__code")
    )
    by_department = []
    for row in raw_departments:
        dept_avg = _average_hours(hours_by_department.get(row["category__department_id"], []))
        row_total = row["total"]
        by_department.append(
            {
                "department_id": row["category__department_id"],
                "code": row["category__department__code"] or "ALL",
                "name": row["category__department__name"] or "Shared Citywide Triage (Others)",
                "total": row_total,
                "open_count": row["open_count"],
                "resolved_count": row["resolved_count"],
                "vote_count": row["vote_count"],
                "resolution_rate": round((row["resolved_count"] / row_total) * 100, 1)
                if row_total
                else 0.0,
                "avg_turnaround_hours": dept_avg,
                "avg_turnaround_display": format_turnaround(dept_avg),
            }
        )

    return {
        "assigned_department": assigned_department,
        "summary": {
            "total_tickets": total_tickets,
            "active_tickets": active_tickets,
            "pending_tickets": totals["pending"] or 0,
            "review_tickets": totals["review"] or 0,
            "scheduled_tickets": totals["scheduled"] or 0,
            "resolved_tickets": resolved_tickets,
            "cancelled_tickets": cancelled_tickets,
            "resolution_rate": resolution_rate,
            "total_votes": total_votes,
            "avg_turnaround_hours": avg_turnaround_hours,
            "avg_turnaround_display": format_turnaround(avg_turnaround_hours),
            "barangays_affected": len(by_barangay),
            "top_category": by_category[0]["name"] if by_category else "—",
            "top_barangay": by_barangay[0]["name"] if by_barangay else "—",
        },
        "status_breakdown": status_breakdown,
        "by_department": by_department,
        "by_category": by_category,
        "by_barangay": by_barangay,
    }
