"""
Management command para crear el usuario Administrador inicial de EvalPro.

Uso interactivo:
    python manage.py create_admin

Uso no interactivo mediante variables de entorno:
    EVALPRO_ADMIN_EMAIL        Correo electrónico del administrador (obligatorio).
    EVALPRO_ADMIN_PASSWORD     Contraseña segura del administrador (obligatorio).
    EVALPRO_ADMIN_FIRST_NAME   Nombre(s) del administrador (obligatorio).
    EVALPRO_ADMIN_LAST_NAME    Apellido(s) del administrador (obligatorio).
    EVALPRO_ADMIN_ID           ID único del administrador, máx. 50 caracteres (obligatorio).
    EVALPRO_ADMIN_FACULTY      Facultad o área, máx. 255 caracteres (obligatorio).
    EVALPRO_ADMIN_USERNAME     Nombre de usuario opcional (por defecto usa el correo).

    python manage.py create_admin --no-input
"""

import getpass
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction

from app_evalpro_api.models import Administrator, EmailVerification

ADMIN_GROUP_NAME = "administrador"

ENV_EMAIL = "EVALPRO_ADMIN_EMAIL"
ENV_PASSWORD = "EVALPRO_ADMIN_PASSWORD"
ENV_FIRST_NAME = "EVALPRO_ADMIN_FIRST_NAME"
ENV_LAST_NAME = "EVALPRO_ADMIN_LAST_NAME"
ENV_ADMIN_ID = "EVALPRO_ADMIN_ID"
ENV_FACULTY = "EVALPRO_ADMIN_FACULTY"
ENV_USERNAME = "EVALPRO_ADMIN_USERNAME"


class Command(BaseCommand):
    help = (
        "Crea de forma segura e idempotente el usuario Administrador de EvalPro "
        "(sin credenciales hardcodeadas). Soporta entrada interactiva en consola o "
        "variables de entorno: EVALPRO_ADMIN_EMAIL, EVALPRO_ADMIN_PASSWORD, "
        "EVALPRO_ADMIN_FIRST_NAME, EVALPRO_ADMIN_LAST_NAME, EVALPRO_ADMIN_ID, "
        "EVALPRO_ADMIN_FACULTY y opcionalmente EVALPRO_ADMIN_USERNAME."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--no-input",
            "--noinput",
            action="store_false",
            dest="interactive",
            default=True,
            help=(
                "Ejecuta en modo no interactivo leyendo todos los campos requeridos "
                "desde las variables de entorno EVALPRO_ADMIN_*."
            ),
        )

    def handle(self, *args, **options):
        interactive = options["interactive"]
        User = get_user_model()

        self.stdout.write(
            self.style.MIGRATE_HEADING("=== Creación segura de Administrador EvalPro ===")
        )

        # 1. Verificación temprana de idempotencia: ¿ya existe algún administrador?
        if self._admin_already_exists(User):
            self.stdout.write(
                self.style.WARNING(
                    "Aviso: Ya existe un administrador registrado en el sistema. "
                    "Operación detenida sin modificar ni sobrescribir datos."
                )
            )
            return

        try:
            # 2. Recopilar y validar datos (variables de entorno o consola interactiva)
            email = self._get_valid_email(interactive)

            env_username = os.environ.get(ENV_USERNAME, "").strip()
            username = self._validate_username(env_username.lower() if env_username else email)

            # Verificación temprana de colisión por correo o username antes de pedir el resto
            conflict_msg = self._find_user_conflict(User, email=email, username=username)
            if conflict_msg:
                self.stdout.write(self.style.WARNING(conflict_msg))
                return

            first_name = self._get_required_text(
                prompt="Nombre(s): ",
                env_var=ENV_FIRST_NAME,
                field_label="Nombre(s)",
                max_length=150,
                interactive=interactive,
            )
            last_name = self._get_required_text(
                prompt="Apellido(s): ",
                env_var=ENV_LAST_NAME,
                field_label="Apellido(s)",
                max_length=150,
                interactive=interactive,
            )
            id_admin = self._get_required_text(
                prompt="ID de Administrador (ej. ADM001): ",
                env_var=ENV_ADMIN_ID,
                field_label="ID de Administrador",
                max_length=50,
                interactive=interactive,
            )

            if Administrator.objects.filter(id_admin__iexact=id_admin).exists():
                self.stdout.write(
                    self.style.WARNING(
                        f"Aviso: Ya existe un perfil de administrador con el ID '{id_admin}'. "
                        "Operación detenida sin modificar ni sobrescribir datos."
                    )
                )
                return

            faculty = self._get_required_text(
                prompt="Facultad / Área: ",
                env_var=ENV_FACULTY,
                field_label="Facultad / Área",
                max_length=255,
                interactive=interactive,
            )

            temp_user = User(
                username=username,
                email=email,
                first_name=first_name,
                last_name=last_name,
            )
            password = self._get_valid_password(temp_user, interactive)

        except (KeyboardInterrupt, EOFError):
            self.stdout.write("")
            self.stdout.write(self.style.WARNING("Operación cancelada por el usuario."))
            return

        # 3. Creación atómica con re-verificación de idempotencia dentro de la transacción
        try:
            with transaction.atomic():
                if self._admin_already_exists(User):
                    self.stdout.write(
                        self.style.WARNING(
                            "Aviso: Ya existe un administrador registrado en el sistema. "
                            "Operación detenida sin modificar ni sobrescribir datos."
                        )
                    )
                    return

                conflict_msg = self._find_user_conflict(User, email=email, username=username)
                if conflict_msg:
                    self.stdout.write(self.style.WARNING(conflict_msg))
                    return

                if Administrator.objects.filter(id_admin__iexact=id_admin).exists():
                    self.stdout.write(
                        self.style.WARNING(
                            f"Aviso: Ya existe un perfil de administrador con el ID '{id_admin}'. "
                            "Operación detenida sin modificar ni sobrescribir datos."
                        )
                    )
                    return

                user = User.objects.create_superuser(
                    username=username,
                    email=email,
                    password=password,
                    first_name=first_name,
                    last_name=last_name,
                )
                user.is_active = True
                user.is_staff = True
                user.is_superuser = True
                user.save(update_fields=["is_active", "is_staff", "is_superuser"])

                admin_group, _ = Group.objects.get_or_create(name=ADMIN_GROUP_NAME)
                user.groups.add(admin_group)

                admin_profile = Administrator.objects.create(
                    user=user,
                    id_admin=id_admin,
                    faculty=faculty,
                )

                EmailVerification.objects.update_or_create(
                    user=user,
                    defaults={
                        "otp_code": None,
                        "is_email_verified": True,
                    },
                )
        except IntegrityError:
            self.stdout.write(
                self.style.WARNING(
                    "Aviso: Se detectó un conflicto de unicidad concurrente (correo, username "
                    "o ID de administrador ya existente). La transacción fue revertida sin "
                    "modificar ni guardar datos parciales."
                )
            )
            return

        self.stdout.write(
            self.style.SUCCESS(
                "\nAdministrador creado exitosamente.\n"
                f"  - Usuario (username): {user.username}\n"
                f"  - Correo electrónico: {user.email}\n"
                f"  - Nombre completo:    {user.first_name} {user.last_name}\n"
                f"  - ID Administrador:   {admin_profile.id_admin}\n"
                f"  - Facultad / Área:    {admin_profile.faculty}\n"
                f"  - Rol asignado:       {ADMIN_GROUP_NAME}\n"
                f"  - Estado:             activo, staff, superusuario y correo verificado."
            )
        )

    @staticmethod
    def _admin_already_exists(User):
        return (
            Administrator.objects.exists()
            or User.objects.filter(groups__name=ADMIN_GROUP_NAME).exists()
            or User.objects.filter(is_superuser=True).exists()
        )

    @staticmethod
    def _find_user_conflict(User, email, username):
        if User.objects.filter(email__iexact=email).exists():
            return (
                f"Aviso: Ya existe un usuario registrado con el correo '{email}'. "
                "Operación detenida sin modificar ni sobrescribir datos."
            )
        if User.objects.filter(username__iexact=username).exists():
            return (
                f"Aviso: Ya existe un usuario registrado con el username '{username}'. "
                "Operación detenida sin modificar ni sobrescribir datos."
            )
        return None

    def _get_valid_email(self, interactive):
        env_value = os.environ.get(ENV_EMAIL, "").strip().lower()
        if env_value:
            self._validate_email_value(env_value)
            return env_value

        if not interactive:
            raise CommandError(
                f"Falta la variable de entorno obligatoria {ENV_EMAIL} en modo --no-input."
            )

        while True:
            raw_value = input("Correo electrónico: ").strip().lower()
            try:
                self._validate_email_value(raw_value)
                return raw_value
            except CommandError as exc:
                self.stderr.write(self.style.ERROR(str(exc)))

    @staticmethod
    def _validate_email_value(email):
        if not email:
            raise CommandError("El correo electrónico es obligatorio.")
        if len(email) > 254:
            raise CommandError("El correo electrónico no puede exceder 254 caracteres.")
        try:
            validate_email(email)
        except ValidationError as exc:
            raise CommandError(
                f"Correo electrónico inválido ('{email}'): {'; '.join(exc.messages)}"
            ) from exc

    @staticmethod
    def _validate_username(username):
        if not username:
            raise CommandError("El nombre de usuario (username) no puede estar vacío.")
        if len(username) > 150:
            raise CommandError(
                "El username no puede exceder 150 caracteres. "
                f"Usa un correo más corto o define {ENV_USERNAME}."
            )
        validator = UnicodeUsernameValidator()
        try:
            validator(username)
        except ValidationError as exc:
            raise CommandError(
                f"Username inválido ('{username}'): {'; '.join(exc.messages)}"
            ) from exc
        return username

    def _get_required_text(self, prompt, env_var, field_label, max_length, interactive):
        env_value = os.environ.get(env_var, "").strip()
        if env_value:
            if len(env_value) > max_length:
                raise CommandError(
                    f"{field_label} ({env_var}) no puede exceder {max_length} caracteres."
                )
            return env_value

        if not interactive:
            raise CommandError(
                f"Falta la variable de entorno obligatoria {env_var} en modo --no-input."
            )

        while True:
            value = input(prompt).strip()
            if not value:
                self.stderr.write(
                    self.style.ERROR(f"El campo '{field_label}' es obligatorio.")
                )
                continue
            if len(value) > max_length:
                self.stderr.write(
                    self.style.ERROR(
                        f"El campo '{field_label}' no puede exceder {max_length} caracteres."
                    )
                )
                continue
            return value

    def _get_valid_password(self, candidate_user, interactive):
        env_password = os.environ.get(ENV_PASSWORD)
        if env_password is not None and env_password != "":
            try:
                validate_password(env_password, user=candidate_user)
            except ValidationError as exc:
                raise CommandError(
                    "La contraseña proporcionada en "
                    f"{ENV_PASSWORD} no cumple los requisitos de seguridad:\n  - "
                    + "\n  - ".join(exc.messages)
                ) from exc
            return env_password

        if not interactive:
            raise CommandError(
                f"Falta la variable de entorno obligatoria {ENV_PASSWORD} en modo --no-input."
            )

        while True:
            password = getpass.getpass("Contraseña: ")
            if not password:
                self.stderr.write(self.style.ERROR("La contraseña no puede estar vacía."))
                continue

            password_confirm = getpass.getpass("Confirmar contraseña: ")
            if password != password_confirm:
                self.stderr.write(
                    self.style.ERROR("Las contraseñas no coinciden. Inténtalo nuevamente.")
                )
                continue

            try:
                validate_password(password, user=candidate_user)
            except ValidationError as exc:
                self.stderr.write(
                    self.style.ERROR("La contraseña no cumple los requisitos de seguridad:")
                )
                for msg in exc.messages:
                    self.stderr.write(self.style.ERROR(f"  - {msg}"))
                continue

            return password
