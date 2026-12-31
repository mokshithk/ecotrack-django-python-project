from django.contrib import admin

from .models import (
    ActivityLog,
    CarbonGoal,
    DashboardActivity,
    Department,
    Organization,
    UserProfile,
)


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "industry", "country", "created_at")
    search_fields = ("name", "industry", "country")


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "organization", "role")
    list_filter = ("role", "organization")
    search_fields = ("user__username", "user__email", "organization__name")


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "location", "managed_by", "created_at")
    list_filter = ("organization",)
    search_fields = ("name", "location", "managed_by__username")


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ("activity_date", "department", "category", "quantity", "emissions_amount", "logged_by")
    list_filter = ("category", "department__organization", "activity_date")
    search_fields = ("department__name", "category", "logged_by__username")
    date_hierarchy = "activity_date"


@admin.register(CarbonGoal)
class CarbonGoalAdmin(admin.ModelAdmin):
    list_display = ("title", "organization", "target_kg", "start_date", "end_date", "status")
    list_filter = ("status", "organization")
    search_fields = ("title", "organization__name")


@admin.register(DashboardActivity)
class DashboardActivityAdmin(admin.ModelAdmin):
    list_display = ("timestamp", "organization", "description")
    list_filter = ("organization",)
    search_fields = ("description", "organization__name")
