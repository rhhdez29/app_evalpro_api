from rest_framework import permissions

from app_evalpro_api.models import Administrator


def is_admin_user(user):
    """
    Verifica que el usuario autenticado esté activo, pertenezca al grupo
    'administrador' y cuente con un perfil Administrator asociado.
    """
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and user.groups.filter(name='administrador').exists()
        and Administrator.objects.filter(user=user).exists()
    )


class IsRoleAdmin(permissions.BasePermission):
    """
    Permite el acceso SOLO a usuarios activos que tengan el rol 'administrador'
    y un perfil administrativo válido.
    """
    def has_permission(self, request, view):
        return is_admin_user(request.user)