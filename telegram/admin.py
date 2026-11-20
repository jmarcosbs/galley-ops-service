from django.contrib import admin

from telegram.models import TelegramAccount


@admin.register(TelegramAccount)
class TelegramAccountAdmin(admin.ModelAdmin):
    list_display = ["user", "telegram_user_id", "active"]
    list_filter = ["active"]
    search_fields = ["user__username", "=telegram_user_id"]
    autocomplete_fields = ["user"]
