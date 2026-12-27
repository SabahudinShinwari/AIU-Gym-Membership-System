from django.conf import settings
from django.contrib.auth.models import Group
from django.core.mail import send_mail


def _send_email(subject, message, recipients):
    """Send plain-text email without allowing delivery failures to break a request."""
    recipient_list = list({email.strip() for email in recipients if email and email.strip()})
    if not recipient_list:
        return False

    try:
        sent_count = send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=recipient_list,
            fail_silently=True,
        )
    except Exception:
        return False
    return sent_count > 0


def send_application_submitted_email(application):
    """Confirm that a student's membership application was received."""
    subject = 'Gym membership application received'
    message = (
        'Your gym membership application has been received.\n\n'
        f'Membership type: {application.get_membership_type_display()}\n'
        'Next step: submit your payment through the Gym Membership System.'
    )
    return _send_email(subject, message, [application.student.email])


def send_payment_review_notification(payment):
    """Notify Finance users that a submitted payment requires review."""
    subject = 'Gym payment requires Finance review'
    message = (
        'A gym membership payment is ready for review.\n\n'
        f'Student: {payment.application.student.username}\n'
        f'Membership type: {payment.application.get_membership_type_display()}\n'
        f'Amount: RM {payment.amount}\n'
        f'Transaction reference: {payment.transaction_reference}'
    )
    return send_group_notification('Finance', subject, message)


def send_payment_decision_email(payment):
    """Inform the student whether Finance approved or rejected their payment."""
    if payment.status == 'APPROVED':
        subject = 'Gym payment approved'
        message = (
            'Your gym membership payment has been approved.\n\n'
            'Your application has been sent to Student Affairs for final review.'
        )
    else:
        subject = 'Gym payment not approved'
        reason = payment.rejection_reason or 'No reason was provided.'
        message = (
            'Your gym membership payment was not approved.\n\n'
            f'Reason: {reason}\n'
            'Please submit a new payment through the Gym Membership System.'
        )
    return _send_email(subject, message, [payment.application.student.email])


def send_application_under_review_email(application):
    """Tell the student about a Student Affairs rejection while Finance decides."""
    subject = 'Gym membership application needs another check'
    reason = application.rejection_reason or 'No reason was provided.'
    message = (
        'Student Affairs did not approve your gym membership application yet.\n\n'
        f'Reason: {reason}\n\n'
        'You do not need to do anything now. The gym office is checking it, and we will '
        'email you if you need to correct your details. Your payment is still valid.'
    )
    return _send_email(subject, message, [application.student.email])


def send_correction_required_email(application):
    """Ask a student to correct application details before another review."""
    subject = 'Gym membership application correction required'
    reason = application.rejection_reason or 'Please review and correct your application details.'
    message = (
        'Your gym membership application requires correction.\n\n'
        f'Reason: {reason}\n'
        'Please sign in to the Gym Membership System, update your application, and resubmit it.'
    )
    return _send_email(subject, message, [application.student.email])


def send_membership_approved_email(membership):
    """Confirm that Student Affairs approved the student's membership."""
    subject = 'Gym membership approved'
    message = (
        'Your university gym membership has been approved.\n\n'
        f'Membership number: {membership.membership_number}\n'
        f'Membership type: {membership.application.get_membership_type_display()}\n'
        f'Start date: {membership.start_date}\n'
        f'End date: {membership.end_date}\n\n'
        'Sign in to the Gym Membership System to view your digital membership card.'
    )
    return _send_email(subject, message, [membership.application.student.email])


def send_group_notification(group_name, subject, message):
    """Send a notification to active users assigned to a Django Group."""
    try:
        group = Group.objects.get(name=group_name)
    except Group.DoesNotExist:
        return False

    recipients = group.user_set.filter(is_active=True).values_list('email', flat=True)
    return _send_email(subject, message, recipients)
