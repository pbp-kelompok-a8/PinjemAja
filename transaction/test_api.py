from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from item.models import Item
from transaction.models import Transaksi


class TransaksiApiTests(APITestCase):
    def setUp(self):
        self.borrower = User.objects.create_user('api_borrower')
        self.owner = User.objects.create_user('api_owner')
        self.other = User.objects.create_user('api_other')
        self.item = Item.objects.create(
            owner=self.owner,
            name='Kamera API',
            description='Untuk tes API',
            price=Decimal('10000'),
        )
        self.client.force_authenticate(self.borrower)

    def make_transaction(self, status='menunggu_verifikasi'):
        today = timezone.localdate()
        return Transaksi.objects.create(
            barang=self.item,
            peminjam=self.borrower,
            pemilik=self.owner,
            tanggal_mulai=today + timedelta(days=5),
            tanggal_selesai=today + timedelta(days=6),
            status=status,
        )

    def test_non_participant_gets_404(self):
        transaksi = self.make_transaction()
        self.client.force_authenticate(self.other)
        response = self.client.post(
            reverse('transaction_api:transaksi_aksi', args=[transaksi.pk]),
            {'aksi': 'batal'}, format='json',
        )
        self.assertEqual(response.status_code, 404)

    def test_valid_and_invalid_transitions(self):
        transaksi = self.make_transaction()
        self.client.force_authenticate(self.owner)
        valid = self.client.post(
            reverse('transaction_api:transaksi_aksi', args=[transaksi.pk]),
            {'aksi': 'terima'}, format='json',
        )
        self.assertEqual(valid.status_code, 200)
        transaksi.refresh_from_db()
        self.assertEqual(transaksi.status, 'menunggu_pembayaran')

        invalid = self.client.post(
            reverse('transaction_api:transaksi_aksi', args=[transaksi.pk]),
            {'aksi': 'terima'}, format='json',
        )
        self.assertEqual(invalid.status_code, 400)

    def test_double_rating_returns_409(self):
        transaksi = self.make_transaction(status='selesai')
        url = reverse('transaction_api:transaksi_rating', args=[transaksi.pk])
        first = self.client.post(url, {'action': 'skip'}, format='json')
        second = self.client.post(url, {'action': 'skip'}, format='json')
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 409)
