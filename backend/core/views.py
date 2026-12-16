"""
Core views including health check endpoint with database retry logic for Neon.
"""

import mimetypes
import time

from django.conf import settings
from django.db import connection
from django.http import Http404, HttpResponse, JsonResponse
from django.views.static import serve
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny

from catalog.models import ProductImage


@api_view(['GET', 'HEAD', 'OPTIONS'])
@permission_classes([AllowAny])
def health_check(request):
    """
    Health check endpoint running SELECT 1 with retry on first attempt.
    Supports Neon serverless database wake-up and Render keep-alive heartbeat.
    """
    if request.method == 'OPTIONS':
        response = JsonResponse({'status': 'ok'})
        response['Allow'] = 'GET, HEAD, OPTIONS'
        return response

    db_status = 'disconnected'
    retries = 3
    delay = 1.0

    is_quick = request.GET.get('quick') in ('1', 'true', 'yes')

    if not is_quick:
        for attempt in range(retries):
            try:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT 1;')
                    row = cursor.fetchone()
                    if row and row[0] == 1:
                        db_status = 'connected'
                        break
            except Exception:
                if attempt < retries - 1:
                    time.sleep(delay)
                    delay *= 1.5
                else:
                    db_status = 'error'
    else:
        db_status = 'skipped'

    status_code = 200 if db_status in ('connected', 'skipped') else 503
    response = JsonResponse(
        {
            'status': 'healthy' if status_code == 200 else 'unhealthy',
            'database': db_status,
            'service': 'supplivix-backend',
            'timestamp': int(time.time()),
        },
        status=status_code
    )
    # Ensure intermediate proxies, CDNs, and browsers do not cache heartbeat keep-alive responses
    response['Cache-Control'] = 'no-cache, no-store, must-revalidate, max-age=0'
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'
    return response


def serve_media_with_db_fallback(request, path):
    """
    Serve media files from MEDIA_ROOT on disk, falling back to persisted
    ProductImage.image_data in PostgreSQL when ephemeral container disk resets.
    """
    try:
        return serve(request, path, document_root=settings.MEDIA_ROOT)
    except Http404:
        clean_path = path.lstrip('/')
        img = (
            ProductImage.objects.filter(image=clean_path)
            .exclude(image_data__isnull=True)
            .only('image_data', 'content_type')
            .first()
        )
        if not img or not img.image_data:
            raise
        content_type = img.content_type or mimetypes.guess_type(clean_path)[0] or 'application/octet-stream'
        response = HttpResponse(bytes(img.image_data), content_type=content_type)
        response['Cache-Control'] = 'public, max-age=86400'
        return response
