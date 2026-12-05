import re

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import StudentProfile


class StudentRegistrationForm(UserCreationForm):
    student_id = forms.CharField(max_length=30, required=True)
    full_name = forms.CharField(max_length=150, required=True)
    email = forms.EmailField(required=True)

    class Meta:
        model = User
        fields = ('student_id', 'full_name', 'email', 'username', 'password1', 'password2')

    def clean_student_id(self):
        student_id = self.cleaned_data['student_id'].strip().upper()
        if not re.fullmatch(r'AIU\d+', student_id):
            raise forms.ValidationError('Student ID must start with AIU followed by digits.')
        if StudentProfile.objects.filter(student_id=student_id).exists():
            raise forms.ValidationError('This Student ID is already registered.')
        return student_id

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if not email.endswith('@student.aiu.edu.my'):
            raise forms.ValidationError(
                'Use your student email ending with @student.aiu.edu.my.'
            )
        return email

    def clean_full_name(self):
        full_name = ' '.join(self.cleaned_data['full_name'].split())
        if not full_name:
            raise forms.ValidationError('Full name is required.')
        return full_name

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
