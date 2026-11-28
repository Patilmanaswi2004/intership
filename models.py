"""CareerBridge data models."""
import os
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

# --------------------------------------------------------------------------
# Choice lists
# --------------------------------------------------------------------------
QUALIFICATIONS = [
    ("BCA", "BCA"),
    ("MCA", "MCA"),
    ("BTECH", "B.Tech / B.E."),
    ("MTECH", "M.Tech / M.E."),
    ("BSC", "B.Sc"),
    ("MSC", "M.Sc"),
    ("BCOM", "B.Com"),
    ("MBA", "MBA"),
    ("DIPLOMA", "Diploma"),
    ("OTHER", "Other"),
]
QUALIFICATION_LABELS = dict(QUALIFICATIONS)
QUALIFICATION_LABELS["ANY"] = "Any qualification"

KIND_CHOICES = [("internship", "Internship"), ("job", "Job (entry level)")]
KIND_LABELS = dict(KIND_CHOICES)

CATEGORY_CHOICES = [
    ("software", "Software development"),
    ("web", "Web / frontend"),
    ("data", "Data / analytics / AI"),
    ("testing", "Testing / QA"),
    ("devops", "DevOps / cloud"),
    ("cyber", "Cybersecurity"),
    ("design", "UI / UX design"),
    ("support", "IT support"),
    ("business", "Business / marketing"),
    ("other", "Other"),
]
CATEGORY_LABELS = dict(CATEGORY_CHOICES)

WORK_MODE_CHOICES = [("remote", "Remote"), ("hybrid", "Hybrid"), ("onsite", "On-site")]
WORK_MODE_LABELS = dict(WORK_MODE_CHOICES)

PAY_PERIOD_CHOICES = [("MONTH", "per month"), ("YEAR", "per year")]

OPPORTUNITY_STATUS_CHOICES = [
    ("pending", "Pending review"),
    ("approved", "Approved"),
    ("rejected", "Rejected"),
    ("closed", "Closed"),
    ("expired", "Expired"),
]

SOURCE_CHOICES = [
    ("internal", "Posted by a company on CareerBridge"),
    ("external", "External listing (links to the official page)"),
]

COMPANY_STATUS_CHOICES = [
    ("pending", "Pending verification"),
    ("verified", "Verified"),
    ("rejected", "Rejected"),
    ("suspended", "Suspended"),
]

APPLICATION_STATUS_CHOICES = [
    ("applied", "Applied"),
    ("under_review", "Under review"),
    ("shortlisted", "Shortlisted"),
    ("rejected", "Not selected"),
    ("selected", "Selected"),
    ("withdrawn", "Withdrawn"),
]
APPLICATION_STATUS_LABELS = dict(APPLICATION_STATUS_CHOICES)

REPORT_REASON_CHOICES = [
    ("fake", "Looks fake or fraudulent"),
    ("payment", "Asks candidates to pay money"),
    ("misleading", "Misleading or wrong details"),
    ("expired", "Already closed / expired"),
    ("other", "Other"),
]


def encode_qualifications(codes):
    """['BCA','MCA'] -> ',BCA,MCA,'  (surrounding commas make exact matching easy)."""
    codes = [c for c in codes if c in QUALIFICATION_LABELS]
    if not codes or "ANY" in codes:
        return ",ANY,"
    return "," + ",".join(sorted(set(codes))) + ","


def decode_qualifications(value):
    return [c for c in (value or "").split(",") if c]


def validate_http_url(value):
    if not value.lower().startswith(("http://", "https://")):
        raise ValidationError("Only http:// and https:// links are allowed.")


# --------------------------------------------------------------------------
# Skills
# --------------------------------------------------------------------------
class Skill(models.Model):
    name = models.CharField(max_length=60)
    slug = models.CharField(max_length=60, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


# --------------------------------------------------------------------------
# Profiles
# --------------------------------------------------------------------------
class StudentProfile(models.Model):
    GRAD_STATUS = [("pursuing", "Currently studying"), ("graduated", "Graduated")]
    KIND_PREF = [("any", "Internships and jobs"), ("internship", "Internships only"), ("job", "Jobs only")]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="student_profile")
    phone = models.CharField(max_length=20, blank=True)
    qualification = models.CharField(max_length=10, choices=QUALIFICATIONS, blank=True)
    specialization = models.CharField("Course / specialisation", max_length=100, blank=True)
    college = models.CharField(max_length=150, blank=True)
    graduation_status = models.CharField(max_length=10, choices=GRAD_STATUS, default="pursuing")
    graduation_year = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(2000), MaxValueValidator(2045)]
    )
    preferred_location = models.CharField(max_length=100, blank=True)
    preferred_kind = models.CharField(max_length=10, choices=KIND_PREF, default="any")
    experience_years = models.DecimalField(
        "Work experience (years)",
        max_digits=3,
        decimal_places=1,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(40)],
    )
    interests = models.TextField("Interests / about you", max_length=1000, blank=True)
    skills = models.ManyToManyField(Skill, blank=True, related_name="students")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return "Student: %s" % (self.user.first_name or self.user.email)

    @property
    def display_name(self):
        return self.user.first_name or self.user.email


class Company(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="company")
    name = models.CharField("Company name", max_length=120)
    website = models.URLField(max_length=300, blank=True, validators=[validate_http_url])
    description = models.TextField(max_length=2000)
    location = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    verification_status = models.CharField(max_length=10, choices=COMPANY_STATUS_CHOICES, default="pending")
    verification_note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "companies"
        ordering = ["-created_at"]

    def __str__(self):
        return self.name

    @property
    def is_verified(self):
        return self.verification_status == "verified"


# --------------------------------------------------------------------------
# Opportunities
# --------------------------------------------------------------------------
class Opportunity(models.Model):
    company = models.ForeignKey(
        Company, null=True, blank=True, on_delete=models.CASCADE, related_name="opportunities"
    )
    kind = models.CharField(max_length=12, choices=KIND_CHOICES, default="internship")
    title = models.CharField(max_length=140)
    category = models.CharField(max_length=12, choices=CATEGORY_CHOICES, default="software")
    description = models.TextField()
    responsibilities = models.TextField(blank=True)
    required_skills = models.ManyToManyField(Skill, blank=True, related_name="opportunities")
    allowed_qualifications = models.CharField(max_length=120, default=",ANY,")
    min_experience_years = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(30)],
    )
    work_mode = models.CharField(max_length=10, choices=WORK_MODE_CHOICES, default="onsite")
    location = models.CharField(max_length=100, blank=True)
    pay_min = models.PositiveIntegerField("Pay (minimum, INR)", null=True, blank=True)
    pay_max = models.PositiveIntegerField("Pay (maximum, INR)", null=True, blank=True)
    pay_period = models.CharField(max_length=5, choices=PAY_PERIOD_CHOICES, default="MONTH")
    pay_monthly_max = models.PositiveIntegerField(null=True, blank=True, editable=False)
    duration_months = models.PositiveSmallIntegerField(null=True, blank=True)
    openings = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1)])
    deadline = models.DateField()
    status = models.CharField(max_length=10, choices=OPPORTUNITY_STATUS_CHOICES, default="pending")
    source_type = models.CharField(max_length=10, choices=SOURCE_CHOICES, default="internal")
    external_url = models.URLField(max_length=500, blank=True, validators=[validate_http_url])
    external_company_name = models.CharField(max_length=120, blank=True)
    is_demo = models.BooleanField(
        default=False, help_text="Sample record for demonstration. It is NOT a real vacancy."
    )
    rejection_reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "deadline"], name="careers_opp_status_deadline")]
        verbose_name_plural = "opportunities"

    def __str__(self):
        return "%s - %s" % (self.title, self.company_name)

    def get_absolute_url(self):
        return reverse("opportunity_detail", args=[self.pk])

    def clean(self):
        errors = {}
        if self.source_type == "external":
            if not self.external_url:
                errors["external_url"] = "External listings need the official application URL."
            if not (self.external_company_name or self.company_id):
                errors["external_company_name"] = "Enter the company name for external listings."
        elif not self.company_id:
            errors["company"] = "Listings posted on CareerBridge must belong to a company."
        if self.pay_min is not None and self.pay_max is not None and self.pay_max < self.pay_min:
            errors["pay_max"] = "Maximum pay cannot be lower than minimum pay."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.pay_max is None:
            self.pay_monthly_max = None
        elif self.pay_period == "YEAR":
            self.pay_monthly_max = self.pay_max // 12
        else:
            self.pay_monthly_max = self.pay_max
        super().save(*args, **kwargs)

    # ---- display helpers -------------------------------------------------
    @property
    def company_name(self):
        if self.company_id:
            return self.company.name
        return self.external_company_name or "Unknown company"

    @property
    def allowed_list(self):
        return decode_qualifications(self.allowed_qualifications)

    @property
    def allowed_labels(self):
        return [QUALIFICATION_LABELS.get(code, code) for code in self.allowed_list]

    @property
    def skill_names(self):
        return [skill.name for skill in self.required_skills.all()]

    @property
    def is_expired(self):
        return self.deadline < timezone.localdate()

    @property
    def is_open(self):
        return self.status == "approved" and not self.is_expired

    @property
    def days_left(self):
        return (self.deadline - timezone.localdate()).days

    @property
    def badge(self):
        """'demo', 'verified', 'external' or '' - what trust label the card may show."""
        if self.is_demo:
            return "demo"
        if self.source_type == "external":
            return "external"
        if self.company_id and self.company.verification_status == "verified":
            return "verified"
        return ""

    @property
    def pay_display(self):
        if self.pay_min is None and self.pay_max is None:
            return "Not disclosed"
        low = self.pay_min if self.pay_min is not None else self.pay_max
        high = self.pay_max if self.pay_max is not None else self.pay_min
        if high == 0:
            return "Unpaid"
        unit = "month" if self.pay_period == "MONTH" else "year"
        if low == high:
            return "\u20b9{:,} / {}".format(low, unit)
        return "\u20b9{:,} \u2013 \u20b9{:,} / {}".format(low, high, unit)

    @property
    def experience_display(self):
        if float(self.min_experience_years) <= 0:
            return "Freshers welcome"
        return "{:g}+ year(s) experience".format(float(self.min_experience_years))


# --------------------------------------------------------------------------
# Resumes (private files)
# --------------------------------------------------------------------------
def resume_upload_path(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    return "resumes/%s/%s%s" % (instance.user_id, uuid.uuid4().hex, ext)


class Resume(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="resumes")
    file = models.FileField(upload_to=resume_upload_path, max_length=255)
    original_name = models.CharField(max_length=150)
    size = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]

    def __str__(self):
        return self.original_name


# --------------------------------------------------------------------------
# Applications and history
# --------------------------------------------------------------------------
class Application(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="applications")
    opportunity = models.ForeignKey(Opportunity, on_delete=models.CASCADE, related_name="applications")
    resume = models.ForeignKey(Resume, null=True, blank=True, on_delete=models.SET_NULL, related_name="applications")
    status = models.CharField(max_length=15, choices=APPLICATION_STATUS_CHOICES, default="applied")
    cover_note = models.TextField(max_length=1000, blank=True)
    is_tracking_only = models.BooleanField(
        default=False, help_text="Student applied on the company's own site and tracks it here."
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["student", "opportunity"], name="careers_unique_application")
        ]

    def __str__(self):
        return "%s -> %s" % (self.student_id, self.opportunity_id)

    @property
    def status_label(self):
        return APPLICATION_STATUS_LABELS.get(self.status, self.status)

    @property
    def badge_class(self):
        return {
            "applied": "secondary",
            "under_review": "info",
            "shortlisted": "primary",
            "rejected": "danger",
            "selected": "success",
            "withdrawn": "dark",
        }.get(self.status, "secondary")


class ApplicationEvent(models.Model):
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="events")
    status = models.CharField(max_length=15, choices=APPLICATION_STATUS_CHOICES)
    note = models.CharField(max_length=200, blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    @property
    def status_label(self):
        return APPLICATION_STATUS_LABELS.get(self.status, self.status)


# --------------------------------------------------------------------------
# Engagement and safety
# --------------------------------------------------------------------------
class SavedOpportunity(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_items")
    opportunity = models.ForeignKey(Opportunity, on_delete=models.CASCADE, related_name="saves")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "opportunity"], name="careers_unique_saved")]


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    message = models.CharField(max_length=255)
    link = models.CharField(max_length=200, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class Report(models.Model):
    STATUS = [("open", "Open"), ("resolved", "Resolved"), ("dismissed", "Dismissed")]

    opportunity = models.ForeignKey(Opportunity, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reports_filed")
    reason = models.CharField(max_length=12, choices=REPORT_REASON_CHOICES)
    details = models.TextField(max_length=1000, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default="open")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["opportunity", "reporter"], name="careers_unique_report")
        ]

    @property
    def reason_label(self):
        return dict(REPORT_REASON_CHOICES).get(self.reason, self.reason)


class ContactMessage(models.Model):
    name = models.CharField(max_length=80)
    email = models.EmailField(max_length=150)
    subject = models.CharField(max_length=120)
    message = models.TextField(max_length=2000)
    is_handled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return "%s (%s)" % (self.subject, self.email)
