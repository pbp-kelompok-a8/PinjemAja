from rest_framework.authentication import SessionAuthentication


class CsrfExemptSessionAuthentication(SessionAuthentication):
    """Session auth untuk klien mobile: lewati pengecekan CSRF."""
    def enforce_csrf(self, request):
        return

    def authenticate_header(self, request):
        return 'Session'