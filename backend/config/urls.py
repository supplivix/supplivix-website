"""
Root URL configuration for Supplivix e-commerce backend.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path

from catalog.views import ProductQRRedirectView
from core.admin_views import AdminProductQRBulkView, AdminProductQRLabelView, AdminProductQRView
from core.seo_views import (
    llms_txt,
    robots_txt,
    sitemap_xml,
    spa_shell_view,
    structured_data_meta,
)
from core.views import health_check

urlpatterns = [
    # Emergency fallback access for Django admin on a non-obvious obscure path
    path('emergency-vault-admin/', admin.site.urls),
    path('robots.txt', robots_txt, name='robots-txt'),
    path('sitemap.xml', sitemap_xml, name='sitemap-xml'),
    path('llms.txt', llms_txt, name='llms-txt'),
    path('health/', health_check, name='health-check-root'),
    path('healthz/', health_check, name='healthz-check-root'),
    path('ping/', health_check, name='ping-check-root'),
    path('api/health/', health_check, name='health-check'),
    path('api/v1/health/', health_check, name='health-check-v1'),
    path('api/v1/seo/organization/', structured_data_meta, name='seo-org'),
    path('api/v1/', include('core.urls')),
    # QR Redirect & /api/admin QR endpoints
    path('qr/', ProductQRRedirectView.as_view(), name='product-qr-redirect-root'),
    re_path(r'^qr/(?P<qr_code_id>[^/]+)/?$', ProductQRRedirectView.as_view(), name='product-qr-redirect'),
    re_path(r'^api/admin/products/(?P<pk>\d+)/qr/?$', AdminProductQRView.as_view(), name='api-admin-product-qr'),
    re_path(r'^api/admin/products/(?P<pk>\d+)/qr/label/?$', AdminProductQRLabelView.as_view(), name='api-admin-product-qr-label'),
    re_path(r'^api/admin/products/qr/bulk/?$', AdminProductQRBulkView.as_view(), name='api-admin-products-qr-bulk'),
]

from django.views.static import serve

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

# SPA Shell catch-all view with SSR head tag injection and noscript DB content
urlpatterns += [
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
    re_path(r'^(?P<path>.*)$', spa_shell_view, name='spa-shell'),
]
