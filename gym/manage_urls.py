from django.urls import path

from . import manage_views as views

urlpatterns = [
    path('', views.home, name='manage_home'),
    path('applications/', views.applications, name='manage_applications'),
    path('applications/<int:application_id>/', views.application, name='manage_application'),
    path('applications/<int:application_id>/move-on/', views.application_move_on, name='manage_application_move_on'),
    path('students/', views.students, name='manage_students'),
    path('students/add/', views.student_add, name='manage_student_add'),
    path('students/<int:user_id>/', views.student, name='manage_student'),
    path('students/<int:user_id>/delete/', views.student_delete, name='manage_student_delete'),
    path('accounts/<int:user_id>/new-password/', views.account_password, name='manage_account_password'),
    path('accounts/<int:user_id>/remove-request/', views.password_request_remove, name='manage_password_request_remove'),
    path('accounts/<int:user_id>/block/', views.account_toggle, name='manage_account_toggle'),
    path('memberships/', views.memberships, name='manage_memberships'),
    path('memberships/<int:membership_id>/<str:action>/', views.membership_action, name='manage_membership_action'),
    path('payments/', views.payments, name='manage_payments'),
    path('payments/download/', views.payments_export, name='manage_payments_export'),
    path('staff/', views.staff, name='manage_staff'),
    path('staff/add/', views.staff_add, name='manage_staff_add'),
    path('staff/<int:user_id>/', views.staff_edit, name='manage_staff_edit'),
    path('settings/', views.settings_page, name='manage_settings'),
    path('activity/', views.activity, name='manage_activity'),
]
