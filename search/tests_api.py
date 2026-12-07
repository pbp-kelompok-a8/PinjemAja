from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from item.models import Item
from search.models import SearchHistory


class SearchApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()

        self.owner_jkt = User.objects.create_user(
            username='owner_jkt',
            email='jkt@example.com',
            password='password123',
        )
        self.owner_jkt.profile.city = 'Jakarta Selatan'
        self.owner_jkt.profile.province = 'DKI Jakarta'
        self.owner_jkt.profile.street_address = 'Jl. Rahasia No. 99'
        self.owner_jkt.profile.phone_number = '081234567890'
        self.owner_jkt.profile.payment_provider = 'BCA'
        self.owner_jkt.profile.payment_number = '1234567890'
        self.owner_jkt.profile.payment_holder = 'Pemilik Rahasia'
        self.owner_jkt.profile.save()

        self.owner_bdg = User.objects.create_user(
            username='owner_bdg',
            email='bdg@example.com',
            password='password123',
        )
        self.owner_bdg.profile.city = 'Bandung'
        self.owner_bdg.profile.province = 'Jawa Barat'
        self.owner_bdg.profile.save()

        self.borrower = User.objects.create_user(
            username='celine',
            email='celine@example.com',
            password='password123',
        )
        self.borrower.profile.city = 'Jakarta Selatan'
        self.borrower.profile.save()

        self.item_switch = Item.objects.create(
            name='Nintendo Switch OLED',
            description='Konsol gaming lengkap dock TV',
            category='game',
            owner=self.owner_jkt,
            price=Decimal('30000.00'),
            condition='baik',
            status='tersedia',
        )
        self.item_projektor = Item.objects.create(
            name='Proyektor Mini HY300',
            description='Proyektor HD untuk presentasi',
            category='elektronik',
            owner=self.owner_jkt,
            price=Decimal('20000.00'),
            condition='baru',
            status='tersedia',
        )
        self.item_tenda = Item.objects.create(
            name='Tenda Dome 4 Orang',
            description='Tenda waterproof untuk camping',
            category='camping',
            owner=self.owner_bdg,
            price=Decimal('45000.00'),
            condition='cukup',
            status='tersedia',
        )
        self.item_hidden = Item.objects.create(
            name='Kamera Nonaktif',
            description='Tidak tersedia sementara',
            category='fotografi',
            owner=self.owner_jkt,
            price=Decimal('50000.00'),
            condition='baik',
            status='tidak_tersedia',
        )

    def test_search_default_returns_available_items_without_private_fields(self):
        response = self.client.get('/api/search/')
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body['status'])
        self.assertEqual(body['count'], 3)
        returned_names = {item['name'] for item in body['items']}
        self.assertNotIn('Kamera Nonaktif', returned_names)

        # Pastikan data privat pemilik tidak bocor di endpoint publik
        sample = body['items'][0]
        for forbidden_key in (
            'street_address',
            'phone_number',
            'payment_provider',
            'payment_number',
            'payment_holder',
            'email',
        ):
            self.assertNotIn(forbidden_key, sample)

    def test_search_keyword_anonymous_does_not_save_or_expose_history(self):
        # Walau ada row anonim lama di DB, respons anonim harus tetap []
        SearchHistory.objects.create(user=None, keyword='legacy_anon')

        response = self.client.get('/api/search/', {'q': 'Switch'})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['count'], 1)
        self.assertEqual(body['items'][0]['name'], 'Nintendo Switch OLED')
        self.assertEqual(body['history'], [])
        self.assertEqual(
            SearchHistory.objects.filter(user=None, keyword='Switch').count(), 0
        )

        res_hist = self.client.get('/api/search/history/')
        self.assertEqual(res_hist.status_code, 200)
        self.assertEqual(res_hist.json()['history'], [])

    def test_search_keyword_authenticated_saves_history(self):
        self.client.force_authenticate(user=self.borrower)
        response = self.client.get('/api/search/', {'q': 'Switch'})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['count'], 1)
        self.assertEqual(body['items'][0]['name'], 'Nintendo Switch OLED')
        self.assertEqual(len(body['history']), 1)
        self.assertEqual(body['history'][0]['keyword'], 'Switch')

    def test_filter_multi_category_comma_and_repeated_params(self):
        res_comma = self.client.get('/api/search/', {'category': 'game,elektronik'})
        self.assertEqual(res_comma.status_code, 200)
        self.assertEqual(res_comma.json()['count'], 2)

        res_multi = self.client.get('/api/search/?category=game&category=camping')
        self.assertEqual(res_multi.status_code, 200)
        self.assertEqual(res_multi.json()['count'], 2)

    def test_filter_location_condition_price_and_sorting(self):
        res = self.client.get(
            '/api/search/',
            {
                'location': 'Jakarta',
                'min_price': '15000',
                'max_price': '35000',
                'sort': 'price_asc',
            },
        )
        self.assertEqual(res.status_code, 200)
        items = res.json()['items']
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]['name'], 'Proyektor Mini HY300')
        self.assertEqual(items[1]['name'], 'Nintendo Switch OLED')

        res_cond = self.client.get('/api/search/', {'condition': 'baru'})
        self.assertEqual(res_cond.status_code, 200)
        self.assertEqual(res_cond.json()['count'], 1)

        res_desc = self.client.get('/api/search/', {'sort': 'price_desc'})
        self.assertEqual(res_desc.json()['items'][0]['name'], 'Tenda Dome 4 Orang')

        res_name = self.client.get('/api/search/', {'sort': 'name_asc'})
        self.assertEqual(res_name.json()['items'][0]['name'], 'Nintendo Switch OLED')

    def test_filter_invalid_price_returns_400_and_does_not_save_history(self):
        self.client.force_authenticate(user=self.borrower)

        for bad_val in (
            'abc',
            'nan',
            'NaN',
            'sNaN',
            'inf',
            '-inf',
            'Infinity',
            '-100',
            '1e99999',
        ):
            res_min = self.client.get(
                '/api/search/', {'q': 'Switch', 'min_price': bad_val}
            )
            self.assertEqual(res_min.status_code, 400, f'min_price={bad_val}')
            self.assertFalse(res_min.json()['status'])
            self.assertIn('min_price', res_min.json()['errors'])

            res_max = self.client.get(
                '/api/search/', {'q': 'Switch', 'max_price': bad_val}
            )
            self.assertEqual(res_max.status_code, 400, f'max_price={bad_val}')
            self.assertFalse(res_max.json()['status'])
            self.assertIn('max_price', res_max.json()['errors'])

        res_inverted = self.client.get(
            '/api/search/', {'q': 'Switch', 'min_price': '50000', 'max_price': '10000'}
        )
        self.assertEqual(res_inverted.status_code, 400)
        self.assertIn('max_price', res_inverted.json()['errors'])

        # Request gagal (400) tidak boleh tersimpan ke riwayat pencarian
        self.assertEqual(SearchHistory.objects.filter(user=self.borrower).count(), 0)

    def test_nearby_filter_uses_authenticated_user_city(self):
        self.client.force_authenticate(user=self.borrower)
        res = self.client.get('/api/search/', {'nearby': '1'})
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body['user_city'], 'Jakarta Selatan')
        self.assertEqual(body['count'], 2)
        for item in body['items']:
            self.assertEqual(item['location'], 'Jakarta Selatan')

    def test_locations_endpoint_returns_cities_and_deduplicates_kota_prefix(self):
        owner_dpk = User.objects.create_user(
            username='owner_dpk',
            email='dpk@example.com',
            password='password123',
        )
        owner_dpk.profile.city = 'Kota Depok'
        owner_dpk.profile.save()
        Item.objects.create(
            name='Tripod Kamera Depok',
            description='Tripod aluminium kokoh',
            category='fotografi',
            owner=owner_dpk,
            price=Decimal('15000.00'),
            condition='baik',
            status='tersedia',
        )

        res = self.client.get('/api/search/locations/')
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body['status'])
        self.assertIn('Jakarta Selatan', body['locations'])
        self.assertIn('Bandung', body['locations'])
        self.assertEqual(body['locations'].count('Depok'), 1)
        self.assertNotIn('Kota Depok', body['locations'])
        self.assertGreater(len(body['categories']), 0)
        self.assertGreater(len(body['conditions']), 0)

        # Pencarian pakai 'Depok' maupun 'Kota Depok' sama-sama menemukan barang
        self.assertEqual(
            self.client.get('/api/search/', {'location': 'Depok'}).json()['count'], 1
        )
        self.assertEqual(
            self.client.get('/api/search/', {'location': 'Kota Depok'}).json()['count'], 1
        )

    def test_anonymous_cannot_delete_or_clear_history(self):
        hist = SearchHistory.objects.create(user=self.borrower, keyword='switch')

        res_del = self.client.delete(f'/api/search/history/{hist.pk}/')
        self.assertEqual(res_del.status_code, 401)
        self.assertTrue(SearchHistory.objects.filter(pk=hist.pk).exists())

        res_clear = self.client.delete('/api/search/history/clear/')
        self.assertEqual(res_clear.status_code, 401)
        self.assertTrue(SearchHistory.objects.filter(pk=hist.pk).exists())

    def test_history_crud_ordering_and_isolation(self):
        self.client.force_authenticate(user=self.borrower)
        for kw in ('satu', 'dua', 'tiga', 'empat', 'lima', 'enam', 'tujuh'):
            self.client.get('/api/search/', {'q': kw})

        # Riwayat milik user lain tidak boleh bisa dihapus oleh borrower
        other_history = SearchHistory.objects.create(
            user=self.owner_bdg, keyword='rahasia'
        )
        res_forbidden = self.client.delete(f'/api/search/history/{other_history.pk}/')
        self.assertEqual(res_forbidden.status_code, 404)

        res_list = self.client.get('/api/search/history/')
        self.assertEqual(res_list.status_code, 200)
        history = res_list.json()['history']
        self.assertEqual(len(history), 5)
        self.assertEqual(
            [h['keyword'] for h in history],
            ['tujuh', 'enam', 'lima', 'empat', 'tiga'],
        )

        # Hapus 1 riwayat
        first_id = history[0]['id']
        res_del = self.client.delete(f'/api/search/history/{first_id}/')
        self.assertEqual(res_del.status_code, 200)
        self.assertEqual(
            [h['keyword'] for h in res_del.json()['history']],
            ['enam', 'lima', 'empat', 'tiga', 'dua'],
        )

        # Hapus semua riwayat
        res_clear = self.client.delete('/api/search/history/clear/')
        self.assertEqual(res_clear.status_code, 200)
        self.assertEqual(res_clear.json()['history'], [])
        self.assertEqual(SearchHistory.objects.filter(user=self.borrower).count(), 0)
        self.assertEqual(SearchHistory.objects.filter(user=self.owner_bdg).count(), 1)

    def test_overlong_search_query_caps_history_keyword_at_255(self):
        self.client.force_authenticate(user=self.borrower)
        long_query = 'a' * 300
        res = self.client.get('/api/search/', {'q': long_query})
        self.assertEqual(res.status_code, 200)
        saved = SearchHistory.objects.filter(user=self.borrower).first()
        self.assertIsNotNone(saved)
        self.assertEqual(len(saved.keyword), 255)
        self.assertEqual(saved.keyword, long_query[:255])

    def test_history_delete_and_clear_reject_post_with_405(self):
        self.client.force_authenticate(user=self.borrower)
        hist = SearchHistory.objects.create(user=self.borrower, keyword='switch')

        res_del_post = self.client.post(f'/api/search/history/{hist.pk}/')
        self.assertEqual(res_del_post.status_code, 405)
        self.assertTrue(SearchHistory.objects.filter(pk=hist.pk).exists())

        res_clear_post = self.client.post('/api/search/history/clear/')
        self.assertEqual(res_clear_post.status_code, 405)
        self.assertTrue(SearchHistory.objects.filter(pk=hist.pk).exists())
