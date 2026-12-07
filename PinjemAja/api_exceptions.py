import logging

from rest_framework.response import Response
from rest_framework.views import exception_handler, set_rollback
from django.conf import settings

logger = logging.getLogger(__name__)

MESSAGES = {
    400: "Permintaan tidak valid.",
    401: "Kamu belum masuk. Silakan login terlebih dahulu.",
    403: "Kamu tidak punya izin untuk aksi ini.",
    404: "Data tidak ditemukan.",
    405: "Metode permintaan tidak diizinkan.",
    415: "Format data tidak didukung.",
    429: "Terlalu banyak percobaan. Coba lagi sebentar lagi.",
}


def _as_list(value):
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    return [str(value)]


def _flatten(data):
    if isinstance(data, dict):
        return {str(k): _as_list(v) for k, v in data.items()}
    return {"non_field_errors": _as_list(data)}


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)

    # Error tak terduga (bug): kembalikan JSON, bukan halaman HTML 500.
    # Saat DEBUG, biarkan Django menampilkan traceback seperti biasa.
    if response is None:
        if settings.DEBUG:
            return None
        logger.exception("Unhandled API error", exc_info=exc)
        set_rollback()
        return Response(
            {"status": False, "message": "Terjadi kesalahan pada server."},
            status=500,
        )

    data = response.data
    code = response.status_code
    only_detail = isinstance(data, dict) and set(data.keys()) == {"detail"}

    if code == 400 and not only_detail:
        body = {
            "status": False,
            "message": "Data tidak valid.",
            "errors": _flatten(data),
        }
    else:
        detail = data.get("detail") if isinstance(data, dict) else None
        body = {
            "status": False,
            "message": MESSAGES.get(code) or str(detail or "Terjadi kesalahan."),
        }

    if code == 429:
        wait = getattr(exc, "wait", None)
        if wait:
            body["retry_after"] = int(wait)
            body["message"] = f"Terlalu banyak percobaan. Coba lagi dalam {int(wait)} detik."

    response.data = body
    return response