import os
import sys
from pathlib import Path

import certifi
from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent

_LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1"}
_raw_db_host = os.environ.get("DB_HOST", "").strip()
_website_hostname = os.environ.get("WEBSITE_HOSTNAME", "").strip()
_django_env = os.environ.get("DJANGO_ENV", "").strip().lower()

IS_PRODUCTION = bool(
    _website_hostname
    or os.environ.get("WEBSITE_SITE_NAME", "").strip()
    or _django_env in ("production", "prod")
    or "gunicorn" in " ".join(sys.argv).lower()
    or "gunicorn" in os.environ.get("SERVER_SOFTWARE", "").lower()
    or _raw_db_host.lower() not in _LOCAL_HOSTS
)

DEBUG = os.environ.get("DEBUG", "False").strip().lower() in ("true", "1", "yes")
if IS_PRODUCTION and DEBUG:
    raise ImproperlyConfigured(
        "DEBUG no puede ser True en un entorno de producción."
    )

SECRET_KEY = os.environ.get("SECRET_KEY", "").strip()
if not SECRET_KEY:
    if IS_PRODUCTION:
        raise ImproperlyConfigured(
            "La variable de entorno SECRET_KEY es obligatoria en producción."
        )
    SECRET_KEY = get_random_secret_key()


def _parse_csv_env(
    env_name,
    default,
    *,
    forbid_wildcards=True,
    forbid_leading_dot=False,
    allowed_schemes=None,
):
    raw_value = os.environ.get(env_name, "")
    if raw_value.strip():
        values = [item.strip() for item in raw_value.split(",") if item.strip()]
    else:
        values = list(default)

    for item in values:
        if forbid_wildcards and "*" in item:
            raise ImproperlyConfigured(f"{env_name} no permite comodines ('*').")
        if forbid_leading_dot and item.startswith("."):
            raise ImproperlyConfigured(
                f"{env_name} no permite comodines implícitos con punto inicial ('{item}')."
            )
        if allowed_schemes and not item.startswith(allowed_schemes):
            schemes_str = " o ".join(allowed_schemes)
            raise ImproperlyConfigured(
                f"{env_name} requiere orígenes con esquema {schemes_str} "
                f"(valor inválido: '{item}')."
            )
    return values


_default_allowed_hosts = (
    ([_website_hostname] if _website_hostname else [])
    if IS_PRODUCTION
    else ["localhost", "127.0.0.1"]
)
ALLOWED_HOSTS = _parse_csv_env(
    "ALLOWED_HOSTS",
    _default_allowed_hosts,
    forbid_wildcards=True,
    forbid_leading_dot=True,
)
if IS_PRODUCTION and not ALLOWED_HOSTS:
    raise ImproperlyConfigured("ALLOWED_HOSTS es obligatorio en producción.")

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django_filters',                 # necesarios para los filtros de DRF
    'rest_framework',
    'rest_framework.authtoken',       # conserva soporte de tokens de DRF
    'corsheaders',                    # librería CORS actualizada
    'app_evalpro_api',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',     # CORS debe ir antes de CommonMiddleware
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

# Configuración de CORS y CSRF sin comodines
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOW_CREDENTIALS = True

_origin_schemes = ("https://",) if IS_PRODUCTION else ("http://", "https://")

_default_cors_origins = (
    [] if IS_PRODUCTION else ["http://localhost:4200", "http://127.0.0.1:4200"]
)
CORS_ALLOWED_ORIGINS = _parse_csv_env(
    "CORS_ALLOWED_ORIGINS",
    _default_cors_origins,
    forbid_wildcards=True,
    allowed_schemes=_origin_schemes,
)

_default_csrf_origins = (
    ([f"https://{_website_hostname}"] if _website_hostname else [])
    if IS_PRODUCTION
    else [
        "http://localhost:4200",
        "http://127.0.0.1:4200",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]
)
CSRF_TRUSTED_ORIGINS = _parse_csv_env(
    "CSRF_TRUSTED_ORIGINS",
    _default_csrf_origins,
    forbid_wildcards=True,
    allowed_schemes=_origin_schemes,
)

if IS_PRODUCTION:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_CONTENT_TYPE_NOSNIFF = True

ROOT_URLCONF = 'app_evalpro_api.urls'

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_USE_FINDERS = not IS_PRODUCTION

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'app_evalpro_api.wsgi.application'

_has_db_env = any(
    k in os.environ and os.environ[k] != ""
    for k in ("DB_NAME", "DB_USER", "DB_PASSWORD", "DB_HOST", "DB_PORT")
)

if IS_PRODUCTION or _has_db_env:
    db_name = os.environ.get("DB_NAME", "" if IS_PRODUCTION else "app_evalpro_db").strip()
    db_user = os.environ.get("DB_USER", "" if IS_PRODUCTION else "root").strip()
    db_password = os.environ.get("DB_PASSWORD", "")
    db_host = os.environ.get("DB_HOST", "" if IS_PRODUCTION else "127.0.0.1").strip()
    db_port = os.environ.get("DB_PORT", "3306").strip() or "3306"

    if IS_PRODUCTION:
        missing_db = [
            name
            for name, val in (
                ("DB_NAME", db_name),
                ("DB_USER", db_user),
                ("DB_PASSWORD", db_password),
                ("DB_HOST", db_host),
            )
            if not val
        ]
        if missing_db:
            raise ImproperlyConfigured(
                "Faltan variables de entorno de base de datos obligatorias en producción: "
                + ", ".join(missing_db)
                + "."
            )

    db_options = {"charset": "utf8mb4"}
    if db_host.lower() not in {"localhost", "127.0.0.1", "::1"}:
        ssl_ca = (
            os.environ.get("DB_SSL_CA", "").strip()
            or (
                "/etc/ssl/certs/ca-certificates.crt"
                if os.path.exists("/etc/ssl/certs/ca-certificates.crt")
                else certifi.where()
            )
        )
        db_options["ssl"] = {"ca": ssl_ca}

    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.mysql',
            'NAME': db_name,
            'USER': db_user,
            'PASSWORD': db_password,
            'HOST': db_host,
            'PORT': db_port,
            'OPTIONS': db_options,
        }
    }
elif (BASE_DIR / "my.cnf").is_file():
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.mysql',
            'OPTIONS': {
                'read_default_file': str(BASE_DIR / "my.cnf"),
                'charset': 'utf8mb4',
            }
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.mysql',
            'NAME': 'app_evalpro_db',
            'USER': 'root',
            'PASSWORD': '',
            'HOST': '127.0.0.1',
            'PORT': '3306',
            'OPTIONS': {
                'charset': 'utf8mb4',
            }
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = "America/Mexico_City"
USE_I18N = True
USE_L10N = True
USE_TZ = True

REST_FRAMEWORK = {
    'COERCE_DECIMAL_TO_STRING': False,
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 10,
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework.authentication.SessionAuthentication',
        'rest_framework.authentication.TokenAuthentication',
        'app_evalpro_api.models.BearerTokenAuthentication',
    ),
    'DEFAULT_FILTER_BACKENDS': (
        'django_filters.rest_framework.DjangoFilterBackend',
    ),
    'DEFAULT_THROTTLE_RATES': {
        'change_password': '5/min',
    },
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Configuración de correo para OTP
_default_email_backend = (
    'django.core.mail.backends.smtp.EmailBackend'
    if IS_PRODUCTION
    else 'django.core.mail.backends.console.EmailBackend'
)
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "").strip() or _default_email_backend
EMAIL_HOST = os.environ.get("EMAIL_HOST", "").strip()
try:
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587").strip() or "587")
except ValueError as exc:
    raise ImproperlyConfigured("EMAIL_PORT debe ser un número entero válido.") from exc
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "True").strip().lower() in ("true", "1", "yes")
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "").strip() or 'no-reply@evalpro.com'
