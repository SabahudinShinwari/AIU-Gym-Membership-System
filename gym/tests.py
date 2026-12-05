import uuid
from datetime import timedelta
from unittest.mock import patch
from io import BytesIO
from PIL import Image

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import Membership, MembershipApplication, Payment, StudentProfile


def create_test_receipt():
    buffer = BytesIO()
    Image.new('RGB', (100, 100), 'white').save(buffer, format='PNG')
    return SimpleUploadedFile(
        'receipt.png',
        buffer.getvalue(),
        content_type='image/png'
    )


class StaffRoleAccessTests(TestCase):
	def setUp(self):
		self.finance_group = Group.objects.get(name='Finance')
		self.student_affairs_group = Group.objects.get(name='Student Affairs')
		self.finance_user = User.objects.create_user(
			username='finance-user',
			password='test-password',
		)
		self.finance_user.groups.add(self.finance_group)
		self.student_affairs_user = User.objects.create_user(
			username='student-affairs-user',
			password='test-password',
		)
		self.student_affairs_user.groups.add(self.student_affairs_group)
		self.student_user = User.objects.create_user(
			username='student-user',
			password='test-password',
		)
		self.superuser = User.objects.create_superuser(
			username='admin-user',
			email='admin@example.com',
			password='test-password',
		)

	def test_finance_user_can_only_access_finance_dashboard(self):
		self.client.force_login(self.finance_user)

		self.assertEqual(self.client.get(reverse('finance_dashboard')).status_code, 200)
		self.assertEqual(
			self.client.get(reverse('student_affairs_dashboard')).status_code,
			302,
		)

	def test_student_affairs_user_can_only_access_student_affairs_dashboard(self):
		self.client.force_login(self.student_affairs_user)

		self.assertEqual(
			self.client.get(reverse('student_affairs_dashboard')).status_code,
			200,
		)
		self.assertEqual(self.client.get(reverse('finance_dashboard')).status_code, 302)

	def test_student_cannot_access_staff_dashboards(self):
		self.client.force_login(self.student_user)

		self.assertEqual(self.client.get(reverse('finance_dashboard')).status_code, 302)
		self.assertEqual(
			self.client.get(reverse('student_affairs_dashboard')).status_code,
			302,
		)

	def test_superuser_can_access_both_staff_dashboards(self):
		self.client.force_login(self.superuser)

		self.assertEqual(self.client.get(reverse('finance_dashboard')).status_code, 200)
		self.assertEqual(
			self.client.get(reverse('student_affairs_dashboard')).status_code,
			200,
		)


class ApplicationPaymentWorkflowTests(TestCase):
	def setUp(self):
		self.user = User.objects.create_user(
			username='workflow-student',
			email='workflow@student.aiu.edu.my',
			password='test-password',
		)
		StudentProfile.objects.create(
			user=self.user,
			full_name='Workflow Student',
			student_id='AIU555555',
		)
		self.client.force_login(self.user)

	def create_application(self, status='PENDING_PAYMENT'):
		return MembershipApplication.objects.create(
			student=self.user,
			membership_type='MONTHLY',
			status=status,
		)

	def create_payment(self, application, status):
		return Payment.objects.create(
			application=application,
			amount='10.00',
			payment_method='CARD',
			transaction_reference=f'PAY-{uuid.uuid4().hex[:8].upper()}',
			status=status,
		)

	def test_application_submission_still_works(self):
		response = self.client.post(
			reverse('apply_membership'),
			{'membership_type': 'MONTHLY'},
		)

		self.assertEqual(response.status_code, 302)
		self.assertEqual(MembershipApplication.objects.filter(student=self.user).count(), 1)

	def test_duplicate_application_is_rejected_safely(self):
		self.create_application()

		response = self.client.post(
			reverse('apply_membership'),
			{'membership_type': 'MONTHLY'},
		)

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'already have an active or pending membership application')
		self.assertEqual(MembershipApplication.objects.filter(student=self.user).count(), 1)

	def test_payment_submission_still_works(self):
		application = self.create_application()

		response = self.client.post(
			reverse('make_payment'),
			{'payment_method': 'CARD', 'receipt': create_test_receipt()},
		)

		self.assertEqual(response.status_code, 302)
		payment = Payment.objects.get(application=application)
		self.assertEqual(payment.status, 'PENDING')

	def test_pending_payment_cannot_be_duplicated(self):
		application = self.create_application()
		payment = self.create_payment(application, 'PENDING')

		response = self.client.post(
			reverse('make_payment'),
			{'payment_method': 'ONLINE_BANKING'},
		)

		self.assertEqual(response.status_code, 302)
		self.assertEqual(Payment.objects.filter(application=application).count(), 1)
		payment.refresh_from_db()
		self.assertEqual(payment.status, 'PENDING')

	def test_rejected_payment_can_be_resubmitted(self):
		application = self.create_application('FINANCE_REJECTED')
		payment = self.create_payment(application, 'REJECTED')

		response = self.client.post(
			reverse('make_payment'),
			{'payment_method': 'E_WALLET', 'receipt': create_test_receipt()},
		)

		self.assertEqual(response.status_code, 302)
		self.assertEqual(Payment.objects.filter(application=application).count(), 1)
		payment.refresh_from_db()
		application.refresh_from_db()
		self.assertEqual(payment.status, 'PENDING')
		self.assertEqual(application.status, 'PENDING_PAYMENT')

	def test_approved_payment_cannot_be_resubmitted(self):
		application = self.create_application('FINANCE_REVIEW')
		self.create_payment(application, 'APPROVED')

		response = self.client.post(
			reverse('make_payment'),
			{'payment_method': 'CARD'},
		)

		self.assertEqual(response.status_code, 302)
		self.assertEqual(Payment.objects.filter(application=application).count(), 1)


class ConcurrentSubmissionProtectionTests(TransactionTestCase):
	def setUp(self):
		self.user = User.objects.create_user(
			username='race-student',
			email='race@student.aiu.edu.my',
			password='test-password',
		)

	def test_database_rejects_second_active_application(self):
		MembershipApplication.objects.create(
			student=self.user,
			membership_type='MONTHLY',
			status='PENDING_PAYMENT',
		)

		with self.assertRaises(IntegrityError):
			with transaction.atomic():
				MembershipApplication.objects.create(
					student=self.user,
					membership_type='MONTHLY',
					status='SA_REVIEW',
				)


class MembershipVerificationTests(TestCase):
	def setUp(self):
		self.user = User.objects.create_user(
			username='verification-owner',
			email='student@student.aiu.edu.my',
			password='test-password',
		)
		StudentProfile.objects.create(
			user=self.user,
			full_name='Private Student Name',
			student_id='AIU123456',
		)
		application = MembershipApplication.objects.create(
			student=self.user,
			membership_type='MONTHLY',
			status='APPROVED',
		)
		start_date = timezone.localdate()
		end_date = start_date + timedelta(days=30)
		self.membership = Membership.objects.create(
			application=application,
			membership_number='GYM-VERIFY-001',
			start_date=start_date,
			end_date=end_date,
			status='ACTIVE',
		)

	def test_valid_token_verifies_membership_without_student_identity(self):
		response = self.client.get(
			reverse('membership_verification', args=[self.membership.verification_token])
		)

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, self.membership.membership_number)
		self.assertContains(response, 'Monthly')
		self.assertContains(response, 'Active')
		self.assertNotContains(response, 'Private Student Name')
		self.assertNotContains(response, 'AIU123456')

	def test_invalid_token_returns_not_found(self):
		response = self.client.get(reverse('membership_verification', args=[uuid.uuid4()]))

		self.assertEqual(response.status_code, 404)

	def test_numeric_primary_key_cannot_verify_membership(self):
		response = self.client.get(
			reverse('membership_verification', args=[str(self.membership.pk)])
		)

		self.assertEqual(response.status_code, 404)


class MembershipExpiryTests(TestCase):
	def setUp(self):
		self.user = User.objects.create_user(
			username='expiry-owner',
			email='expiry@student.aiu.edu.my',
			password='test-password',
		)
		StudentProfile.objects.create(
			user=self.user,
			full_name='Expiry Test Student',
			student_id='AIU987654',
		)

	def create_membership(self, end_date):
		application = MembershipApplication.objects.create(
			student=self.user,
			membership_type='MONTHLY',
			status='APPROVED',
		)
		return Membership.objects.create(
			application=application,
			membership_number=f'GYM-EXP-{uuid.uuid4().hex[:8].upper()}',
			start_date=end_date - timedelta(days=30),
			end_date=end_date,
			status='ACTIVE',
		)

	def test_active_membership_before_end_date_remains_active(self):
		membership = self.create_membership(timezone.localdate() + timedelta(days=1))

		membership.refresh_expiry_status()
		membership.refresh_from_db()

		self.assertEqual(membership.status, 'ACTIVE')

	def test_membership_after_end_date_becomes_expired(self):
		membership = self.create_membership(timezone.localdate() - timedelta(days=1))

		membership.refresh_expiry_status()
		membership.refresh_from_db()

		self.assertEqual(membership.status, 'EXPIRED')

	def test_expire_memberships_command_updates_overdue_memberships(self):
		membership = self.create_membership(timezone.localdate() - timedelta(days=1))

		call_command('expire_memberships')
		membership.refresh_from_db()

		self.assertEqual(membership.status, 'EXPIRED')

	def test_expired_membership_cannot_download_pdf(self):
		self.create_membership(timezone.localdate() - timedelta(days=1))
		self.client.force_login(self.user)

		response = self.client.get(reverse('download_membership_card_pdf'))

		self.assertEqual(response.status_code, 404)

	def test_qr_verification_displays_expired_status(self):
		membership = self.create_membership(timezone.localdate() - timedelta(days=1))

		response = self.client.get(
			reverse('membership_verification', args=[membership.verification_token])
		)

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Expired')
		membership.refresh_from_db()
		self.assertEqual(membership.status, 'EXPIRED')

	def test_dashboard_does_not_show_active_card_for_expired_membership(self):
		self.create_membership(timezone.localdate() - timedelta(days=1))
		self.client.force_login(self.user)

		response = self.client.get(reverse('dashboard'))

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Membership Expired')
		self.assertNotContains(response, 'Download Membership Card PDF')


class EmailNotificationTests(TransactionTestCase):
	"""Test that email notifications are sent for these events:
	1. Finance rejection with reason
	2. Student Affairs rejection with reason
	3. Final membership approval
	"""

	def setUp(self):
		self.student = User.objects.create_user(
			username='student-notify',
			email='student@student.aiu.edu.my',
			password='test-password',
		)
		StudentProfile.objects.create(
			user=self.student,
			full_name='Notification Test Student',
			student_id='AIU111111',
		)
		# Create required groups (migrations don't run automatically in TransactionTestCase)
		self.finance_group, _ = Group.objects.get_or_create(name='Finance')
		self.student_affairs_group, _ = Group.objects.get_or_create(name='Student Affairs')
		self.finance_user = User.objects.create_user(
			username='finance-notify',
			email='finance@example.com',
			password='test-password',
		)
		self.finance_user.groups.add(self.finance_group)
		self.student_affairs_user = User.objects.create_user(
			username='sa-notify',
			email='studentaffairs@example.com',
			password='test-password',
		)
		self.student_affairs_user.groups.add(self.student_affairs_group)

	@patch('gym.services.notifications.send_mail')
	def test_no_email_sent_on_initial_application_submission(self, mock_send_mail):
		"""Application submission should NOT send email."""
		self.client.force_login(self.student)
		response = self.client.post(
			reverse('apply_membership'),
			{'membership_type': 'MONTHLY'},
		)

		# Verify redirect to application_status
		self.assertEqual(response.status_code, 302)

		# Verify NO email was sent
		mock_send_mail.assert_not_called()

	@patch('gym.services.notifications.send_mail')
	def test_no_email_sent_on_payment_submission(self, mock_send_mail):
		"""Payment submission should NOT send email."""
		application = MembershipApplication.objects.create(
			student=self.student,
			membership_type='MONTHLY',
			status='PENDING_PAYMENT',
		)

		self.client.force_login(self.student)
		response = self.client.post(
         reverse('make_payment'),
    {'payment_method': 'CARD', 'receipt': create_test_receipt()},
        )
		# Verify redirect to payment_status
		self.assertEqual(response.status_code, 302)

		# Verify NO email was sent
		mock_send_mail.assert_not_called()

	@patch('gym.services.notifications.send_mail')
	def test_no_email_sent_on_finance_approval(self, mock_send_mail):
		"""Finance approving payment should NOT send email."""
		application = MembershipApplication.objects.create(
			student=self.student,
			membership_type='MONTHLY',
			status='PENDING_PAYMENT',
		)
		payment = Payment.objects.create(
			application=application,
			amount='10.00',
			payment_method='CARD',
			transaction_reference='PAY-TEST001',
			status='PENDING',
		)

		self.client.force_login(self.finance_user)
		response = self.client.post(
			reverse('finance_payment_action', args=[payment.id, 'approve']),
		)

		# Verify redirect
		self.assertEqual(response.status_code, 302)

		# Verify NO email was sent
		mock_send_mail.assert_not_called()

	@patch('gym.services.notifications.send_mail')
	def test_finance_rejection_sends_email_with_reason(self, mock_send_mail):
		"""Finance rejecting payment should send email to student with reason."""
		mock_send_mail.return_value = 1

		application = MembershipApplication.objects.create(
			student=self.student,
			membership_type='MONTHLY',
			status='PENDING_PAYMENT',
		)
		payment = Payment.objects.create(
			application=application,
			amount='10.00',
			payment_method='CARD',
			transaction_reference='PAY-TEST002',
			status='PENDING',
		)

		rejection_reason = 'Transaction reference not found in bank system'
		self.client.force_login(self.finance_user)
		response = self.client.post(
			reverse('finance_payment_action', args=[payment.id, 'reject']),
			{'rejection_reason': rejection_reason},
		)

		# Verify redirect
		self.assertEqual(response.status_code, 302)

		# Verify email was sent to student with reason
		mock_send_mail.assert_called_once()
		call_args = mock_send_mail.call_args
		self.assertEqual(call_args[1]['recipient_list'], [self.student.email])
		self.assertIn('not approved', call_args[1]['subject'].lower())
		self.assertIn(rejection_reason, call_args[1]['message'])

	@patch('gym.services.notifications.send_mail')
	def test_student_affairs_rejection_sends_email_with_reason(self, mock_send_mail):
		"""Student Affairs rejecting membership should send email to student with reason."""
		mock_send_mail.return_value = 1

		application = MembershipApplication.objects.create(
			student=self.student,
			membership_type='MONTHLY',
			status='SA_REVIEW',
		)

		rejection_reason = 'Student ID does not match university records'
		self.client.force_login(self.student_affairs_user)
		response = self.client.post(
			reverse('student_affairs_application_action', args=[application.id, 'reject']),
			{'rejection_reason': rejection_reason},
		)

		# Verify redirect
		self.assertEqual(response.status_code, 302)

		# Verify email was sent to student with reason
		mock_send_mail.assert_called_once()
		call_args = mock_send_mail.call_args
		self.assertEqual(call_args[1]['recipient_list'], [self.student.email])
		self.assertIn('correction required', call_args[1]['subject'].lower())
		self.assertIn(rejection_reason, call_args[1]['message'])

	@patch('gym.services.notifications.send_mail')
	def test_membership_approval_sends_email_with_details(self, mock_send_mail):
		"""Student Affairs approving membership should send email to student with card info."""
		mock_send_mail.return_value = 1

		application = MembershipApplication.objects.create(
			student=self.student,
			membership_type='MONTHLY',
			status='SA_REVIEW',
		)
		# Create an approved payment so the application can proceed
		Payment.objects.create(
			application=application,
			amount='10.00',
			payment_method='CARD',
			transaction_reference='PAY-TEST003',
			status='APPROVED',
		)

		self.client.force_login(self.student_affairs_user)
		response = self.client.post(
			reverse('student_affairs_application_action', args=[application.id, 'approve']),
		)

		# Verify redirect
		self.assertEqual(response.status_code, 302)

		# Verify email was sent to student
		mock_send_mail.assert_called_once()
		call_args = mock_send_mail.call_args
		self.assertEqual(call_args[1]['recipient_list'], [self.student.email])
		self.assertIn('membership approved', call_args[1]['subject'].lower())
		message = call_args[1]['message']
		self.assertIn('membership number', message.lower())
		self.assertIn('start date', message.lower())
		self.assertIn('end date', message.lower())

	@patch('gym.services.notifications.send_mail')
	def test_membership_approval_with_pending_payment_fails_safely(self, mock_send_mail):
		application = MembershipApplication.objects.create(
			student=self.student,
			membership_type='MONTHLY',
			status='SA_REVIEW',
		)
		Payment.objects.create(
			application=application,
			amount='10.00',
			payment_method='CARD',
			transaction_reference='PAY-TEST004',
			status='PENDING',
		)

		self.client.force_login(self.student_affairs_user)
		response = self.client.post(
			reverse('student_affairs_application_action', args=[application.id, 'approve']),
		)

		self.assertEqual(response.status_code, 302)
		application.refresh_from_db()
		self.assertEqual(application.status, 'SA_REVIEW')
		self.assertFalse(Membership.objects.filter(application=application).exists())
		mock_send_mail.assert_not_called()

	@patch('gym.services.notifications.send_mail')
	def test_membership_approval_without_payment_fails_safely(self, mock_send_mail):
		application = MembershipApplication.objects.create(
			student=self.student,
			membership_type='MONTHLY',
			status='SA_REVIEW',
		)

		self.client.force_login(self.student_affairs_user)
		response = self.client.post(
			reverse('student_affairs_application_action', args=[application.id, 'approve']),
		)

		self.assertEqual(response.status_code, 302)
		application.refresh_from_db()
		self.assertEqual(application.status, 'SA_REVIEW')
		self.assertFalse(Membership.objects.filter(application=application).exists())
		mock_send_mail.assert_not_called()
