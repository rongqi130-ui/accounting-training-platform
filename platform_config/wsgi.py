"""WSGI entry point for the release service."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "platform_config.settings_production")
application = get_wsgi_application()
