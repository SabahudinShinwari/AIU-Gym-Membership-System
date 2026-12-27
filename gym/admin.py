from django.contrib import admin
from .models import ActivityLog, GymSettings, MembershipApplication, PasswordRequest, Payment, Membership, StudentProfile

admin.site.register(GymSettings)
admin.site.register(PasswordRequest)


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'actor', 'student', 'text')


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ('student_id', 'full_name', 'user', 'student_email')
    search_fields = ('student_id', 'full_name', 'user__username', 'user__email')

    @admin.display(description='Student Email')
    def student_email(self, profile):
        return profile.user.email


@admin.register(MembershipApplication)
class MembershipApplicationAdmin(admin.ModelAdmin):
    list_display = (
        'student',
        'membership_type',
        'status',
        'application_date',
    )
    list_filter = ('status', 'membership_type')
    search_fields = ('student__username', 'student__email')


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        'application',
        'amount',
        'payment_method',
        'status',
        'payment_date',
    )
    list_filter = ('status', 'payment_method')
    search_fields = (
        'application__student__username',
        'transaction_reference',
    )


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = (
        'membership_number',
        'application',
        'start_date',
        'end_date',
        'status',
    )
    list_filter = ('status',)
    search_fields = (
        'membership_number',
        'application__student__username',
    )