"""
Management command para poblar datos de prueba consistentes en desarrollo local.

Uso básico (entorno local con DEBUG=True):
    python manage.py seed_test_data

Opciones útiles:
    --password <clave>   Define la contraseña para cuentas de prueba nuevas
                         (alternativamente usa la variable EVALPRO_SEED_PASSWORD).
    --with-admin         Crea un administrador de prueba SOLO si no existe ningún
                         administrador ni superusuario en el sistema.
    --reset              Elimina únicamente los datos sembrados previamente por este
                         comando (usuarios *@evalpro.test y materias SEED-*) antes
                         de volver a sembrarlos. Requiere --confirm-reset.
    --confirm-reset      Confirma de forma explícita la limpieza solicitada por --reset.
    --force              Permite ejecutar el comando incluso si settings.DEBUG=False.
"""

from datetime import timedelta
from decimal import Decimal
import json
import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from app_evalpro_api.models import (
    Administrator,
    AnswerOption,
    EmailVerification,
    Exam,
    ExamAttempt,
    Question,
    Student,
    StudentAnswer,
    Subject,
    SubjectEnrollment,
    Teacher,
)

SEED_EMAIL_DOMAIN = "@evalpro.test"
SEED_SUBJECT_PREFIX = "SEED-"
DEFAULT_DEV_PASSWORD = "EvalProTest!2026"
ENV_SEED_PASSWORD = "EVALPRO_SEED_PASSWORD"


class Command(BaseCommand):
    help = (
        "Inserta datos de prueba consistentes e idempotentes para desarrollo local "
        "(maestros, alumnos, materias, exámenes MCQ/TF/MATCH/CODE, intentos y respuestas). "
        "Bloqueado automáticamente cuando settings.DEBUG=False salvo que se pase --force."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            type=str,
            default=None,
            help=(
                "Contraseña para las cuentas de prueba nuevas. Si se omite, lee "
                f"{ENV_SEED_PASSWORD} o usa un valor por defecto solo para desarrollo."
            ),
        )
        parser.add_argument(
            "--with-admin",
            action="store_true",
            default=False,
            help=(
                "Crea un administrador de prueba (admin.seed@evalpro.test) únicamente "
                "si no existe ningún administrador ni superusuario en la base de datos."
            ),
        )
        parser.add_argument(
            "--reset",
            action="store_true",
            default=False,
            help=(
                "Elimina únicamente los datos de prueba anteriores (*@evalpro.test y "
                "materias SEED-*) antes de volver a sembrar. Requiere --confirm-reset."
            ),
        )
        parser.add_argument(
            "--confirm-reset",
            action="store_true",
            default=False,
            help="Confirmación explícita requerida junto con --reset.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            default=False,
            help="Permite ejecutar el comando incluso si settings.DEBUG es False.",
        )

    def handle(self, *args, **options):
        # 1. Protección contra ejecución accidental en producción
        if not settings.DEBUG and not options["force"]:
            raise CommandError(
                "Operación bloqueada: settings.DEBUG es False. "
                "Este comando está diseñado exclusivamente para desarrollo/pruebas locales. "
                "Si estás seguro de ejecutarlo en este entorno, añade la bandera --force."
            )

        if not settings.DEBUG and options["force"]:
            self.stdout.write(
                self.style.WARNING(
                    "ADVERTENCIA: Ejecutando seed_test_data con DEBUG=False por uso de --force."
                )
            )

        if options["reset"] and not options["confirm_reset"]:
            raise CommandError(
                "Para evitar borrados accidentales, --reset requiere confirmar "
                "explícitamente con --confirm-reset."
            )

        seed_password = self._resolve_password(options.get("password"))
        User = get_user_model()

        self.stdout.write(
            self.style.MIGRATE_HEADING("=== Iniciando Seeding de Datos de Prueba (EvalPro) ===")
        )

        stats = {
            "groups_created": 0,
            "users_created": 0,
            "users_skipped": 0,
            "subjects_created": 0,
            "subjects_skipped": 0,
            "enrollments_created": 0,
            "exams_created": 0,
            "exams_skipped": 0,
            "questions_created": 0,
            "options_created": 0,
            "attempts_created": 0,
            "attempts_skipped": 0,
            "answers_created": 0,
        }
        accounts_summary = []

        with transaction.atomic():
            if options["reset"]:
                self._reset_seed_data(User)

            # 2. Garantizar grupos exactos de RBAC
            groups = {}
            for group_name in ("administrador", "maestro", "alumno"):
                group, created = Group.objects.get_or_create(name=group_name)
                groups[group_name] = group
                if created:
                    stats["groups_created"] += 1

            # 3. Verificar/respetar Administrador existente
            admin_info = self._handle_optional_admin(
                User=User,
                admin_group=groups["administrador"],
                create_if_missing=options["with_admin"],
                password=seed_password,
                stats=stats,
            )
            if admin_info:
                accounts_summary.append(admin_info)

            # 4. Crear Maestros de prueba (2 activos para RBAC/Ownership + 1 pendiente)
            teachers_spec = [
                {
                    "email": f"maestro1{SEED_EMAIL_DOMAIN}",
                    "first_name": "Elena",
                    "last_name": "Martínez",
                    "id_teacher": "SEED-DOC01",
                    "faculty": "Facultad de Ingeniería",
                    "status": "active",
                    "note": "Maestro activo (titular de Redes y Algoritmos)",
                },
                {
                    "email": f"maestro2{SEED_EMAIL_DOMAIN}",
                    "first_name": "Carlos",
                    "last_name": "Ramírez",
                    "id_teacher": "SEED-DOC02",
                    "faculty": "Ciencias de la Computación",
                    "status": "active",
                    "note": "Maestro activo (titular de Bases de Datos - prueba Ownership)",
                },
                {
                    "email": f"maestro.pendiente{SEED_EMAIL_DOMAIN}",
                    "first_name": "Sofía",
                    "last_name": "Hernández",
                    "id_teacher": "SEED-DOC03",
                    "faculty": "Facultad de Ingeniería",
                    "status": "pending",
                    "note": "Maestro pendiente de aprobación por Admin",
                },
            ]

            teachers_by_key = {}
            for spec in teachers_spec:
                user, teacher, created = self._get_or_create_teacher(
                    User=User,
                    group=groups["maestro"],
                    spec=spec,
                    password=seed_password,
                    stats=stats,
                )
                teachers_by_key[spec["id_teacher"]] = (user, teacher)
                accounts_summary.append(
                    (
                        user.email,
                        "maestro",
                        f"status={teacher.status}, verificado=Sí",
                        "Creado" if created else "Existente",
                        spec["note"],
                    )
                )

            # 5. Crear Alumnos de prueba (5 verificados + 1 pendiente de OTP)
            students_spec = [
                {
                    "email": f"alumno1{SEED_EMAIL_DOMAIN}",
                    "first_name": "Diego",
                    "last_name": "López",
                    "id_student": "SEED-ALU001",
                    "career": "Ingeniería en Sistemas Computacionales",
                    "semester": "5to Semestre",
                    "verified": True,
                    "otp": None,
                    "note": "Alumno con exámenes completados (para estadísticas)",
                },
                {
                    "email": f"alumno2{SEED_EMAIL_DOMAIN}",
                    "first_name": "Valeria",
                    "last_name": "Gómez",
                    "id_student": "SEED-ALU002",
                    "career": "Ingeniería en Sistemas Computacionales",
                    "semester": "5to Semestre",
                    "verified": True,
                    "otp": None,
                    "note": "Alumna con examen pendiente de calificación manual (CODE)",
                },
                {
                    "email": f"alumno3{SEED_EMAIL_DOMAIN}",
                    "first_name": "Andrés",
                    "last_name": "Torres",
                    "id_student": "SEED-ALU003",
                    "career": "Ingeniería en Ciencias de la Computación",
                    "semester": "6to Semestre",
                    "verified": True,
                    "otp": None,
                    "note": "Alumno con intento anulado por fraude (prueba reset_attempt)",
                },
                {
                    "email": f"alumno4{SEED_EMAIL_DOMAIN}",
                    "first_name": "Mariana",
                    "last_name": "Cruz",
                    "id_student": "SEED-ALU004",
                    "career": "Ingeniería en Tecnologías de la Información",
                    "semester": "4to Semestre",
                    "verified": True,
                    "otp": None,
                    "note": "Alumna sin intentos (lista para presentar exámenes en vivo)",
                },
                {
                    "email": f"alumno5{SEED_EMAIL_DOMAIN}",
                    "first_name": "Luis",
                    "last_name": "Mendoza",
                    "id_student": "SEED-ALU005",
                    "career": "Ingeniería en Sistemas Computacionales",
                    "semester": "7mo Semestre",
                    "verified": True,
                    "otp": None,
                    "note": "Alumno sin intentos (listo para presentar exámenes en vivo)",
                },
                {
                    "email": f"alumno.sinverificar{SEED_EMAIL_DOMAIN}",
                    "first_name": "Paola",
                    "last_name": "Vargas",
                    "id_student": "SEED-ALU006",
                    "career": "Ingeniería en Sistemas Computacionales",
                    "semester": "3er Semestre",
                    "verified": False,
                    "otp": "123456",
                    "note": "Alumna sin verificar correo (OTP de prueba: 123456)",
                },
            ]

            students_by_key = {}
            for spec in students_spec:
                user, student, created = self._get_or_create_student(
                    User=User,
                    group=groups["alumno"],
                    spec=spec,
                    password=seed_password,
                    stats=stats,
                )
                students_by_key[spec["id_student"]] = (user, student)
                verif_label = "verificado=Sí" if spec["verified"] else f"verificado=No (OTP={spec['otp']})"
                accounts_summary.append(
                    (
                        user.email,
                        "alumno",
                        verif_label,
                        "Creado" if created else "Existente",
                        spec["note"],
                    )
                )

            # 6. Crear Materias e Inscripciones
            teacher1_user = teachers_by_key["SEED-DOC01"][0]
            teacher2_user = teachers_by_key["SEED-DOC02"][0]

            verified_students = [
                students_by_key[f"SEED-ALU00{i}"][1] for i in range(1, 6)
            ]

            subjects_spec = [
                {
                    "code": f"{SEED_SUBJECT_PREFIX}RED101",
                    "name": "Redes de Computadoras",
                    "department": "Infraestructura y Redes",
                    "color": "bg-indigo-600",
                    "created_by": teacher1_user,
                    "students": verified_students,
                },
                {
                    "code": f"{SEED_SUBJECT_PREFIX}ALG202",
                    "name": "Algoritmos y Estructuras de Datos",
                    "department": "Ciencias de la Computación",
                    "color": "bg-emerald-600",
                    "created_by": teacher1_user,
                    "students": verified_students,
                },
                {
                    "code": f"{SEED_SUBJECT_PREFIX}BD303",
                    "name": "Bases de Datos Relacionales",
                    "department": "Sistemas de Información",
                    "color": "bg-amber-600",
                    "created_by": teacher2_user,
                    "students": verified_students[:3],
                },
            ]

            subjects_by_code = {}
            for subj_spec in subjects_spec:
                subject, created = Subject.objects.get_or_create(
                    code=subj_spec["code"],
                    created_by=subj_spec["created_by"],
                    defaults={
                        "name": subj_spec["name"],
                        "department": subj_spec["department"],
                        "color": subj_spec["color"],
                    },
                )
                if created:
                    stats["subjects_created"] += 1
                else:
                    stats["subjects_skipped"] += 1

                for student in subj_spec["students"]:
                    _, enrolled = SubjectEnrollment.objects.get_or_create(
                        subject=subject,
                        student=student,
                    )
                    if enrolled:
                        stats["enrollments_created"] += 1

                subjects_by_code[subj_spec["code"]] = subject

            # 7. Crear Exámenes y Preguntas (MCQ, TF, MATCH, CODE)
            now = timezone.now()
            exams_by_key = self._seed_exams_and_questions(
                subjects_by_code=subjects_by_code,
                teacher1_user=teacher1_user,
                teacher2_user=teacher2_user,
                now=now,
                stats=stats,
            )

            # 8. Crear Intentos y Respuestas realistas (completed, needs_grading, annulled_by_fraud)
            self._seed_attempts_and_answers(
                exams_by_key=exams_by_key,
                students_by_key=students_by_key,
                now=now,
                stats=stats,
            )

        # 9. Imprimir resumen final en consola
        self._print_summary(stats, accounts_summary, seed_password)

    def _resolve_password(self, cli_password):
        raw_password = cli_password or os.environ.get(ENV_SEED_PASSWORD) or DEFAULT_DEV_PASSWORD
        try:
            validate_password(raw_password)
        except ValidationError as exc:
            raise CommandError(
                "La contraseña de prueba no cumple las políticas de seguridad de Django:\n  - "
                + "\n  - ".join(exc.messages)
            ) from exc
        return raw_password

    def _reset_seed_data(self, User):
        self.stdout.write(
            self.style.WARNING(
                "Limpiando únicamente registros de prueba previos (*@evalpro.test y materias SEED-*)..."
            )
        )
        deleted_subjects, _ = Subject.objects.filter(
            code__startswith=SEED_SUBJECT_PREFIX
        ).delete()
        deleted_users, _ = User.objects.filter(
            Q(email__iendswith=SEED_EMAIL_DOMAIN) | Q(username__iendswith=SEED_EMAIL_DOMAIN)
        ).delete()
        self.stdout.write(
            f"  - Objetos eliminados por limpieza de materias SEED-*: {deleted_subjects}"
        )
        self.stdout.write(
            f"  - Objetos eliminados por limpieza de usuarios {SEED_EMAIL_DOMAIN}: {deleted_users}"
        )

    def _handle_optional_admin(self, User, admin_group, create_if_missing, password, stats):
        existing_admin = Administrator.objects.select_related("user").first()
        has_any_admin = (
            existing_admin is not None
            or User.objects.filter(groups__name="administrador").exists()
            or User.objects.filter(is_superuser=True).exists()
        )

        if has_any_admin:
            if existing_admin:
                self.stdout.write(
                    f"✓ Se respeta el administrador existente sin modificarlo: {existing_admin.user.email}"
                )
            else:
                self.stdout.write(
                    "✓ Se detectó un superusuario/administrador existente; no se crea ni altera ninguno."
                )
            return None

        if not create_if_missing:
            self.stdout.write(
                self.style.WARNING(
                    "ℹ No existe un administrador aún. Crea uno real con "
                    "'python manage.py create_admin' o usa '--with-admin' solo para pruebas locales."
                )
            )
            return None

        email = f"admin.seed{SEED_EMAIL_DOMAIN}"
        user = User.objects.create_superuser(
            username=email,
            email=email,
            password=password,
            first_name="Admin",
            last_name="Pruebas",
        )
        user.is_active = True
        user.is_staff = True
        user.is_superuser = True
        user.save(update_fields=["is_active", "is_staff", "is_superuser"])
        user.groups.add(admin_group)

        Administrator.objects.create(
            user=user,
            id_admin="SEED-ADM01",
            faculty="Dirección Académica",
        )
        EmailVerification.objects.update_or_create(
            user=user,
            defaults={"otp_code": None, "is_email_verified": True},
        )
        stats["users_created"] += 1
        return (
            user.email,
            "administrador",
            "superuser=Sí, verificado=Sí",
            "Creado",
            "Administrador de prueba local (--with-admin)",
        )

    def _get_or_create_teacher(self, User, group, spec, password, stats):
        email = spec["email"].strip().lower()
        user = User.objects.filter(
            Q(username__iexact=email) | Q(email__iexact=email)
        ).first()
        user_created = False

        if user is None:
            user = User.objects.create(
                username=email,
                email=email,
                first_name=spec["first_name"],
                last_name=spec["last_name"],
                is_active=True,
                is_staff=False,
                is_superuser=False,
            )
            user.set_password(password)
            user.save()
            user_created = True
            stats["users_created"] += 1
        else:
            stats["users_skipped"] += 1

        if not user.groups.filter(id=group.id).exists():
            user.groups.add(group)

        teacher = Teacher.objects.filter(user=user).first()
        if teacher is None:
            teacher = Teacher.objects.create(
                user=user,
                id_teacher=spec["id_teacher"],
                faculty=spec["faculty"],
                status=spec["status"],
            )

        EmailVerification.objects.get_or_create(
            user=user,
            defaults={"otp_code": None, "is_email_verified": True},
        )

        return user, teacher, user_created

    def _get_or_create_student(self, User, group, spec, password, stats):
        email = spec["email"].strip().lower()
        user = User.objects.filter(
            Q(username__iexact=email) | Q(email__iexact=email)
        ).first()
        user_created = False

        if user is None:
            user = User.objects.create(
                username=email,
                email=email,
                first_name=spec["first_name"],
                last_name=spec["last_name"],
                is_active=True,
                is_staff=False,
                is_superuser=False,
            )
            user.set_password(password)
            user.save()
            user_created = True
            stats["users_created"] += 1
        else:
            stats["users_skipped"] += 1

        if not user.groups.filter(id=group.id).exists():
            user.groups.add(group)

        student = Student.objects.filter(user=user).first()
        if student is None:
            student = Student.objects.create(
                user=user,
                id_student=spec["id_student"],
                career=spec["career"],
                semester=spec["semester"],
            )

        EmailVerification.objects.get_or_create(
            user=user,
            defaults={
                "otp_code": spec["otp"],
                "is_email_verified": spec["verified"],
            },
        )

        return user, student, user_created

    def _seed_exams_and_questions(self, subjects_by_code, teacher1_user, teacher2_user, now, stats):
        exams_spec = [
            {
                "key": "redes_parcial_1",
                "subject": subjects_by_code[f"{SEED_SUBJECT_PREFIX}RED101"],
                "created_by": teacher1_user,
                "title": "Parcial 1: Fundamentos de Redes",
                "description": (
                    "Evaluación integral sobre modelo OSI, protocolos TCP/UDP, puertos "
                    "estándar y validación de direcciones IPv4."
                ),
                "start_date": now - timedelta(days=2),
                "end_date": now + timedelta(days=14),
                "duration_minutes": 45,
                "total_score": Decimal("100.00"),
                "status": "published",
                "questions": [
                    {
                        "order": 1,
                        "question_type": "MCQ",
                        "prompt": (
                            "¿Cuál es la capa del modelo OSI encargada del direccionamiento "
                            "lógico IP y el enrutamiento de paquetes?"
                        ),
                        "points": Decimal("25.00"),
                        "metadata": {},
                        "options": [
                            ("Capa de Red (Network)", True, Decimal("25.00")),
                            ("Capa de Enlace de Datos", False, Decimal("0.00")),
                            ("Capa de Transporte", False, Decimal("0.00")),
                            ("Capa de Aplicación", False, Decimal("0.00")),
                        ],
                    },
                    {
                        "order": 2,
                        "question_type": "TF",
                        "prompt": (
                            "El protocolo TCP es un protocolo no orientado a conexión y no "
                            "garantiza la entrega ordenada de segmentos."
                        ),
                        "points": Decimal("25.00"),
                        "metadata": {"correctAnswer": False},
                    },
                    {
                        "order": 3,
                        "question_type": "MATCH",
                        "prompt": "Relaciona cada protocolo de aplicación con su puerto estándar.",
                        "points": Decimal("25.00"),
                        "metadata": {
                            "pairs": [
                                {"left": "HTTP", "right": "Puerto 80"},
                                {"left": "HTTPS", "right": "Puerto 443"},
                                {"left": "SSH", "right": "Puerto 22"},
                            ]
                        },
                    },
                    {
                        "order": 4,
                        "question_type": "CODE",
                        "prompt": (
                            "Escribe una función en Python validar_ip(ip) que devuelva True "
                            "si la cadena recibida tiene formato IPv4 válido y False en caso contrario."
                        ),
                        "points": Decimal("25.00"),
                        "metadata": {
                            "language": "python",
                            "framework": "standard",
                            "starterCode": (
                                "def validar_ip(ip: str) -> bool:\n"
                                "    # Implementa tu validación aquí\n"
                                "    return False\n"
                            ),
                        },
                    },
                ],
            },
            {
                "key": "algoritmos_eval",
                "subject": subjects_by_code[f"{SEED_SUBJECT_PREFIX}ALG202"],
                "created_by": teacher1_user,
                "title": "Evaluación de Algoritmos y Complejidad",
                "description": (
                    "Cuestionario teórico-práctico sobre complejidad asintótica, estructuras "
                    "lineales y manipulación de cadenas."
                ),
                "start_date": now - timedelta(days=1),
                "end_date": now + timedelta(days=21),
                "duration_minutes": 60,
                "total_score": Decimal("100.00"),
                "status": "published",
                "questions": [
                    {
                        "order": 1,
                        "question_type": "MCQ",
                        "prompt": "¿Cuál es la complejidad temporal promedio del algoritmo QuickSort?",
                        "points": Decimal("25.00"),
                        "metadata": {},
                        "options": [
                            ("O(n log n)", True, Decimal("25.00")),
                            ("O(n^2)", False, Decimal("0.00")),
                            ("O(n)", False, Decimal("0.00")),
                            ("O(1)", False, Decimal("0.00")),
                        ],
                    },
                    {
                        "order": 2,
                        "question_type": "TF",
                        "prompt": (
                            "Una estructura de datos de tipo Pila (Stack) sigue el principio "
                            "LIFO (Last In, First Out)."
                        ),
                        "points": Decimal("25.00"),
                        "metadata": {"correctAnswer": True},
                    },
                    {
                        "order": 3,
                        "question_type": "MATCH",
                        "prompt": "Empareja cada estructura de datos con su característica principal.",
                        "points": Decimal("25.00"),
                        "metadata": {
                            "pairs": [
                                {"left": "Pila (Stack)", "right": "LIFO"},
                                {"left": "Cola (Queue)", "right": "FIFO"},
                                {"left": "Tabla Hash", "right": "Acceso O(1) promedio"},
                            ]
                        },
                    },
                    {
                        "order": 4,
                        "question_type": "CODE",
                        "prompt": (
                            "Implementa en JavaScript la función esPalindromo(texto) que devuelva "
                            "true si la cadena se lee igual al derecho y al revés ignorando espacios."
                        ),
                        "points": Decimal("25.00"),
                        "metadata": {
                            "language": "javascript",
                            "framework": "vanilla",
                            "starterCode": (
                                "function esPalindromo(texto) {\n"
                                "  // Escribe tu solución aquí\n"
                                "  return false;\n"
                                "}\n"
                            ),
                        },
                    },
                ],
            },
            {
                "key": "algoritmos_programado",
                "subject": subjects_by_code[f"{SEED_SUBJECT_PREFIX}ALG202"],
                "created_by": teacher1_user,
                "title": "Examen Programado: Grafos y Árboles",
                "description": (
                    "Evaluación programada próximamente sobre recorridos BFS, DFS y árboles binarios."
                ),
                "start_date": now + timedelta(hours=18),
                "end_date": now + timedelta(days=7),
                "duration_minutes": 75,
                "total_score": Decimal("50.00"),
                "status": "scheduled",
                "questions": [
                    {
                        "order": 1,
                        "question_type": "MCQ",
                        "prompt": "¿Qué estructura de datos se emplea normalmente para implementar BFS?",
                        "points": Decimal("25.00"),
                        "metadata": {},
                        "options": [
                            ("Cola (Queue)", True, Decimal("25.00")),
                            ("Pila (Stack)", False, Decimal("0.00")),
                            ("Árbol AVL", False, Decimal("0.00")),
                            ("Conjunto disjunto", False, Decimal("0.00")),
                        ],
                    },
                    {
                        "order": 2,
                        "question_type": "TF",
                        "prompt": "Un árbol con N nodos siempre tiene exactamente N - 1 aristas.",
                        "points": Decimal("25.00"),
                        "metadata": {"correctAnswer": True},
                    },
                ],
            },
            {
                "key": "bd_parcial_1",
                "subject": subjects_by_code[f"{SEED_SUBJECT_PREFIX}BD303"],
                "created_by": teacher2_user,
                "title": "Parcial 1: SQL y Normalización",
                "description": (
                    "Examen sobre consultas SQL de agregación, integridad referencial y formas normales."
                ),
                "start_date": now - timedelta(days=1),
                "end_date": now + timedelta(days=15),
                "duration_minutes": 50,
                "total_score": Decimal("100.00"),
                "status": "published",
                "questions": [
                    {
                        "order": 1,
                        "question_type": "MCQ",
                        "prompt": (
                            "¿Qué cláusula SQL se utiliza para filtrar los grupos generados "
                            "por una operación GROUP BY?"
                        ),
                        "points": Decimal("25.00"),
                        "metadata": {},
                        "options": [
                            ("HAVING", True, Decimal("25.00")),
                            ("WHERE", False, Decimal("0.00")),
                            ("ORDER BY", False, Decimal("0.00")),
                            ("DISTINCT", False, Decimal("0.00")),
                        ],
                    },
                    {
                        "order": 2,
                        "question_type": "TF",
                        "prompt": (
                            "Una clave foránea (Foreign Key) puede aceptar valores NULL si "
                            "la columna no tiene restricción NOT NULL."
                        ),
                        "points": Decimal("25.00"),
                        "metadata": {"correctAnswer": True},
                    },
                    {
                        "order": 3,
                        "question_type": "MATCH",
                        "prompt": "Relaciona cada forma normal con su objetivo principal.",
                        "points": Decimal("25.00"),
                        "metadata": {
                            "pairs": [
                                {"left": "1FN", "right": "Atributos atómicos sin grupos repetitivos"},
                                {"left": "2FN", "right": "Eliminar dependencias parciales"},
                                {"left": "3FN", "right": "Eliminar dependencias transitivas"},
                            ]
                        },
                    },
                    {
                        "order": 4,
                        "question_type": "CODE",
                        "prompt": (
                            "Escribe una consulta SQL que obtenga id_student y career de todos "
                            "los alumnos inscritos ordenados alfabéticamente por career."
                        ),
                        "points": Decimal("25.00"),
                        "metadata": {
                            "language": "sql",
                            "framework": "mysql",
                            "starterCode": (
                                "-- Escribe tu consulta SQL aquí\n"
                                "SELECT id_student, career\n"
                                "FROM app_evalpro_api_student;\n"
                            ),
                        },
                    },
                ],
            },
            {
                "key": "bd_borrador",
                "subject": subjects_by_code[f"{SEED_SUBJECT_PREFIX}BD303"],
                "created_by": teacher2_user,
                "title": "Borrador: Transacciones ACID e Índices",
                "description": "Examen en borrador para probar edición y publicación por el profesor titular.",
                "start_date": now + timedelta(days=5),
                "end_date": now + timedelta(days=12),
                "duration_minutes": 40,
                "total_score": Decimal("25.00"),
                "status": "draft",
                "questions": [
                    {
                        "order": 1,
                        "question_type": "TF",
                        "prompt": "La propiedad 'A' en ACID corresponde a Atomicidad.",
                        "points": Decimal("25.00"),
                        "metadata": {"correctAnswer": True},
                    },
                ],
            },
        ]

        exams_by_key = {}
        for exam_spec in exams_spec:
            exam, created = Exam.objects.get_or_create(
                subject=exam_spec["subject"],
                title=exam_spec["title"],
                defaults={
                    "created_by": exam_spec["created_by"],
                    "description": exam_spec["description"],
                    "start_date": exam_spec["start_date"],
                    "end_date": exam_spec["end_date"],
                    "duration_minutes": exam_spec["duration_minutes"],
                    "total_score": exam_spec["total_score"],
                    "status": exam_spec["status"],
                },
            )
            if created:
                stats["exams_created"] += 1
            else:
                stats["exams_skipped"] += 1

            for q_spec in exam_spec["questions"]:
                question, q_created = Question.objects.get_or_create(
                    exam=exam,
                    order=q_spec["order"],
                    defaults={
                        "question_type": q_spec["question_type"],
                        "prompt": q_spec["prompt"],
                        "points": q_spec["points"],
                        "metadata": q_spec.get("metadata", {}),
                    },
                )
                if q_created:
                    stats["questions_created"] += 1

                for opt_text, is_corr, partial_pts in q_spec.get("options", []):
                    _, opt_created = AnswerOption.objects.get_or_create(
                        question=question,
                        text=opt_text,
                        defaults={
                            "is_correct": is_corr,
                            "partial_points": partial_pts,
                        },
                    )
                    if opt_created:
                        stats["options_created"] += 1

            exams_by_key[exam_spec["key"]] = exam

        return exams_by_key

    def _seed_attempts_and_answers(self, exams_by_key, students_by_key, now, stats):
        student1 = students_by_key["SEED-ALU001"][1]
        student2 = students_by_key["SEED-ALU002"][1]
        student3 = students_by_key["SEED-ALU003"][1]

        # 1) Redes - Alumno 1: COMPLETADO (100/100, incluyendo CODE calificado manualmente)
        self._create_sample_attempt(
            exam=exams_by_key["redes_parcial_1"],
            student=student1,
            end_time=now - timedelta(hours=12),
            status=ExamAttempt.AttemptStatus.COMPLETED,
            score=Decimal("100.00"),
            answers_config=[
                {"order": 1, "pick_correct_option": True},
                {"order": 2, "text_response": "false"},
                {
                    "order": 3,
                    "text_response": json.dumps(
                        {
                            "HTTP": "Puerto 80",
                            "HTTPS": "Puerto 443",
                            "SSH": "Puerto 22",
                        },
                        ensure_ascii=False,
                    ),
                },
                {
                    "order": 4,
                    "text_response": (
                        "def validar_ip(ip: str) -> bool:\n"
                        "    partes = ip.split('.')\n"
                        "    return len(partes) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 for p in partes)\n"
                    ),
                    "manual_grade": (True, Decimal("25.00"), False),
                },
            ],
            stats=stats,
        )

        # 2) Redes - Alumno 2: PENDIENTE DE CALIFICACIÓN MANUAL (CODE sin calificar aún)
        self._create_sample_attempt(
            exam=exams_by_key["redes_parcial_1"],
            student=student2,
            end_time=now - timedelta(hours=4),
            status=ExamAttempt.AttemptStatus.NEEDS_GRADING,
            score=Decimal("50.00"),
            answers_config=[
                {"order": 1, "pick_correct_option": True},
                {"order": 2, "text_response": "true"},  # Incorrecta (0 pts)
                {
                    "order": 3,
                    "text_response": json.dumps(
                        [
                            {"left": "HTTP", "right": "Puerto 80"},
                            {"left": "HTTPS", "right": "Puerto 443"},
                            {"left": "SSH", "right": "Puerto 22"},
                        ],
                        ensure_ascii=False,
                    ),
                },
                {
                    "order": 4,
                    "text_response": (
                        "def validar_ip(ip: str) -> bool:\n"
                        "    octets = ip.split('.')\n"
                        "    return len(octets) == 4\n"
                    ),
                    # Sin manual_grade -> StudentAnswer.save() marca needs_manual_review=True
                },
            ],
            stats=stats,
        )

        # 3) Redes - Alumno 3: ANULADO POR FRAUDE (para probar reset_attempt)
        self._create_sample_attempt(
            exam=exams_by_key["redes_parcial_1"],
            student=student3,
            end_time=now - timedelta(hours=3),
            status=ExamAttempt.AttemptStatus.ANNULLED_BY_FRAUD,
            score=Decimal("0.00"),
            cancellation_reason="Fraude detectado: pérdida de foco de ventana repetida",
            answers_config=[],
            stats=stats,
        )

        # 4) Algoritmos - Alumno 1: COMPLETADO (75/100 - aprobado)
        self._create_sample_attempt(
            exam=exams_by_key["algoritmos_eval"],
            student=student1,
            end_time=now - timedelta(hours=6),
            status=ExamAttempt.AttemptStatus.COMPLETED,
            score=Decimal("75.00"),
            answers_config=[
                {"order": 1, "pick_correct_option": True},
                {"order": 2, "text_response": "true"},
                {
                    "order": 3,
                    "text_response": json.dumps(
                        {
                            "Pila (Stack)": "FIFO",
                            "Cola (Queue)": "LIFO",
                            "Tabla Hash": "Acceso O(1) promedio",
                        },
                        ensure_ascii=False,
                    ),
                },
                {
                    "order": 4,
                    "text_response": (
                        "function esPalindromo(texto) {\n"
                        "  const limpio = texto.toLowerCase().replace(/\\s+/g, '');\n"
                        "  return limpio === limpio.split('').reverse().join('');\n"
                        "}\n"
                    ),
                    "manual_grade": (True, Decimal("25.00"), False),
                },
            ],
            stats=stats,
        )

        # 5) Algoritmos - Alumno 2: COMPLETADO (50/100 - reprobado para variedad en métricas)
        self._create_sample_attempt(
            exam=exams_by_key["algoritmos_eval"],
            student=student2,
            end_time=now - timedelta(hours=5),
            status=ExamAttempt.AttemptStatus.COMPLETED,
            score=Decimal("50.00"),
            is_auto_submitted=True,
            answers_config=[
                {"order": 1, "pick_correct_option": False},
                {"order": 2, "text_response": "true"},
                {
                    "order": 3,
                    "text_response": json.dumps(
                        {
                            "Pila (Stack)": "LIFO",
                            "Cola (Queue)": "FIFO",
                            "Tabla Hash": "Acceso O(1) promedio",
                        },
                        ensure_ascii=False,
                    ),
                },
                {
                    "order": 4,
                    "text_response": "function esPalindromo(texto) { return false; }\n",
                    "manual_grade": (False, Decimal("0.00"), False),
                },
            ],
            stats=stats,
        )

        # 6) Bases de Datos (maestro2) - Alumno 1: COMPLETADO (100/100)
        self._create_sample_attempt(
            exam=exams_by_key["bd_parcial_1"],
            student=student1,
            end_time=now - timedelta(hours=2),
            status=ExamAttempt.AttemptStatus.COMPLETED,
            score=Decimal("100.00"),
            answers_config=[
                {"order": 1, "pick_correct_option": True},
                {"order": 2, "text_response": "true"},
                {
                    "order": 3,
                    "text_response": json.dumps(
                        {
                            "1FN": "Atributos atómicos sin grupos repetitivos",
                            "2FN": "Eliminar dependencias parciales",
                            "3FN": "Eliminar dependencias transitivas",
                        },
                        ensure_ascii=False,
                    ),
                },
                {
                    "order": 4,
                    "text_response": (
                        "SELECT id_student, career\n"
                        "FROM app_evalpro_api_student\n"
                        "ORDER BY career ASC;\n"
                    ),
                    "manual_grade": (True, Decimal("25.00"), False),
                },
            ],
            stats=stats,
        )

    def _create_sample_attempt(
        self,
        exam,
        student,
        end_time,
        status,
        score,
        answers_config,
        stats,
        is_auto_submitted=False,
        cancellation_reason=None,
    ):
        attempt, created = ExamAttempt.objects.get_or_create(
            student=student,
            exam=exam,
            defaults={
                "end_time": end_time,
                "status": status,
                "score": score,
                "is_auto_submitted": is_auto_submitted,
                "cancellation_reason": cancellation_reason,
            },
        )
        if not created:
            stats["attempts_skipped"] += 1
            return

        stats["attempts_created"] += 1
        questions_by_order = {q.order: q for q in exam.questions.prefetch_related("options")}

        for ans_cfg in answers_config:
            question = questions_by_order.get(ans_cfg["order"])
            if not question:
                continue

            selected_option = None
            if question.question_type == "MCQ":
                want_correct = ans_cfg.get("pick_correct_option", True)
                selected_option = question.options.filter(is_correct=want_correct).first()

            kwargs = {
                "attempt": attempt,
                "question": question,
                "selected_option": selected_option,
                "text_response": ans_cfg.get("text_response"),
            }

            if "manual_grade" in ans_cfg:
                is_corr, pts, needs_review = ans_cfg["manual_grade"]
                kwargs["is_correct"] = is_corr
                kwargs["points_earned"] = pts
                kwargs["needs_manual_review"] = needs_review

            StudentAnswer.objects.create(**kwargs)
            stats["answers_created"] += 1

    def _print_summary(self, stats, accounts_summary, seed_password):
        self.stdout.write(
            self.style.SUCCESS("\n=====================================================================")
        )
        self.stdout.write(
            self.style.SUCCESS("  ✓ SEEDING COMPLETADO EXITOSAMENTE")
        )
        self.stdout.write(
            self.style.SUCCESS("=====================================================================")
        )
        self.stdout.write(
            f"\nResumen de registros:\n"
            f"  • Grupos creados:        {stats['groups_created']}\n"
            f"  • Usuarios:              {stats['users_created']} creados / {stats['users_skipped']} existentes\n"
            f"  • Materias:              {stats['subjects_created']} creadas / {stats['subjects_skipped']} existentes\n"
            f"  • Inscripciones nuevas:  {stats['enrollments_created']}\n"
            f"  • Exámenes:              {stats['exams_created']} creados / {stats['exams_skipped']} existentes\n"
            f"  • Preguntas nuevas:      {stats['questions_created']} (MCQ, TF, MATCH, CODE)\n"
            f"  • Opciones MCQ nuevas:   {stats['options_created']}\n"
            f"  • Intentos de examen:    {stats['attempts_created']} creados / {stats['attempts_skipped']} existentes\n"
            f"  • Respuestas creadas:    {stats['answers_created']}\n"
        )

        self.stdout.write(
            f"Contraseña aplicada a las cuentas de prueba NUEVAS: {seed_password}\n"
            "(Las cuentas que ya existían conservaron intacta su contraseña original.)\n"
        )
        self.stdout.write(
            f"{'CORREO':<34} {'ROL':<14} {'ESTADO':<10} {'DETALLE'}"
        )
        self.stdout.write("-" * 98)
        for email, role, flags, state, note in accounts_summary:
            self.stdout.write(f"{email:<34} {role:<14} {state:<10} {flags} | {note}")
        self.stdout.write("-" * 98)
