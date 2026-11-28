"""Small shared helpers: roles, notifications, client IP, safe redirects."""
from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.utils.http import url_has_allowed_host_and_scheme

from .models import Notification


def get_student_profile(user):
    """Return the StudentProfile of `user`, or None (anonymous, company, staff)."""
    if not getattr(user, "is_authenticated", False):
        return None
    try:
        return user.student_profile
    except ObjectDoesNotExist:
        return None


def get_company(user):
    """Return the Company of `user`, or None."""
    if not getattr(user, "is_authenticated", False):
        return None
    try:
        return user.company
    except ObjectDoesNotExist:
        return None


def client_ip(request):
    """Best-effort client IP. X-Forwarded-For is only trusted when TRUST_FORWARDED_FOR is on."""
    if settings.TRUST_FORWARDED_FOR:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            # The right-most entry is the one appended by OUR proxy; left entries can be spoofed.
            return forwarded.split(",")[-1].strip()[:45]
    return request.META.get("REMOTE_ADDR", "")[:45]


def safe_next(request, fallback):
    """Return the ?next / POST next URL only if it points back to this site."""
    candidate = request.POST.get("next") or request.GET.get("next") or ""
    if candidate and url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return candidate
    return fallback


def notify(user, message, link=""):
    """Create an in-site notification (silently ignored if user is None)."""
    if user is None:
        return None
    return Notification.objects.create(user=user, message=message[:255], link=link[:200])
