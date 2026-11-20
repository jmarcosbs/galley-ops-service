from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def build_order_model():
    from langchain_google_genai import ChatGoogleGenerativeAI

    if not settings.AI_MODEL or not settings.GOOGLE_CLOUD_PROJECT:
        raise ImproperlyConfigured("Configure AI_MODEL and GOOGLE_CLOUD_PROJECT")
    return ChatGoogleGenerativeAI(
        model=settings.AI_MODEL,
        project=settings.GOOGLE_CLOUD_PROJECT,
        location=settings.GOOGLE_CLOUD_LOCATION,
        vertexai=True,
        timeout=30,
        max_retries=2,
    )
