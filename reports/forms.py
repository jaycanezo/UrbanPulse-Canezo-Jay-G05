from django import forms
from django.core.validators import FileExtensionValidator

from accounts.forms import _CivicValidatedFormMixin, _style_form_fields

from .models import Barangay, Department, HazardCategory, HazardReport
from .routing import ordered_categories_queryset
from .validators import validate_attachment_file, validate_dispatch_remarks, validate_landmark_desc


class HazardReportForm(_CivicValidatedFormMixin, forms.ModelForm):
    """Citizen form to create or update a pending hazard report."""

    photo = forms.FileField(
        required=False,
        label="Photo Evidence (Optional)",
        validators=[
            FileExtensionValidator(["jpg", "jpeg", "png", "webp"]),
            validate_attachment_file,
        ],
    )

    class Meta:
        model = HazardReport
        fields = ("barangay", "category", "landmark_desc")
        labels = {
            "barangay": "Barangay Jurisdiction",
            "category": "Hazard Category",
            "landmark_desc": "Street & Landmark Description",
        }
        widgets = {
            "landmark_desc": forms.Textarea(
                attrs={
                    "rows": 4,
                    "minlength": "10",
                    "maxlength": "1000",
                }
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields["barangay"].queryset = Barangay.objects.all()
        self.fields["barangay"].empty_label = "Select your barangay"
        self.fields["category"].queryset = ordered_categories_queryset()
        self.fields["category"].empty_label = "Select hazard type"
        _style_form_fields(
            self,
            placeholders={
                "landmark_desc": "e.g., Corner Salinas Drive near JY Square, deep pothole blocking right lane",
            },
            extra_attrs={
                "photo": {"accept": ".jpg,.jpeg,.png,.webp,image/*"},
            },
        )

    def clean_landmark_desc(self):
        cleaned = " ".join((self.cleaned_data.get("landmark_desc") or "").split())
        validate_landmark_desc(cleaned)
        return cleaned

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo and hasattr(photo, "size"):
            validate_attachment_file(photo)
        return photo

    def clean(self):
        cleaned_data = super().clean()
        barangay = cleaned_data.get("barangay")
        category = cleaned_data.get("category")
        landmark_desc = cleaned_data.get("landmark_desc")
        if self.user and barangay and category and landmark_desc:
            duplicate_qs = HazardReport.objects.filter(
                user=self.user,
                barangay=barangay,
                category=category,
                landmark_desc__iexact=landmark_desc,
                status=HazardReport.Status.PENDING,
            )
            if self.instance and self.instance.pk:
                duplicate_qs = duplicate_qs.exclude(pk=self.instance.pk)
            if duplicate_qs.exists():
                raise forms.ValidationError(
                    "You already have an identical pending hazard report for this location."
                )
        return cleaned_data


class ReportFilterForm(forms.Form):
    """Shared filter form for Community Feed and LGU Dispatch Queue."""

    barangay = forms.ModelChoiceField(
        queryset=Barangay.objects.all(),
        required=False,
        empty_label="All Barangays",
    )
    category = forms.ModelChoiceField(
        queryset=HazardCategory.objects.none(),
        required=False,
        empty_label="All Categories",
    )
    status = forms.ChoiceField(
        choices=[("", "All Statuses"), *HazardReport.Status.choices],
        required=False,
    )
    sort = forms.ChoiceField(
        choices=[("votes", "Most Power-Ups"), ("newest", "Newest First")],
        required=False,
    )

    def __init__(self, *args, department_scope=None, include_department_filter=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = ordered_categories_queryset(department=department_scope)
        if include_department_filter:
            self.fields["department"] = forms.ModelChoiceField(
                queryset=Department.objects.all(),
                required=False,
                empty_label="All Departments",
            )
        _style_form_fields(self)


class _RerouteCategoryChoiceField(forms.ModelChoiceField):
    """Category dropdown showing each hazard alongside its responsible LGU department."""

    def label_from_instance(self, obj):
        return f"{obj.name} ({obj.department_short})"


class AdminReportRerouteForm(_CivicValidatedFormMixin, forms.Form):
    """LGU Staff form to reclassify a misfiled report and reroute it to the right department."""

    new_category = _RerouteCategoryChoiceField(
        label="Correct Hazard Category",
        queryset=HazardCategory.objects.none(),
        empty_label="Select correct hazard category",
    )
    reroute_remarks = forms.CharField(
        label="Reason for Rerouting",
        required=True,
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "minlength": "5",
                "maxlength": "500",
                "placeholder": "Explain why this ticket is being reassigned to another category or department...",
            }
        ),
    )

    def __init__(self, *args, current_category=None, current_status=None, **kwargs):
        self.current_category = current_category
        self.current_status = current_status
        super().__init__(*args, **kwargs)
        self.fields["new_category"].queryset = ordered_categories_queryset()
        _style_form_fields(self)

    def clean_reroute_remarks(self):
        cleaned = " ".join((self.cleaned_data.get("reroute_remarks") or "").split())
        if not cleaned:
            raise forms.ValidationError("Please provide a reason for rerouting this ticket.")
        validate_dispatch_remarks(cleaned)
        return cleaned

    def clean(self):
        cleaned_data = super().clean()
        new_category = cleaned_data.get("new_category")

        if self.current_status in {HazardReport.Status.RESOLVED, HazardReport.Status.CANCELLED}:
            raise forms.ValidationError(
                "Resolved or cancelled tickets are closed and cannot be rerouted."
            )

        if new_category and self.current_category and new_category.pk == self.current_category.pk:
            self.add_error(
                "new_category",
                "Please select a different hazard category than the current one.",
            )
        return cleaned_data


class AnalyticsFilterForm(forms.Form):
    """Filter form for the LGU Analytical Summary Reports dashboard."""

    period = forms.ChoiceField(
        choices=[
            ("", "All Time"),
            ("7", "Last 7 Days"),
            ("30", "Last 30 Days"),
            ("90", "Last 90 Days"),
        ],
        required=False,
    )
    barangay = forms.ModelChoiceField(
        queryset=Barangay.objects.all(),
        required=False,
        empty_label="All Barangays",
    )
    category = forms.ModelChoiceField(
        queryset=HazardCategory.objects.none(),
        required=False,
        empty_label="All Categories",
    )

    def __init__(self, *args, department_scope=None, include_department_filter=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = ordered_categories_queryset(department=department_scope)
        if include_department_filter:
            self.fields["department"] = forms.ModelChoiceField(
                queryset=Department.objects.all(),
                required=False,
                empty_label="All Departments",
            )
        _style_form_fields(self)


class AdminStatusUpdateForm(_CivicValidatedFormMixin, forms.Form):
    """LGU Admin form to update ticket status and log transparent dispatch remarks."""

    new_status = forms.ChoiceField(
        label="New Ticket Status",
        choices=HazardReport.Status.choices,
    )
    remarks = forms.CharField(
        label="Dispatch / Resolution Remarks",
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "maxlength": "500",
                "placeholder": "Explain the dispatch action, schedule, or resolution details...",
            }
        ),
    )

    def __init__(self, *args, current_status=None, **kwargs):
        self.current_status = current_status
        super().__init__(*args, **kwargs)
        if current_status and not self.is_bound:
            self.fields["new_status"].initial = current_status
        _style_form_fields(self)

    def clean_remarks(self):
        cleaned = " ".join((self.cleaned_data.get("remarks") or "").split())
        validate_dispatch_remarks(cleaned)
        return cleaned

    def clean(self):
        cleaned_data = super().clean()
        new_status = cleaned_data.get("new_status")
        remarks = cleaned_data.get("remarks", "")

        if self.current_status == HazardReport.Status.CANCELLED:
            raise forms.ValidationError("Cancelled tickets are closed and cannot be updated.")

        if new_status and self.current_status and new_status == self.current_status:
            self.add_error(
                "new_status",
                "Please choose a different status than the current one.",
            )

        if new_status in {HazardReport.Status.RESOLVED, HazardReport.Status.CANCELLED} and not remarks:
            self.add_error(
                "remarks",
                "Please provide resolution or cancellation remarks for citizen transparency.",
            )
        return cleaned_data
