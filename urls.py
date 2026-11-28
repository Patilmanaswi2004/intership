"""URL routes."""
from django.conf import settings
from django.contrib import admin
from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("about/", views.about, name="about"),
    path("privacy/", views.privacy, name="privacy"),
    path("contact/", views.contact, name="contact"),
    path("explore/", views.explore, name="explore"),
    path("internships/", views.explore, {"kind": "internship"}, name="internships"),
    path("jobs/", views.explore, {"kind": "job"}, name="jobs"),
    path("opportunity/<int:pk>/", views.opportunity_detail, name="opportunity_detail"),
    path("opportunity/<int:pk>/save/", views.toggle_save, name="toggle_save"),
    path("opportunity/<int:pk>/apply/", views.apply, name="apply"),
    path("opportunity/<int:pk>/track/", views.track_external, name="track_external"),
    path("opportunity/<int:pk>/report/", views.report_opportunity, name="report_opportunity"),
    # accounts
    path("accounts/login/", views.ThrottledLoginView.as_view(), name="login"),
    path("accounts/logout/", views.logout_view, name="logout"),
    path("register/student/", views.register_student, name="register_student"),
    path("register/company/", views.register_company, name="register_company"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("notifications/", views.notifications, name="notifications"),
    path("notifications/read/", views.notifications_read, name="notifications_read"),
    path("resume/<int:pk>/download/", views.resume_download, name="resume_download"),
    # student
    path("student/dashboard/", views.student_dashboard, name="student_dashboard"),
    path("student/profile/", views.student_profile, name="student_profile"),
    path("student/resume/", views.student_resume, name="student_resume"),
    path("student/resume/<int:pk>/delete/", views.student_resume_delete, name="student_resume_delete"),
    path("student/recommended/", views.recommended, name="recommended"),
    path("student/skill-gap/", views.skill_gap, name="skill_gap"),
    path("student/saved/", views.saved, name="saved"),
    path("student/applications/", views.applications, name="applications"),
    path("student/applications/<int:pk>/withdraw/", views.withdraw_application, name="withdraw_application"),
    path("student/applications/<int:pk>/status/", views.update_tracking_status, name="update_tracking_status"),
    # company
    path("company/dashboard/", views.company_dashboard, name="company_dashboard"),
    path("company/profile/", views.company_profile, name="company_profile"),
    path("company/post/", views.post_opportunity, name="post_opportunity"),
    path("company/opportunity/<int:pk>/edit/", views.edit_opportunity, name="edit_opportunity"),
    path("company/opportunity/<int:pk>/close/", views.close_opportunity, name="close_opportunity"),
    path("company/opportunity/<int:pk>/applicants/", views.applicants, name="applicants"),
    path("company/application/<int:pk>/status/", views.company_application_status, name="company_application_status"),
    # staff
    path("manage/", views.manage_dashboard, name="manage_dashboard"),
    path("manage/companies/", views.manage_companies, name="manage_companies"),
    path("manage/companies/<int:pk>/action/", views.manage_company_action, name="manage_company_action"),
    path("manage/opportunities/", views.manage_opportunities, name="manage_opportunities"),
    path("manage/opportunities/<int:pk>/action/", views.manage_opportunity_action, name="manage_opportunity_action"),
    path("manage/expire/", views.manage_expire, name="manage_expire"),
    path("manage/reports/", views.manage_reports, name="manage_reports"),
    path("manage/reports/<int:pk>/action/", views.manage_report_action, name="manage_report_action"),
    path("manage/users/", views.manage_users, name="manage_users"),
    path("manage/users/<int:pk>/toggle/", views.manage_user_toggle, name="manage_user_toggle"),
    path(settings.ADMIN_URL, admin.site.urls),
]
