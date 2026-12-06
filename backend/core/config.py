"""Configuration helpers for reading environment-backed site settings."""

import os

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def get_site_base_url(required: bool = True) -> str:
    """
    Return the configured public site base URL without a trailing slash.

    Reads ``settings.SITE_BASE_URL`` first and falls back to the
    ``SITE_BASE_URL`` environment variable. Raises ``ImproperlyConfigured``
    if ``required=True`` and no value is configured.
    """
    raw = getattr(settings, 'SITE_BASE_URL', '') or os.environ.get('SITE_BASE_URL', '')
    base_url = str(raw).strip().rstrip('/')
    if required and not base_url:
        raise ImproperlyConfigured('SITE_BASE_URL environment variable must be configured.')
    return base_url
