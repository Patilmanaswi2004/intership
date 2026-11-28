"""Django admin registrations (use it to add EXTERNAL listings and inspect data)."""
from django.contrib import admin, messages
from django.utils import timezone

from .models import (
    Application, ApplicationEvent, Company, ContactMessage, Notification, Opportunity, Report, Resume,
    SavedOpportunity, Skill, StudentProfile,
)

admin.site.site_header = "CareerBridge administration"
admin.site.site_title = "CareerBridge admin"


@admin.register(Skill)
class SkillAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name", "slug")


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "qualification", "college", "preferred_location")
    search_fields = ("user__email", "user__first_name", "college")
    raw_id_fields = ("user",)
    filter_horizontal = ("skills",)


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "verification_status", "website", "created_at")
    list_filter = ("verification_status",)
    search_fields = ("name", "user__email")
    raw_id_fields = ("user",)


@admin.register(Opportunity)
class OpportunityAdmin(admin.ModelAdmin):
    list_display = ("title", "company_name", "kind", "status", "source_type", "is_demo", "deadline")
    list_filter = ("status", "kind", "source_type", "is_demo", "category")
    search_fields = ("title", "company__name", "external_company_name")
    filter_horizontal = ("required_skills",)
    raw_id_fields = ("company",)
    actions = ["approve_selected", "close_selected"]

    @admin.action(description="Approve selected (verified companies / external listings only)")
    def approve_selected(self, request, queryset):
        done = 0
        for opp in queryset.select_related("company"):
            if opp.source_type == "internal" and not (opp.company_id and opp.company.is_verified):
                continue
            if opp.deadline < timezone.localdate():
                continue
            opp.status = "approved"
            opp.approved_at = timezone.now()
            opp.save(update_fields=["status", "approved_at", "updated_at"])
            done += 1
        self.message_user(request, "%d listing(s) approved." % done, messages.SUCCESS)

    @admin.action(description="Close selected")
    def close_selected(self, request, queryset):
        count = queryset.update(status="closed")
        self.message_user(request, "%d listing(s) closed." % count, messages.SUCCESS)


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ("student", "opportunity", "status", "is_tracking_only", "created_at")
    list_filter = ("status", "is_tracking_only")
    raw_id_fields = ("student", "opportunity", "resume")


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("opportunity", "reason", "status", "created_at")
    list_filter = ("status", "reason")


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ("subject", "email", "is_handled", "created_at")
    list_filter = ("is_handled",)


admin.site.register([ApplicationEvent, Notification, SavedOpportunity, Resume])
