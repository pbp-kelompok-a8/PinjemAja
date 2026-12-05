import datetime
import io
import shutil
import tempfile
import uuid
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image
from rest_framework.test import APITestCase

from item.forms import MAX_IMAGES, MAX_PRICE
from item.models import Item, ItemImage
from transaction.models import Transaksi

TEMP_MEDIA = tempfile.mkdtemp()
LOCAL_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}


def tearDownModule():
    shutil.rmtree(TEMP_MEDIA, ignore_errors=True)


def _png(name='foto.png'):
    buf = io.BytesIO()
    Image.new('RGB', (8, 8), 'green').save(buf, format='PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


@override_settings(MEDIA_ROOT=TEMP_MEDIA, STORAGES=LOCAL_STORAGES)
class ItemAPITest(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username='jihyo', email='jihyo@test.com', password='password123'
        )
        profile = self.owner.profile
        profile.city = 'KOTA DEPOK'
        profile.phone_number = '081234567890'
        profile.street_address = 'Jl. Rahasia No. 99'
        profile.payment_provider = 'BCA'
        profile.payment_number = '1234567890'
        profile.payment_holder = 'Jihyo'
        profile.save()

        self.other = User.objects.create_user(
            username='tzuyu', email='tzuyu@test.com', password='password123'
        )

        self.item = Item.objects.create(
            owner=self.owner,
            name='Kamera Fujifilm',
            description='Kamera mirrorless mulus',
            category='fotografi',
            price=Decimal('50000.00'),
            condition='baik',
            latitude=-6.3645123,
            longitude=106.8286789,
        )
        self.list_url = reverse('item_api:collection')
        self.my_url = reverse('item_api:my')
        self.detail_url = reverse('item_api:detail', args=[self.item.pk])

    def _valid_payload(self, **overrides):
        data = {
            'name': 'Tenda Dome',
            'description': 'Tenda kapasitas 4 orang',
            'category': 'camping',
            'price': '75000',
            'condition': 'baik',
        }
        data.update(overrides)
        return data

    # ==========================================
    # GET /api/items/
    # ==========================================
    def test_list_items_public_format_and_privacy(self):
        img = ItemImage.objects.create(item=self.item, image=_png('a.png'), order=0)
        ItemImage.objects.create(item=self.item, image=_png('b.png'), order=1)
        Item.objects.create(
            owner=self.owner,
            name='Barang Nonaktif',
            description='Tidak disewakan',
            category='buku',
            price=Decimal('10000'),
            status='tidak_tersedia',
        )

        res = self.client.get(self.list_url)
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body['status'])
        self.assertEqual(body['count'], 1)
        item_data = body['items'][0]
        self.assertEqual(item_data['id'], str(self.item.pk))
        self.assertEqual(item_data['name'], 'Kamera Fujifilm')
        self.assertEqual(item_data['price'], 50000)
        self.assertIsInstance(item_data['price'], int)
        self.assertEqual(item_data['city'], 'Kota Depok')
        self.assertEqual(item_data['display_status'], 'tersedia')
        self.assertTrue(item_data['image_url'].endswith(img.image.url))
        self.assertEqual(item_data['owner_id'], self.owner.id)
        self.assertEqual(item_data['owner_username'], 'jihyo')
        for private_key in ('phone_number', 'street_address', 'payment_number', 'payment_provider'):
            self.assertNotIn(private_key, item_data)

    def test_list_items_filters_and_invalid_params(self):
        other_item = Item.objects.create(
            owner=self.other, name='Novel', description='Novel', category='buku', price=15000
        )

        res = self.client.get(self.list_url, {'owner': self.other.id, 'category': 'buku'})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['count'], 1)
        self.assertEqual(res.json()['items'][0]['id'], str(other_item.pk))
        self.assertEqual(res.json()['items'][0]['city'], 'Lokasi belum diatur')
        self.assertIsNone(res.json()['items'][0]['image_url'])

        bad = self.client.get(self.list_url, {'owner': 'bukan-angka', 'category': 'ngawur'})
        self.assertEqual(bad.status_code, 400)
        self.assertFalse(bad.json()['status'])
        self.assertIn('owner', bad.json()['errors'])
        self.assertIn('category', bad.json()['errors'])

    def test_list_items_no_n_plus_one_queries(self):
        for i in range(4):
            extra = Item.objects.create(
                owner=self.owner, name=f'Barang {i}', description='Desc',
                category='camping', price=10000,
            )
            ItemImage.objects.create(item=extra, image=_png(f'{i}.png'), order=0)

        with self.assertNumQueries(2):
            res = self.client.get(self.list_url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['count'], 5)

    def test_list_items_display_status_annotations(self):
        tx = Transaksi.objects.create(
            barang=self.item, peminjam=self.other, pemilik=self.owner,
            tanggal_mulai=datetime.date(2026, 12, 1),
            tanggal_selesai=datetime.date(2026, 12, 3),
            status='menunggu_verifikasi',
        )
        res = self.client.get(self.list_url)
        self.assertEqual(res.json()['items'][0]['display_status'], 'pending')

        tx.status = 'disetujui'
        tx.save()
        res = self.client.get(self.list_url)
        self.assertEqual(res.json()['items'][0]['display_status'], 'dipinjam')

    # ==========================================
    # POST /api/items/
    # ==========================================
    def test_create_item_requires_login_and_payment_info(self):
        res = self.client.post(self.list_url, self._valid_payload())
        self.assertEqual(res.status_code, 401)
        self.assertFalse(res.json()['status'])

        self.client.force_authenticate(user=self.other)
        res = self.client.post(self.list_url, self._valid_payload())
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()['code'], 'payment_info_required')

    def test_create_item_multipart_multiple_images_and_validations(self):
        self.client.force_authenticate(user=self.owner)
        payload = self._valid_payload(status='dipinjam')  # status tidak boleh di-set via API
        payload['images'] = [_png('1.png'), _png('2.png')]
        res = self.client.post(self.list_url, payload, format='multipart')
        self.assertEqual(res.status_code, 201)
        body = res.json()
        self.assertTrue(body['status'])
        self.assertEqual(body['item']['status'], 'tersedia')
        self.assertEqual(len(body['item']['images']), 2)

        for bad_price in ('50.000', '0', str(MAX_PRICE + 1)):
            bad = self.client.post(self.list_url, self._valid_payload(price=bad_price))
            self.assertEqual(bad.status_code, 400)
            self.assertIn('price', bad.json()['errors'])

        too_many = self._valid_payload(images=[_png(f'{i}.png') for i in range(MAX_IMAGES + 1)])
        res_many = self.client.post(self.list_url, too_many, format='multipart')
        self.assertEqual(res_many.status_code, 400)
        self.assertIn('images', res_many.json()['errors'])

        with patch('item.serializers.MAX_IMAGE_SIZE', 1):
            res_big = self.client.post(
                self.list_url, self._valid_payload(images=[_png('big.png')]), format='multipart'
            )
        self.assertEqual(res_big.status_code, 400)
        self.assertIn('images', res_big.json()['errors'])

    def test_create_item_is_atomic_when_image_save_fails(self):
        self.client.force_authenticate(user=self.owner)
        with patch('item.serializers.ItemWriteSerializer._save_images', side_effect=RuntimeError('upload error')):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    self.list_url,
                    self._valid_payload(name='Barang Gagal Atomic', images=[_png()]),
                    format='multipart',
                )
        self.assertFalse(Item.objects.filter(name='Barang Gagal Atomic').exists())

    # ==========================================
    # GET /api/items/my/
    # ==========================================
    def test_my_items_requires_login_and_filters_owner(self):
        self.assertEqual(self.client.get(self.my_url).status_code, 401)

        Item.objects.create(
            owner=self.owner, name='Arsip Saya', description='Off',
            category='buku', price=10000, status='tidak_tersedia',
        )
        Item.objects.create(
            owner=self.other, name='Barang Orang Lain', description='Other',
            category='buku', price=10000,
        )
        self.client.force_authenticate(user=self.owner)
        res = self.client.get(self.my_url)
        self.assertEqual(res.status_code, 200)
        names = {item['name'] for item in res.json()['items']}
        self.assertEqual(names, {'Kamera Fujifilm', 'Arsip Saya'})

    # ==========================================
    # GET /api/items/<uuid>/
    # ==========================================
    def test_detail_public_rounds_coordinates_and_hides_private_fields(self):
        ItemImage.objects.create(item=self.item, image=_png('detail.png'), order=0)
        res = self.client.get(self.detail_url)
        self.assertEqual(res.status_code, 200)
        item = res.json()['item']
        self.assertEqual(item['latitude'], -6.36)
        self.assertEqual(item['longitude'], 106.83)
        self.assertFalse(item['is_owner'])
        self.assertEqual(set(item['owner'].keys()), {'id', 'username', 'avatar_url', 'city'})
        serialized = str(res.json())
        self.assertNotIn('081234567890', serialized)
        self.assertNotIn('Jl. Rahasia', serialized)
        self.assertNotIn('1234567890', serialized)

        self.assertEqual(
            self.client.get(reverse('item_api:detail', args=[uuid.uuid4()])).status_code, 404
        )

    # ==========================================
    # PUT / PATCH /api/items/<uuid>/
    # ==========================================
    def test_update_item_permissions_partial_atomic_and_image_limit(self):
        self.assertEqual(self.client.patch(self.detail_url, {'name': 'X'}).status_code, 401)

        self.client.force_authenticate(user=self.other)
        self.assertEqual(self.client.patch(self.detail_url, {'name': 'X'}).status_code, 403)

        self.client.force_authenticate(user=self.owner)
        for i in range(4):
            ItemImage.objects.create(item=self.item, image=_png(f'old{i}.png'), order=i)

        # Sudah ada 4 foto, tambah 2 lagi -> melebihi batas total 5 foto
        res_limit = self.client.patch(
            self.detail_url,
            {'images': [_png('new1.png'), _png('new2.png')]},
            format='multipart',
        )
        self.assertEqual(res_limit.status_code, 400)
        self.assertIn('images', res_limit.json()['errors'])

        # Tambah 1 lagi -> total 5, berhasil
        res_ok = self.client.patch(
            self.detail_url,
            {'name': 'Kamera Updated', 'images': [_png('new1.png')]},
            format='multipart',
        )
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.json()['item']['name'], 'Kamera Updated')
        self.assertEqual(self.item.images.count(), 5)

        # Sudah 5 foto, PATCH tanpa upload foto baru tetap bisa
        res_text = self.client.patch(self.detail_url, {'price': '60000'})
        self.assertEqual(res_text.status_code, 200)
        self.assertEqual(res_text.json()['item']['price'], 60000)

        # PUT full update berhasil
        res_put = self.client.put(self.detail_url, self._valid_payload(name='Kamera PUT'))
        self.assertEqual(res_put.status_code, 200)
        self.assertEqual(res_put.json()['item']['name'], 'Kamera PUT')

        # Atomic rollback saat update gagal di _save_images
        with patch('item.serializers.ItemWriteSerializer._save_images', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                self.client.patch(self.detail_url, {'name': 'Should Rollback'})
        self.item.refresh_from_db()
        self.assertEqual(self.item.name, 'Kamera PUT')

    def test_update_and_delete_blocked_when_item_locked(self):
        tx = Transaksi.objects.create(
            barang=self.item, peminjam=self.other, pemilik=self.owner,
            tanggal_mulai=datetime.date(2026, 12, 1),
            tanggal_selesai=datetime.date(2026, 12, 3),
            status='disetujui',
        )
        img = ItemImage.objects.create(item=self.item, image=_png('lock.png'), order=0)

        self.client.force_authenticate(user=self.owner)
        res_patch = self.client.patch(self.detail_url, {'name': 'Locked Edit'})
        self.assertEqual(res_patch.status_code, 409)
        self.assertEqual(res_patch.json()['code'], 'item_locked')

        res_del = self.client.delete(self.detail_url)
        self.assertEqual(res_del.status_code, 409)
        self.assertEqual(res_del.json()['code'], 'item_locked')
        self.assertTrue(Item.objects.filter(pk=self.item.pk).exists())
        self.assertTrue(Transaksi.objects.filter(pk=tx.pk).exists())

        img_del_url = reverse('item_api:image_delete', args=[self.item.pk, img.pk])
        res_img = self.client.delete(img_del_url)
        self.assertEqual(res_img.status_code, 409)
        self.assertEqual(res_img.json()['code'], 'item_locked')
        self.assertTrue(ItemImage.objects.filter(pk=img.pk).exists())

        # Setelah transaksi selesai, foto dan barang boleh dihapus
        tx.status = 'selesai'
        tx.save()
        self.assertEqual(self.client.delete(img_del_url).status_code, 200)
        self.assertFalse(ItemImage.objects.filter(pk=img.pk).exists())
        self.assertEqual(self.client.delete(self.detail_url).status_code, 200)
        self.assertFalse(Item.objects.filter(pk=self.item.pk).exists())

    # ==========================================
    # DELETE /api/items/<uuid>/ & /images/<id>/
    # ==========================================
    def test_delete_item_and_image_permissions_and_404(self):
        img = ItemImage.objects.create(item=self.item, image=_png('del.png'), order=0)
        img_url = reverse('item_api:image_delete', args=[self.item.pk, img.pk])

        self.assertEqual(self.client.delete(self.detail_url).status_code, 401)
        self.assertEqual(self.client.delete(img_url).status_code, 401)

        self.client.force_authenticate(user=self.other)
        self.assertEqual(self.client.delete(self.detail_url).status_code, 403)
        self.assertEqual(self.client.delete(img_url).status_code, 403)

        self.client.force_authenticate(user=self.owner)
        self.assertEqual(
            self.client.delete(reverse('item_api:image_delete', args=[self.item.pk, 99999])).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(reverse('item_api:image_delete', args=[uuid.uuid4(), img.pk])).status_code,
            404,
        )
        self.assertEqual(self.client.delete(img_url).status_code, 200)
        self.assertFalse(ItemImage.objects.filter(pk=img.pk).exists())

        self.assertEqual(self.client.delete(self.detail_url).status_code, 200)
        self.assertFalse(Item.objects.filter(pk=self.item.pk).exists())
