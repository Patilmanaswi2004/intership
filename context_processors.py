"""Template context available on every page."""
from .helpers import get_company, get_student_profile
from .models import Notification


def site(request):
    context = {
        "site_name": "CareerBridge",
        "is_student": False,
        "is_company": False,
        "unread_notifications": 0,
    }
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        context["is_student"] = get_student_profile(user) is not None
        if not context["is_student"]:
            context["is_company"] = get_company(user) is not None
        context["unread_notifications"] = Notification.objects.filter(user=user, is_read=False).count()
    return context
