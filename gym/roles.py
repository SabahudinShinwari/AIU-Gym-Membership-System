from functools import wraps
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.utils.functional import SimpleLazyObject
from .models import GymSettings, StudentProfile


def portal_roles(user):
    authenticated = user.is_authenticated and user.is_active
    names = set(user.groups.values_list('name', flat=True)) if authenticated else set()
    admin = authenticated and user.is_superuser
    finance = authenticated and (admin or 'Finance' in names)
    affairs = authenticated and (admin or 'Student Affairs' in names)
    student = (authenticated and not user.is_staff and not finance and not affairs
               and StudentProfile.objects.filter(user=user).exists())
    return {'portal_admin': admin, 'portal_finance': finance,
            'portal_affairs': affairs, 'portal_student': student}


def portal_destination(user):
    roles = portal_roles(user)
    if roles['portal_admin']:
        return 'manage_home'
    if roles['portal_finance']:
        return 'finance_dashboard'
    if roles['portal_affairs']:
        return 'student_affairs_dashboard'
    return 'dashboard'


def portal_context(request):
    context = portal_roles(request.user)
    context['gym_settings'] = SimpleLazyObject(GymSettings.load)
    return context


def student_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if not portal_roles(request.user)['portal_student']:
            return HttpResponseForbidden('This page is for registered students only.')
        return view(request, *args, **kwargs)
    return wrapped


def admin_required(view):
    """Only the gym administrator (a superuser) may open the Admin Dashboard."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if not portal_roles(request.user)['portal_admin']:
            return HttpResponseForbidden('This page is for the gym administrator only.')
        return view(request, *args, **kwargs)
    return wrapped
