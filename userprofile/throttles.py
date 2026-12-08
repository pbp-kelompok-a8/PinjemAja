import hashlib

from rest_framework.throttling import SimpleRateThrottle


class LoginThrottle(SimpleRateThrottle):
    scope = "login"

    def get_cache_key(self, request, view):
        try:
            username = str(request.data.get("username", "")).strip().lower()
        except Exception:
            username = ""
        # Username + IP klien: pihak lain tidak bisa mengunci akun korban.
        raw = f"{username}|{self.get_ident(request)}"
        ident = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        return self.cache_format % {"scope": self.scope, "ident": ident}

class RegisterThrottle(SimpleRateThrottle):
    scope = "register"

    def get_cache_key(self, request, view):
        return self.cache_format % {
            "scope": self.scope, "ident": self.get_ident(request)}


class AccountDeleteThrottle(SimpleRateThrottle):
    scope = "account_delete"

    def get_cache_key(self, request, view):
        user = request.user
        ident = user.pk if user.is_authenticated else self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}