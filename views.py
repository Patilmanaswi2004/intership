"""All views. Permission checks are explicit: every object lookup is scoped to its owner."""
import hashlib
import logging
from datetime import timedelta
from functools import wraps
from urllib.parse import urlencode, urlparse

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login as auth_login, logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import matching
from .forms import (
    ApplyForm,
    CompanyProfileForm,
    CompanyRegisterForm,
    ContactForm,
    ExploreForm,
    LoginForm,
    OpportunityForm,
    ReportForm,
    ResumeForm,
    StatusForm,
    StudentProfileForm,
    StudentRegisterForm,
)
from .helpers import client_ip, get_company, get_student_profile, notify, safe_next
from .models import (
    APPLICATION_STATUS_CHOICES,
    CATEGORY_LABELS,
    Application,
    ApplicationEvent,
    Company,
    ContactMessage,
    Notification,
    Opportunity,
    Report,
    Resume,
    SavedOpportunity,
    Skill,
    StudentProfile,
)

logger = logging.getLogger("careers")
User = get_user_model()

COMPANY_STATUSES = ("under_review", "shortlisted", "rejected", "selected")
STUDENT_TRACK_STATUSES = ("applied", "under_review", "shortlisted", "rejected", "selected")
FREE_MAIL_DOMAINS = {
    "gmail.com", "yahoo.com", "yahoo.in", "outlook.com", "hotmail.com", "live.com", "proton.me",
    "protonmail.com", "icloud.com", "rediffmail.com", "aol.com", "mail.com", "yandex.com",
}
RESUME_CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


# --------------------------------------------------------------------------
# Decorators and small helpers
# --------------------------------------------------------------------------
def student_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        profile = get_student_profile(request.user)
        if profile is None:
            raise PermissionDenied("This page is for student accounts.")
        request.student = profile
        return view(request, *args, **kwargs)

    return login_required(wrapper)


def company_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        company = get_company(request.user)
        if company is None:
            raise PermissionDenied("This page is for company accounts.")
        request.company = company
        return view(request, *args, **kwargs)

    return login_required(wrapper)


def staff_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not (request.user.is_staff and request.user.is_active):
            raise PermissionDenied("Staff only.")
        return view(request, *args, **kwargs)

    return login_required(wrapper)


def open_opportunities():
    """Listings that students may see and apply to right now."""
    return (
        Opportunity.objects.filter(status="approved", deadline__gte=timezone.localdate())
        .select_related("company")
        .prefetch_related("required_skills")
    )


def _profile_completion(profile, skill_count, has_resume):
    checks = [
        ("Add your full name", bool(profile.user.first_name)),
        ("Choose your qualification", bool(profile.qualification)),
        ("Add your college", bool(profile.college)),
        ("Add your graduation year", bool(profile.graduation_year)),
        ("Add your preferred location", bool(profile.preferred_location)),
        ("List at least 3 skills", skill_count >= 3),
        ("Write a short 'about you'", bool(profile.interests)),
        ("Upload your resume", has_resume),
    ]
    done = sum(1 for _, ok in checks if ok)
    return int(100 * done / len(checks)), [label for label, ok in checks if not ok]


def _domain_of_email(email):
    return email.rsplit("@", 1)[-1].lower() if "@" in email else ""


def _domain_of_url(url):
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


# --------------------------------------------------------------------------
# Public pages
# --------------------------------------------------------------------------
def home(request):
    base = Opportunity.objects.filter(status="approved", deadline__gte=timezone.localdate())
    featured = list(open_opportunities().order_by("-created_at")[:6])
    category_rows = [
        (row["category"], CATEGORY_LABELS.get(row["category"], row["category"]), row["n"])
        for row in base.values("category").annotate(n=Count("id")).order_by("-n")[:8]
    ]
    context = {
        "featured": featured,
        "category_rows": category_rows,
        "total_open": base.count(),
        "total_internships": base.filter(kind="internship").count(),
        "total_jobs": base.filter(kind="job").count(),
        "total_companies": Company.objects.filter(verification_status="verified").count(),
    }
    return render(request, "home.html", context)


def about(request):
    return render(request, "about.html")


def privacy(request):
    return render(request, "privacy.html")


def contact(request):
    form = ContactForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        if data.get("website_url"):  # honeypot filled -> bot; pretend success
            messages.success(request, "Thanks! Your message has been sent.")
            return redirect("contact")
        key = "contact:" + client_ip(request)
        cache.add(key, 0, 3600)
        if cache.get(key, 0) >= 5:
            messages.error(request, "Too many messages from your network. Please try again later.")
        else:
            cache.incr(key)
            ContactMessage.objects.create(
                name=data["name"], email=data["email"], subject=data["subject"], message=data["message"]
            )
            messages.success(request, "Thanks! Your message has been sent.")
            return redirect("contact")
    return render(request, "contact.html", {"form": form})


def explore(request, kind=None):
    form = ExploreForm(request.GET)
    queryset = open_opportunities()
    if kind in ("internship", "job"):
        queryset = queryset.filter(kind=kind)
    cleaned = form.cleaned_data if form.is_valid() else {}

    if cleaned:
        if not kind and cleaned.get("kind"):
            queryset = queryset.filter(kind=cleaned["kind"])
        for term in (cleaned.get("q") or "").split()[:5]:
            queryset = queryset.filter(
                Q(title__icontains=term)
                | Q(description__icontains=term)
                | Q(company__name__icontains=term)
                | Q(external_company_name__icontains=term)
                | Q(required_skills__name__icontains=term)
            )
        if cleaned.get("category"):
            queryset = queryset.filter(category=cleaned["category"])
        if cleaned.get("work_mode"):
            queryset = queryset.filter(work_mode=cleaned["work_mode"])
        if cleaned.get("qualification"):
            code = cleaned["qualification"]
            queryset = queryset.filter(
                Q(allowed_qualifications__contains="," + code + ",") | Q(allowed_qualifications__contains=",ANY,")
            )
        if cleaned.get("location"):
            queryset = queryset.filter(location__icontains=cleaned["location"].strip())
        if cleaned.get("skill"):
            try:
                slug, _ = matching.canonical_skill(cleaned["skill"])
                queryset = queryset.filter(required_skills__slug=slug)
            except ValueError:
                pass
        if cleaned.get("min_pay"):
            queryset = queryset.filter(pay_monthly_max__gte=cleaned["min_pay"])
        if cleaned.get("fresher_only"):
            queryset = queryset.filter(min_experience_years=0)

    sort = cleaned.get("sort") or "new"
    student = get_student_profile(request.user)
    slugs = matching.student_skill_slugs(student)

    if sort == "deadline":
        queryset = queryset.order_by("deadline", "-created_at")
    elif sort == "pay":
        queryset = queryset.order_by(F("pay_monthly_max").desc(nulls_last=True), "-created_at")
    else:
        queryset = queryset.order_by("-created_at")
    queryset = queryset.distinct()

    if sort == "match" and student is not None:
        rows = matching.rank_opportunities(student, list(queryset[:300]), slugs)
        paginator = Paginator(rows, 12)
        page = paginator.get_page(request.GET.get("page"))
        items = list(page.object_list)
    else:
        paginator = Paginator(queryset, 12)
        page = paginator.get_page(request.GET.get("page"))
        items = [
            (opp, matching.evaluate(student, opp, slugs) if student is not None else None)
            for opp in page.object_list
        ]

    params = request.GET.copy()
    params.pop("page", None)
    context = {
        "form": form,
        "page": page,
        "items": items,
        "kind": kind,
        "total": paginator.count,
        "querystring": params.urlencode(),
        "is_student_user": student is not None,
    }
    return render(request, "explore.html", context)


def opportunity_detail(request, pk):
    opp = get_object_or_404(
        Opportunity.objects.select_related("company").prefetch_related("required_skills"), pk=pk
    )
    user = request.user
    company = get_company(user)
    is_owner = bool(company and opp.company_id == company.pk)
    if opp.status != "approved" and not (is_owner or user.is_staff):
        raise Http404("No such opportunity.")

    student = get_student_profile(user)
    match = matching.evaluate(student, opp) if student is not None else None
    application = None
    saved = False
    if student is not None:
        application = Application.objects.filter(student=user, opportunity=opp).first()
        saved = SavedOpportunity.objects.filter(user=user, opportunity=opp).exists()

    context = {
        "opp": opp,
        "match": match,
        "application": application,
        "saved": saved,
        "is_owner": is_owner,
        "is_student_user": student is not None,
        "has_resume": bool(student and Resume.objects.filter(user=user, is_active=True).exists()),
    }
    return render(request, "opportunity_detail.html", context)


# --------------------------------------------------------------------------
# Accounts
# --------------------------------------------------------------------------
class ThrottledLoginView(LoginView):
    """Login with a simple brute-force throttle (5 failures / 15 minutes per IP + username)."""

    template_name = "login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def _key(self, request):
        username = (request.POST.get("username") or "").strip().lower()[:150]
        digest = hashlib.sha256(("%s|%s" % (client_ip(request), username)).encode("utf-8")).hexdigest()[:32]
        return "login-fail:" + digest

    def post(self, request, *args, **kwargs):
        if cache.get(self._key(request), 0) >= settings.LOGIN_MAX_ATTEMPTS:
            form = LoginForm(request)
            form.add_error(None, "Too many failed attempts. Please wait 15 minutes and try again.")
            return self.render_to_response(self.get_context_data(form=form))
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        key = self._key(self.request)
        cache.add(key, 0, settings.LOGIN_LOCK_SECONDS)
        try:
            cache.incr(key)
        except ValueError:  # key expired between add() and incr()
            cache.set(key, 1, settings.LOGIN_LOCK_SECONDS)
        return super().form_invalid(form)

    def form_valid(self, form):
        cache.delete(self._key(self.request))
        return super().form_valid(form)


@require_POST
def logout_view(request):
    auth_logout(request)
    messages.success(request, "You have been logged out.")
    return redirect("home")


def register_student(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = StudentRegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            user = form.save()
        except IntegrityError:
            form.add_error("email", "An account with this email already exists.")
        else:
            auth_login(request, user, backend="careers.auth_backends.EmailOrUsernameBackend")
            messages.success(request, "Welcome to CareerBridge! Add your skills to get recommendations.")
            return redirect("student_profile")
    return render(request, "register_student.html", {"form": form})


def register_company(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = CompanyRegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            user = form.save()
        except IntegrityError:
            form.add_error("email", "An account with this email already exists.")
        else:
            auth_login(request, user, backend="careers.auth_backends.EmailOrUsernameBackend")
            messages.success(
                request,
                "Company account created. An admin will verify your details before your listings go live.",
            )
            return redirect("company_dashboard")
    return render(request, "register_company.html", {"form": form})


@login_required
def dashboard(request):
    user = request.user
    if user.is_staff:
        return redirect("manage_dashboard")
    if get_student_profile(user) is not None:
        return redirect("student_dashboard")
    if get_company(user) is not None:
        return redirect("company_dashboard")
    return redirect("home")


# --------------------------------------------------------------------------
# Student area
# --------------------------------------------------------------------------
@student_required
def student_dashboard(request):
    profile = request.student
    user = request.user
    skill_count = profile.skills.count()
    has_resume = Resume.objects.filter(user=user, is_active=True).exists()
    percent, todo = _profile_completion(profile, skill_count, has_resume)

    candidates = list(open_opportunities().order_by("-created_at")[:200])
    ranked = matching.rank_opportunities(profile, candidates)
    eligible = [(opp, m) for opp, m in ranked if m.eligible]

    today = timezone.localdate()
    applications = Application.objects.filter(student=user)
    deadlines = (
        SavedOpportunity.objects.filter(
            user=user,
            opportunity__status="approved",
            opportunity__deadline__range=(today, today + timedelta(days=7)),
        )
        .select_related("opportunity", "opportunity__company")
        .order_by("opportunity__deadline")
    )
    context = {
        "profile": profile,
        "percent": percent,
        "todo": todo,
        "recommended": eligible[:5],
        "eligible_count": len(eligible),
        "skill_count": skill_count,
        "app_total": applications.count(),
        "app_shortlisted": applications.filter(status="shortlisted").count(),
        "app_selected": applications.filter(status="selected").count(),
        "saved_count": SavedOpportunity.objects.filter(user=user).count(),
        "deadlines": deadlines,
        "recent_applications": applications.select_related("opportunity", "opportunity__company")[:5],
        "notifications": Notification.objects.filter(user=user)[:5],
    }
    return render(request, "student_dashboard.html", context)


@student_required
def student_profile(request):
    profile = request.student
    form = StudentProfileForm(request.POST or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile updated.")
        return redirect("student_profile")
    return render(request, "student_profile.html", {"form": form})


@student_required
def student_resume(request):
    user = request.user
    form = ResumeForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        with transaction.atomic():
            Resume.objects.filter(user=user, is_active=True).update(is_active=False)
            Resume.objects.create(
                user=user, file=upload, original_name=upload.name.replace("\\", "/").split("/")[-1][:150], size=upload.size
            )
        messages.success(request, "Resume uploaded.")
        return redirect("student_resume")
    resumes = Resume.objects.filter(user=user)[:10]
    return render(request, "student_resume.html", {"form": form, "resumes": resumes})


@student_required
@require_POST
def student_resume_delete(request, pk):
    resume = get_object_or_404(Resume, pk=pk, user=request.user)
    resume.file.delete(save=False)
    resume.delete()
    messages.success(request, "Resume deleted.")
    return redirect("student_resume")


@student_required
def recommended(request):
    profile = request.student
    kind = request.GET.get("kind")
    queryset = open_opportunities()
    if kind in ("internship", "job"):
        queryset = queryset.filter(kind=kind)
    else:
        kind = ""
    ranked = matching.rank_opportunities(profile, list(queryset.order_by("-created_at")[:400]))
    eligible = [(opp, m) for opp, m in ranked if m.eligible]
    ineligible = [(opp, m) for opp, m in ranked if not m.eligible]
    context = {
        "kind": kind,
        "eligible": eligible[:30],
        "eligible_total": len(eligible),
        "ineligible": ineligible[:15],
        "ineligible_total": len(ineligible),
        "skill_count": profile.skills.count(),
    }
    return render(request, "recommended.html", context)


@student_required
def skill_gap(request):
    profile = request.student
    ranked = matching.rank_opportunities(
        profile, list(open_opportunities().order_by("-created_at")[:400])
    )
    gap = matching.skill_gap(ranked, top_n=30)
    context = {
        "gap": gap,
        "skills": list(profile.skills.all()),
    }
    return render(request, "skill_gap.html", context)


@student_required
def saved(request):
    items = []
    student = request.student
    slugs = matching.student_skill_slugs(student)
    rows = (
        SavedOpportunity.objects.filter(user=request.user)
        .select_related("opportunity", "opportunity__company")
        .prefetch_related("opportunity__required_skills")
    )
    for row in rows:
        if row.opportunity.status == "approved":
            items.append((row.opportunity, matching.evaluate(student, row.opportunity, slugs)))
    return render(request, "saved.html", {"items": items})


@student_required
def applications(request):
    rows = (
        Application.objects.filter(student=request.user)
        .select_related("opportunity", "opportunity__company", "resume")
        .prefetch_related("events")
    )
    context = {
        "rows": rows,
        "track_statuses": [(v, l) for v, l in APPLICATION_STATUS_CHOICES if v in STUDENT_TRACK_STATUSES],
    }
    return render(request, "applications.html", context)


@student_required
@require_POST
def toggle_save(request, pk):
    opp = get_object_or_404(Opportunity, pk=pk, status="approved")
    existing = SavedOpportunity.objects.filter(user=request.user, opportunity=opp)
    if existing.exists():
        existing.delete()
        messages.info(request, "Removed from saved opportunities.")
    else:
        SavedOpportunity.objects.get_or_create(user=request.user, opportunity=opp)
        messages.success(request, "Saved. Find it under Saved opportunities.")
    return redirect(safe_next(request, opp.get_absolute_url()))


@student_required
def apply(request, pk):
    opp = get_object_or_404(
        Opportunity.objects.select_related("company").prefetch_related("required_skills"), pk=pk, status="approved"
    )
    if opp.source_type == "external":
        messages.info(request, "This is an external listing. Apply on the company's own page, then track it here.")
        return redirect(opp)
    if Application.objects.filter(student=request.user, opportunity=opp).exists():
        messages.info(request, "You have already applied to this opportunity.")
        return redirect("applications")

    profile = request.student
    match = matching.evaluate(profile, opp)
    resume = Resume.objects.filter(user=request.user, is_active=True).order_by("-uploaded_at").first()
    problems = list(match.blockers)
    if resume is None:
        problems.append("Upload your resume before applying.")

    form = ApplyForm(request.POST or None)
    if request.method == "POST":
        if problems:
            messages.error(request, "You cannot apply yet: " + " ".join(problems))
        elif form.is_valid():
            try:
                with transaction.atomic():
                    application = Application.objects.create(
                        student=request.user,
                        opportunity=opp,
                        resume=resume,
                        cover_note=form.cleaned_data["cover_note"].strip(),
                    )
                    ApplicationEvent.objects.create(
                        application=application, status="applied", changed_by=request.user, note="Application submitted"
                    )
            except IntegrityError:
                messages.info(request, "You have already applied to this opportunity.")
                return redirect("applications")
            if opp.company_id:
                notify(
                    opp.company.user,
                    "New application from %s for %s" % (profile.display_name, opp.title),
                    reverse("applicants", args=[opp.pk]),
                )
            messages.success(request, "Application submitted. Track its status under My applications.")
            return redirect("applications")
    context = {"opp": opp, "match": match, "form": form, "resume": resume, "problems": problems}
    return render(request, "apply.html", context)


@student_required
@require_POST
def track_external(request, pk):
    opp = get_object_or_404(Opportunity, pk=pk, status="approved", source_type="external")
    try:
        with transaction.atomic():
            application = Application.objects.create(
                student=request.user, opportunity=opp, is_tracking_only=True, status="applied"
            )
            ApplicationEvent.objects.create(
                application=application, status="applied", changed_by=request.user, note="Added to tracker"
            )
    except IntegrityError:
        messages.info(request, "This opportunity is already in your tracker.")
        return redirect("applications")
    messages.success(request, "Added to your application tracker.")
    return redirect("applications")


@student_required
@require_POST
def withdraw_application(request, pk):
    application = get_object_or_404(Application, pk=pk, student=request.user)
    if application.status in ("applied", "under_review", "shortlisted"):
        application.status = "withdrawn"
        application.save(update_fields=["status", "updated_at"])
        ApplicationEvent.objects.create(
            application=application, status="withdrawn", changed_by=request.user, note="Withdrawn by student"
        )
        messages.info(request, "Application withdrawn.")
    else:
        messages.error(request, "This application can no longer be withdrawn.")
    return redirect("applications")


@student_required
@require_POST
def update_tracking_status(request, pk):
    application = get_object_or_404(Application, pk=pk, student=request.user, is_tracking_only=True)
    form = StatusForm(request.POST, allowed=STUDENT_TRACK_STATUSES)
    if form.is_valid() and application.status != "withdrawn":
        new_status = form.cleaned_data["status"]
        if new_status != application.status:
            application.status = new_status
            application.save(update_fields=["status", "updated_at"])
            ApplicationEvent.objects.create(
                application=application, status=new_status, changed_by=request.user, note="Updated by student"
            )
            messages.success(request, "Status updated.")
    else:
        messages.error(request, "Invalid status.")
    return redirect("applications")


@login_required
def notifications(request):
    rows = Notification.objects.filter(user=request.user)[:50]
    return render(request, "notifications.html", {"rows": rows})


@login_required
@require_POST
def notifications_read(request):
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    return redirect("notifications")


@login_required
def report_opportunity(request, pk):
    opp = get_object_or_404(Opportunity, pk=pk, status="approved")
    form = ReportForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        _, created = Report.objects.get_or_create(
            opportunity=opp,
            reporter=request.user,
            defaults={"reason": form.cleaned_data["reason"], "details": form.cleaned_data["details"].strip()},
        )
        if created:
            messages.success(request, "Thank you. An admin will review this listing.")
        else:
            messages.info(request, "You have already reported this listing.")
        return redirect(opp)
    return render(request, "report_form.html", {"opp": opp, "form": form})


@login_required
def resume_download(request, pk):
    resume = get_object_or_404(Resume, pk=pk)
    allowed = resume.user_id == request.user.id or request.user.is_staff
    if not allowed:
        company = get_company(request.user)
        if company is not None:
            allowed = Application.objects.filter(
                resume=resume, opportunity__company=company, is_tracking_only=False
            ).exists()
    if not allowed:
        raise Http404("Not found.")  # do not reveal that the file exists
    try:
        handle = resume.file.open("rb")
    except (FileNotFoundError, ValueError):
        raise Http404("The file is no longer available.")
    extension = "." + resume.file.name.rsplit(".", 1)[-1].lower() if "." in resume.file.name else ""
    response = FileResponse(handle, as_attachment=True, filename=resume.original_name or "resume" + extension)
    response["Content-Type"] = RESUME_CONTENT_TYPES.get(extension, "application/octet-stream")
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["X-Content-Type-Options"] = "nosniff"
    return response


# --------------------------------------------------------------------------
# Company area
# --------------------------------------------------------------------------
@company_required
def company_dashboard(request):
    company = request.company
    rows = (
        Opportunity.objects.filter(company=company)
        .annotate(app_count=Count("applications"))
        .order_by("-created_at")
    )
    context = {
        "company": company,
        "rows": rows,
        "pending_total": Opportunity.objects.filter(company=company, status="pending").count(),
        "applicant_total": Application.objects.filter(opportunity__company=company, is_tracking_only=False).count(),
    }
    return render(request, "company_dashboard.html", context)


@company_required
def company_profile(request):
    company = request.company
    form = CompanyProfileForm(request.POST or None, instance=company)
    if request.method == "POST" and form.is_valid():
        changed = set(form.changed_data)
        company = form.save()
        if company.verification_status == "verified" and changed & {"name", "website"}:
            company.verification_status = "pending"
            company.verification_note = "Re-verification required after changing name or website."
            company.save(update_fields=["verification_status", "verification_note"])
            Opportunity.objects.filter(company=company, status="approved").update(status="pending")
            messages.warning(
                request, "Because you changed the company name or website, an admin must verify it again."
            )
        messages.success(request, "Company profile updated.")
        return redirect("company_profile")
    return render(request, "company_profile.html", {"form": form, "company": company})


@company_required
def post_opportunity(request):
    company = request.company
    if company.verification_status in ("rejected", "suspended"):
        messages.error(request, "Your company account cannot post listings. Contact support.")
        return redirect("company_dashboard")
    form = OpportunityForm(request.POST or None, company=company)
    if request.method == "POST" and form.is_valid():
        opp = form.save()
        messages.success(request, "Submitted for admin review. It goes live once approved.")
        logger.info("Opportunity %s submitted by company %s", opp.pk, company.pk)
        return redirect("company_dashboard")
    return render(request, "opportunity_form.html", {"form": form, "editing": False})


@company_required
def edit_opportunity(request, pk):
    opp = get_object_or_404(Opportunity, pk=pk, company=request.company)
    if request.company.verification_status in ("rejected", "suspended"):
        raise PermissionDenied("Your company account cannot edit listings.")
    form = OpportunityForm(request.POST or None, instance=opp, company=request.company)
    if request.method == "POST" and form.is_valid():
        opp = form.save()
        if opp.status != "pending":
            opp.status = "pending"
            opp.rejection_reason = ""
            opp.approved_at = None
            opp.save(update_fields=["status", "rejection_reason", "approved_at", "updated_at"])
        messages.success(request, "Saved. The listing is back in the admin review queue.")
        return redirect("company_dashboard")
    return render(request, "opportunity_form.html", {"form": form, "editing": True, "opp": opp})


@company_required
@require_POST
def close_opportunity(request, pk):
    opp = get_object_or_404(Opportunity, pk=pk, company=request.company)
    if opp.status in ("pending", "approved"):
        opp.status = "closed"
        opp.save(update_fields=["status", "updated_at"])
        messages.info(request, "Listing closed.")
    return redirect("company_dashboard")


@company_required
def applicants(request, pk):
    opp = get_object_or_404(
        Opportunity.objects.prefetch_related("required_skills"), pk=pk, company=request.company
    )
    status_filter = request.GET.get("status", "")
    queryset = (
        Application.objects.filter(opportunity=opp, is_tracking_only=False)
        .select_related("student", "student__student_profile", "resume")
        .prefetch_related("student__student_profile__skills", "events")
    )
    if status_filter in dict(APPLICATION_STATUS_CHOICES):
        queryset = queryset.filter(status=status_filter)
    rows = []
    for application in queryset:
        profile = get_student_profile(application.student)
        match = matching.evaluate(profile, opp) if profile is not None else None
        rows.append({"app": application, "profile": profile, "match": match})
    rows.sort(key=lambda row: -(row["match"].total if row["match"] else 0))
    context = {
        "opp": opp,
        "rows": rows,
        "status_filter": status_filter,
        "all_statuses": APPLICATION_STATUS_CHOICES,
        "company_statuses": [(v, l) for v, l in APPLICATION_STATUS_CHOICES if v in COMPANY_STATUSES],
    }
    return render(request, "applicants.html", context)


@company_required
@require_POST
def company_application_status(request, pk):
    application = get_object_or_404(
        Application.objects.select_related("opportunity", "student"),
        pk=pk,
        opportunity__company=request.company,
        is_tracking_only=False,
    )
    form = StatusForm(request.POST, allowed=COMPANY_STATUSES)
    if application.status == "withdrawn":
        messages.error(request, "The student withdrew this application.")
    elif form.is_valid():
        new_status = form.cleaned_data["status"]
        if new_status != application.status:
            application.status = new_status
            application.save(update_fields=["status", "updated_at"])
            ApplicationEvent.objects.create(
                application=application, status=new_status, changed_by=request.user, note="Updated by recruiter"
            )
            notify(
                application.student,
                "Your application for %s is now: %s" % (application.opportunity.title, application.status_label),
                reverse("applications"),
            )
            messages.success(request, "Status updated and the student was notified.")
    else:
        messages.error(request, "Invalid status.")
    return redirect("applicants", pk=application.opportunity_id)


# --------------------------------------------------------------------------
# Staff (admin) area - custom moderation screens
# --------------------------------------------------------------------------
@staff_required
def manage_dashboard(request):
    today = timezone.localdate()
    stats = {
        "students": StudentProfile.objects.count(),
        "companies": Company.objects.count(),
        "companies_pending": Company.objects.filter(verification_status="pending").count(),
        "active_listings": Opportunity.objects.filter(status="approved", deadline__gte=today).count(),
        "internships": Opportunity.objects.filter(status="approved", deadline__gte=today, kind="internship").count(),
        "jobs": Opportunity.objects.filter(status="approved", deadline__gte=today, kind="job").count(),
        "pending": Opportunity.objects.filter(status="pending").count(),
        "applications": Application.objects.count(),
        "reports_open": Report.objects.filter(status="open").count(),
        "expired_unflagged": Opportunity.objects.filter(status="approved", deadline__lt=today).count(),
    }
    context = {
        "stats": stats,
        "top_demand": Skill.objects.annotate(n=Count("opportunities")).filter(n__gt=0).order_by("-n")[:8],
        "top_supply": Skill.objects.annotate(n=Count("students")).filter(n__gt=0).order_by("-n")[:8],
        "admin_url": "/" + settings.ADMIN_URL,
    }
    return render(request, "manage_dashboard.html", context)


@staff_required
def manage_companies(request):
    status = request.GET.get("status", "pending")
    queryset = Company.objects.select_related("user").annotate(opp_count=Count("opportunities"))
    if status in ("pending", "verified", "rejected", "suspended"):
        queryset = queryset.filter(verification_status=status)
    else:
        status = "all"
    rows = []
    for company in queryset.order_by("-created_at")[:100]:
        email_domain = _domain_of_email(company.user.email)
        site_domain = _domain_of_url(company.website)
        rows.append(
            {
                "company": company,
                "email_domain": email_domain,
                "site_domain": site_domain,
                "free_mail": email_domain in FREE_MAIL_DOMAINS,
                "domain_match": bool(site_domain and (email_domain == site_domain or email_domain.endswith("." + site_domain))),
            }
        )
    return render(request, "manage_companies.html", {"rows": rows, "status": status})


@staff_required
@require_POST
def manage_company_action(request, pk):
    company = get_object_or_404(Company.objects.select_related("user"), pk=pk)
    action = request.POST.get("action")
    note = (request.POST.get("note") or "").strip()[:300]
    mapping = {"verify": "verified", "reject": "rejected", "suspend": "suspended", "reset": "pending"}
    if action not in mapping:
        raise PermissionDenied("Unknown action.")
    if action in ("reject", "suspend") and not note:
        messages.error(request, "Please add a short reason so the company understands the decision.")
        return redirect("manage_companies")
    company.verification_status = mapping[action]
    company.verification_note = note
    company.save(update_fields=["verification_status", "verification_note"])
    if action in ("reject", "suspend"):
        Opportunity.objects.filter(company=company, status="approved").update(status="closed")
    notify(
        company.user,
        "Your company verification status is now: %s." % company.get_verification_status_display(),
        reverse("company_dashboard"),
    )
    logger.info("Staff %s set company %s to %s", request.user.pk, company.pk, company.verification_status)
    messages.success(request, "%s: %s." % (company.name, company.get_verification_status_display()))
    return redirect("manage_companies")


@staff_required
def manage_opportunities(request):
    status = request.GET.get("status", "pending")
    queryset = Opportunity.objects.select_related("company").prefetch_related("required_skills")
    if status in ("pending", "approved", "rejected", "closed", "expired"):
        queryset = queryset.filter(status=status)
    else:
        status = "all"
    page = Paginator(queryset.order_by("-created_at"), 20).get_page(request.GET.get("page"))
    context = {"page": page, "status": status, "querystring": urlencode({"status": status})}
    return render(request, "manage_opportunities.html", context)


@staff_required
@require_POST
def manage_opportunity_action(request, pk):
    opp = get_object_or_404(Opportunity.objects.select_related("company__user"), pk=pk)
    action = request.POST.get("action")
    reason = (request.POST.get("reason") or "").strip()[:300]
    owner = opp.company.user if opp.company_id else None
    back = redirect("manage_opportunities")

    if action == "approve":
        if opp.source_type == "internal" and not (opp.company_id and opp.company.is_verified):
            messages.error(request, "Verify the company first - listings of unverified companies cannot go live.")
            return back
        if opp.deadline < timezone.localdate():
            messages.error(request, "The deadline has already passed; ask the company to extend it.")
            return back
        opp.status = "approved"
        opp.rejection_reason = ""
        opp.approved_at = timezone.now()
        opp.save(update_fields=["status", "rejection_reason", "approved_at", "updated_at"])
        notify(owner, "Your listing '%s' was approved and is now live." % opp.title, opp.get_absolute_url())
        messages.success(request, "Approved: %s" % opp.title)
    elif action == "reject":
        if not reason:
            messages.error(request, "A rejection reason is required.")
            return back
        opp.status = "rejected"
        opp.rejection_reason = reason
        opp.save(update_fields=["status", "rejection_reason", "updated_at"])
        notify(owner, "Your listing '%s' was rejected: %s" % (opp.title, reason), reverse("company_dashboard"))
        messages.success(request, "Rejected: %s" % opp.title)
    elif action == "remove":
        opp.status = "closed"
        opp.save(update_fields=["status", "updated_at"])
        notify(owner, "Your listing '%s' was removed by an admin." % opp.title, reverse("company_dashboard"))
        messages.success(request, "Removed: %s" % opp.title)
    else:
        raise PermissionDenied("Unknown action.")
    logger.info("Staff %s performed %s on opportunity %s", request.user.pk, action, opp.pk)
    return back


@staff_required
@require_POST
def manage_expire(request):
    count = Opportunity.objects.filter(status="approved", deadline__lt=timezone.localdate()).update(
        status="expired"
    )
    messages.success(request, "%d expired listing(s) were marked as expired." % count)
    return redirect("manage_dashboard")


@staff_required
def manage_reports(request):
    rows = Report.objects.filter(status="open").select_related("opportunity", "opportunity__company", "reporter")
    return render(request, "manage_reports.html", {"rows": rows})


@staff_required
@require_POST
def manage_report_action(request, pk):
    report = get_object_or_404(Report.objects.select_related("opportunity__company__user"), pk=pk)
    action = request.POST.get("action")
    if action == "dismiss":
        report.status = "dismissed"
        report.save(update_fields=["status"])
        messages.success(request, "Report dismissed.")
    elif action == "takedown":
        opp = report.opportunity
        opp.status = "closed"
        opp.save(update_fields=["status", "updated_at"])
        Report.objects.filter(opportunity=opp, status="open").update(status="resolved")
        owner = opp.company.user if opp.company_id else None
        notify(owner, "Your listing '%s' was taken down after a report." % opp.title, reverse("company_dashboard"))
        messages.success(request, "Listing taken down and all its reports resolved.")
    elif action == "resolve":
        report.status = "resolved"
        report.save(update_fields=["status"])
        messages.success(request, "Report marked as resolved.")
    else:
        raise PermissionDenied("Unknown action.")
    return redirect("manage_reports")


@staff_required
def manage_users(request):
    query = (request.GET.get("q") or "").strip()[:100]
    queryset = User.objects.all().select_related("student_profile", "company")
    if query:
        queryset = queryset.filter(Q(email__icontains=query) | Q(first_name__icontains=query))
    page = Paginator(queryset.order_by("-date_joined"), 25).get_page(request.GET.get("page"))
    rows = []
    for user in page.object_list:
        if user.is_staff:
            role = "Staff"
        elif get_student_profile(user) is not None:
            role = "Student"
        elif get_company(user) is not None:
            role = "Company"
        else:
            role = "-"
        rows.append((user, role))
    context = {"rows": rows, "page": page, "q": query, "querystring": urlencode({"q": query}) if query else ""}
    return render(request, "manage_users.html", context)


@staff_required
@require_POST
def manage_user_toggle(request, pk):
    target = get_object_or_404(User, pk=pk)
    if target.pk == request.user.pk:
        messages.error(request, "You cannot deactivate your own account.")
    elif (target.is_superuser or target.is_staff) and not request.user.is_superuser:
        messages.error(request, "Only a superuser can change another staff account.")
    else:
        target.is_active = not target.is_active
        target.save(update_fields=["is_active"])
        logger.info("Staff %s set user %s active=%s", request.user.pk, target.pk, target.is_active)
        messages.success(request, "%s is now %s." % (target.email or target.username, "active" if target.is_active else "deactivated"))
    return redirect("manage_users")
