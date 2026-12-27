import calendar
import base64
import re
import uuid
from io import BytesIO
from datetime import date

from django.contrib import messages
from django.conf import settings
from PIL import Image
from django.views.decorators.http import require_GET
from django.contrib.auth.views import LoginView
from django.contrib.auth.decorators import user_passes_test
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse, HttpResponseForbidden, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
import qrcode
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdfcanvas

from .forms import ForgotPasswordForm, StudentRegistrationForm
from .roles import portal_roles, portal_destination, student_required
from .models import (
	ActivityLog, GymSettings, Membership, MembershipApplication, PasswordRequest, Payment,
	StudentProfile,
)
from .services.notifications import (
	send_application_under_review_email,
	send_payment_decision_email,
	send_correction_required_email,
	send_membership_approved_email,
)


def _record(request, text, student=None):
	ActivityLog.record(request.user, text, student)


def _next_or(request, name, **kwargs):
	"""Go back to the page that sent the form when it is a page of this site."""
	target = request.POST.get('next', '')
	if target and url_has_allowed_host_and_scheme(
		target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
	):
		return redirect(target)
	return redirect(name, **kwargs)


def _can_start_new_application(application):
	"""A finished membership (expired or cancelled) may be renewed."""
	if application.status != 'APPROVED':
		return False
	membership = Membership.objects.filter(application=application).first()
	return membership is None or membership.refresh_expiry_status() != 'ACTIVE'


def _membership_qr_code(request, membership):
	verification_url = request.build_absolute_uri(
		reverse('membership_verification', args=[membership.verification_token])
	)
	qr_image = qrcode.make(verification_url)
	buffer = BytesIO()
	qr_image.save(buffer, format='PNG')
	encoded_image = base64.b64encode(buffer.getvalue()).decode('ascii')
	return f'data:image/png;base64,{encoded_image}'


def _pdf_field(c, x, y, label, value, label_color, value_color):
	c.setFillColor(label_color)
	c.setFont('Helvetica-Bold', 8)
	c.drawString(x, y, label.upper())
	c.setFillColor(value_color)
	c.setFont('Helvetica-Bold', 11)
	c.drawString(x, y - 14, str(value))


def _membership_card_pdf(request, membership, student_profile):
	verification_url = request.build_absolute_uri(
		reverse('membership_verification', args=[membership.verification_token])
	)
	qr_buffer = BytesIO()
	qrcode.make(verification_url).convert('RGB').save(qr_buffer, format='PNG')
	qr_buffer.seek(0)
	qr_reader = ImageReader(qr_buffer)

	navy = HexColor('#12355B')
	teal = HexColor('#0FA3B1')
	teal_light = HexColor('#8FD3DE')
	white = HexColor('#FFFFFF')
	muted = HexColor('#64748B')

	buffer = BytesIO()
	page_width, page_height = A4
	c = pdfcanvas.Canvas(buffer, pagesize=A4)
	c.setTitle('AIU Gym Membership Card - Demo')
	margin = 50
	content_width = page_width - 2 * margin

	# Brand row
	brand_y = page_height - 80
	logo = settings.BASE_DIR / 'gym/static/gym/images/AIU-Official-Logo-01.png'
	if logo.is_file():
		c.drawImage(str(logo), margin, brand_y, width=34, height=34, preserveAspectRatio=True, anchor='c', mask='auto')
	else:
		c.setFillColor(teal)
		c.roundRect(margin, brand_y, 34, 34, 7, fill=1, stroke=0)
		c.setFillColor(white)
		c.setFont('Helvetica-Bold', 12)
		c.drawCentredString(margin + 17, brand_y + 12, 'AIU')
	c.setFillColor(navy)
	c.setFont('Helvetica-Bold', 13)
	c.drawString(margin + 44, brand_y + 20, 'Albukhary International University')
	c.setFont('Helvetica-Bold', 19)
	c.drawString(margin + 44, brand_y - 1, 'AIU Gym Membership Card')

	# The two-line heading shares the existing logo; leave room above the panel.
	title_y = brand_y - 6

	# Card panel
	panel_height = 320
	panel_top = title_y - 28
	panel_bottom = panel_top - panel_height
	c.setFillColor(navy)
	c.roundRect(margin, panel_bottom, content_width, panel_height, 16, fill=1, stroke=0)

	pad = 26
	content_x = margin + pad

	qr_box_size = 118
	qr_box_x = margin + content_width - pad - qr_box_size
	qr_box_y = panel_top - pad - qr_box_size
	c.setFillColor(white)
	c.roundRect(qr_box_x, qr_box_y, qr_box_size, qr_box_size, 10, fill=1, stroke=0)
	qr_inner_pad = 9
	c.drawImage(
		qr_reader,
		qr_box_x + qr_inner_pad,
		qr_box_y + qr_inner_pad,
		qr_box_size - 2 * qr_inner_pad,
		qr_box_size - 2 * qr_inner_pad,
		mask='auto',
	)

	fields = [
		('Full Name', student_profile.full_name or 'Not available'),
		('Student ID', student_profile.student_id or 'Not available'),
		('University Email', request.user.email),
		('Membership Number', membership.membership_number),
		('Membership Type', membership.application.get_membership_type_display()),
		('Status', membership.get_status_display()),
		('Start Date', membership.start_date.strftime('%d %b %Y')),
		('End Date', membership.end_date.strftime('%d %b %Y')),
	]
	row_height = 32
	y = panel_top - pad - 8
	for label, value in fields:
		_pdf_field(c, content_x, y, label, value, teal_light, white)
		y -= row_height

	# Footer
	c.setFillColor(muted)
	c.setFont('Helvetica', 9)
	footer_y = panel_bottom - 26
	c.drawString(margin, footer_y, 'Demonstration only - not valid for actual gym entry.')
	c.drawString(margin, footer_y - 14, f'Generated on {timezone.localdate().strftime("%d %b %Y")}')

	c.showPage()
	c.save()
	return buffer.getvalue()


def register(request):
	if request.user.is_authenticated:
		return redirect(portal_destination(request.user))
	if request.method == 'POST':
		form = StudentRegistrationForm(request.POST)
		if form.is_valid():
			form.save()
			return redirect('login')
	else:
		form = StudentRegistrationForm()

	return render(request, 'gym/register.html', {'form': form})


def forgot_password(request):
	"""Ask the administrator for a new password. The answer is the same for every name."""
	form = ForgotPasswordForm(request.POST or None)
	if request.method == 'POST' and form.is_valid():
		person = form.find_user()
		if person:
			PasswordRequest.objects.get_or_create(user=person)
		return redirect('forgot_password_done')
	return render(request, 'gym/forgot_password.html', {'form': form})


def forgot_password_done(request):
	return render(request, 'gym/forgot_password_done.html')


class GymLoginView(LoginView):
	template_name = 'gym/login.html'

	def get_success_url(self):
		return reverse(portal_destination(self.request.user))


def dashboard(request):
	if not request.user.is_authenticated:
		return redirect('login')
	destination = portal_destination(request.user)
	if destination != 'dashboard':
		return redirect(destination)
	if not portal_roles(request.user)['portal_student']:
		return HttpResponseForbidden('This page is for registered students only.')

	application = MembershipApplication.objects.filter(
		student=request.user
	).order_by('-application_date').first()
	payment = Payment.objects.filter(application=application).first() if application else None
	membership = Membership.objects.filter(
		application=application
	).first() if application else None
	if membership:
		membership.refresh_expiry_status()
	student_profile = StudentProfile.objects.filter(user=request.user).first()
	qr_code = _membership_qr_code(request, membership) if membership and membership.status == 'ACTIVE' else None
	if payment and payment.status == 'APPROVED' and application.status == 'PENDING_PAYMENT':
		application.status = 'FINANCE_REVIEW'
		application.save(update_fields=['status', 'updated_at'])
	return render(request, 'gym/dashboard.html', {
		'application': application,
		'payment': payment,
		'membership': membership,
		'student_profile': student_profile,
		'qr_code': qr_code,
	})


@student_required
def apply_membership(request):
	if not request.user.is_authenticated:
		return redirect('login')

	if not GymSettings.load().applications_open:
		return render(request, 'gym/apply_membership.html', {
			'error': 'New gym applications are closed at the moment. Please try again later.',
			'form_closed': True,
		})

	is_renewal = False
	try:
		with transaction.atomic():
			student = User.objects.select_for_update().get(pk=request.user.pk)
			previous = MembershipApplication.objects.filter(
				student=student
			).exclude(status__in=MembershipApplication.CLOSED_STATUSES).first()
			is_renewal = bool(previous and _can_start_new_application(previous))
			if previous and not is_renewal:
				return render(request, 'gym/apply_membership.html', {
					'error': 'You already have an active or pending membership application.',
					'form_closed': True,
				})

			if request.method == 'POST':
				membership_type = request.POST.get('membership_type')
				valid_types = {'MONTHLY'}
				if membership_type not in valid_types:
					return render(request, 'gym/apply_membership.html', {
						'error': 'Please select a valid membership type.',
						'is_renewal': is_renewal,
						'membership_types': MembershipApplication.MEMBERSHIP_TYPES,
					})

				if is_renewal:
					previous.status = 'ENDED'
					previous.save(update_fields=['status', 'updated_at'])
				MembershipApplication.objects.create(
					student=student,
					membership_type=membership_type,
					status='PENDING_PAYMENT'
				)
				_record(
					request,
					'Started a membership renewal' if is_renewal else 'Applied for a membership',
					student,
				)
				return redirect('application_status')
	except IntegrityError:
		return render(request, 'gym/apply_membership.html', {
			'error': 'You already have an active or pending membership application.',
			'form_closed': True,
		})

	return render(request, 'gym/apply_membership.html', {
		'is_renewal': is_renewal,
		'membership_types': MembershipApplication.MEMBERSHIP_TYPES,
	})


@student_required
def edit_membership_application(request):
	if not request.user.is_authenticated:
		return redirect('login')

	if request.user.is_staff or request.user.is_superuser:
		return HttpResponseForbidden('Only students can edit membership applications.')

	application = get_object_or_404(
		MembershipApplication,
		student=request.user,
		status='STUDENT_CORRECTION_REQUIRED'
	)
	student_profile = StudentProfile.objects.filter(user=request.user).first()

	if request.method == 'POST':
		membership_type = request.POST.get('membership_type')
		corrected_full_name = ' '.join(request.POST.get('full_name', '').split())
		corrected_student_id = request.POST.get('student_id', '').strip().upper()
		valid_types = {'MONTHLY'}
		if membership_type not in valid_types:
			return render(request, 'gym/apply_membership.html', {
				'application': application,
				'error': 'Please select a valid membership type.',
				'is_edit': True,
				'membership_types': MembershipApplication.MEMBERSHIP_TYPES,
				'student_profile': student_profile,
			})
		if not corrected_full_name or len(corrected_full_name) > 150:
			return render(request, 'gym/apply_membership.html', {
				'application': application,
				'error': 'Full name is required and must be at most 150 characters.',
				'is_edit': True,
				'membership_types': MembershipApplication.MEMBERSHIP_TYPES,
				'student_profile': student_profile,
			})
		if len(corrected_student_id) > 30 or not re.fullmatch(r'AIU\d+', corrected_student_id):
			return render(request, 'gym/apply_membership.html', {
				'application': application,
				'error': 'Student ID must start with AIU followed by digits.',
				'is_edit': True,
				'membership_types': MembershipApplication.MEMBERSHIP_TYPES,
				'student_profile': student_profile,
			})
		if StudentProfile.objects.exclude(user=request.user).filter(
			student_id=corrected_student_id
		).exists():
			return render(request, 'gym/apply_membership.html', {
				'application': application,
				'error': 'This Student ID is already registered.',
				'is_edit': True,
				'membership_types': MembershipApplication.MEMBERSHIP_TYPES,
				'student_profile': student_profile,
			})

		if not Payment.objects.filter(application=application, status='APPROVED').exists():
			return HttpResponseForbidden('An approved payment is required for correction.')
		application.membership_type = membership_type
		application.corrected_full_name = corrected_full_name
		application.corrected_student_id = corrected_student_id
		application.rejection_reason = None
		application.status = 'SA_REVIEW'
		application.save(update_fields=[
			'membership_type',
			'corrected_full_name',
			'corrected_student_id',
			'rejection_reason',
			'status',
			'updated_at',
		])
		_record(request, 'Corrected the application and sent it again', request.user)
		return redirect('application_status')

	return render(request, 'gym/apply_membership.html', {
		'application': application,
		'is_edit': True,
		'membership_types': MembershipApplication.MEMBERSHIP_TYPES,
		'student_profile': student_profile,
	})


@student_required
def application_status(request):
	if not request.user.is_authenticated:
		return redirect('login')

	application = MembershipApplication.objects.filter(
		student=request.user
	).order_by('-application_date').first()
	payment = Payment.objects.filter(application=application).first() if application else None
	membership = Membership.objects.filter(application=application).first() if application else None
	if membership:
		membership.refresh_expiry_status()
	return render(request, 'gym/application_status.html', {
		'application': application,
		'payment': payment,
		'membership': membership,
		'student_profile': StudentProfile.objects.filter(user=request.user).first(),
	})


@student_required
def membership_details(request):
	if not request.user.is_authenticated:
		return redirect('login')

	membership = Membership.objects.filter(
		application__student=request.user
	).select_related('application__student').order_by('-start_date', '-id').first()
	if membership:
		membership.refresh_expiry_status()
	return render(request, 'gym/membership_details.html', {
		'membership': membership,
		'application': membership.application if membership else None,
		'payment': Payment.objects.filter(application=membership.application).first() if membership else None,
		'student_profile': StudentProfile.objects.filter(user=request.user).first(),
	})


@student_required
def download_membership_card_pdf(request):
	if not request.user.is_authenticated:
		return redirect('login')

	membership = Membership.objects.select_related('application').filter(
		application__student=request.user
	).order_by('-start_date', '-id').first()
	if not membership or membership.refresh_expiry_status() != 'ACTIVE':
		raise Http404('An active membership is required to download a card.')
	student_profile = get_object_or_404(StudentProfile, user=request.user)
	response = HttpResponse(
		_membership_card_pdf(request, membership, student_profile),
		content_type='application/pdf'
	)
	response['Content-Disposition'] = 'attachment; filename="gym_membership_card.pdf"'
	return response


def membership_verification(request, token):
	try:
		membership = Membership.objects.select_related('application').get(
			verification_token=token
		)
	except (Membership.DoesNotExist, ValidationError, ValueError):
		raise Http404('Membership not found.')
	membership.refresh_expiry_status()

	return render(request, 'gym/membership_verification.html', {
		'membership': membership,
	})


@student_required
def make_payment(request):
	if not request.user.is_authenticated:
		return redirect('login')

	try:
		with transaction.atomic():
			User.objects.select_for_update().get(pk=request.user.pk)
			application = MembershipApplication.objects.select_for_update().filter(
				student_id=request.user.pk
			).order_by('-application_date').first()
			if not application:
				return redirect('dashboard')

			if application.status not in ('PENDING_PAYMENT', 'FINANCE_REJECTED'):
				return redirect('payment_status')

			payment = Payment.objects.select_for_update().filter(
				application=application
			).first()
			if payment and payment.status == 'APPROVED':
				return redirect('payment_status')
			if payment and payment.status == 'PENDING':
				return redirect('payment_status')

			if request.method == 'POST':
				payment_method = request.POST.get('payment_method')
				valid_methods = {'ONLINE_BANKING', 'CARD', 'E_WALLET'}
				if payment_method not in valid_methods:
					return render(request, 'gym/make_payment.html', {
						'application': application,
						'payment_methods': Payment.PAYMENT_METHODS,
					'receipt_required': settings.REQUIRE_RECEIPT,
						'error': 'Please select a valid payment method.',
					})

				# Receipt bytes are stored privately in the database.
				upload = request.FILES.get('receipt')
				try:
				    receipt, receipt_type = validate_receipt(upload)
				except ValueError as exc:
				    return render(request, 'gym/make_payment.html', {'application': application, 'payment_methods': Payment.PAYMENT_METHODS,
					'receipt_required': settings.REQUIRE_RECEIPT, 'error': str(exc)})
				payment_data = {
					'amount': GymSettings.load().monthly_fee,
					'receipt': receipt,
					'receipt_type': receipt_type,
					'payment_method': payment_method,
					'status': 'PENDING',
					'transaction_reference': f'PAY-{uuid.uuid4().hex[:8].upper()}',
				}
				if payment and payment.status == 'REJECTED':
					for field, value in payment_data.items():
						setattr(payment, field, value)
					payment.payment_date = timezone.now()
					payment.reviewed_at = None
					payment.rejection_reason = None
					payment.save()
				else:
					Payment.objects.create(application=application, **payment_data)
				if application.status == 'FINANCE_REJECTED':
					application.status = 'PENDING_PAYMENT'
					application.rejection_reason = None
					application.save(update_fields=['status', 'rejection_reason', 'updated_at'])
				_record(request, f"Sent a payment of RM {payment_data['amount']} for checking", request.user)
				return redirect('payment_status')
	except IntegrityError:
		return redirect('payment_status')

	return render(request, 'gym/make_payment.html', {
		'application': application,
		'payment_methods': Payment.PAYMENT_METHODS,
					'receipt_required': settings.REQUIRE_RECEIPT,
	})


@student_required
def payment_status(request):
	if not request.user.is_authenticated:
		return redirect('login')

	application = MembershipApplication.objects.filter(
		student=request.user
	).order_by('-application_date').first()
	payment = Payment.objects.filter(application=application).first() if application else None
	if payment and payment.status == 'APPROVED' and application.status == 'PENDING_PAYMENT':
		application.status = 'FINANCE_REVIEW'
		application.save(update_fields=['status', 'updated_at'])
	membership = Membership.objects.filter(application=application).first() if application else None
	if membership:
		membership.refresh_expiry_status()
	return render(request, 'gym/payment_status.html', {
		'application': application,
		'payment': payment,
		'membership': membership,
	})


def is_finance_user(user):
	return user.is_authenticated and (
		user.is_superuser or user.groups.filter(name='Finance').exists()
	)


def is_student_affairs_user(user):
	return user.is_authenticated and (
		user.is_superuser or user.groups.filter(name='Student Affairs').exists()
	)


@user_passes_test(is_finance_user, login_url='login')
def finance_dashboard(request):
	pending_payments = Payment.objects.filter(
		status='PENDING'
	).select_related('application__student').order_by('payment_date')
	sa_rejected_applications = MembershipApplication.objects.filter(
		status='SA_REJECTED_PENDING_FINANCE'
	).select_related('student', 'payment').order_by('updated_at')
	return render(request, 'gym/finance_dashboard.html', {
		'pending_payments': pending_payments,
		'sa_rejected_applications': sa_rejected_applications,
	})


@user_passes_test(is_finance_user, login_url='login')
def finance_payment_detail(request, payment_id):
	payment = get_object_or_404(
		Payment.objects.select_related('application__student'),
		pk=payment_id
	)
	student_profile = StudentProfile.objects.filter(
		user=payment.application.student
	).first()
	return render(request, 'gym/finance_payment_detail.html', {
		'payment': payment,
		'student_profile': student_profile,
		'is_sa_rejection_handoff': (
			payment.application.status == 'SA_REJECTED_PENDING_FINANCE'
			and payment.status == 'APPROVED'
		),
	})


@user_passes_test(is_finance_user, login_url='login')
def finance_return_to_student(request, application_id):
	if request.method != 'POST':
		return HttpResponseNotAllowed(['POST'])

	with transaction.atomic():
		application = get_object_or_404(
			MembershipApplication.objects.select_for_update(),
			pk=application_id
		)
		if application.status != 'SA_REJECTED_PENDING_FINANCE':
			messages.error(request, 'This application is not awaiting Finance review.')
			return _next_or(request, 'finance_dashboard')

		application.status = 'STUDENT_CORRECTION_REQUIRED'
		application.save(update_fields=['status', 'updated_at'])
		_record(request, 'Asked the student to correct the application', application.student)
		transaction.on_commit(
			lambda application=application: send_correction_required_email(application)
		)
		messages.success(
			request,
			'Application returned to the student for correction. The approved payment remains unchanged.'
		)

	return _next_or(request, 'finance_payment_detail', payment_id=application.payment.id)


@user_passes_test(is_finance_user, login_url='login')
def finance_send_to_sa_review(request, application_id):
	if request.method != 'POST':
		return HttpResponseNotAllowed(['POST'])

	with transaction.atomic():
		application = get_object_or_404(
			MembershipApplication.objects.select_for_update(),
			pk=application_id
		)
		if application.status != 'SA_REJECTED_PENDING_FINANCE':
			messages.error(request, 'This application is not awaiting Finance review.')
			return _next_or(request, 'finance_dashboard')

		application.status = 'SA_REVIEW'
		application.save(update_fields=['status', 'updated_at'])
		_record(request, 'Sent the application back to Student Affairs', application.student)

	messages.success(
		request,
		'Application sent back to Student Affairs for review. The approved payment remains unchanged.'
	)
	return _next_or(request, 'finance_payment_detail', payment_id=application.payment.id)


@user_passes_test(is_finance_user, login_url='login')
def finance_payment_action(request, payment_id, action):
	if request.method != 'POST':
		return HttpResponseNotAllowed(['POST'])

	with transaction.atomic():
		payment = get_object_or_404(
			Payment.objects.select_for_update().select_related('application'),
			pk=payment_id
		)
		if payment.status != 'PENDING':
			messages.error(
				request,
				f'Payment is already {payment.get_status_display().lower()}.'
			)
			return _next_or(request, 'finance_payment_detail', payment_id=payment.id)

		if action == 'approve':
			payment.status = 'APPROVED'
			payment.rejection_reason = None
			payment.application.status = 'SA_REVIEW'
			message = 'Payment approved and sent to Student Affairs review.'
		elif action == 'reject':
			rejection_reason = request.POST.get('rejection_reason', '').strip()
			if not rejection_reason:
				messages.error(request, 'A rejection reason is required.')
				return _next_or(request, 'finance_payment_detail', payment_id=payment.id)
			payment.status = 'REJECTED'
			payment.rejection_reason = rejection_reason
			payment.application.status = 'FINANCE_REJECTED'
			message = 'Payment rejected.'
		else:
			messages.error(request, 'Invalid payment action.')
			return _next_or(request, 'finance_payment_detail', payment_id=payment.id)

		payment.reviewed_at = timezone.now()
		payment.save(update_fields=['status', 'reviewed_at', 'rejection_reason'])
		payment.application.save(update_fields=['status', 'updated_at'])
		_record(
			request,
			'Approved the payment' if action == 'approve' else f'Rejected the payment: {payment.rejection_reason}',
			payment.application.student,
		)

		if action == 'reject':
			transaction.on_commit(
				lambda payment=payment: send_payment_decision_email(payment)
			)

	messages.warning(request, message) if action == 'reject' else messages.success(request, message)
	return _next_or(request, 'finance_payment_detail', payment_id=payment.id)


@user_passes_test(is_student_affairs_user, login_url='login')
def student_affairs_dashboard(request):
	applications = MembershipApplication.objects.filter(
		status='SA_REVIEW'
	).select_related('student').order_by('application_date')
	return render(request, 'gym/student_affairs_dashboard.html', {
		'applications': applications,
	})


@user_passes_test(is_student_affairs_user, login_url='login')
def student_affairs_application_detail(request, application_id):
	application = get_object_or_404(
		MembershipApplication.objects.select_related('student'),
		pk=application_id
	)
	payment = Payment.objects.filter(application=application).first()
	student_profile = StudentProfile.objects.filter(
		user=application.student
	).first()
	return render(request, 'gym/student_affairs_application_detail.html', {
		'application': application,
		'payment': payment,
		'student_profile': student_profile,
	})


def _add_one_month(start_date):
	month = start_date.month + 1
	year = start_date.year
	if month == 13:
		month = 1
		year += 1
	day = min(start_date.day, calendar.monthrange(year, month)[1])
	return date(year, month, day)


def _membership_number():
	while True:
		number = f'GYM-{timezone.localdate().year}-{uuid.uuid4().hex[:4].upper()}'
		if not Membership.objects.filter(membership_number=number).exists():
			return number


@user_passes_test(is_student_affairs_user, login_url='login')
def student_affairs_application_action(request, application_id, action):
	if request.method != 'POST':
		return HttpResponseNotAllowed(['POST'])

	with transaction.atomic():
		application = get_object_or_404(
			MembershipApplication.objects.select_for_update(),
			pk=application_id
		)
		if application.status != 'SA_REVIEW':
			messages.error(
				request,
				f'Application is already {application.get_status_display().lower()}.'
			)
			return _next_or(
				request,
				'student_affairs_application_detail',
				application_id=application.id
			)

		if action == 'approve':
			payment = Payment.objects.select_for_update().filter(
				application=application,
			).first()
			if not payment or payment.status != 'APPROVED':
				messages.error(
					request,
					'An approved payment is required before approving this application.',
				)
				return _next_or(
					request,
					'student_affairs_application_detail',
					application_id=application.id
				)

			if application.corrected_full_name and application.corrected_student_id:
				student_profile = StudentProfile.objects.select_for_update().get(
					user=application.student
				)
				student_profile.full_name = application.corrected_full_name
				student_profile.student_id = application.corrected_student_id
				student_profile.save(update_fields=['full_name', 'student_id'])

				application.student.first_name = application.corrected_full_name
				application.student.save(update_fields=['first_name'])

			start_date = timezone.localdate()
			if application.membership_type == 'MONTHLY':
				end_date = _add_one_month(start_date)
			else:
				end_date = date(start_date.year + 1, start_date.month, start_date.day)
			membership, _ = Membership.objects.get_or_create(
				application=application,
				defaults={
					'membership_number': _membership_number(),
					'start_date': start_date,
					'end_date': end_date,
					'status': 'ACTIVE',
				}
			)
			application.status = 'APPROVED'
			application.rejection_reason = None
			message = 'Membership application approved.'
			transaction.on_commit(
				lambda membership=membership: send_membership_approved_email(membership)
			)
		elif action == 'reject':
			rejection_reason = request.POST.get('rejection_reason', '').strip()
			if not rejection_reason:
				messages.error(request, 'A rejection reason is required.')
				return _next_or(
					request,
					'student_affairs_application_detail',
					application_id=application.id
				)
			payment = Payment.objects.filter(application=application).first()
			if payment and payment.status == 'APPROVED':
				application.status = 'SA_REJECTED_PENDING_FINANCE'
			else:
				application.status = 'REJECTED'
			application.rejection_reason = rejection_reason
			message = 'Membership application rejected.'
			# Finance decides next, so do not ask the student for changes yet.
			notify = (
				send_application_under_review_email
				if application.status == 'SA_REJECTED_PENDING_FINANCE'
				else send_correction_required_email
			)
			transaction.on_commit(
				lambda application=application: notify(application)
			)
		else:
			messages.error(request, 'Invalid application action.')
			return _next_or(
				request,
				'student_affairs_application_detail',
				application_id=application.id
			)

		application.save(update_fields=['status', 'rejection_reason', 'updated_at'])
		_record(
			request,
			f'Approved the membership {membership.membership_number}' if action == 'approve'
			else f'Rejected the application: {application.rejection_reason}',
			application.student,
		)

	messages.warning(request, message) if action == 'reject' else messages.success(request, message)
	return _next_or(
		request,
		'student_affairs_application_detail',
		application_id=application.id
	)


def validate_receipt(upload):
    if not upload:
        if settings.REQUIRE_RECEIPT:
            raise ValueError('Please upload a payment receipt.')
        return None, ''
    if upload.size > 2 * 1024 * 1024 or not upload.size:
        raise ValueError('Receipt must be between 1 byte and 2 MB.')
    data = upload.read()
    if data.startswith(b'%PDF-') and b'%%EOF' in data[-2048:]:
        return data, 'application/pdf'
    try:
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > 16000000 or image.format not in ('JPEG', 'PNG'):
                raise ValueError('Unsupported image.')
            fmt = image.format
            image.verify()
        return data, 'image/jpeg' if fmt == 'JPEG' else 'image/png'
    except Exception:
        raise ValueError('Upload a valid PDF, PNG or JPEG receipt.')

@require_GET
def receipt_download(request, payment_id):
    if not request.user.is_authenticated:
        return redirect('login')
    payment = get_object_or_404(Payment, pk=payment_id)
    if not (is_finance_user(request.user) or (portal_roles(request.user)['portal_student'] and payment.application.student_id == request.user.pk)):
        raise Http404
    if not payment.receipt:
        raise Http404
    ext = {'application/pdf': 'pdf', 'image/jpeg': 'jpg', 'image/png': 'png'}[payment.receipt_type]
    response = HttpResponse(bytes(payment.receipt), content_type=payment.receipt_type)
    disposition = 'inline' if request.GET.get('view') else 'attachment'
    response['Content-Disposition'] = f'{disposition}; filename="receipt-{payment.pk}.{ext}"'
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response

def home(request):
    return render(request, 'gym/home.html')

@require_GET
def assistant_status(request):
    from django.http import JsonResponse
    if not request.user.is_authenticated:
        return JsonResponse({'answer': 'Log in to view your application status.'})
    if not portal_roles(request.user)['portal_student']:
        return JsonResponse({'answer': 'Use your department dashboard for staff operations.'}, status=403)
    application = MembershipApplication.objects.filter(student=request.user).order_by('-application_date').first()
    if not application:
        return JsonResponse({'answer': 'You have no application yet. Open your dashboard to apply.'})
    payment = Payment.objects.filter(application=application).first()
    answer = 'Application: ' + application.get_status_display() + '. Payment: ' + (payment.get_status_display() if payment else 'Not submitted') + '.'
    if application.status == 'STUDENT_CORRECTION_REQUIRED':
        answer += ' Edit and resubmit your application; no additional payment is required.'
    membership = Membership.objects.filter(application=application).first()
    if membership:
        membership.refresh_expiry_status()
        answer += ' Membership: ' + membership.get_status_display() + '. Valid until ' + membership.end_date.strftime('%d %b %Y') + '.'
    response = JsonResponse({'answer': answer})
    response['Cache-Control'] = 'private, no-store'
    return response
