from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("health", views.health, name="health"),
    path("gmail/push/", views.gmail_push, name="gmail_push"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("signup/", views.signup, name="signup"),
    path("login/", auth_views.LoginView.as_view(
        template_name="accounts/login.html", redirect_authenticated_user=True,
    ), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("settings/", views.save_settings, name="settings"),
    path("run/", views.run_now, name="run_now"),
    path("catch-up/", views.catch_up, name="catch_up"),
    path("cleanup/", views.cleanup_now, name="cleanup_now"),
    path("labels/", views.labels_page, name="labels"),
    path("labels/add-missing/", views.add_missing_labels, name="add_missing_labels"),
    path("labels/push/", views.push_missing_labels, name="push_missing_labels"),
    path("labels/reset/", views.reset_labels, name="reset_labels"),
    path("google/connect/", views.google_connect_start, name="google_connect"),
    path("google/callback/", views.google_callback, name="google_callback"),
    path("google/disconnect/", views.google_disconnect, name="google_disconnect"),
]
