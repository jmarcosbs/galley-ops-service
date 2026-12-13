import os
from pathlib import Path
from datetime import timedelta

from corsheaders.defaults import default_headers
from kombu import Exchange, Queue


# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY")

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get("DEBUG", "false").lower() == "true"

# ALB termina HTTPS e repassa o protocolo original por este header.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

def env_list(key: str, fallback: list[str]) -> list[str]:
    raw_value = os.environ.get(key)
    if not raw_value:
        return fallback
    parsed = [item.strip() for item in raw_value.split(",") if item.strip()]
    return parsed or fallback


SERVICE_DOMAIN = os.environ.get("SERVICE_DOMAIN", "service.example.galleyops.com")
APP_DOMAIN = os.environ.get("APP_DOMAIN", "app.example.galleyops.com")
PUBLIC_SITE_DOMAIN = os.environ.get("PUBLIC_SITE_DOMAIN", "example.galleyops.com")

DEFAULT_ALLOWED_HOSTS = [
    SERVICE_DOMAIN,
    APP_DOMAIN,
    PUBLIC_SITE_DOMAIN,
    "127.0.0.1",
    "localhost",
]

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", DEFAULT_ALLOWED_HOSTS)

DEFAULT_CSRF_TRUSTED_ORIGINS = [
    f"https://{SERVICE_DOMAIN}",
    f"https://{APP_DOMAIN}",
    f"https://{PUBLIC_SITE_DOMAIN}",
]

CSRF_TRUSTED_ORIGINS = env_list(
    "DJANGO_CSRF_TRUSTED_ORIGINS", DEFAULT_CSRF_TRUSTED_ORIGINS
)

DEFAULT_CORS_ALLOWED_ORIGINS = DEFAULT_CSRF_TRUSTED_ORIGINS + [
    "http://localhost:3000",
    "http://localhost:4321",
]

CORS_ALLOWED_ORIGINS = env_list(
    "DJANGO_CORS_ALLOWED_ORIGINS", DEFAULT_CORS_ALLOWED_ORIGINS
)

CORS_ALLOW_HEADERS = list(default_headers) + [
    "Idempotency-Key",
    "idempotency-key",
]

# Application definition

INSTALLED_APPS = [
    "jazzmin",
    "admin_extra_buttons",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "channels",
    "corsheaders",
    "rest_framework",
    "menu",
    "ai.apps.AiConfig",
    "telegram.apps.TelegramConfig",
    "common",
    "dashboard",
    "orders.apps.OrdersConfig",
    "nfce",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "core.middleware.HealthCheckHostMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "idempotency_key.middleware.ExemptIdempotencyKeyMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "core.urls"

ASGI_APPLICATION = "core.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "core.wsgi.application"


REDIS_HOST = os.environ.get("REDIS_HOST")
REDIS_PORT = os.environ.get("REDIS_PORT", "6379")
REDIS_TLS = os.environ.get("REDIS_TLS", "false").lower() == "true"
REDIS_SCHEME = "rediss" if REDIS_TLS else "redis"
REDIS_SSL_QUERY = "?ssl_cert_reqs=required" if REDIS_TLS else ""

if REDIS_HOST:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {
                "hosts": [
                    f"{REDIS_SCHEME}://{REDIS_HOST}:{REDIS_PORT}/0{REDIS_SSL_QUERY}"
                ],
            },
        }
    }
else:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer",
        }
    }

CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL")
if not CELERY_BROKER_URL:
    if REDIS_HOST:
        CELERY_BROKER_URL = (
            f"{REDIS_SCHEME}://{REDIS_HOST}:{REDIS_PORT}/0{REDIS_SSL_QUERY}"
        )
    else:
        CELERY_BROKER_URL = "redis://localhost:6379/0"

CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", CELERY_BROKER_URL)
CELERY_TASK_ALWAYS_EAGER = (
    os.environ.get("CELERY_TASK_ALWAYS_EAGER", "false").lower() == "true"
)
CELERY_TASK_TIME_LIMIT = int(os.environ.get("CELERY_TASK_TIME_LIMIT", "120"))
CELERY_TASK_SOFT_TIME_LIMIT = int(os.environ.get("CELERY_TASK_SOFT_TIME_LIMIT", "90"))
CELERY_TASK_QUEUES = (
    Queue("default", Exchange("default"), routing_key="default"),
    Queue("notifications", Exchange("notifications"), routing_key="notifications"),
    Queue("kitchen", Exchange("kitchen"), routing_key="kitchen"),
    Queue("bar", Exchange("bar"), routing_key="bar"),
    Queue("printing", Exchange("printing"), routing_key="printing"),
)
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_TASK_DEFAULT_EXCHANGE = "default"
CELERY_TASK_DEFAULT_ROUTING_KEY = "default"


# Database
# https://docs.djangoproject.com/en/5.2/ref/settings/#databases

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "app"),
        "USER": os.environ.get("POSTGRES_USER", "postgres"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "postgres"),
        "HOST": os.environ.get("POSTGRES_HOST", "db"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}

default_cache_backend = {
    "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    "LOCATION": "galley-ops-default-cache",
}

if REDIS_HOST:
    default_cache_backend = {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": f"{REDIS_SCHEME}://{REDIS_HOST}:{REDIS_PORT}/1{REDIS_SSL_QUERY}",
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
        },
    }

CACHES = {
    "default": default_cache_backend,
}

IDEMPOTENCY_KEY = {
    "STORAGE": {
        "CLASS": "idempotency_key.storage.CacheKeyStorage",
        "CACHE_NAME": "default",
    },
}

if REDIS_HOST:
    IDEMPOTENCY_KEY["LOCK"] = {
        "CLASS": "idempotency_key.locks.redis.MultiProcessRedisLock",
        "LOCATION": f"{REDIS_SCHEME}://{REDIS_HOST}:{REDIS_PORT}/1{REDIS_SSL_QUERY}",
        "NAME": "galley-ops-idempotency-lock",
        "TTL": 30,
        "ENABLE": True,
        "TIMEOUT": 1,
    }


# Password validation
# https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# Internationalization
# https://docs.djangoproject.com/en/5.2/topics/i18n/

LANGUAGE_CODE = "pt-BR"
LANGUAGES = [
    ("pt-BR", "Português (Brasil)"),
    ("en-US", "English"),
    ("es-ES", "Espanhol"),
]

TIME_ZONE = "America/Sao_Paulo"

USE_I18N = True

USE_TZ = True

# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.2/howto/static-files/

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}


# Default primary key field type
# https://docs.djangoproject.com/en/5.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{levelname}] {asctime} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "django.request": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
        "django.db.backends": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },
    },
}

# AI configuration; no network access during Django startup.
AWS_REGION = os.environ.get("AWS_REGION", "us-east-2")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")

TELEGRAM_TOKEN = os.environ.get('TELEGRAM_TOKEN', '')

TELEGRAM_WEBHOOK_SECRET = os.environ.get('TELEGRAM_WEBHOOK_SECRET', '')
TELEGRAM_BOT_KEY = os.environ.get('TELEGRAM_BOT_KEY', TELEGRAM_TOKEN.split(':')[0] or 'default')
TELEGRAM_MAX_VOICE_SECONDS = int(os.environ.get('TELEGRAM_MAX_VOICE_SECONDS', '60'))
TELEGRAM_MAX_VOICE_BYTES = int(os.environ.get('TELEGRAM_MAX_VOICE_BYTES', str(10 * 1024 * 1024)))
