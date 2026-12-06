import re
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import User
from catalog.models import Category, Product, generate_unique_qr_code_id
from core.config import get_site_base_url

URL_SAFE_QR_RE = re.compile(r'^[A-Za-z0-9]{8,10}$')


@pytest.fixture
def category():
    return Category.objects.create(name='Multivitamins', slug='multivitamins-qr-test')


@pytest.fixture
def admin_client():
    client = APIClient()
    admin_user = User.objects.create_superuser(
        email='qr-admin@supplivix.com',
        password='AdminPassword123!',
        full_name='QR Admin',
    )
    client.force_authenticate(user=admin_user)
    return client


@pytest.mark.django_db
class TestProductQRDataLayer:
    def test_product_auto_generates_qr_code_id_and_defaults(self, category):
        p1 = Product.objects.create(
            name='Daily Multi 60s',
            slug='daily-multi-60s-qr',
            category=category,
            price=2450,
            sku='QR-TEST-001',
            stock=25,
        )
        p2 = Product.objects.create(
            name='Glow Serum 30ml',
            slug='glow-serum-30ml-qr',
            category=category,
            price=1850,
            sku='QR-TEST-002',
            stock=15,
        )

        assert p1.qr_code_id is not None
        assert p2.qr_code_id is not None
        assert URL_SAFE_QR_RE.match(p1.qr_code_id)
        assert URL_SAFE_QR_RE.match(p2.qr_code_id)
        assert p1.qr_code_id != p2.qr_code_id
        assert p1.qr_scan_count == 0
        assert p1.qr_last_scanned_at is None

    def test_bulk_create_assigns_unique_qr_code_ids(self, category):
        products = [
            Product(
                name=f'Bulk QR Product {i}',
                slug=f'bulk-qr-product-{i}',
                category=category,
                price=1000 + i,
                sku=f'QR-BULK-{i:03d}',
                stock=10,
            )
            for i in range(15)
        ]
        Product.objects.bulk_create(products)

        created = list(Product.objects.filter(sku__startswith='QR-BULK-'))
        assert len(created) == 15
        codes = [p.qr_code_id for p in created]
        assert all(code and URL_SAFE_QR_RE.match(code) for code in codes)
        assert len(set(codes)) == 15

    def test_qr_code_id_is_permanent_across_updates(self, category):
        product = Product.objects.create(
            name='Original Name',
            slug='original-name-qr',
            category=category,
            price=2000,
            sku='QR-PERM-001',
            stock=10,
        )
        original_qr = product.qr_code_id

        product.name = 'Renamed Product'
        product.slug = 'renamed-product-qr'
        product.price = 2999
        product.save()

        product.refresh_from_db()
        assert product.qr_code_id == original_qr

        # Direct mutation attempt on instance must also be rejected/preserved
        product.qr_code_id = 'TAMPERED'
        product.save(update_fields=['qr_code_id'])

        product.refresh_from_db()
        assert product.qr_code_id == original_qr

    def test_collision_handling_in_qr_generation(self, category):
        existing = Product.objects.create(
            name='Existing Product',
            slug='existing-product-qr',
            category=category,
            price=1500,
            sku='QR-COLL-001',
            stock=5,
        )
        with patch(
            'catalog.models.generate_qr_code_id',
            side_effect=[existing.qr_code_id, 'FreshQr9'],
        ):
            generated = generate_unique_qr_code_id()
        assert generated == 'FreshQr9'

    def test_backfill_command_populates_missing_and_is_idempotent(self, category):
        p_existing = Product.objects.create(
            name='Already Has QR',
            slug='already-has-qr',
            category=category,
            price=1200,
            sku='QR-BF-001',
            stock=5,
        )
        p_missing_null = Product.objects.create(
            name='Missing Null QR',
            slug='missing-null-qr',
            category=category,
            price=1300,
            sku='QR-BF-002',
            stock=5,
        )
        p_missing_empty = Product.objects.create(
            name='Missing Empty QR',
            slug='missing-empty-qr',
            category=category,
            price=1400,
            sku='QR-BF-003',
            stock=5,
        )

        # Simulate legacy pre-migration rows without qr_code_id
        Product.objects.filter(pk=p_missing_null.pk).update(qr_code_id=None)
        Product.objects.filter(pk=p_missing_empty.pk).update(qr_code_id='')

        original_existing_code = p_existing.qr_code_id

        # Dry run leaves DB untouched
        dry_out = StringIO()
        call_command('backfill_product_qr_codes', '--dry-run', stdout=dry_out)
        assert '2 product(s)' in dry_out.getvalue()
        p_missing_null.refresh_from_db()
        assert p_missing_null.qr_code_id is None

        # First run with forced collision on first candidate
        out1 = StringIO()
        with patch(
            'catalog.models.generate_qr_code_id',
            side_effect=[original_existing_code, 'Backfl01', 'Backfl02'],
        ):
            call_command('backfill_product_qr_codes', stdout=out1)

        p_existing.refresh_from_db()
        p_missing_null.refresh_from_db()
        p_missing_empty.refresh_from_db()

        assert p_existing.qr_code_id == original_existing_code
        assert p_missing_null.qr_code_id == 'Backfl01'
        assert p_missing_empty.qr_code_id == 'Backfl02'
        assert 'updated 2 product(s)' in out1.getvalue()

        # Second run is idempotent
        out2 = StringIO()
        call_command('backfill_product_qr_codes', stdout=out2)
        assert 'Updated 0 products' in out2.getvalue()

        p_existing.refresh_from_db()
        p_missing_null.refresh_from_db()
        p_missing_empty.refresh_from_db()
        assert p_existing.qr_code_id == original_existing_code
        assert p_missing_null.qr_code_id == 'Backfl01'
        assert p_missing_empty.qr_code_id == 'Backfl02'

    def test_existing_admin_crud_flows_remain_intact(self, admin_client, category):
        list_url = reverse('admin-products')
        create_res = admin_client.post(
            list_url,
            {
                'name': 'QR Flow Product',
                'slug': 'qr-flow-product',
                'category_id': category.id,
                'product_type': 'multivitamin',
                'price': 2100,
                'stock': 30,
            },
        )
        assert create_res.status_code == status.HTTP_201_CREATED
        product_id = create_res.data['id']

        product = Product.objects.get(pk=product_id)
        initial_qr = product.qr_code_id
        assert initial_qr and URL_SAFE_QR_RE.match(initial_qr)

        detail_url = reverse('admin-product-detail', kwargs={'pk': product_id})
        patch_res = admin_client.patch(
            detail_url,
            {'name': 'QR Flow Product Updated', 'slug': 'qr-flow-updated', 'price': 2500},
        )
        assert patch_res.status_code == status.HTTP_200_OK

        product.refresh_from_db()
        assert product.name == 'QR Flow Product Updated'
        assert product.slug == 'qr-flow-updated'
        assert product.price == 2500
        assert product.qr_code_id == initial_qr

        list_res = admin_client.get(list_url)
        assert list_res.status_code == status.HTTP_200_OK
        assert list_res.data['count'] >= 1

        del_res = admin_client.delete(detail_url)
        assert del_res.status_code == status.HTTP_200_OK
        assert not Product.objects.filter(pk=product_id).exists()


class TestSiteBaseUrlHelper:
    def test_strips_trailing_slash(self):
        with override_settings(SITE_BASE_URL='https://example.test///'):
            assert get_site_base_url() == 'https://example.test'

    def test_raises_when_missing_and_required(self, monkeypatch):
        monkeypatch.delenv('SITE_BASE_URL', raising=False)
        with override_settings(SITE_BASE_URL=''):
            with pytest.raises(ImproperlyConfigured):
                get_site_base_url(required=True)

    def test_returns_empty_when_missing_and_optional(self, monkeypatch):
        monkeypatch.delenv('SITE_BASE_URL', raising=False)
        with override_settings(SITE_BASE_URL=''):
            assert get_site_base_url(required=False) == ''
