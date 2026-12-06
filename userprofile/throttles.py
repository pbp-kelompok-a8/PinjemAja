from rest_framework.throttling import SimpleRateThrottle


class LoginThrottle(SimpleRateThrottle):
    scope = "login"

    def get_cache_key(self, request, view):
        try:
            username = str(request.data.get("username", "")).strip().lower()
        except Exception:
            username = ""
        ident = username or self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}