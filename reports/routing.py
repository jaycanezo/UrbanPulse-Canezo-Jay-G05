from django.db.models import Case, IntegerField, Q, Value, When

from .models import Department, HazardCategory


def ordered_categories_queryset(department: Department | None = None):
    """Return HazardCategory queryset ordered alphabetically with 'Others' pinned last."""
    qs = HazardCategory.objects.select_related("department")
    if department is not None:
        qs = qs.filter(Q(department=department) | Q(department__isnull=True))
    return qs.annotate(
        is_others=Case(
            When(name__iexact="Others", then=Value(1)),
            default=Value(0),
            output_field=IntegerField(),
        )
    ).order_by("is_others", "name")


def get_user_department(user) -> Department | None:
    """Resolve an LGU staff user's assigned Department, or None for citywide oversight."""
    if not user or not getattr(user, "is_authenticated", False):
        return None
    if getattr(user, "is_superuser", False):
        return None
    raw = (getattr(user, "department", "") or "").strip()
    if not raw:
        return None
    return Department.objects.filter(Q(code__iexact=raw) | Q(name__iexact=raw)).first()


def scope_reports_for_admin(queryset, user):
    """Filter a HazardReport queryset to an LGU staff member's assigned department + 'Others'."""
    dept = get_user_department(user)
    if dept is None:
        return queryset
    return queryset.filter(Q(category__department=dept) | Q(category__department__isnull=True))


def can_admin_manage_report(user, report) -> bool:
    """Return True if an LGU admin is authorized to view/resolve/reroute the given report."""
    if not user or not getattr(user, "is_authenticated", False) or not user.is_lgu_admin:
        return False
    dept = get_user_department(user)
    if dept is None:
        return True
    if report.category.department_id is None:
        return True
    return report.category.department_id == dept.pk
