import secrets

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Q
from rest_framework import generics, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response

from app_evalpro_api.models import Student, EmailVerification
from app_evalpro_api.serializers import StudentSerializer


class StudentsView(generics.CreateAPIView):

    def post(self, request, *args, **kwargs):
        # Los datos de texto vienen en request.data
        data = request.data

        # Rol fijo en servidor: ignora cualquier 'rol'/'role' enviado en el payload
        role = 'alumno'
        first_name = str(data.get('first_name') or '').strip()
        last_name = str(data.get('last_name') or '').strip()
        email = str(data.get('email') or '').strip().lower()
        password = data.get('password') or ''
        id_student = str(data.get('id_student') or '').strip()
        career = str(data.get('career') or '').strip()
        semester = str(data.get('semester') or '').strip()

        if not all([first_name, last_name, email, password, id_student, career, semester]):
            return Response(
                {
                    "message": "Todos los campos obligatorios deben completarse.",
                    "error": "Todos los campos obligatorios deben completarse.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            validate_email(email)
        except ValidationError:
            return Response(
                {
                    "message": "El formato del correo electrónico no es válido.",
                    "error": "El formato del correo electrónico no es válido.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Verificamos unicidad insensible a mayúsculas por email y username
        if User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
            msg = f"El usuario con el email {email} ya existe"
            return Response(
                {"message": msg, "error": msg},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if Student.objects.filter(id_student__iexact=id_student).exists():
            msg = f"La matrícula {id_student} ya está registrada."
            return Response(
                {"message": msg, "error": msg},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validamos la fortaleza de la contraseña con los validadores de Django
        temp_user = User(
            username=email,
            email=email,
            first_name=first_name,
            last_name=last_name,
        )
        try:
            validate_password(password, user=temp_user)
        except ValidationError as exc:
            error_text = " ".join(exc.messages)
            return Response(
                {
                    "message": error_text,
                    "error": error_text,
                    "errors": exc.messages,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            with transaction.atomic():
                # 1. Creamos el usuario activo para Django pero con correo pendiente de verificar
                user = User.objects.create(
                    username=email,
                    email=email,
                    first_name=first_name,
                    last_name=last_name,
                    is_active=True,
                )
                user.set_password(password)
                user.save()

                # 2. Asignamos el grupo fijo 'alumno'
                group, _ = Group.objects.get_or_create(name=role)
                user.groups.add(group)

                # 3. Creamos el perfil de Alumno
                student = Student.objects.create(
                    user=user,
                    id_student=id_student,
                    career=career,
                    semester=semester,
                )

                # 4. Generamos OTP de 6 dígitos con CSPRNG y lo guardamos con is_email_verified=False
                otp_code = f"{secrets.randbelow(900000) + 100000}"
                EmailVerification.objects.update_or_create(
                    user=user,
                    defaults={'otp_code': otp_code, 'is_email_verified': False},
                )

                # 5. Enviamos correo de verificación
                send_mail(
                    subject="Código de verificación - EvalPro",
                    message=f"Tu código de verificación es: {otp_code}",
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[email],
                    fail_silently=False,
                )
        except IntegrityError:
            msg = "No se pudo completar el registro: el correo o la matrícula ya existen."
            return Response(
                {"message": msg, "error": msg},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "profile_created_id": student.id,
                "message": "Alumno registrado exitosamente. Por favor verifica tu correo con el código OTP enviado.",
            },
            status=status.HTTP_201_CREATED,
        )


    def get(self, request):
        search_email = request.query_params.get('email', None)

        if search_email:
            # Lógica: Buscar un alumno específico por correo
            try:
                student = Student.objects.select_related('user').get(user__email=search_email)
                data = {
                    "id": student.id,
                    "name": student.user.first_name + " " + student.user.last_name,
                    "email": student.user.email
                }
                return Response(data, status=status.HTTP_200_OK)
            except Student.DoesNotExist:
                return Response(
                    {"error": f"No se encontró ningún alumno con el correo: {search_email}"},
                    status=status.HTTP_404_NOT_FOUND
                )
        else:
            # Lógica: ¿Qué pasa si hacen un GET sin el '?email='?
            # Aquí podrías devolver una lista de todos los alumnos, 
            # o simplemente devolver un error diciendo que se requiere el email.
            return Response(
                {"error": "Debes proporcionar un parámetro '?email=' para buscar."},
                status=status.HTTP_400_BAD_REQUEST
            )