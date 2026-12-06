import io
import zipfile
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from PIL import Image
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import User
from catalog.models import Category, Product
from catalog.qr_utils import (
    _compute_logo_badge_geometry,
    build_qr_scan_url,
    build_safe_redirect_url,
)


@pytest.fixture
def category():
    return Category.objects.create(name='Skincare', slug='skincare-qr-backend')


@pytest.fixture
def active_product(category):
    return Product.objects.create(
        name='Hydra Barrier Cream',
        slug='hydra-barrier-cream',
        category=category,
        price=2200,
        sku='SPLV-HBC-01',
        stock=20,
        is_active=True,
    )


@pytest.fixture
def inactive_product(category):
    return Product.objects.create(
        name='Hidden Serum',
        slug='hidden-serum',
        category=category,
        price=1900,
        sku='SPLV-HS-02',
        stock=5,
        is_active=False,
    )


@pytest.fixture
def admin_client():
    client = APIClient()
    admin_user = User.objects.create_superuser(
        email='qr-backend-admin@supplivix.com',
        password='AdminPassword123!',
        full_name='QR Backend Admin',
    )
    client.force_authenticate(user=admin_user)
    return client


@pytest.fixture
def regular_client():
    client = APIClient()
    user = User.objects.create_user(
        email='qr-backend-user@supplivix.com',
        password='UserPassword123!',
        full_name='Regular Buyer',
    )
    client.force_authenticate(user=user)
    return client


@pytest.fixture(autouse=True)
def _qr_site_base_url(settings):
    settings.SITE_BASE_URL = 'https://supplivix.com'


@pytest.mark.django_db
class TestPublicQRRedirectRoute:
    def setup_method(self):
        cache.clear()

    def teardown_method(self):
        cache.clear()

    def test_valid_qr_redirects_302_and_tracks_scan(self, active_product):
        client = APIClient()
        res = client.get(f'/qr/{active_product.qr_code_id}', follow=False)

        assert res.status_code == status.HTTP_302_FOUND
        assert res['Location'] == f'https://supplivix.com/products/{active_product.slug}'

        active_product.refresh_from_db()
        assert active_product.qr_scan_count == 1
        assert active_product.qr_last_scanned_at is not None

        # Updating slug later keeps the same qr_code_id redirecting to the new slug
        active_product.slug = 'hydra-barrier-cream-v2'
        active_product.save()

        res2 = client.get(f'/qr/{active_product.qr_code_id}/', follow=False)
        assert res2.status_code == status.HTTP_302_FOUND
        assert res2['Location'] == 'https://supplivix.com/products/hydra-barrier-cream-v2'

        active_product.refresh_from_db()
        assert active_product.qr_scan_count == 2

    def test_missing_or_inactive_product_redirects_to_shop(self, inactive_product):
        client = APIClient()

        res_missing = client.get('/qr/NoSuchCode', follow=False)
        assert res_missing.status_code == status.HTTP_302_FOUND
        assert res_missing['Location'] == 'https://supplivix.com/shop'

        res_inactive = client.get(f'/qr/{inactive_product.qr_code_id}', follow=False)
        assert res_inactive.status_code == status.HTTP_302_FOUND
        assert res_inactive['Location'] == 'https://supplivix.com/shop'

        inactive_product.refresh_from_db()
        assert inactive_product.qr_scan_count == 0
        assert inactive_product.qr_last_scanned_at is None

    @pytest.mark.parametrize(
        'bad_code',
        [
            'bad$code',
            'a' * 21,
            'http:evil',
            'code.html',
            'space code',
        ],
    )
    def test_invalid_qr_code_id_redirects_safely_to_shop(self, bad_code):
        client = APIClient()
        res = client.get(f'/qr/{bad_code}', follow=False)
        assert res.status_code == status.HTTP_302_FOUND
        assert res['Location'] == 'https://supplivix.com/shop'

    def test_open_redirect_prevention(self):
        assert build_safe_redirect_url('//evil.com/phish') == 'https://supplivix.com/shop'
        assert build_safe_redirect_url('https://evil.com') == 'https://supplivix.com/shop'
        assert build_safe_redirect_url('\\evil.com') == 'https://supplivix.com/shop'
        assert build_safe_redirect_url('/products/clean-slug') == 'https://supplivix.com/products/clean-slug'

    def test_public_qr_route_rate_limiting(self, active_product):
        client = APIClient()
        from rest_framework.throttling import ScopedRateThrottle

        with patch.object(ScopedRateThrottle, 'get_rate', return_value='3/min'):
            for _ in range(3):
                res = client.get(f'/qr/{active_product.qr_code_id}', follow=False)
                assert res.status_code == status.HTTP_302_FOUND

            throttled = client.get(f'/qr/{active_product.qr_code_id}', follow=False)
            assert throttled.status_code == status.HTTP_429_TOO_MANY_REQUESTS


@pytest.mark.django_db
class TestAdminProductQREndpoints:
    def test_qr_endpoints_require_admin_auth(self, regular_client, active_product):
        anon = APIClient()
        for url in (
            f'/api/admin/products/{active_product.id}/qr',
            f'/api/v1/admin/products/{active_product.id}/qr/',
            '/api/admin/products/qr/bulk',
            '/api/v1/admin/products/qr/bulk/',
        ):
            assert anon.get(url).status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
            assert regular_client.get(url).status_code == status.HTTP_403_FORBIDDEN

    def test_staff_without_products_perm_forbidden(self, active_product):
        staff = User.objects.create_user(
            email='orders-only@supplivix.com',
            password='StaffPassword123!',
            full_name='Orders Staff',
            is_staff=True,
            staff_permissions=['orders'],
        )
        client = APIClient()
        client.force_authenticate(user=staff)

        assert client.get(f'/api/admin/products/{active_product.id}/qr').status_code == status.HTTP_403_FORBIDDEN
        assert client.get('/api/admin/products/qr/bulk').status_code == status.HTTP_403_FORBIDDEN

    def test_single_product_qr_png_default_1024(self, admin_client, active_product):
        expected_url = build_qr_scan_url(active_product.qr_code_id)
        assert expected_url == f'https://supplivix.com/qr/{active_product.qr_code_id}'

        with patch('core.admin_views.generate_qr_png_bytes', wraps=__import__('catalog.qr_utils', fromlist=['generate_qr_png_bytes']).generate_qr_png_bytes) as mock_png:
            res = admin_client.get(f'/api/admin/products/{active_product.id}/qr')

        mock_png.assert_called_once_with(expected_url, size=1024)
        assert res.status_code == status.HTTP_200_OK
        assert res['Content-Type'] == 'image/png'
        assert res['Content-Disposition'] == 'attachment; filename="supplivix-splv-hbc-01-qr.png"'

        img = Image.open(io.BytesIO(res.content))
        assert img.size == (1024, 1024)
        # Quiet zone corner pixel must be pure white
        assert img.getpixel((0, 0)) == (255, 255, 255)

    def test_single_product_qr_custom_size_and_v1_route(self, admin_client, active_product):
        res = admin_client.get(f'/api/v1/admin/products/{active_product.id}/qr/?format=png&size=512')
        assert res.status_code == status.HTTP_200_OK
        img = Image.open(io.BytesIO(res.content))
        assert img.size == (512, 512)

    def test_single_product_qr_svg(self, admin_client, active_product):
        res = admin_client.get(f'/api/admin/products/{active_product.id}/qr?format=svg')
        assert res.status_code == status.HTTP_200_OK
        assert res['Content-Type'] == 'image/svg+xml'
        assert res['Content-Disposition'] == 'attachment; filename="supplivix-splv-hbc-01-qr.svg"'

        svg_text = res.content.decode('utf-8')
        assert '<svg' in svg_text
        assert 'fill="#ffffff"' in svg_text
        assert 'fill="#000000"' in svg_text

    def test_single_product_qr_validation_and_404(self, admin_client, active_product):
        assert admin_client.get('/api/admin/products/999999/qr').status_code == status.HTTP_404_NOT_FOUND
        assert admin_client.get(f'/api/admin/products/{active_product.id}/qr?format=pdf').status_code == status.HTTP_400_BAD_REQUEST
        assert admin_client.get(f'/api/admin/products/{active_product.id}/qr?size=abc').status_code == status.HTTP_400_BAD_REQUEST
        assert admin_client.get(f'/api/admin/products/{active_product.id}/qr?size=50').status_code == status.HTTP_400_BAD_REQUEST

    def test_bulk_qr_zip_selected_and_all(self, admin_client, active_product, inactive_product):
        res_selected = admin_client.get(f'/api/admin/products/qr/bulk?ids={active_product.id}')
        assert res_selected.status_code == status.HTTP_200_OK
        assert res_selected['Content-Type'] == 'application/zip'
        assert res_selected['Content-Disposition'] == 'attachment; filename="supplivix-products-qr.zip"'

        with zipfile.ZipFile(io.BytesIO(res_selected.content), 'r') as zf:
            names = zf.namelist()
            assert names == ['supplivix-splv-hbc-01-qr.png']
            img = Image.open(io.BytesIO(zf.read(names[0])))
            assert img.size == (1024, 1024)

        # Omitting ids includes all products (both active and inactive)
        res_all = admin_client.get('/api/v1/admin/products/qr/bulk/')
        assert res_all.status_code == status.HTTP_200_OK
        with zipfile.ZipFile(io.BytesIO(res_all.content), 'r') as zf:
            assert set(zf.namelist()) == {
                'supplivix-splv-hbc-01-qr.png',
                'supplivix-splv-hs-02-qr.png',
            }

    def test_bulk_qr_validation_and_404(self, admin_client):
        assert admin_client.get('/api/admin/products/qr/bulk?ids=abc').status_code == status.HTTP_400_BAD_REQUEST
        assert admin_client.get('/api/admin/products/qr/bulk?ids=999999').status_code == status.HTTP_404_NOT_FOUND

    def test_label_endpoint_requires_admin_auth(self, regular_client, active_product):
        anon = APIClient()
        for url in (
            f'/api/admin/products/{active_product.id}/qr/label',
            f'/api/v1/admin/products/{active_product.id}/qr/label/',
        ):
            assert anon.get(url).status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
            assert regular_client.get(url).status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.parametrize(
        'size_key,expected_cm',
        [
            ('small', 3.0),
            ('medium', 5.0),
            ('large', 8.0),
        ],
    )
    def test_label_png_sizes_at_min_300_dpi(self, admin_client, active_product, size_key, expected_cm):
        res = admin_client.get(
            f'/api/admin/products/{active_product.id}/qr/label?size={size_key}&format=png'
        )
        assert res.status_code == status.HTTP_200_OK
        assert res['Content-Type'] == 'image/png'
        assert res['Content-Disposition'] == (
            f'attachment; filename="supplivix-splv-hbc-01-label-{size_key}.png"'
        )

        img = Image.open(io.BytesIO(res.content))
        dpi_x, dpi_y = img.info['dpi']
        assert round(dpi_x) >= 300
        assert round(dpi_y) >= 300
        width_cm = img.width / dpi_x * 2.54
        height_cm = img.height / dpi_y * 2.54
        assert abs(width_cm - expected_cm) < 0.05
        assert abs(height_cm - expected_cm) < 0.05

    def test_label_svg_contains_required_text_and_vector_qr(self, admin_client, active_product):
        res = admin_client.get(
            f'/api/v1/admin/products/{active_product.id}/qr/label/?size=large&format=svg'
        )
        assert res.status_code == status.HTTP_200_OK
        assert res['Content-Type'] == 'image/svg+xml'
        assert res['Content-Disposition'] == 'attachment; filename="supplivix-splv-hbc-01-label-large.svg"'

        svg_text = res.content.decode('utf-8')
        assert 'width="8cm" height="8cm"' in svg_text
        assert active_product.name in svg_text
        assert 'Scan to view on Supplivix' in svg_text
        assert 'https://supplivix.com' in svg_text
        assert 'fill="#ffffff"' in svg_text
        assert 'fill="#000000"' in svg_text

    def test_label_center_logo_area_budget_and_output(self, admin_client, active_product):
        badge_w, badge_h, pad = _compute_logo_badge_geometry(
            qr_total_px=600,
            qr_modules_count=33,
            logo_aspect=1.5,
        )
        matrix_px = 600 * (33 / (33 + 8))
        coverage_ratio = (badge_w * badge_h) / (matrix_px ** 2)
        assert coverage_ratio <= 0.20
        assert pad >= 3

        res_plain = admin_client.get(
            f'/api/admin/products/{active_product.id}/qr/label?size=medium&format=png&logo=false'
        )
        res_logo = admin_client.get(
            f'/api/admin/products/{active_product.id}/qr/label?size=medium&format=png&logo=true'
        )
        assert res_plain.status_code == status.HTTP_200_OK
        assert res_logo.status_code == status.HTTP_200_OK
        assert res_logo.content != res_plain.content

        res_svg_logo = admin_client.get(
            f'/api/admin/products/{active_product.id}/qr/label?size=small&format=svg&logo=true'
        )
        assert res_svg_logo.status_code == status.HTTP_200_OK
        assert 'data:image/png;base64,' in res_svg_logo.content.decode('utf-8')

    def test_label_validation_and_404(self, admin_client, active_product):
        assert admin_client.get('/api/admin/products/999999/qr/label').status_code == status.HTTP_404_NOT_FOUND
        assert admin_client.get(f'/api/admin/products/{active_product.id}/qr/label?size=xlarge').status_code == status.HTTP_400_BAD_REQUEST
        assert admin_client.get(f'/api/admin/products/{active_product.id}/qr/label?format=bmp').status_code == status.HTTP_400_BAD_REQUEST

    def test_qr_analytics_overview_and_no_n_plus_one(self, admin_client, category):
        now = timezone.now()
        products = [
            Product.objects.create(
                name=f'Analytics Product {i}',
                slug=f'analytics-product-{i}',
                category=category,
                price=1500 + i,
                sku=f'SPLV-AN-{i:02d}',
                stock=10,
                qr_scan_count=i * 3,
                qr_last_scanned_at=now if i > 0 else None,
            )
            for i in range(8)
        ]

        with CaptureQueriesContext(connection) as overview_queries:
            res = admin_client.get('/api/v1/admin/overview/')

        assert res.status_code == status.HTTP_200_OK
        assert res.data['total_qr_scans'] == sum(p.qr_scan_count for p in products)
        top_scanned = res.data['top_scanned_products']
        assert len(top_scanned) == 5
        assert [item['qr_scan_count'] for item in top_scanned] == [21, 18, 15, 12, 9]
        assert set(top_scanned[0].keys()) == {
            'id', 'name', 'sku', 'qr_code_id', 'qr_scan_count', 'qr_last_scanned_at',
        }

        # List endpoint sorted by -qr_scan_count uses constant query count (no N+1)
        with CaptureQueriesContext(connection) as list_queries:
            list_res = admin_client.get('/api/v1/admin/products/?ordering=-qr_scan_count')
        assert list_res.status_code == status.HTTP_200_OK
        assert list_res.data['results'][0]['qr_scan_count'] == 21
        assert list_res.data['results'][0]['qr_last_scanned_at'] is not None
        assert len(list_queries) <= 6
        assert len(overview_queries) <= 20

    def test_deleted_product_qr_redirects_to_shop(self, category):
        prod = Product.objects.create(
            name='Temporary Product',
            slug='temporary-product',
            category=category,
            price=1000,
            sku='SPLV-DEL-01',
            stock=5,
            is_active=True,
        )
        qr_id = prod.qr_code_id
        prod.delete()

        client = APIClient()
        res = client.get(f'/qr/{qr_id}', follow=False)
        assert res.status_code == status.HTTP_302_FOUND
        assert res['Location'] == 'https://supplivix.com/shop'

    def test_qr_redirect_supports_auto_slug_with_parentheses(self, category):
        prod = Product.objects.create(
            name='Vitamin C (1000mg)',
            slug='vitamin-c-(1000mg)',
            category=category,
            price=1600,
            sku='SPLV-VC-1000',
            stock=12,
            is_active=True,
        )
        client = APIClient()
        res = client.get(f'/qr/{prod.qr_code_id}', follow=False)
        assert res.status_code == status.HTTP_302_FOUND
        assert res['Location'] == 'https://supplivix.com/products/vitamin-c-%281000mg%29'

    def test_qr_download_returns_503_if_site_base_url_missing(self, admin_client, active_product, settings, monkeypatch):
        monkeypatch.delenv('SITE_BASE_URL', raising=False)
        settings.SITE_BASE_URL = ''
        res = admin_client.get(f'/api/admin/products/{active_product.id}/qr')
        assert res.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
