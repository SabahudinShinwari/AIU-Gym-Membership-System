from django.urls import path

from . import views
from .views import GymLoginView, forgot_password, forgot_password_done, register

urlpatterns = [
    path('', views.home, name='home'),
    path('assistant/status/', views.assistant_status, name='assistant_status'),
    path('receipt/<int:payment_id>/', views.receipt_download, name='receipt_download'),
    path('register/', register, name='register'),
    path('forgot-password/', forgot_password, name='forgot_password'),
    path('forgot-password/sent/', forgot_password_done, name='forgot_password_done'),
    path('login/', GymLoginView.as_view(), name='login'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path(
        'apply-membership/',
        views.apply_membership,
        name='apply_membership'
    ),
    path(
        'application/edit/',
        views.edit_membership_application,
        name='edit_membership_application'
    ),
    path(
        'application-status/',
        views.application_status,
        name='application_status'
    ),
    path(
        'membership/',
        views.membership_details,
        name='membership_details'
    ),
    path(
        'membership-card/pdf/',
        views.download_membership_card_pdf,
        name='download_membership_card_pdf'
    ),
    path(
        'verify-membership/<str:token>/',
        views.membership_verification,
        name='membership_verification'
    ),
    path(
        'make-payment/',
        views.make_payment,
        name='make_payment'
    ),
    path(
        'payment-status/',
        views.payment_status,
        name='payment_status'
    ),
    path(
        'finance/',
        views.finance_dashboard,
        name='finance_dashboard'
    ),
    path(
        'finance/payment/<int:payment_id>/',
        views.finance_payment_detail,
        name='finance_payment_detail'
    ),
    path(
        'finance/payment/<int:payment_id>/<str:action>/',
        views.finance_payment_action,
        name='finance_payment_action'
    ),
    path(
        'finance/application/<int:application_id>/return-student/',
        views.finance_return_to_student,
        name='finance_return_to_student'
    ),
    path(
        'finance/application/<int:application_id>/send-sa-review/',
        views.finance_send_to_sa_review,
        name='finance_send_to_sa_review'
    ),
    path(
        'student-affairs/',
        views.student_affairs_dashboard,
        name='student_affairs_dashboard'
    ),
    path(
        'student-affairs/application/<int:application_id>/',
        views.student_affairs_application_detail,
        name='student_affairs_application_detail'
    ),
    path(
        'student-affairs/application/<int:application_id>/<str:action>/',
        views.student_affairs_application_action,
        name='student_affairs_application_action'
    ),
]
