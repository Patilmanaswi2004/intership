"""Authentication backend that accepts either the e-mail address or the username."""
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q


class EmailOrUsernameBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        user_model = get_user_model()
        if username is None:
            username = kwargs.get(user_model.USERNAME_FIELD)
        if not username or password is None:
            return None
        username = str(username).strip()
        candidates = list(
            user_model.objects.filter(Q(username__iexact=username) | Q(email__iexact=username))[:2]
        )
        if len(candidates) != 1:
            # Run the hasher anyway so response time does not reveal whether the account exists.
            user_model().set_password(password)
            return None
        user = candidates[0]
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
