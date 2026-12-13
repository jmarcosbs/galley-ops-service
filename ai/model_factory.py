from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def build_order_model():
    from langchain_openai import ChatOpenAI

    if not settings.OPENAI_API_KEY:
        raise ImproperlyConfigured("Configure OPENAI_API_KEY")
    if not settings.OPENAI_MODEL:
        raise ImproperlyConfigured("Configure OPENAI_MODEL")
    return ChatOpenAI(
        model=settings.OPENAI_MODEL,
        api_key=settings.OPENAI_API_KEY,
        temperature=0,
        max_tokens=1024,
        timeout=30,
        max_retries=2,
    )
