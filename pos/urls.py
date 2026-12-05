from django.contrib.auth import views as auth_views
from django.urls import path

from . import views, views_customers, views_manage, views_staff

app_name = "pos"

urlpatterns = [
    path("", views.home, name="home"),
    path(
        "login/",
        auth_views.LoginView.as_view(
            template_name="pos/login.html",
            redirect_authenticated_user=True,
        ),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("tickets/new/", views.ticket_new, name="ticket_new"),
    path("tickets/<int:pk>/", views.ticket_detail, name="ticket_detail"),
    path(
        "tickets/<int:pk>/items/<int:item_pk>/remove/",
        views.item_remove,
        name="item_remove",
    ),
    path("tickets/<int:pk>/pay/", views.payment_add, name="payment_add"),
    path("tickets/<int:pk>/close/", views.ticket_close, name="ticket_close"),
    path("tickets/<int:pk>/void/", views.ticket_void, name="ticket_void"),
    path("tickets/<int:pk>/mpesa/start/", views.mpesa_start, name="mpesa_start"),
    path(
        "tickets/<int:pk>/mpesa/<int:req_pk>/status/",
        views.mpesa_status,
        name="mpesa_status",
    ),
    path("manage/services/", views_manage.service_list, name="service_list"),
    path("manage/services/new/", views_manage.service_new, name="service_new"),
    path("manage/services/<int:pk>/", views_manage.service_edit, name="service_edit"),
    path(
        "manage/services/<int:pk>/toggle/",
        views_manage.service_toggle,
        name="service_toggle",
    ),
        path("manage/stylists/", views_staff.stylist_list, name="stylist_list"),
    path("manage/stylists/new/", views_staff.stylist_new, name="stylist_new"),
    path("manage/stylists/<int:pk>/", views_staff.stylist_edit, name="stylist_edit"),
    path(
        "manage/stylists/<int:pk>/toggle/",
        views_staff.stylist_toggle,
        name="stylist_toggle",
    ),
        path("customers/", views_customers.customer_list, name="customer_list"),
    path("customers/new/", views_customers.customer_new, name="customer_new"),
    path("customers/<int:pk>/", views_customers.customer_detail, name="customer_detail"),
    path("customers/<int:pk>/edit/", views_customers.customer_edit, name="customer_edit"),
    path(
        "customers/<int:pk>/ticket/",
        views_customers.customer_ticket,
        name="customer_ticket",
    ),
    path("reports/daily/", views.daily_report, name="daily_report"),
    path("reports/end-of-day/", views.end_of_day, name="end_of_day"),
    path("reports/payout/", views.payout_add, name="payout_add"),
    path("reports/mpesa-review/", views.mpesa_review, name="mpesa_review"),
    path(
        "reports/mpesa-review/<int:pk>/resolve/",
        views.mpesa_resolve,
        name="mpesa_resolve",
    ),
]