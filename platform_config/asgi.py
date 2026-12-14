"""ASGI entry point for a separately validated deployment."""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "platform_config.settings_production")
application = get_asgi_application()
