import uuid
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import DatabaseError, models, transaction
from django.db.models import Q
from django.utils import timezone
from django.contrib.auth.models import User


class GymSettings(models.Model):
    """One row of options that the admin changes from the Admin Dashboard."""

    monthly_fee = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        default=Decimal('10.00'),
        validators=[MinValueValidator(Decimal('1.00'))],
    )
    applications_open = models.BooleanField(default=True)
    announcement = models.CharField(max_length=300, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = 'Gym settings'

    @classmethod
    def load(cls):
        """Return the saved settings, or the defaults when nothing is saved yet."""
        try:
            with transaction.atomic():
                return cls.objects.filter(pk=1).first() or cls(pk=1)
        except DatabaseError:
            return cls(pk=1)

    def __str__(self):
        return 'Gym settings'


class ActivityLog(models.Model):
    """A plain-language history of who did what."""

    actor = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name='gym_actions'
    )
    student = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name='gym_history'
    )
    text = models.CharField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    @classmethod
    def record(cls, actor, text, student=None):
        """Save one line of history. A failure here never stops the real action."""
        try:
            with transaction.atomic():
                cls.objects.create(actor=actor, student=student, text=text[:300])
        except DatabaseError:
            pass

    def __str__(self):
        return self.text


class PasswordRequest(models.Model):
    """A person who forgot the password. The row is deleted when the admin is done."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='password_request')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f'{self.user.username} forgot the password'


class StudentProfile(models.Model):

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='student_profile'
    )

    student_id = models.CharField(
        max_length=30,
        unique=True,
        null=True,
        blank=True
    )

    full_name = models.CharField(
        max_length=150,
        blank=True
    )

    def __str__(self):
        return f"{self.student_id or self.user.username} - {self.full_name}"


class MembershipApplication(models.Model):

    STATUS_CHOICES = [
        ('PENDING_PAYMENT', 'Pending Payment'),
        ('FINANCE_REVIEW', 'Finance Review'),
        ('FINANCE_APPROVED', 'Finance Approved'),
        ('FINANCE_REJECTED', 'Finance Rejected'),
        ('SA_REVIEW', 'Student Affairs Review'),
        ('SA_REJECTED_PENDING_FINANCE', 'Rejected by Student Affairs - Pending Finance'),
        ('STUDENT_CORRECTION_REQUIRED', 'Student Correction Required'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
        ('ENDED', 'Previous Membership'),
    ]

    # These no longer block a student from applying again.
    CLOSED_STATUSES = ('REJECTED', 'ENDED')

    MEMBERSHIP_TYPES = [
        ('MONTHLY', 'Monthly'),
    ]

    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='membership_applications'
    )

    membership_type = models.CharField(
        max_length=20,
        choices=MEMBERSHIP_TYPES
    )

    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default='PENDING_PAYMENT'
    )

    application_date = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    rejection_reason = models.TextField(
        null=True,
        blank=True
    )

    corrected_full_name = models.CharField(
        max_length=150,
        null=True,
        blank=True
    )

    corrected_student_id = models.CharField(
        max_length=30,
        null=True,
        blank=True
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['student'],
                condition=~Q(status__in=['REJECTED', 'ENDED']),
                name='one_active_application_per_student',
            )
        ]

    def __str__(self):
        return f"{self.student.username} - {self.get_status_display()}"


class Payment(models.Model):

    PAYMENT_METHODS = [
        ('ONLINE_BANKING', 'Online Banking'),
        ('CARD', 'Debit/Credit Card'),
        ('E_WALLET', 'E-Wallet'),
    ]

    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
    ]

    application = models.OneToOneField(
        MembershipApplication,
        on_delete=models.CASCADE,
        related_name='payment'
    )

    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    payment_method = models.CharField(
        max_length=30,
        choices=PAYMENT_METHODS
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='PENDING'
    )

    transaction_reference = models.CharField(
        max_length=100,
        unique=True
    )

    receipt = models.BinaryField(null=True, blank=True, editable=False)
    receipt_type = models.CharField(max_length=40, blank=True)
    payment_date = models.DateTimeField(auto_now_add=True)

    reviewed_at = models.DateTimeField(
        null=True,
        blank=True
    )

    rejection_reason = models.TextField(
        null=True,
        blank=True
    )

    def __str__(self):
        return f"{self.application.student.username} - {self.status}"


class Membership(models.Model):

    STATUS_CHOICES = [
        ('ACTIVE', 'Active'),
        ('EXPIRED', 'Expired'),
        ('CANCELLED', 'Cancelled'),
    ]

    application = models.OneToOneField(
        MembershipApplication,
        on_delete=models.CASCADE,
        related_name='membership'
    )

    membership_number = models.CharField(
        max_length=30,
        unique=True
    )

    verification_token = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False
    )

    start_date = models.DateField()

    end_date = models.DateField()

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='ACTIVE'
    )

    created_at = models.DateTimeField(auto_now_add=True)

    def refresh_expiry_status(self, today=None):
        """Mark an active membership expired once its end date has passed."""
        today = today or timezone.localdate()
        if self.status == 'ACTIVE' and self.end_date < today:
            self.status = 'EXPIRED'
            self.save(update_fields=['status'])
        return self.status

    def __str__(self):
        return f"{self.membership_number} - {self.status}"
