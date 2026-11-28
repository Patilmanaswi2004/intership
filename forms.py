"""All forms (validation lives here, not in the views)."""
import os
import re
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import matching
from .models import (
    CATEGORY_CHOICES,
    KIND_CHOICES,
    QUALIFICATIONS,
    REPORT_REASON_CHOICES,
    WORK_MODE_CHOICES,
    APPLICATION_STATUS_CHOICES,
    Company,
    Opportunity,
    StudentProfile,
    encode_qualifications,
    validate_http_url,
)

User = get_user_model()

RESUME_SIGNATURES = {
    ".pdf": (b"%PDF-",),
    ".docx": (b"PK\x03\x04",),
    ".doc": (b"\xd0\xcf\x11\xe0",),
}

SCAM_RE = re.compile(
    r"(registration\s*fee|security\s*deposit|processing\s*fee|training\s*fee|refundable\s*deposit|"
    r"pay\s+to\s+apply|pay\s+rs|upfront\s*payment|send\s+money|whats\s*app|telegram)",
    re.IGNORECASE,
)


class BootstrapMixin:
    """Adds Bootstrap 5 CSS classes to every widget."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple)):
                css = "form-check-input"
            elif isinstance(widget, forms.Select):
                css = "form-select"
            else:
                css = "form-control"
            existing = widget.attrs.get("class", "")
            widget.attrs["class"] = (existing + " " + css).strip()


# --------------------------------------------------------------------------
# Registration
# --------------------------------------------------------------------------
class AccountBase(BootstrapMixin, forms.Form):
    full_name = forms.CharField(max_length=80, label="Full name")
    email = forms.EmailField(max_length=150, label="Email address")
    password1 = forms.CharField(
        label="Password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"})
    )
    password2 = forms.CharField(
        label="Confirm password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"})
    )
    accept_terms = forms.BooleanField(
        label="I have read the Privacy & Data notice and agree to it.",
        error_messages={"required": "You must accept the Privacy & Data notice to create an account."},
    )

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(Q(username__iexact=email) | Q(email__iexact=email)).exists():
            raise ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        if password1 and password2:
            if password1 != password2:
                self.add_error("password2", "The two passwords do not match.")
            else:
                probe = User(
                    username=cleaned.get("email", ""),
                    email=cleaned.get("email", ""),
                    first_name=cleaned.get("full_name", ""),
                )
                try:
                    validate_password(password1, probe)
                except ValidationError as exc:
                    self.add_error("password1", exc)
        return cleaned

    def create_user(self):
        data = self.cleaned_data
        return User.objects.create_user(
            username=data["email"],
            email=data["email"],
            password=data["password1"],
            first_name=data["full_name"].strip(),
        )


class StudentRegisterForm(AccountBase):
    qualification = forms.ChoiceField(choices=[("", "Select your qualification")] + QUALIFICATIONS)
    preferred_location = forms.CharField(max_length=100, required=False, label="Preferred city (optional)")
    field_order = [
        "full_name", "email", "qualification", "preferred_location", "password1", "password2", "accept_terms",
    ]

    @transaction.atomic
    def save(self):
        user = self.create_user()
        StudentProfile.objects.create(
            user=user,
            qualification=self.cleaned_data["qualification"],
            preferred_location=self.cleaned_data["preferred_location"].strip(),
        )
        return user


class CompanyRegisterForm(AccountBase):
    company_name = forms.CharField(max_length=120)
    website = forms.URLField(max_length=300, required=False, validators=[validate_http_url],
                             help_text="Official company website (helps verification).")
    phone = forms.CharField(max_length=20, required=False)
    location = forms.CharField(max_length=100, required=False, label="Head office city")
    description = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 4}), max_length=2000, label="About the company",
        help_text="What does the company do? At least 40 characters.",
    )
    field_order = [
        "company_name", "website", "location", "phone", "description",
        "full_name", "email", "password1", "password2", "accept_terms",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["full_name"].label = "Contact person"
        self.fields["email"].label = "Official work email"

    def clean_description(self):
        value = self.cleaned_data["description"].strip()
        if len(value) < 40:
            raise ValidationError("Please describe the company in at least 40 characters.")
        return value

    @transaction.atomic
    def save(self):
        user = self.create_user()
        Company.objects.create(
            user=user,
            name=self.cleaned_data["company_name"].strip(),
            website=self.cleaned_data["website"],
            description=self.cleaned_data["description"],
            location=self.cleaned_data["location"].strip(),
            phone=self.cleaned_data["phone"].strip(),
        )
        return user


# --------------------------------------------------------------------------
# Student profile + resume
# --------------------------------------------------------------------------
class StudentProfileForm(BootstrapMixin, forms.ModelForm):
    full_name = forms.CharField(max_length=80)
    skills_text = forms.CharField(
        label="Skills",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Python, SQL, HTML, CSS, Django"}),
        help_text="Separate skills with commas (max 40). Common short forms like JS are recognised.",
    )

    class Meta:
        model = StudentProfile
        fields = [
            "phone", "qualification", "specialization", "college", "graduation_status", "graduation_year",
            "preferred_location", "preferred_kind", "experience_years", "interests",
        ]
        widgets = {"interests": forms.Textarea(attrs={"rows": 3})}

    field_order = [
        "full_name", "qualification", "specialization", "college", "graduation_status", "graduation_year",
        "skills_text", "preferred_location", "preferred_kind", "experience_years", "phone", "interests",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["qualification"].required = True
        self.fields["qualification"].choices = [("", "Select your qualification")] + QUALIFICATIONS
        if self.instance.pk:
            self.initial["full_name"] = self.instance.user.first_name
            self.initial["skills_text"] = ", ".join(skill.name for skill in self.instance.skills.all())
        self._skill_pairs = []

    def clean_skills_text(self):
        text = self.cleaned_data.get("skills_text", "")
        pairs, errors = matching.parse_skills(text)
        if errors:
            raise ValidationError(errors)
        if len(pairs) > matching.MAX_SKILLS:
            raise ValidationError("Please list at most %d skills." % matching.MAX_SKILLS)
        self._skill_pairs = pairs
        return text

    @transaction.atomic
    def save(self, commit=True):  # `commit` is accepted for API compatibility; we always save.
        profile = super().save(commit=True)
        user = profile.user
        user.first_name = self.cleaned_data["full_name"].strip()
        user.save(update_fields=["first_name"])
        profile.skills.set(matching.resolve_skills(self._skill_pairs))
        return profile


class ResumeForm(BootstrapMixin, forms.Form):
    file = forms.FileField(label="Resume file (PDF, DOC or DOCX, max 2 MB)")

    def clean_file(self):
        upload = self.cleaned_data["file"]
        ext = os.path.splitext(upload.name)[1].lower()
        if ext not in RESUME_SIGNATURES:
            raise ValidationError("Only PDF, DOC and DOCX files are accepted.")
        if upload.size > settings.RESUME_MAX_BYTES:
            raise ValidationError("The file is larger than 2 MB.")
        if upload.size == 0:
            raise ValidationError("The file is empty.")
        head = upload.read(8)
        upload.seek(0)
        if not any(head.startswith(signature) for signature in RESUME_SIGNATURES[ext]):
            raise ValidationError("The file content does not match its extension.")
        return upload


# --------------------------------------------------------------------------
# Company side
# --------------------------------------------------------------------------
class CompanyProfileForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Company
        fields = ["name", "website", "location", "phone", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}


class OpportunityForm(BootstrapMixin, forms.ModelForm):
    skills_text = forms.CharField(
        label="Required skills",
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Python, Django, SQL"}),
        help_text="Comma separated. Be honest - students are shown how well they match.",
    )
    qualifications = forms.MultipleChoiceField(
        label="Eligible qualifications",
        choices=[("ANY", "Any qualification")] + QUALIFICATIONS,
        widget=forms.CheckboxSelectMultiple,
        initial=["ANY"],
    )

    class Meta:
        model = Opportunity
        fields = [
            "kind", "title", "category", "description", "responsibilities", "work_mode", "location",
            "min_experience_years", "pay_min", "pay_max", "pay_period", "duration_months", "openings",
            "deadline",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 6}),
            "responsibilities": forms.Textarea(attrs={"rows": 4}),
            "deadline": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }
        help_texts = {
            "min_experience_years": "Use 0 for freshers. Internships are always 0.",
            "pay_min": "Leave both pay fields empty if you do not want to disclose. Use 0 for unpaid.",
            "duration_months": "Required for internships.",
        }

    field_order = [
        "kind", "title", "category", "description", "responsibilities", "skills_text", "qualifications",
        "min_experience_years", "work_mode", "location", "pay_min", "pay_max", "pay_period",
        "duration_months", "openings", "deadline",
    ]

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        if company is not None:
            self.instance.company = company
        self.instance.source_type = "internal"
        self.fields["min_experience_years"].required = False
        self.fields["min_experience_years"].initial = 0
        self._skill_pairs = []
        if self.instance.pk:
            self.initial["skills_text"] = ", ".join(self.instance.skill_names)
            self.initial["qualifications"] = self.instance.allowed_list or ["ANY"]

    def clean_title(self):
        title = self.cleaned_data["title"].strip()
        if len(title) < 5:
            raise ValidationError("Please enter a descriptive title (at least 5 characters).")
        return title

    def clean_description(self):
        text = self.cleaned_data["description"].strip()
        if len(text) < 50:
            raise ValidationError("Please write at least 50 characters so students understand the role.")
        return text

    def clean_skills_text(self):
        pairs, errors = matching.parse_skills(self.cleaned_data.get("skills_text", ""))
        if errors:
            raise ValidationError(errors)
        if not pairs:
            raise ValidationError("List at least one required skill.")
        if len(pairs) > 25:
            raise ValidationError("Please list at most 25 required skills.")
        self._skill_pairs = pairs
        return self.cleaned_data["skills_text"]

    def clean_deadline(self):
        deadline = self.cleaned_data["deadline"]
        today = timezone.localdate()
        if deadline < today:
            raise ValidationError("The deadline cannot be in the past.")
        if deadline > today + timedelta(days=365):
            raise ValidationError("The deadline cannot be more than one year away.")
        return deadline

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get("kind")
        if kind == "internship":
            cleaned["min_experience_years"] = 0
            if not cleaned.get("duration_months"):
                self.add_error("duration_months", "Internships need a duration in months.")
        elif cleaned.get("min_experience_years") is None:
            cleaned["min_experience_years"] = 0

        pay_min, pay_max = cleaned.get("pay_min"), cleaned.get("pay_max")
        if pay_min is not None and pay_max is None:
            cleaned["pay_max"] = pay_min
        elif pay_min is None and pay_max is not None:
            cleaned["pay_min"] = pay_max
        elif pay_min is not None and pay_max is not None and pay_max < pay_min:
            self.add_error("pay_max", "Maximum pay cannot be lower than minimum pay.")

        combined = " ".join(
            [cleaned.get("title", ""), cleaned.get("description", ""), cleaned.get("responsibilities", "")]
        )
        if SCAM_RE.search(combined):
            raise ValidationError(
                "Listings must not ask candidates to pay any fee or to contact you through WhatsApp/Telegram. "
                "Remove those phrases - candidates apply through CareerBridge."
            )
        return cleaned

    @transaction.atomic
    def save(self, commit=True):  # `commit` is accepted for API compatibility; we always save.
        opportunity = super().save(commit=False)
        opportunity.allowed_qualifications = encode_qualifications(self.cleaned_data["qualifications"])
        opportunity.save()
        opportunity.required_skills.set(matching.resolve_skills(self._skill_pairs))
        return opportunity


# --------------------------------------------------------------------------
# Applications, reports, contact
# --------------------------------------------------------------------------
class ApplyForm(BootstrapMixin, forms.Form):
    cover_note = forms.CharField(
        required=False,
        max_length=1000,
        label="Short note to the recruiter (optional)",
        widget=forms.Textarea(attrs={"rows": 4}),
    )


class StatusForm(forms.Form):
    status = forms.ChoiceField(choices=[])

    def __init__(self, *args, allowed=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = [(v, label) for v, label in APPLICATION_STATUS_CHOICES if v in allowed]


class ReportForm(BootstrapMixin, forms.Form):
    reason = forms.ChoiceField(choices=REPORT_REASON_CHOICES)
    details = forms.CharField(
        required=False, max_length=1000, widget=forms.Textarea(attrs={"rows": 4}), label="Details (optional)"
    )


class ContactForm(BootstrapMixin, forms.Form):
    name = forms.CharField(max_length=80)
    email = forms.EmailField(max_length=150)
    subject = forms.CharField(max_length=120)
    message = forms.CharField(max_length=2000, widget=forms.Textarea(attrs={"rows": 5}))
    website_url = forms.CharField(required=False)  # honeypot: humans never see or fill this


class ExploreForm(BootstrapMixin, forms.Form):
    SORT_CHOICES = [
        ("new", "Newest first"),
        ("deadline", "Deadline (soonest)"),
        ("pay", "Highest pay"),
        ("match", "Best match (students)"),
    ]
    q = forms.CharField(required=False, max_length=100, label="Search")
    kind = forms.ChoiceField(required=False, choices=[("", "Internships & jobs")] + KIND_CHOICES)
    category = forms.ChoiceField(required=False, choices=[("", "Any category")] + CATEGORY_CHOICES)
    work_mode = forms.ChoiceField(required=False, choices=[("", "Any work mode")] + WORK_MODE_CHOICES)
    qualification = forms.ChoiceField(required=False, choices=[("", "Any qualification")] + QUALIFICATIONS)
    location = forms.CharField(required=False, max_length=100)
    skill = forms.CharField(required=False, max_length=50)
    min_pay = forms.IntegerField(required=False, min_value=0, max_value=10000000, label="Min pay / month (INR)")
    fresher_only = forms.BooleanField(required=False, label="Freshers welcome (no experience needed)")
    sort = forms.ChoiceField(required=False, choices=SORT_CHOICES)



class LoginForm(BootstrapMixin, AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Email address"
