from datetime import timedelta
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from .models import Membership, MembershipApplication, Payment, StudentProfile


@override_settings(REQUIRE_RECEIPT=True)
class Version30Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = User.objects.create_user(username='v30-student', password='Test-password-30!')
        StudentProfile.objects.create(user=cls.student, full_name='Demo Student', student_id='AIU300001')
        cls.application = MembershipApplication.objects.create(student=cls.student, membership_type='MONTHLY', status='PENDING_PAYMENT')

    def setUp(self):
        self.client.force_login(self.student)

    def test_first_payment_button(self):
        response = self.client.get(reverse('application_status'))
        self.assertContains(response, 'payment-next-v3')
        self.assertContains(response, 'Proceed to Payment')

    def test_rejected_payment_button(self):
        self.application.status = 'FINANCE_REJECTED'
        self.application.save(update_fields=['status'])
        Payment.objects.create(application=self.application, amount='10.00', payment_method='CARD', status='REJECTED', transaction_reference='PAY-V30')
        response = self.client.get(reverse('application_status'))
        self.assertContains(response, 'Resubmit Payment')

    def test_active_membership_notice_and_assistant(self):
        self.application.status = 'APPROVED'
        self.application.save(update_fields=['status'])
        Payment.objects.create(application=self.application, amount='10.00', payment_method='CARD', status='APPROVED', transaction_reference='PAY-V30')
        today = timezone.localdate()
        Membership.objects.create(application=self.application, membership_number='GYM-V30', start_date=today, end_date=today+timedelta(days=30), status='ACTIVE')
        self.assertContains(self.client.get(reverse('payment_status')), 'Your digital membership card is ready.')
        response = self.client.get(reverse('assistant_status'))
        self.assertIn('Membership: Active', response.json()['answer'])
        self.assertEqual(response['Cache-Control'], 'private, no-store')
        self.assertContains(self.client.get(reverse('dashboard')), 'AIU Gym Membership Card')
