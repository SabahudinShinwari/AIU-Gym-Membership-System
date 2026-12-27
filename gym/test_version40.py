import re
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core import mail
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (
    ActivityLog, GymSettings, Membership, MembershipApplication, Payment, StudentProfile,
)
from .tests import create_test_receipt

PASSWORD = 'Test-password-40!'


@override_settings(REQUIRE_RECEIPT=True, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class Version40Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser('v40-admin', password=PASSWORD)
        cls.finance = User.objects.create_user('v40-finance', password=PASSWORD)
        cls.finance.groups.add(Group.objects.get_or_create(name='Finance')[0])
        cls.affairs = User.objects.create_user('v40-affairs', password=PASSWORD)
        cls.affairs.groups.add(Group.objects.get_or_create(name='Student Affairs')[0])
        cls.student = User.objects.create_user(
            'v40-student', email='one@student.aiu.edu.my', password=PASSWORD, first_name='Student One')
        StudentProfile.objects.create(user=cls.student, full_name='Student One', student_id='AIU400001')

    def application(self, status='PENDING_PAYMENT', student=None):
        return MembershipApplication.objects.create(
            student=student or self.student, membership_type='MONTHLY', status=status)

    def payment(self, application, status='APPROVED'):
        return Payment.objects.create(
            application=application, amount='10.00', payment_method='CARD', status=status,
            transaction_reference=f'PAY-{application.pk}', receipt=create_test_receipt().read(),
            receipt_type='image/png')

    def membership(self, days=20, status='ACTIVE'):
        application = self.application('APPROVED')
        self.payment(application)
        today = timezone.localdate()
        return Membership.objects.create(
            application=application, membership_number=f'GYM-40-{application.pk}', status=status,
            start_date=today - timedelta(days=10), end_date=today + timedelta(days=days))


class AccessTests(Version40Base):
    def test_only_the_admin_can_open_any_dashboard_page(self):
        application = self.application()
        self.payment(application, 'PENDING')
        pages = [reverse(f'manage_{name}') for name in (
            'home', 'applications', 'students', 'student_add', 'memberships', 'payments',
            'payments_export', 'staff', 'staff_add', 'settings', 'activity')]
        pages += [
            reverse('manage_application', args=[application.pk]),
            reverse('manage_student', args=[self.student.pk]),
            reverse('manage_student_delete', args=[self.student.pk]),
            reverse('manage_staff_edit', args=[self.finance.pk]),
        ]
        for url in pages:
            self.client.logout()
            self.assertRedirects(self.client.get(url), reverse('login'), fetch_redirect_response=False)
            for user in (self.student, self.finance, self.affairs):
                self.client.force_login(user)
                self.assertEqual(self.client.get(url).status_code, 403, (url, user.username))
            self.client.force_login(self.admin)
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_others_cannot_send_admin_actions(self):
        member = self.membership()
        for user in (self.student, self.finance, self.affairs):
            self.client.force_login(user)
            for url in (
                reverse('manage_account_password', args=[self.admin.pk]),
                reverse('manage_account_toggle', args=[self.admin.pk]),
                reverse('manage_student_delete', args=[self.student.pk]),
                reverse('manage_membership_action', args=[member.pk, 'cancel']),
                reverse('manage_settings'),
                reverse('manage_staff_edit', args=[self.finance.pk]),
            ):
                self.assertEqual(self.client.post(url, {'role': 'admin'}).status_code, 403)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active and self.admin.check_password(PASSWORD))
        member.refresh_from_db()
        self.assertEqual(member.status, 'ACTIVE')

    def test_actions_need_a_button_press_not_a_link(self):
        self.client.force_login(self.admin)
        for name, args in (('account_password', [self.student.pk]), ('account_toggle', [self.student.pk]),
                           ('membership_action', [self.membership().pk, 'cancel'])):
            self.assertEqual(self.client.get(reverse(f'manage_{name}', args=args)).status_code, 405)


class AdminWorkTests(Version40Base):
    def setUp(self):
        self.client.force_login(self.admin)

    def test_admin_completes_an_application_without_leaving_the_dashboard(self):
        application = self.application()
        payment = self.payment(application, 'PENDING')
        page = reverse('manage_application', args=[application.pk])
        self.assertContains(self.client.get(reverse('manage_home')), 'Check the payment')
        self.assertContains(self.client.get(page), 'Approve payment')
        self.assertRedirects(self.client.post(
            reverse('finance_payment_action', args=[payment.pk, 'approve']), {'next': page}), page)
        self.assertContains(self.client.get(page), 'Approve and create card')
        self.assertRedirects(self.client.post(
            reverse('student_affairs_application_action', args=[application.pk, 'approve']), {'next': page}), page)
        self.assertContains(self.client.get(page), 'The student has a membership card.')
        self.assertEqual(ActivityLog.objects.filter(student=self.student, actor=self.admin).count(), 2)

    def test_every_stage_has_a_page(self):
        application = self.application()
        self.payment(application)
        for status, _ in MembershipApplication.STATUS_CHOICES:
            MembershipApplication.objects.filter(pk=application.pk).update(status=status)
            for url in (reverse('manage_application', args=[application.pk]),
                        reverse('manage_applications') + '?show=all', reverse('manage_students'),
                        reverse('manage_student', args=[self.student.pk]), reverse('manage_home')):
                self.assertEqual(self.client.get(url).status_code, 200, (status, url))

    def test_next_never_leaves_the_site(self):
        payment = self.payment(self.application(), 'PENDING')
        response = self.client.post(
            reverse('finance_payment_action', args=[payment.pk, 'approve']), {'next': 'https://evil.example/'})
        self.assertRedirects(response, reverse('finance_payment_detail', args=[payment.pk]))

    def test_admin_can_finish_a_correction_for_the_student(self):
        application = self.application('STUDENT_CORRECTION_REQUIRED')
        self.payment(application)
        self.client.post(reverse('manage_student', args=[self.student.pk]), {
            'full_name': 'Fixed Name', 'student_id': 'AIU400009', 'email': 'one@student.aiu.edu.my'})
        self.client.post(reverse('manage_application_move_on', args=[application.pk]))
        self.client.post(reverse('student_affairs_application_action', args=[application.pk, 'approve']))
        self.assertEqual(StudentProfile.objects.get(user=self.student).full_name, 'Fixed Name')
        self.assertTrue(Membership.objects.filter(application=application, status='ACTIVE').exists())

    def test_move_on_needs_an_approved_payment(self):
        application = self.application('FINANCE_REVIEW')
        self.client.post(reverse('manage_application_move_on', args=[application.pk]))
        application.refresh_from_db()
        self.assertEqual(application.status, 'FINANCE_REVIEW')

    def test_add_student_and_log_in_with_the_shown_password(self):
        response = self.client.post(reverse('manage_student_add'), {
            'full_name': 'New Person', 'student_id': 'aiu400077', 'email': 'New@student.aiu.edu.my', 'username': 'newperson'})
        self.assertContains(response, 'shown only once')
        self.assertIn('no-store', response['Cache-Control'])
        password = re.search(r'<dt>Password</dt><dd>([^<]+)</dd>', response.content.decode()).group(1)
        self.client.logout()
        self.assertRedirects(
            self.client.post(reverse('login'), {'username': 'newperson', 'password': password}), reverse('dashboard'))

    def test_student_details_must_be_unique(self):
        other = User.objects.create_user('v40-other', email='two@student.aiu.edu.my')
        StudentProfile.objects.create(user=other, full_name='Two', student_id='AIU400002')
        response = self.client.post(reverse('manage_student', args=[self.student.pk]), {
            'full_name': 'One', 'student_id': 'AIU400002', 'email': 'TWO@student.aiu.edu.my'})
        self.assertContains(response, 'This Student ID is already registered.')
        self.assertContains(response, 'This email is already registered.')

    def test_new_password_block_and_unblock(self):
        response = self.client.post(reverse('manage_account_password', args=[self.student.pk]))
        self.assertContains(response, 'v40-student')
        self.student.refresh_from_db()
        self.assertFalse(self.student.check_password(PASSWORD))
        for expected in (False, True):
            self.client.post(reverse('manage_account_toggle', args=[self.student.pk]))
            self.student.refresh_from_db()
            self.assertEqual(self.student.is_active, expected)

    def test_admin_cannot_block_or_demote_self(self):
        self.client.post(reverse('manage_account_toggle', args=[self.admin.pk]))
        self.client.post(reverse('manage_staff_edit', args=[self.admin.pk]), {'full_name': 'X', 'role': 'finance'})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active and self.admin.is_superuser)

    def test_delete_student_needs_the_student_id(self):
        self.membership()
        url = reverse('manage_student_delete', args=[self.student.pk])
        self.client.post(url, {'confirm': 'yes'})
        self.assertTrue(User.objects.filter(pk=self.student.pk).exists())
        self.client.post(url, {'confirm': 'AIU400001'})
        self.assertFalse(User.objects.filter(pk=self.student.pk).exists())
        self.assertFalse(Payment.objects.exists())
        self.assertContains(self.client.get(reverse('manage_activity')), 'Deleted the student account')

    def test_membership_buttons(self):
        member = self.membership(days=-1)
        self.assertContains(self.client.get(reverse('manage_memberships') + '?show=expired'), member.membership_number)
        act = lambda action, **data: (self.client.post(
            reverse('manage_membership_action', args=[member.pk, action]), data), member.refresh_from_db())
        act('extend')
        self.assertEqual(member.status, 'ACTIVE')
        self.assertGreater(member.end_date, timezone.localdate() + timedelta(days=26))
        act('cancel')
        self.assertEqual(member.status, 'CANCELLED')
        act('extend')
        self.assertEqual(member.status, 'CANCELLED')
        act('restore')
        self.assertEqual(member.status, 'ACTIVE')
        act('date', end_date='not-a-date')
        self.assertEqual(member.status, 'ACTIVE')
        new_date = timezone.localdate() + timedelta(days=3)
        act('date', end_date=new_date.isoformat())
        self.assertEqual(member.end_date, new_date)
        act('unknown')
        self.assertEqual(member.status, 'ACTIVE')

    def test_staff_roles(self):
        self.client.post(reverse('manage_staff_add'), {
            'full_name': 'Money Person', 'username': 'money', 'email': '', 'role': 'finance'})
        person = User.objects.get(username='money')
        self.assertEqual([g.name for g in person.groups.all()], ['Finance'])
        self.assertFalse(person.is_staff or person.is_superuser)
        self.client.post(reverse('manage_staff_edit', args=[person.pk]), {'full_name': 'Money Person', 'role': 'affairs'})
        self.assertEqual([g.name for g in person.groups.all()], ['Student Affairs'])
        self.client.post(reverse('manage_staff_edit', args=[person.pk]), {'full_name': 'Money Person', 'role': 'admin'})
        person.refresh_from_db()
        self.assertTrue(person.is_superuser)
        self.assertFalse(person.groups.exists())
        self.assertContains(self.client.get(reverse('manage_staff')), 'Money Person')

    def test_payment_download_is_safe_for_spreadsheets(self):
        StudentProfile.objects.filter(user=self.student).update(full_name='=1+1')
        self.payment(self.application())
        text = self.client.get(reverse('manage_payments_export')).content.decode('utf-8-sig')
        self.assertIn("'=1+1", text)
        self.assertIn('AIU400001', text)

    def test_search_and_pages(self):
        for n in range(25):
            user = User.objects.create_user(f'many{n}', email=f'many{n}@student.aiu.edu.my')
            StudentProfile.objects.create(user=user, full_name=f'Many {n:02}', student_id=f'AIU7{n:03}')
        self.assertContains(self.client.get(reverse('manage_students')), 'Page 1 of 2')
        self.assertContains(self.client.get(reverse('manage_students') + '?q=many&page=2'), 'Many 24')
        self.assertContains(self.client.get(reverse('manage_students') + '?q=AIU7003'), 'Many 03')
        self.assertContains(self.client.get(reverse('manage_students') + '?q=zzz'), 'No student matches')


class SettingsTests(Version40Base):
    def save(self, **data):
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(reverse('manage_settings'), data), reverse('manage_settings'))

    def test_fee_message_and_closing(self):
        self.save(monthly_fee='15.50', applications_open='on', announcement='Closed on Friday')
        application = self.application()
        self.client.force_login(self.student)
        self.assertContains(self.client.get(reverse('dashboard')), 'Closed on Friday')
        self.assertContains(self.client.get(reverse('make_payment')), 'RM 15.50')
        self.client.post(reverse('make_payment'), {'payment_method': 'CARD', 'receipt': create_test_receipt()})
        self.assertEqual(application.payment.amount, Decimal('15.50'))
        application.delete()
        self.save(monthly_fee='15.50', announcement='')
        self.client.force_login(self.student)
        response = self.client.post(reverse('apply_membership'), {'membership_type': 'MONTHLY'})
        self.assertContains(response, 'applications are closed')
        self.assertFalse(MembershipApplication.objects.exists())
        self.assertEqual(GymSettings.objects.count(), 1)

    def test_fee_cannot_be_zero(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse('manage_settings'), {'monthly_fee': '0'}).status_code, 200)
        self.assertEqual(GymSettings.load().monthly_fee, Decimal('10.00'))


class RenewalTests(Version40Base):
    def test_expired_member_can_renew_and_get_a_new_card(self):
        old = self.membership(days=-1)
        self.client.force_login(self.student)
        self.assertContains(self.client.get(reverse('dashboard')), 'Renew Membership')
        self.assertContains(self.client.get(reverse('apply_membership')), 'Renew Your Gym Membership')
        self.client.post(reverse('apply_membership'), {'membership_type': 'MONTHLY'})
        old.application.refresh_from_db()
        self.assertEqual(old.application.status, 'ENDED')
        self.assertContains(self.client.get(reverse('membership_details')), 'previous card')
        self.client.post(reverse('make_payment'), {'payment_method': 'CARD', 'receipt': create_test_receipt()})
        new = MembershipApplication.objects.get(student=self.student, status='PENDING_PAYMENT')
        self.client.force_login(self.finance)
        self.client.post(reverse('finance_payment_action', args=[new.payment.pk, 'approve']))
        self.client.force_login(self.affairs)
        self.client.post(reverse('student_affairs_application_action', args=[new.pk, 'approve']))
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse('download_membership_card_pdf')).status_code, 200)
        self.assertContains(self.client.get(reverse('membership_details')), new.membership.membership_number)
        verify = reverse('membership_verification', args=[old.verification_token])
        self.assertContains(self.client.get(verify), 'Expired')

    def test_active_member_cannot_apply_again(self):
        self.membership()
        self.client.force_login(self.student)
        self.client.post(reverse('apply_membership'), {'membership_type': 'MONTHLY'})
        self.assertEqual(MembershipApplication.objects.count(), 1)

    def test_database_still_allows_only_one_open_application(self):
        self.application('ENDED')
        self.application('REJECTED')
        self.application()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.application('APPROVED')


class EmailAndAccountTests(Version40Base):
    def test_correction_email_comes_only_when_the_student_can_edit(self):
        application = self.application('SA_REVIEW')
        self.payment(application)
        self.client.force_login(self.affairs)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('student_affairs_application_action', args=[application.pk, 'reject']),
                             {'rejection_reason': 'Wrong ID'})
        self.assertIn('You do not need to do anything now', mail.outbox[-1].body)
        self.client.force_login(self.finance)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('finance_return_to_student', args=[application.pk]))
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn('correction required', mail.outbox[-1].subject)
        self.assertIn('Wrong ID', mail.outbox[-1].body)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse('edit_membership_application')).status_code, 200)

    def test_one_email_makes_only_one_account(self):
        response = self.client.post(reverse('register'), {
            'student_id': 'AIU400055', 'full_name': 'Copy', 'email': 'ONE@student.aiu.edu.my',
            'username': 'copy', 'password1': PASSWORD, 'password2': PASSWORD})
        self.assertContains(response, 'This email is already registered.')
        self.assertFalse(User.objects.filter(username='copy').exists())

    def test_everyone_can_change_their_own_password(self):
        self.client.force_login(self.student)
        response = self.client.post(reverse('password_change'), {
            'old_password': PASSWORD, 'new_password1': 'Another-pass-41!', 'new_password2': 'Another-pass-41!'})
        self.assertRedirects(response, reverse('password_change_done'))
        self.student.refresh_from_db()
        self.assertTrue(self.student.check_password('Another-pass-41!'))
