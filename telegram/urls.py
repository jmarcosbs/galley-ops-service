from django.urls import path

from telegram.views import webhook

urlpatterns = [path("webhook/", webhook, name="telegram-webhook")]
