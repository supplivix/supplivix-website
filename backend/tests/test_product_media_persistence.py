import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import User
from catalog.models import Category, Product, ProductImage


@pytest.mark.django_db
def test_uploaded_product_image_persists_in_db_after_disk_reset(tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path

    category = Category.objects.create(name='Multivitamins', slug='mv-media-test')
    product = Product.objects.create(
        name='Media Persist Test',
        slug='media-persist-test',
        category=category,
        price=1500,
        sku='SPLV-MEDIA-01',
        stock=10,
    )

    admin_user = User.objects.create_superuser(
        email='media-admin@supplivix.com',
        password='AdminPassword123!',
        full_name='Media Admin',
    )
    admin_client = APIClient()
    admin_client.force_authenticate(user=admin_user)

    img_buf = io.BytesIO()
    Image.new('RGB', (32, 32), color=(1, 106, 56)).save(img_buf, format='PNG')
    png_bytes = img_buf.getvalue()

    upload = SimpleUploadedFile('bottle.png', png_bytes, content_type='image/png')
    url = reverse('admin-product-images', kwargs={'pk': product.id})
    res = admin_client.post(url, {'image': upload, 'alt_text': 'Bottle front'}, format='multipart')
    assert res.status_code == status.HTTP_201_CREATED

    product_img = ProductImage.objects.get(pk=res.data['id'])
    assert bytes(product_img.image_data) == png_bytes
    assert product_img.content_type == 'image/png'

    # Simulate Render ephemeral disk wipe by deleting the file from disk
    disk_file = tmp_path / product_img.image.name
    assert disk_file.exists()
    disk_file.unlink()
    assert not disk_file.exists()

    # Public media endpoint must still serve the image from DB fallback
    public_client = APIClient()
    media_res = public_client.get(product_img.image.url)
    assert media_res.status_code == status.HTTP_200_OK
    assert media_res['Content-Type'] == 'image/png'
    assert media_res.content == png_bytes

    # Unknown media path still returns 404
    missing_res = public_client.get('/media/products/no-such-file.png')
    assert missing_res.status_code == status.HTTP_404_NOT_FOUND
