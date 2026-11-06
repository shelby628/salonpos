from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from accounts.models import User


def role_required(*roles):
    """Allow only logged-in users whose role is in `roles`. Superusers always pass."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = request.user
            if not (user.is_superuser or user.role in roles):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return login_required(wrapper)

    return decorator


owner_only = role_required(User.Role.OWNER)
front_desk = role_required(User.Role.OWNER, User.Role.RECEPTIONIST)