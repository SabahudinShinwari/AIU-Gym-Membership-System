from datetime import timedelta
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from .models import Membership, MembershipApplication, Payment, StudentProfile
from .tests import create_test_receipt


@override_settings(REQUIRE_RECEIPT=True, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class Version22Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = User.objects.create_user(username='v22-student', password='Test-password-22!')
        StudentProfile.objects.create(user=cls.student, full_name='Original Student', student_id='AIU220001')
        cls.other = User.objects.create_user(username='v22-other', password='Test-password-22!')
        StudentProfile.objects.create(user=cls.other, full_name='Other Student', student_id='AIU220002')
        cls.finance = User.objects.create_user(username='v22-finance', password='Test-password-22!')
        cls.finance.groups.add(Group.objects.get_or_create(name='Finance')[0])
        cls.affairs = User.objects.create_user(username='v22-affairs', password='Test-password-22!')
        cls.affairs.groups.add(Group.objects.get_or_create(name='Student Affairs')[0])
        cls.admin = User.objects.create_superuser(username='v22-admin', password='Test-password-22!')

    def create_application(self, status='PENDING_PAYMENT'):
        return MembershipApplication.objects.create(student=self.student, membership_type='MONTHLY', status=status)

    def create_payment(self, application, status='APPROVED'):
        return Payment.objects.create(application=application, amount='10.00', payment_method='CARD',
            status=status, transaction_reference='PAY-V22', receipt=b'test-receipt', receipt_type='image/png')

    def test_login_redirects_by_role(self):
        for user, target in ((self.student, 'dashboard'), (self.finance, 'finance_dashboard'),
                             (self.affairs, 'student_affairs_dashboard'), (self.admin, 'admin:index')):
            with self.subTest(user=user.username):
                self.client.logout()
                response = self.client.post(reverse('login'), {'username': user.username, 'password': 'Test-password-22!'})
                self.assertRedirects(response, reverse(target), fetch_redirect_response=False)

    def test_staff_cannot_access_student_pages_or_submit_forms(self):
        for user, destination in ((self.finance, 'finance_dashboard'), (self.affairs, 'student_affairs_dashboard'), (self.admin, 'admin:index')):
            self.client.force_login(user)
            self.assertRedirects(self.client.get(reverse('dashboard')), reverse(destination), fetch_redirect_response=False)
            for url in ('apply_membership', 'edit_membership_application', 'application_status', 'make_payment',
                        'payment_status', 'membership_details', 'download_membership_card_pdf'):
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(self.client.get(reverse(url)).status_code, 403)
                    self.assertEqual(self.client.post(reverse(url), {'membership_type': 'MONTHLY'}).status_code, 403)
        self.assertFalse(MembershipApplication.objects.exists())

    def test_wrong_roles_cannot_change_staff_decisions(self):
        app = self.create_application('SA_REVIEW')
        payment = self.create_payment(app, 'PENDING')
        for user in (self.student, self.affairs):
            self.client.force_login(user)
            response = self.client.post(reverse('finance_payment_action', args=[payment.pk, 'approve']))
            self.assertEqual(response.status_code, 302)
        for user in (self.student, self.finance):
            self.client.force_login(user)
            response = self.client.post(reverse('student_affairs_application_action', args=[app.pk, 'reject']), {'rejection_reason': 'Unauthorized'})
            self.assertEqual(response.status_code, 302)
        app.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(app.status, 'SA_REVIEW')
        self.assertEqual(payment.status, 'PENDING')
        self.assertFalse(Membership.objects.exists())

    def test_receipt_access_is_private(self):
        payment = self.create_payment(self.create_application())
        url = reverse('receipt_download', args=[payment.pk])
        for user in (self.other, self.affairs):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 404)
        for user in (self.student, self.finance, self.admin):
            self.client.force_login(user)
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, b'test-receipt')
            self.assertIn('attachment', response['Content-Disposition'])
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_receipt_is_required_and_invalid_receipt_is_rejected(self):
        app = self.create_application()
        self.client.force_login(self.student)
        url = reverse('make_payment')
        self.assertEqual(self.client.post(url, {'payment_method': 'CARD'}).status_code, 200)
        self.assertFalse(Payment.objects.filter(application=app).exists())
        invalid = SimpleUploadedFile('fake.png', b'not an image', content_type='image/png')
        self.assertEqual(self.client.post(url, {'payment_method': 'CARD', 'receipt': invalid}).status_code, 200)
        self.assertFalse(Payment.objects.filter(application=app).exists())
        self.assertRedirects(self.client.post(url, {'payment_method': 'CARD', 'receipt': create_test_receipt()}), reverse('payment_status'), fetch_redirect_response=False)
        self.assertTrue(Payment.objects.get(application=app).receipt)

    def test_resubmission_updates_payment_timestamp(self):
        app = self.create_application('FINANCE_REJECTED')
        payment = self.create_payment(app, 'REJECTED')
        old_date = timezone.now() - timedelta(days=2)
        Payment.objects.filter(pk=payment.pk).update(payment_date=old_date)
        self.client.force_login(self.student)
        response = self.client.post(reverse('make_payment'), {'payment_method': 'CARD', 'receipt': create_test_receipt()})
        self.assertEqual(response.status_code, 302)
        payment.refresh_from_db()
        self.assertGreater(payment.payment_date, old_date)
        self.assertNotEqual(payment.transaction_reference, 'PAY-V22')
        self.assertEqual(payment.status, 'PENDING')
        self.assertEqual(Payment.objects.filter(application=app).count(), 1)

    def test_changed_identity_is_saved_only_after_approval(self):
        app = self.create_application('STUDENT_CORRECTION_REQUIRED')
        app.rejection_reason = 'Correct name and ID'
        app.save(update_fields=['rejection_reason'])
        payment = self.create_payment(app)
        self.client.force_login(self.student)
        response = self.client.post(reverse('edit_membership_application'), {
            'membership_type': 'MONTHLY', 'full_name': 'Updated Student', 'student_id': 'AIU220003'})
        self.assertEqual(response.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.status, 'SA_REVIEW')
        self.assertIsNone(app.rejection_reason)
        self.assertEqual(StudentProfile.objects.get(user=self.student).student_id, 'AIU220001')
        self.client.force_login(self.affairs)
        response = self.client.post(reverse('student_affairs_application_action', args=[app.pk, 'approve']))
        self.assertEqual(response.status_code, 302)
        app.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(app.status, 'APPROVED')
        self.assertEqual(payment.status, 'APPROVED')
        self.assertEqual(payment.transaction_reference, 'PAY-V22')
        profile = StudentProfile.objects.get(user=self.student)
        self.assertEqual(profile.full_name, 'Updated Student')
        self.assertEqual(profile.student_id, 'AIU220003')
        self.assertEqual(Membership.objects.get(application=app).status, 'ACTIVE')
