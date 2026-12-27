"""The Admin Dashboard: every daily task as a page with buttons, no coding needed."""
import csv
import secrets
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.models import Group, User
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .forms import (
    ROLE_ADMIN, ROLE_AFFAIRS, ROLE_CHOICES, ROLE_FINANCE, ROLE_NONE,
    AdminNewStudentForm, AdminStudentForm, GymSettingsForm, NewStaffForm, StaffForm,
)
from .models import (
    ActivityLog, GymSettings, Membership, MembershipApplication, PasswordRequest, Payment,
    StudentProfile,
)
from .roles import admin_required
from .views import _add_one_month

PAGE_SIZE = 20
STAFF_GROUPS = {ROLE_FINANCE: 'Finance', ROLE_AFFAIRS: 'Student Affairs'}

CHECK_PAYMENT = Q(payment__status='PENDING', status='PENDING_PAYMENT')
FINAL_APPROVAL = Q(status='SA_REVIEW')
DECIDE_REJECTION = Q(status='SA_REJECTED_PENDING_FINANCE')
MOVE_ON = Q(status__in=['FINANCE_REVIEW', 'FINANCE_APPROVED'])
NEEDS_ADMIN = CHECK_PAYMENT | FINAL_APPROVAL | DECIDE_REJECTION | MOVE_ON
WAITING_STUDENT = (
    Q(status='PENDING_PAYMENT', payment__isnull=True)
    | Q(status__in=['FINANCE_REJECTED', 'STUDENT_CORRECTION_REQUIRED'])
)


def describe(application):
    """Return the stage in plain words: (key, short label, what happens next, badge colour)."""
    status = application.status
    payment = getattr(application, 'payment', None)
    if status == 'PENDING_PAYMENT':
        if payment and payment.status == 'PENDING':
            return ('payment', 'Check the payment', 'Look at the receipt, then approve or reject it.', 'pending')
        return ('wait_payment', 'Waiting for the student to pay', 'Nothing to do now. The student must send a receipt.', 'review')
    return {
        'FINANCE_REJECTED': ('wait_payment', 'Waiting for a new payment', 'Nothing to do now. The payment was rejected and the student must send a new receipt.', 'rejected'),
        'FINANCE_REVIEW': ('move_on', 'Payment approved, not sent on', 'Send it to final approval.', 'pending'),
        'FINANCE_APPROVED': ('move_on', 'Payment approved, not sent on', 'Send it to final approval.', 'pending'),
        'SA_REVIEW': ('final', 'Final approval needed', 'Check the student details. Approving creates the membership card.', 'pending'),
        'SA_REJECTED_PENDING_FINANCE': ('decide', 'Rejected: choose what happens next', 'Ask the student to correct the details, or check the application again.', 'rejected'),
        'STUDENT_CORRECTION_REQUIRED': ('wait_correction', 'Waiting for the student to correct details', 'Nothing to do now. The student must correct the details. No new payment is needed.', 'review'),
        'APPROVED': ('approved', 'Approved', 'The student has a membership card.', 'approved'),
        'REJECTED': ('closed', 'Rejected', 'This application is closed. The student can apply again.', 'rejected'),
        'ENDED': ('closed', 'Old membership', 'The student has renewed. This is the old record.', 'review'),
    }[status]


def _with_stage(applications):
    for application in applications:
        application.stage_key, application.stage, application.next_step, application.tone = describe(application)
    return applications


def _expire_old_memberships():
    Membership.objects.filter(
        status='ACTIVE', end_date__lt=timezone.localdate()
    ).update(status='EXPIRED')


def _page(request, queryset):
    page = Paginator(queryset, PAGE_SIZE).get_page(request.GET.get('page'))
    query = request.GET.copy()
    query.pop('page', None)
    page.query = query.urlencode()
    return page


def _render(request, template, section, context=None):
    _expire_old_memberships()
    todo = MembershipApplication.objects.filter(NEEDS_ADMIN).count()
    return render(request, f'gym/manage/{template}.html', {
        'section': section, 'todo_count': todo,
        'password_count': PasswordRequest.objects.count(), **(context or {}),
    })


def _log(request, text, student=None):
    ActivityLog.record(request.user, text, student)


def _students():
    return User.objects.filter(student_profile__isnull=False).select_related('student_profile')


def _student_search(prefix, text):
    return (
        Q(**{f'{prefix}student_profile__full_name__icontains': text})
        | Q(**{f'{prefix}student_profile__student_id__icontains': text})
        | Q(**{f'{prefix}email__icontains': text})
        | Q(**{f'{prefix}username__icontains': text})
    )


def _temporary_password():
    alphabet = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789'
    return '-'.join(''.join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))


def _show_password(request, section, person, password, back, new=False):
    """Show a temporary password once. It is never saved or put in a message."""
    return _render(request, 'password', section, {
        'person': person, 'password': password, 'back': back, 'is_new': new,
    })


@admin_required
def home(request):
    _expire_old_memberships()
    today = timezone.localdate()
    applications = MembershipApplication.objects
    active = Membership.objects.filter(status='ACTIVE')
    soon = active.filter(end_date__lte=today + timedelta(days=7))
    waiting = _with_stage(
        applications.filter(NEEDS_ADMIN)
        .select_related('student__student_profile', 'payment').order_by('updated_at')[:6]
    )
    return _render(request, 'home', 'home', {
        'count_payment': applications.filter(CHECK_PAYMENT).count(),
        'count_final': applications.filter(FINAL_APPROVAL | MOVE_ON).count(),
        'count_decide': applications.filter(DECIDE_REJECTION).count(),
        'count_students': _students().count(),
        'count_active': active.count(),
        'count_soon': soon.count(),
        'total_paid': Payment.objects.filter(status='APPROVED').aggregate(total=Sum('amount'))['total'] or 0,
        'waiting': waiting,
        'password_requests': PasswordRequest.objects.select_related('user__student_profile')[:20],
        'activity': ActivityLog.objects.select_related('actor', 'student__student_profile')[:6],
    })


APPLICATION_TABS = [
    ('todo', 'Needs your action', NEEDS_ADMIN),
    ('student', 'Waiting for student', WAITING_STUDENT),
    ('approved', 'Approved', Q(status='APPROVED')),
    ('all', 'All', Q()),
]


@admin_required
def applications(request):
    tab = request.GET.get('show', 'todo')
    filters = {key: condition for key, _, condition in APPLICATION_TABS}
    if tab not in filters:
        tab = 'todo'
    search = request.GET.get('q', '').strip()
    rows = MembershipApplication.objects.filter(filters[tab]).select_related(
        'student__student_profile', 'payment'
    ).order_by('updated_at' if tab == 'todo' else '-updated_at')
    if search:
        rows = rows.filter(_student_search('student__', search))
    page = _page(request, rows)
    _with_stage(page.object_list)
    return _render(request, 'applications', 'applications', {
        'page': page, 'search': search, 'tab': tab,
        'tabs': [
            (key, label, MembershipApplication.objects.filter(condition).count())
            for key, label, condition in APPLICATION_TABS
        ],
    })


@admin_required
def application(request, application_id):
    item = get_object_or_404(
        MembershipApplication.objects.select_related('student__student_profile', 'payment'),
        pk=application_id,
    )
    _with_stage([item])
    return _render(request, 'application', 'applications', {
        'application': item,
        'payment': getattr(item, 'payment', None),
        'membership': Membership.objects.filter(application=item).first(),
        'profile': getattr(item.student, 'student_profile', None),
    })


@admin_required
@require_POST
def application_move_on(request, application_id):
    """Send a paid application to final approval without waiting for anyone else."""
    with transaction.atomic():
        item = get_object_or_404(MembershipApplication.objects.select_for_update(), pk=application_id)
        paid = Payment.objects.filter(application=item, status='APPROVED').exists()
        if item.status in ('FINANCE_REVIEW', 'FINANCE_APPROVED', 'STUDENT_CORRECTION_REQUIRED') and paid:
            item.status = 'SA_REVIEW'
            item.rejection_reason = None
            item.save(update_fields=['status', 'rejection_reason', 'updated_at'])
            _log(request, 'Sent the application to final approval', item.student)
            messages.success(request, 'Sent to final approval.')
        else:
            messages.error(request, 'This application cannot be moved now.')
    return redirect('manage_application', application_id=application_id)


@admin_required
def students(request):
    search = request.GET.get('q', '').strip()
    rows = _students().order_by('student_profile__full_name', 'pk')
    if search:
        rows = rows.filter(_student_search('', search))
    page = _page(request, rows)
    people = list(page.object_list)
    current = {}
    for item in MembershipApplication.objects.filter(student__in=people).select_related(
        'payment', 'membership'
    ).order_by('application_date'):
        current[item.student_id] = item
    for person in people:
        person.current = current.get(person.pk)
        person.member = getattr(person.current, 'membership', None) if person.current else None
        if person.current:
            _with_stage([person.current])
    page.object_list = people
    return _render(request, 'students', 'students', {'page': page, 'search': search})


@admin_required
@never_cache
def student_add(request):
    form = AdminNewStudentForm(request.POST or None)
    form.order_fields(['full_name', 'student_id', 'email', 'username'])
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        password = _temporary_password()
        with transaction.atomic():
            person = User.objects.create_user(
                username=data['username'], email=data['email'], password=password,
                first_name=data['full_name'],
            )
            StudentProfile.objects.create(
                user=person, full_name=data['full_name'], student_id=data['student_id']
            )
            _log(request, 'Created the student account', person)
        return _show_password(request, 'students', person, password, 'manage_students', new=True)
    return _render(request, 'form', 'students', {
        'form': form, 'title': 'Add a student', 'button': 'Create student account',
        'intro': 'Fill in the details. You will get a password to give to the student.',
        'back': 'manage_students', 'back_label': 'Back to students',
    })


@admin_required
def student(request, user_id):
    person = get_object_or_404(_students(), pk=user_id)
    profile = person.student_profile
    form = AdminStudentForm(request.POST or None, user=person, initial={
        'full_name': profile.full_name, 'student_id': profile.student_id, 'email': person.email,
    })
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            if (profile.full_name, profile.student_id) != (data['full_name'], data['student_id']):
                # The admin's version replaces a correction that is still waiting.
                MembershipApplication.objects.filter(student=person).exclude(
                    status__in=MembershipApplication.CLOSED_STATUSES
                ).update(corrected_full_name=None, corrected_student_id=None)
            profile.full_name, profile.student_id = data['full_name'], data['student_id']
            profile.save(update_fields=['full_name', 'student_id'])
            person.first_name, person.email = data['full_name'], data['email']
            person.save(update_fields=['first_name', 'email'])
            _log(request, 'Changed the student details', person)
        messages.success(request, 'Student details saved.')
        return redirect('manage_student', user_id=person.pk)
    history = _with_stage(list(
        MembershipApplication.objects.filter(student=person)
        .select_related('payment', 'membership').order_by('-application_date')
    ))
    _expire_old_memberships()
    member = Membership.objects.filter(application__student=person).select_related(
        'application').order_by('-start_date', '-id').first()
    return _render(request, 'student', 'students', {
        'person': person, 'profile': profile, 'form': form, 'history': history, 'member': member,
        'activity': ActivityLog.objects.filter(student=person).select_related('actor')[:10],
    })


@admin_required
def student_delete(request, user_id):
    person = get_object_or_404(_students(), pk=user_id)
    if person.is_superuser or person == request.user:
        messages.error(request, 'An administrator account cannot be deleted here.')
        return redirect('manage_student', user_id=person.pk)
    profile = person.student_profile
    confirm_text = profile.student_id or person.username
    if request.method == 'POST':
        if request.POST.get('confirm', '').strip().upper() != confirm_text.upper():
            messages.error(request, f'Nothing was deleted. Type {confirm_text} exactly to confirm.')
            return redirect('manage_student_delete', user_id=person.pk)
        name = profile.full_name or person.username
        person.delete()
        _log(request, f'Deleted the student account of {name} ({confirm_text})')
        messages.success(request, f'{name} was deleted.')
        return redirect('manage_students')
    return _render(request, 'student_delete', 'students', {
        'person': person, 'profile': profile, 'confirm_text': confirm_text,
    })


def _is_student(person):
    return StudentProfile.objects.filter(user=person).exists() and not person.is_superuser


@admin_required
@require_POST
@never_cache
def account_password(request, user_id):
    person = get_object_or_404(User, pk=user_id)
    if person == request.user:
        return redirect('password_change')
    password = _temporary_password()
    person.set_password(password)
    person.save(update_fields=['password'])
    PasswordRequest.objects.filter(user=person).delete()
    is_student = _is_student(person)
    _log(request, f'Gave a new password to {person.first_name or person.username}', person if is_student else None)
    return _show_password(
        request, 'students' if is_student else 'staff', person, password,
        'manage_students' if is_student else 'manage_staff',
    )


@admin_required
@require_POST
def password_request_remove(request, user_id):
    waiting = PasswordRequest.objects.filter(user_id=user_id).select_related('user').first()
    if waiting:
        person = waiting.user
        waiting.delete()
        name = person.first_name or person.username
        _log(request, f'Removed the password request of {name}', person if _is_student(person) else None)
        messages.success(request, f'Request removed. The password of {name} did not change.')
    return redirect('manage_home')


@admin_required
@require_POST
def account_toggle(request, user_id):
    person = get_object_or_404(User, pk=user_id)
    is_student = _is_student(person)
    name = person.first_name or person.username
    if person == request.user:
        messages.error(request, 'You cannot block your own account.')
    else:
        person.is_active = not person.is_active
        person.save(update_fields=['is_active'])
        word = 'Unblocked' if person.is_active else 'Blocked'
        _log(request, f'{word} the account of {name}', person if is_student else None)
        messages.success(request, f'{word}: {name}.')
    if is_student:
        return redirect('manage_student', user_id=person.pk)
    return redirect('manage_staff')


@admin_required
def memberships(request):
    _expire_old_memberships()
    today = timezone.localdate()
    tabs = [
        ('active', 'Active', Q(status='ACTIVE')),
        ('soon', 'Ending in 7 days', Q(status='ACTIVE', end_date__lte=today + timedelta(days=7))),
        ('expired', 'Expired', Q(status='EXPIRED')),
        ('cancelled', 'Cancelled', Q(status='CANCELLED')),
        ('all', 'All', Q()),
    ]
    filters = {key: condition for key, _, condition in tabs}
    tab = request.GET.get('show', 'active')
    if tab not in filters:
        tab = 'active'
    search = request.GET.get('q', '').strip()
    rows = Membership.objects.filter(filters[tab]).select_related(
        'application__student__student_profile').order_by('end_date', 'pk')
    if search:
        rows = rows.filter(
            _student_search('application__student__', search) | Q(membership_number__icontains=search)
        )
    return _render(request, 'memberships', 'memberships', {
        'page': _page(request, rows), 'search': search, 'tab': tab,
        'tabs': [(key, label, Membership.objects.filter(cond).count()) for key, label, cond in tabs],
    })


@admin_required
@require_POST
def membership_action(request, membership_id, action):
    today = timezone.localdate()
    with transaction.atomic():
        member = get_object_or_404(
            Membership.objects.select_for_update().select_related('application'), pk=membership_id
        )
        person = member.application.student
        back = redirect('manage_student', user_id=person.pk)
        member.refresh_expiry_status(today)
        if member.application.status == 'ENDED':
            messages.error(request, 'This is an old membership. The student already renewed.')
            return back
        if action == 'extend':
            if member.status == 'CANCELLED':
                messages.error(request, 'Turn the membership on again before you extend it.')
                return back
            member.end_date = _add_one_month(max(member.end_date, today))
            member.status = 'ACTIVE'
            text = f'Extended the membership to {member.end_date:%d %b %Y}'
        elif action == 'date':
            try:
                new_date = date.fromisoformat(request.POST.get('end_date', ''))
            except ValueError:
                messages.error(request, 'Choose a valid date.')
                return back
            if new_date < member.start_date:
                messages.error(request, 'The end date cannot be before the start date.')
                return back
            member.end_date = new_date
            if member.status != 'CANCELLED':
                member.status = 'ACTIVE' if new_date >= today else 'EXPIRED'
            text = f'Changed the membership end date to {new_date:%d %b %Y}'
        elif action == 'cancel':
            member.status = 'CANCELLED'
            text = 'Cancelled the membership'
        elif action == 'restore':
            if member.status != 'CANCELLED':
                messages.error(request, 'This membership is not cancelled.')
                return back
            member.status = 'ACTIVE' if member.end_date >= today else 'EXPIRED'
            text = 'Turned the membership on again'
            if member.status == 'EXPIRED':
                text += ' (it has expired, so extend it to make it active)'
        else:
            messages.error(request, 'Unknown action.')
            return back
        member.save(update_fields=['end_date', 'status'])
        _log(request, text, person)
    messages.success(request, f'{text}.')
    return back


PAYMENT_TABS = [
    ('all', 'All', Q()),
    ('pending', 'To check', Q(status='PENDING')),
    ('approved', 'Approved', Q(status='APPROVED')),
    ('rejected', 'Rejected', Q(status='REJECTED')),
]


def _payments(request):
    filters = {key: condition for key, _, condition in PAYMENT_TABS}
    tab = request.GET.get('show', 'all')
    if tab not in filters:
        tab = 'all'
    search = request.GET.get('q', '').strip()
    rows = Payment.objects.filter(filters[tab]).defer('receipt').select_related(
        'application__student__student_profile').order_by('-payment_date')
    if search:
        rows = rows.filter(
            _student_search('application__student__', search)
            | Q(transaction_reference__icontains=search)
        )
    return tab, search, rows


@admin_required
def payments(request):
    tab, search, rows = _payments(request)
    return _render(request, 'payments', 'payments', {
        'page': _page(request, rows), 'search': search, 'tab': tab,
        'total': rows.filter(status='APPROVED').aggregate(total=Sum('amount'))['total'] or 0,
        'tabs': [(key, label, Payment.objects.filter(cond).count()) for key, label, cond in PAYMENT_TABS],
    })


def _safe_cell(value):
    """Stop a spreadsheet from treating typed text as a formula."""
    text = str(value or '')
    return "'" + text if text[:1] in ('=', '+', '-', '@', '\t', '\r') else text


@admin_required
def payments_export(request):
    _, _, rows = _payments(request)
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="gym_payments.csv"'
    response['Cache-Control'] = 'private, no-store'
    response.write('\ufeff')
    writer = csv.writer(response)
    writer.writerow(['Date', 'Student', 'Student ID', 'Email', 'Amount (RM)', 'Method', 'Status', 'Reference'])
    for payment in rows:
        person = payment.application.student
        profile = getattr(person, 'student_profile', None)
        writer.writerow([
            timezone.localtime(payment.payment_date).strftime('%Y-%m-%d %H:%M'),
            _safe_cell(profile.full_name if profile else person.username),
            _safe_cell(profile.student_id if profile else ''),
            _safe_cell(person.email),
            payment.amount,
            payment.get_payment_method_display(),
            payment.get_status_display(),
            payment.transaction_reference,
        ])
    return response


def _staff():
    return User.objects.filter(
        Q(is_superuser=True) | Q(is_staff=True) | Q(groups__name__in=STAFF_GROUPS.values())
        | Q(student_profile__isnull=True)
    ).distinct()


def _role(person):
    if person.is_superuser:
        return ROLE_ADMIN
    names = {group.name for group in person.groups.all()}
    for role, name in STAFF_GROUPS.items():
        if name in names:
            return role
    return ROLE_NONE


def _set_role(person, role):
    person.is_superuser = person.is_staff = role == ROLE_ADMIN
    person.save(update_fields=['is_superuser', 'is_staff'])
    person.groups.remove(*Group.objects.filter(name__in=STAFF_GROUPS.values()))
    if role in STAFF_GROUPS:
        person.groups.add(Group.objects.get_or_create(name=STAFF_GROUPS[role])[0])


@admin_required
def staff(request):
    labels = {key: label.split(':')[0] for key, label in ROLE_CHOICES}
    people = list(_staff().prefetch_related('groups').order_by('first_name', 'username'))
    for person in people:
        person.role_label = labels.get(_role(person), 'No job chosen')
    return _render(request, 'staff', 'staff', {'people': people})


@admin_required
@never_cache
def staff_add(request):
    form = NewStaffForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        password = _temporary_password()
        with transaction.atomic():
            person = User.objects.create_user(
                username=data['username'], email=data['email'], password=password,
                first_name=data['full_name'],
            )
            _set_role(person, data['role'])
            _log(request, f"Created a staff account for {data['full_name']}")
        return _show_password(request, 'staff', person, password, 'manage_staff', new=True)
    return _render(request, 'form', 'staff', {
        'form': form, 'title': 'Add a staff member', 'button': 'Create staff account',
        'intro': 'Fill in the details. You will get a password to give to the person.',
        'back': 'manage_staff', 'back_label': 'Back to staff',
    })


@admin_required
def staff_edit(request, user_id):
    person = get_object_or_404(_staff(), pk=user_id)
    if person == request.user:
        messages.error(request, 'You cannot change your own role. Ask another administrator.')
        return redirect('manage_staff')
    role = _role(person)
    form = StaffForm(request.POST or None, initial={
        'full_name': person.first_name or person.username, 'email': person.email,
        'role': None if role == ROLE_NONE else role,
    })
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            person.first_name, person.email = data['full_name'], data['email']
            person.save(update_fields=['first_name', 'email'])
            _set_role(person, data['role'])
            _log(request, f"Changed the staff account of {data['full_name']}")
        messages.success(request, 'Staff details saved.')
        return redirect('manage_staff')
    return _render(request, 'form', 'staff', {
        'form': form, 'title': f'Edit {person.first_name or person.username}', 'button': 'Save',
        'intro': f'Username: {person.username}',
        'back': 'manage_staff', 'back_label': 'Back to staff',
    })


@admin_required
def settings_page(request):
    form = GymSettingsForm(request.POST or None, instance=GymSettings.load(), label_suffix='')
    if request.method == 'POST' and form.is_valid():
        form.save()
        _log(request, 'Changed the gym settings')
        messages.success(request, 'Settings saved.')
        return redirect('manage_settings')
    return _render(request, 'settings', 'settings', {'form': form})


@admin_required
def activity(request):
    rows = ActivityLog.objects.select_related('actor', 'student__student_profile')
    return _render(request, 'activity', 'activity', {'page': _page(request, rows)})
