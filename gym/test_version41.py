import re

from django.db import IntegrityError, transaction
from django.urls import reverse

from .models import ActivityLog, PasswordRequest
from .test_version40 import PASSWORD, Version40Base


class ForgotPasswordTests(Version40Base):
    def ask(self, text):
        self.client.logout()
        return self.client.post(reverse('forgot_password'), {'login': text}, follow=True)

    def test_full_way_from_request_to_new_login(self):
        self.assertContains(self.client.get(reverse('login')), reverse('forgot_password'))
        self.assertContains(self.ask(' aiu400001 '), 'What to do next')
        self.ask('V40-Student')
        self.assertEqual(PasswordRequest.objects.count(), 1)
        self.student.refresh_from_db()
        self.assertTrue(self.student.check_password(PASSWORD))  # a request alone changes nothing
        self.client.force_login(self.admin)
        page = self.client.get(reverse('manage_home'))
        self.assertContains(page, 'Forgot password')
        self.assertContains(page, 'AIU400001')
        answer = self.client.post(reverse('manage_account_password', args=[self.student.pk]))
        password = re.search(r'<dt>Password</dt><dd>([^<]+)</dd>', answer.content.decode()).group(1)
        self.assertFalse(PasswordRequest.objects.exists())
        self.assertNotContains(self.client.get(reverse('manage_home')), 'Give new password')
        self.client.logout()
        self.assertRedirects(self.client.post(
            reverse('login'), {'username': 'v40-student', 'password': password}), reverse('dashboard'))

    def test_the_answer_never_shows_if_an_account_exists(self):
        real, fake = self.ask('AIU400001'), self.ask('AIU999999')
        self.assertEqual(real.redirect_chain, fake.redirect_chain)
        self.assertEqual(real.content, fake.content)
        self.assertEqual(PasswordRequest.objects.count(), 1)

    def test_blocked_account_and_empty_form(self):
        self.student.is_active = False
        self.student.save()
        self.ask('AIU400001')
        self.assertEqual(self.ask('').status_code, 200)
        self.assertFalse(PasswordRequest.objects.exists())

    def test_staff_can_ask_and_admin_can_remove(self):
        self.ask('v40-finance')
        self.ask('v40-admin')
        remove = reverse('manage_password_request_remove', args=[self.finance.pk])
        for user in (self.student, self.finance, self.affairs):
            self.client.force_login(user)
            self.assertEqual(self.client.post(remove).status_code, 403)
        self.client.force_login(self.admin)
        page = self.client.get(reverse('manage_home'))
        self.assertContains(page, 'Staff, username v40-finance')
        self.assertContains(page, 'This is your own account.')
        self.assertEqual(self.client.get(remove).status_code, 405)
        self.client.post(remove)
        self.client.post(remove)
        self.finance.refresh_from_db()
        self.assertTrue(self.finance.check_password(PASSWORD))
        self.assertEqual(ActivityLog.objects.filter(text__startswith='Removed the password').count(), 1)

    def test_one_open_request_for_each_person(self):
        PasswordRequest.objects.create(user=self.student)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PasswordRequest.objects.create(user=self.student)
