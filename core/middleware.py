"""Small adjustments for infrastructure health checks."""

from django.conf import settings


class HealthCheckHostMiddleware:
    """Use the configured host for ALB checks sent to a task's private IP."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/health/":
            request.META["HTTP_HOST"] = settings.SERVICE_DOMAIN
        return self.get_response(request)
