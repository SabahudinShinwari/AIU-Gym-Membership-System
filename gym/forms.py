import re

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import GymSettings, StudentProfile

STUDENT_EMAIL_DOMAIN = '@student.aiu.edu.my'


def check_student_id(value, user=None):
    student_id = value.strip().upper()
    if not re.fullmatch(r'AIU\d+', student_id):
        raise forms.ValidationError('Student ID must start with AIU followed by digits.')
    others = StudentProfile.objects.filter(student_id=student_id)
    if user:
        others = others.exclude(user=user)
    if others.exists():
        raise forms.ValidationError('This Student ID is already registered.')
    return student_id


def check_student_email(value, user=None):
    email = value.strip().lower()
    if not email.endswith(STUDENT_EMAIL_DOMAIN):
        raise forms.ValidationError(
            'Use your student email ending with @student.aiu.edu.my.'
        )
    others = User.objects.filter(email__iexact=email)
    if user:
        others = others.exclude(pk=user.pk)
    if others.exists():
        raise forms.ValidationError('This email is already registered.')
    return email


def check_full_name(value):
    full_name = ' '.join(value.split())
    if not full_name:
        raise forms.ValidationError('Full name is required.')
    return full_name


class StudentRegistrationForm(UserCreationForm):
    student_id = forms.CharField(max_length=30, required=True)
    full_name = forms.CharField(max_length=150, required=True)
    email = forms.EmailField(required=True)

    class Meta:
        model = User
        fields = ('student_id', 'full_name', 'email', 'username', 'password1', 'password2')

    def clean_student_id(self):
        return check_student_id(self.cleaned_data['student_id'])

    def clean_email(self):
        return check_student_email(self.cleaned_data['email'])

    def clean_full_name(self):
        return check_full_name(self.cleaned_data['full_name'])

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data['email']
        user.first_name = self.cleaned_data['full_name']
        if commit:
            user.save()
            StudentProfile.objects.create(
                user=user,
                student_id=self.cleaned_data['student_id'],
                full_name=self.cleaned_data['full_name'],
            )
        return user


class ForgotPasswordForm(forms.Form):
    login = forms.CharField(
        max_length=150, label='Student ID or username', help_text='Example: AIU123456',
        widget=forms.TextInput(attrs={'autofocus': True, 'autocomplete': 'username'}),
    )

    def find_user(self):
        """Return the active account, or None. Never tell the visitor which one it was."""
        text = self.cleaned_data['login'].strip()
        people = User.objects.filter(is_active=True)
        return (
            people.filter(student_profile__student_id__iexact=text).first()
            or people.filter(username=text).first()
            or people.filter(username__iexact=text).first()
        )


class _UsernameMixin:
    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('This username is already used. Choose another one.')
        return username


class AdminStudentForm(forms.Form):
    """Edit a student from the Admin Dashboard."""
    full_name = forms.CharField(max_length=150)
    student_id = forms.CharField(max_length=30, label='Student ID', help_text='Example: AIU123456')
    email = forms.EmailField(label='Student email', help_text='Ends with @student.aiu.edu.my')

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_full_name(self):
        return check_full_name(self.cleaned_data['full_name'])

    def clean_student_id(self):
        return check_student_id(self.cleaned_data['student_id'], self.user)

    def clean_email(self):
        return check_student_email(self.cleaned_data['email'], self.user)


class AdminNewStudentForm(_UsernameMixin, AdminStudentForm):
    username = forms.CharField(
        max_length=150, validators=User._meta.get_field('username').validators,
        help_text='The student uses this to log in. No spaces.',
    )


ROLE_FINANCE = 'finance'
ROLE_AFFAIRS = 'affairs'
ROLE_ADMIN = 'admin'
ROLE_NONE = 'none'
ROLE_CHOICES = [
    (ROLE_FINANCE, 'Finance: checks payments'),
    (ROLE_AFFAIRS, 'Student Affairs: gives the final approval'),
    (ROLE_ADMIN, 'Administrator: can do everything'),
]


class StaffForm(forms.Form):
    full_name = forms.CharField(max_length=150)
    email = forms.EmailField(required=False, help_text='Optional.')
    role = forms.ChoiceField(choices=ROLE_CHOICES, widget=forms.RadioSelect, label='What can this person do?')

    def clean_full_name(self):
        return check_full_name(self.cleaned_data['full_name'])


class NewStaffForm(_UsernameMixin, StaffForm):
    username = forms.CharField(
        max_length=150, validators=User._meta.get_field('username').validators,
        help_text='The person uses this to log in. No spaces.',
    )
    field_order = ['full_name', 'username', 'email', 'role']


class GymSettingsForm(forms.ModelForm):
    class Meta:
        model = GymSettings
        fields = ('monthly_fee', 'applications_open', 'announcement')
        labels = {
            'monthly_fee': 'Monthly fee (RM)',
            'applications_open': 'Students can apply for a membership',
            'announcement': 'Message to students',
        }
        help_texts = {
            'monthly_fee': 'New payments use this price. Old payments do not change.',
            'applications_open': 'Turn this off to stop new applications and renewals for a while.',
            'announcement': 'Students see this at the top of every page. Leave it empty to show nothing.',
        }
        widgets = {'announcement': forms.Textarea(attrs={'rows': 3, 'maxlength': 300})}
