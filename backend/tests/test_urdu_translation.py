from unittest.mock import patch

import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import User
from catalog.models import Category, Product
from core.admin_views import translate_text_to_urdu


@pytest.fixture
def admin_client():
    client = APIClient()
    admin_user = User.objects.create_superuser(
        email='urdu-admin@supplivix.com',
        password='AdminPassword123!',
        full_name='Urdu Admin',
    )
    client.force_authenticate(user=admin_user)
    return client


def test_translate_text_to_urdu_chunks_multiline_text():
    long_line = 'Word ' * 110  # > 450 chars
    source = f'Header\n{long_line.strip()}'

    with patch('core.admin_views._translate_chunk_to_urdu', side_effect=['', 'اردو متن', 'مزید اردو']) as mock_chunk:
        result = translate_text_to_urdu(source)

    assert mock_chunk.call_count >= 3
    assert 'اردو متن' in result


@pytest.mark.django_db
class TestAdminUrduTranslation:
    def test_patch_auto_translates_blank_and_english_ur_fields(self, admin_client):
        category = Category.objects.create(name='Multivitamins', slug='multivitamins')
        product = Product.objects.create(
            name='VTYZEN',
            slug='vtyzen',
            sku='SPLV-VTYZEN-1',
            price=1000,
            stock=100,
            category=category,
            description='Complete daily nutrition.',
            description_ur='Complete daily nutrition.',
            directions_ur='',
        )

        url = reverse('admin-product-detail', kwargs={'pk': product.id})
        with patch('core.admin_views.translate_text_to_urdu', return_value='مکمل روزانہ غذائیت') as mock_tr:
            res = admin_client.patch(
                url,
                {
                    'description': 'Complete daily nutrition.',
                    'description_ur': 'Complete daily nutrition.',
                    'directions': 'Take one tablet daily.',
                    'directions_ur': '',
                    'ingredients': 'Vitamin C',
                    'ingredients_ur': '',
                },
                format='json',
            )

        assert res.status_code == status.HTTP_200_OK
        assert mock_tr.call_count == 3
        product.refresh_from_db()
        assert product.description_ur == 'مکمل روزانہ غذائیت'
        assert product.directions_ur == 'مکمل روزانہ غذائیت'
        assert product.ingredients_ur == 'مکمل روزانہ غذائیت'

    def test_translate_endpoint_returns_503_when_upstream_fails(self, admin_client):
        url = reverse('admin-products-translate-urdu')
        with patch('core.admin_views.translate_text_to_urdu', return_value=''):
            res = admin_client.post(
                url,
                {'description': 'Daily multivitamin'},
                format='json',
            )

        assert res.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert 'message' in res.data

    def test_translate_endpoint_returns_urdu_when_upstream_succeeds(self, admin_client):
        url = reverse('admin-products-translate-urdu')
        with patch('core.admin_views.translate_text_to_urdu', return_value='روزانہ ملٹی وٹامن'):
            res = admin_client.post(
                url,
                {'description': 'Daily multivitamin'},
                format='json',
            )

        assert res.status_code == status.HTTP_200_OK
        assert res.data['description_ur'] == 'روزانہ ملٹی وٹامن'
