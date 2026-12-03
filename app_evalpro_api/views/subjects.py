
from rest_framework import viewsets, status
from rest_framework.permissions import IsAuthenticated
from rest_framework import generics, permissions
from rest_framework.exceptions import PermissionDenied
from app_evalpro_api.models import Subject, SubjectEnrollment, Student, Exam, ExamAttempt
from app_evalpro_api.serializers import SubjectListSerializer, SubjectDetailSerializer, EnrolledStudentSerializer, ExamDetailSerializer, ExamListSerializer, StudentPendingExamSerializer, StudentGradeSerializer
from rest_framework.response import Response
from rest_framework.decorators import action

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from app_evalpro_api.pagination import Pagination10, Pagination6, Pagination4, Pagination3
from .permissions import is_admin_user

MAX_BULK_ENROLL_EMAILS = 200

class SubjectViewSet(viewsets.ModelViewSet):

    # Protegemos la ruta para que solo usuarios logueados la vean
    permission_classes = [IsAuthenticated] 

    @property
    def paginator(self):
        """Sobrescribe el paginador para usar la clase dinámica"""
        if not hasattr(self, '_paginator'):
            if hasattr(self, 'get_pagination_class'):
                pagination_class = self.get_pagination_class()
            else:
                pagination_class = getattr(self, 'pagination_class', None)

            if pagination_class is None:
                self._paginator = None
            else:
                self._paginator = pagination_class()
        return self._paginator

    def get_pagination_class(self):
        """Asigna la paginación de acuerdo a la acción o rol"""
        if self.action == 'results_matrix':
            return None
        if self.action == 'enrolled_students':
            return Pagination10
        if self.action == 'student_exams':
            return Pagination3
        if self.action == 'student_grades':
            return Pagination3
            
        user = self.request.user
        if not user or not user.is_authenticated:
            return None
            
        if is_admin_user(user):
            return Pagination10
        if hasattr(user, 'teacher_profile'):
            return Pagination6
        if hasattr(user, 'student_profile'):
            return Pagination4
            
        return Pagination10 

    def get_queryset(self):
        user = self.request.user

        if not user.is_authenticated:
            return Subject.objects.none()

        # Si es administrador
        if is_admin_user(user):
            # Si pide "solo las mías" (vista Mis Materias del maestro), filtrar por created_by
            if self.request.query_params.get('mine') == 'true':
                return Subject.objects.filter(created_by=user)
            # Por defecto el admin ve todas (Gestión de Materias)
            return Subject.objects.all()

        # Si es Maestro, ve solo las materias que ÉL creó
        if hasattr(user, 'teacher_profile'):
            return Subject.objects.filter(created_by=user)
            
        # Si es Alumno, ve solo las materias donde está INSCRITO
        if hasattr(user, 'student_profile'):
            return Subject.objects.filter(students=user.student_profile)

        return Subject.objects.none()

    def get_serializer_class(self):
        # este serializador pesado solo cuando piden el detalle (ID)
        if self.action == 'retrieve':
            return SubjectDetailSerializer
        
        # Si es un GET normal (lista), puedes retornar un SubjectListSerializer más básico
        return SubjectListSerializer
    
    def perform_create(self, serializer):
        # Al crear la materia, le asignamos automáticamente como dueño al usuario del token
        serializer.save(created_by=self.request.user)
    
    def check_object_permissions(self, request, obj):
        super().check_object_permissions(request, obj)
        user = request.user
        is_admin = is_admin_user(user)
        is_owner = obj.created_by == user

        # PUT/PATCH: Estrictamente permitido solo si es el profesor titular (dueño)
        if request.method in ['PUT', 'PATCH']:
            if not is_owner:
                raise PermissionDenied("Solo el profesor titular (dueño) de la materia puede editarla.")

        # DELETE: Permitido para el dueño y para el admin
        elif request.method == 'DELETE':
            if not (is_admin or is_owner):
                raise PermissionDenied("No tienes permiso para eliminar esta materia.")

        # GET: Permitido para el dueño, admin y alumnos inscritos
        elif request.method in ('GET', 'HEAD', 'OPTIONS'):
            if not (is_admin or is_owner):
                if hasattr(user, 'student_profile') and obj.students.filter(id=user.student_profile.id).exists():
                    return
                raise PermissionDenied("No tienes permiso para ver esta materia.")

    def destroy(self, request, *args, **kwargs):
        subject = self.get_object()
        subject.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=['get'])
    def stats(self, request):
        user = request.user

        # Materias del usuario (admin solo ve las suyas)
        if is_admin_user(user):
            subjects_qs = Subject.objects.filter(created_by=user)
        else:
            subjects_qs = Subject.objects.filter(created_by=user)

        total_subjects = subjects_qs.count()

        # Estudiantes únicos inscritos en TODAS sus materias
        total_students = Student.objects.filter(
            enrolled_subjects__in=subjects_qs
        ).distinct().count()

        # Exámenes totales en todas sus materias
        from app_evalpro_api.models import Exam
        total_exams = Exam.objects.filter(subject__in=subjects_qs).count()

        return Response({
            "total_subjects": total_subjects,
            "total_students": total_students,
            "total_exams": total_exams,
        })

    @action(detail=True, methods=['post'])
    def add_student(self, request, pk=None):
        # 1. Obtenemos la materia de la URL (ej: /api/subjects/5/add_student/)
        subject = self.get_object()
        user = request.user
        
        # 2. Seguridad: Solo el creador de la materia o un admin pueden agregar alumnos
        is_creator = subject.created_by == user
        is_admin = is_admin_user(user)
        
        if not (is_creator or is_admin):
            return Response(
                {"error": "No tienes permiso para agregar alumnos a esta materia."}, 
                status=status.HTTP_403_FORBIDDEN
            )

        # 3. Leemos la matrícula que el frontend nos manda en el Body
        email_alumno = request.data.get('email')
        
        if not email_alumno:
            return Response(
                {"error": "Debes proporcionar la matrícula (id_student) del alumno."}, 
                status=status.HTTP_400_BAD_REQUEST
            )

        # 4. Buscamos al alumno navegando a través de su usuario (user__email)
        try:
            student = Student.objects.get(user__email=email_alumno)
            
            # Verificamos si ya está inscrito
            if subject.students.filter(id=student.id).exists():
                return Response(
                    {"error": "Este alumno ya está inscrito en la materia."}, 
                    status=status.HTTP_400_BAD_REQUEST
                )
                
            # Lo agregamos
            subject.students.add(student)
            
            # student.user.first_name saca el nombre desde la tabla User
            nombre_alumno = student.user.first_name or student.user.username
            
            return Response(
                {"message": f"Alumno {nombre_alumno} agregado exitosamente a la materia."}, 
                status=status.HTTP_200_OK
            )
            
        except Student.DoesNotExist:
            return Response(
                {"error": f"No se encontró ningún alumno registrado con el correo: {email_alumno}."}, 
                status=status.HTTP_404_NOT_FOUND
            )

    @action(detail=True, methods=['delete'], url_path='remove_student/(?P<student_id>[^/.]+)')
    def remove_student(self, request, pk=None, student_id=None):
        subject = self.get_object()
        user = request.user
        
        # Seguridad: Solo el creador de la materia o un admin pueden eliminar alumnos
        is_creator = subject.created_by == user
        is_admin = is_admin_user(user)
        
        if not (is_creator or is_admin):
            return Response(
                {"error": "No tienes permiso para eliminar alumnos de esta materia."}, 
                status=status.HTTP_403_FORBIDDEN
            )

        try:
            student = Student.objects.get(id=student_id)
            if not subject.students.filter(id=student.id).exists():
                return Response(
                    {"error": "El alumno no está inscrito en esta materia."}, 
                    status=status.HTTP_400_BAD_REQUEST
                )
                
            subject.students.remove(student)
            return Response(status=status.HTTP_204_NO_CONTENT)
            
        except Student.DoesNotExist:
            return Response(
                {"error": "Estudiante no encontrado."}, 
                status=status.HTTP_404_NOT_FOUND
            )

    @action(detail=True, methods=['get'])
    def enrolled_students(self, request, pk=None):
        # 1. Obtenemos la materia
        subject = self.get_object()
        
        # 2. Obtenemos todos los estudiantes vinculados a esta materia
        enrollments = SubjectEnrollment.objects.filter(
            subject=subject
        ).select_related('student__user')
        if not enrollments.exists():
            return Response([])

        page = self.paginate_queryset(enrollments)
        if page is not None:
            serializer = EnrolledStudentSerializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = EnrolledStudentSerializer(enrollments, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['get'])
    def student_exams(self, request, pk=None):
        # 1. Obtenemos la materia de la URL
        subject = self.get_object()
        user = request.user
        now = timezone.now()

        # 2. Verificamos que el usuario logueado sea un alumno
        if not hasattr(user, 'student_profile'):
            return Response(
                {"error": "Solo los alumnos pueden acceder a esta sección."},
                status=status.HTTP_403_FORBIDDEN
            )
        
        student = request.user.student_profile

        # 3. SEGURIDAD: Verificamos que el alumno esté inscrito en esta materia
        is_enrolled = SubjectEnrollment.objects.filter(
            subject=subject, 
            student=student
        ).exists()

        if not is_enrolled:
            return Response(
                {"error": "No tienes permiso para ver los exámenes de esta materia porque no estás inscrito."},
                status=status.HTTP_403_FORBIDDEN
            )

        # 4. Obtenemos solo los exámenes publicados/programados que ya hayan iniciado (incluye disponibles y vencidos)
        exams = Exam.objects.filter(
            subject=subject,
            status__in=['scheduled', 'published'],
            start_date__lte=now # Fecha inicio menor o igual a la actual
        )

        # 4.1 Excluir exámenes donde el alumno ya tiene un intento finalizado
        finished_exam_ids = ExamAttempt.objects.filter(
            student=student,
            exam__subject=subject,
            status__in=['completed', 'needs_grading', 'annulled_by_fraud', 'annulled']
        ).values_list('exam_id', flat=True)

        exams = exams.exclude(id__in=finished_exam_ids)

        # 5. Verificamos si hay exámenes
        if not exams.exists():
            return Response(
                {"message": "Aún no hay exámenes disponibles para esta materia."},
                status=status.HTTP_200_OK
            )

        page = self.paginate_queryset(exams)
        if page is not None:
            serializer = StudentPendingExamSerializer(page, many=True, context={'request': request})
            return self.get_paginated_response(serializer.data)

        # 6. Serializamos y devolvemos la lista
        serializer = StudentPendingExamSerializer(exams, many=True, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'])
    def student_grades(self, request, pk=None):
        subject = self.get_object()
        user = request.user

        if not hasattr(user, 'student_profile'):
            return Response(
                {"error": "Solo los alumnos pueden acceder a esta sección."},
                status=status.HTTP_403_FORBIDDEN
            )

        student = request.user.student_profile

        is_enrolled = SubjectEnrollment.objects.filter(
            subject=subject,
            student=student
        ).exists()

        if not is_enrolled:
            return Response(
                {"error": "No tienes permiso para ver las calificaciones de esta materia porque no estás inscrito."},
                status=status.HTTP_403_FORBIDDEN
            )

        attempts = ExamAttempt.objects.filter(
            student=student,
            exam__subject=subject,
            status__in=['completed', 'needs_grading', 'annulled_by_fraud']
        ).select_related('exam').order_by('-end_time')

        page = self.paginate_queryset(attempts)
        if page is not None:
            serializer = StudentGradeSerializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = StudentGradeSerializer(attempts, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'])
    def results_matrix(self, request, pk=None):
        user = request.user
        forbidden_response = Response(
            {"error": "No tienes permiso para ver la matriz de resultados de esta materia."},
            status=status.HTTP_403_FORBIDDEN,
        )

        # 1. Validar cuenta activa, correo verificado y rol autorizado (maestro aprobado/activo o admin)
        teacher_profile = getattr(user, 'teacher_profile', None)
        is_approved_teacher = bool(
            teacher_profile and teacher_profile.status in ('approved', 'active')
        )
        if (
            not user.is_active
            or not user.is_email_verified
            or not (is_approved_teacher or is_admin_user(user))
        ):
            return forbidden_response

        # 2. Obtener materia y validar ownership estricto (anti-IDOR)
        subject = self.get_object()
        if subject.created_by_id != user.id:
            return forbidden_response

        now = timezone.now()

        # 3. Exámenes publicados/activos o cerrados (excluyendo borradores y exámenes futuros)
        exams = list(
            Exam.objects.filter(subject=subject)
            .exclude(status='draft')
            .filter(
                Q(status='closed')
                | Q(status__in=['published', 'scheduled'], start_date__lte=now)
            )
            .only('id', 'title', 'start_date', 'end_date', 'total_score', 'status')
            .order_by('start_date', 'id')
        )

        # 4. Alumnos inscritos con sus datos de usuario en una sola query
        enrollments = list(
            SubjectEnrollment.objects.filter(subject=subject)
            .select_related('student__user')
            .order_by('student__user__last_name', 'student__user__first_name', 'student_id')
        )

        # 5. Todos los intentos de la matriz en una sola query (sin N+1)
        exam_ids = [exam.id for exam in exams]
        student_ids = [enr.student_id for enr in enrollments]
        attempts_map = {}
        if exam_ids and student_ids:
            attempts = ExamAttempt.objects.filter(
                exam_id__in=exam_ids,
                student_id__in=student_ids,
            ).only('student_id', 'exam_id', 'status', 'score')
            attempts_map = {(a.student_id, a.exam_id): a for a in attempts}

        exams_payload = [
            {
                "id": exam.id,
                "title": exam.title,
                "start_date": exam.start_date.isoformat() if exam.start_date else None,
                "end_date": exam.end_date.isoformat() if exam.end_date else None,
                "total_score": float(exam.total_score or 0),
                "status": exam.current_status,
            }
            for exam in exams
        ]

        students_payload = []
        for enr in enrollments:
            student = enr.student
            u = student.user
            results = {}

            for exam in exams:
                attempt = attempts_map.get((student.id, exam.id))
                if not attempt:
                    cell = {"score": 0, "status": "not_submitted"}
                elif attempt.status in (ExamAttempt.AttemptStatus.ANNULLED_BY_FRAUD, 'annulled'):
                    cell = {"score": 0, "status": "fraud"}
                elif attempt.status == ExamAttempt.AttemptStatus.COMPLETED:
                    cell = {"score": float(attempt.score or 0), "status": "completed"}
                elif attempt.status == ExamAttempt.AttemptStatus.NEEDS_GRADING:
                    cell = {"score": float(attempt.score or 0), "status": "needs_grading"}
                elif attempt.status == ExamAttempt.AttemptStatus.IN_PROGRESS:
                    if exam.end_date is None or now <= exam.end_date:
                        cell = {"score": 0, "status": "in_progress"}
                    else:
                        cell = {"score": 0, "status": "not_submitted"}
                else:
                    cell = {"score": 0, "status": "not_submitted"}

                results[str(exam.id)] = cell

            students_payload.append(
                {
                    "student_id": student.id,
                    "full_name": f"{u.first_name} {u.last_name}".strip() or u.username,
                    "enrollment_id": student.id_student,
                    "email": u.email,
                    "results": results,
                }
            )

        return Response(
            {
                "subject_id": subject.id,
                "subject_name": subject.name,
                "exams": exams_payload,
                "students": students_payload,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=['post'])
    def bulk_enroll_students(self, request, pk=None):
        user = request.user
        forbidden_response = Response(
            {"error": "No tienes permiso para inscribir alumnos en esta materia."},
            status=status.HTTP_403_FORBIDDEN,
        )

        # 1. Validar cuenta activa, correo verificado y rol autorizado (maestro aprobado/activo o admin)
        teacher_profile = getattr(user, 'teacher_profile', None)
        is_approved_teacher = bool(
            teacher_profile and teacher_profile.status in ('approved', 'active')
        )
        if (
            not user.is_active
            or not user.is_email_verified
            or not (is_approved_teacher or is_admin_user(user))
        ):
            return forbidden_response

        # 2. Obtener materia y validar ownership estricto (anti-IDOR)
        subject = self.get_object()
        if subject.created_by_id != user.id:
            return forbidden_response

        # 3. Validar payload y límite anti-DoS
        raw_emails = request.data.get('emails') if isinstance(request.data, dict) else None
        if not isinstance(raw_emails, list) or len(raw_emails) == 0:
            return Response(
                {"error": "Debes enviar una lista no vacía en el campo 'emails'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if len(raw_emails) > MAX_BULK_ENROLL_EMAILS:
            return Response(
                {"error": f"El máximo permitido por petición es de {MAX_BULK_ENROLL_EMAILS} correos."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 4. Normalizar, deduplicar y validar formato preservando el orden
        total_received = len(raw_emails)
        duplicates_removed = 0
        seen_emails = set()
        ordered_entries = []
        valid_emails = []

        for raw_item in raw_emails:
            if not isinstance(raw_item, str):
                display_val = "" if raw_item is None else str(raw_item)[:254]
                ordered_entries.append(
                    ('invalid', display_val, "El formato del correo electrónico no es válido.")
                )
                continue

            normalized = raw_item.strip().lower()
            if not normalized:
                ordered_entries.append(
                    ('invalid', "", "El formato del correo electrónico no es válido.")
                )
                continue

            if normalized in seen_emails:
                duplicates_removed += 1
                continue
            seen_emails.add(normalized)

            if len(normalized) > 254:
                ordered_entries.append(
                    ('invalid', normalized[:254], "El formato del correo electrónico no es válido.")
                )
                continue

            try:
                validate_email(normalized)
            except ValidationError:
                ordered_entries.append(
                    ('invalid', normalized, "El formato del correo electrónico no es válido.")
                )
                continue

            ordered_entries.append(('valid', normalized, None))
            valid_emails.append(normalized)

        # 5. Consultas en lote (cero N+1) para resolver usuarios y elegibilidad estricta
        def _is_eligible_student(candidate_user):
            return (
                candidate_user.is_active
                and getattr(candidate_user, 'student_profile', None) is not None
                and any(g.name == 'alumno' for g in candidate_user.groups.all())
            )

        User = get_user_model()
        users_by_email = {}
        if valid_emails:
            users_qs = (
                User.objects.annotate(email_lower=Lower('email'))
                .filter(email_lower__in=valid_emails)
                .select_related('student_profile')
                .prefetch_related('groups')
            )
            for candidate in users_qs:
                key = (candidate.email_lower or candidate.email).strip().lower()
                prev = users_by_email.get(key)
                if prev is None or (
                    not _is_eligible_student(prev) and _is_eligible_student(candidate)
                ):
                    users_by_email[key] = candidate

        eligible_students_by_email = {}
        for kind, email, _ in ordered_entries:
            if kind != 'valid':
                continue
            candidate = users_by_email.get(email)
            if candidate is not None and _is_eligible_student(candidate):
                eligible_students_by_email[email] = candidate.student_profile

        eligible_student_ids = [s.id for s in eligible_students_by_email.values()]
        existing_student_ids = set()
        if eligible_student_ids:
            existing_student_ids = set(
                SubjectEnrollment.objects.filter(
                    subject=subject,
                    student_id__in=eligible_student_ids,
                ).values_list('student_id', flat=True)
            )

        # 6. Inserción atómica en lote únicamente para los alumnos elegibles nuevos
        new_enrollments = []
        seen_new_student_ids = set()
        for student in eligible_students_by_email.values():
            if student.id not in existing_student_ids and student.id not in seen_new_student_ids:
                new_enrollments.append(SubjectEnrollment(subject=subject, student=student))
                seen_new_student_ids.add(student.id)

        if new_enrollments:
            with transaction.atomic():
                SubjectEnrollment.objects.bulk_create(new_enrollments, ignore_conflicts=True)

        # 7. Armar reporte por correo en el orden deduplicado (sin PII extra)
        counts = {
            "enrolled": 0,
            "already_enrolled": 0,
            "not_found": 0,
            "not_eligible": 0,
            "invalid": 0,
        }
        results = []

        for kind, email, invalid_reason in ordered_entries:
            if kind == 'invalid':
                counts["invalid"] += 1
                results.append(
                    {
                        "email": email,
                        "status": "invalid",
                        "enrolled": False,
                        "reason": invalid_reason,
                    }
                )
                continue

            candidate = users_by_email.get(email)
            if candidate is None:
                counts["not_found"] += 1
                results.append(
                    {
                        "email": email,
                        "status": "not_found",
                        "enrolled": False,
                        "reason": "No existe una cuenta registrada con este correo.",
                    }
                )
                continue

            student = eligible_students_by_email.get(email)
            if student is None:
                counts["not_eligible"] += 1
                results.append(
                    {
                        "email": email,
                        "status": "not_eligible",
                        "enrolled": False,
                        "reason": "El correo no corresponde a una cuenta activa con rol de alumno.",
                    }
                )
                continue

            if student.id in existing_student_ids:
                counts["already_enrolled"] += 1
                results.append(
                    {
                        "email": email,
                        "status": "already_enrolled",
                        "enrolled": False,
                        "reason": "El alumno ya estaba inscrito en esta materia.",
                    }
                )
            else:
                counts["enrolled"] += 1
                results.append(
                    {
                        "email": email,
                        "status": "enrolled",
                        "enrolled": True,
                        "reason": "Alumno inscrito exitosamente en la materia.",
                    }
                )

        return Response(
            {
                "subject_id": subject.id,
                "summary": {
                    "total_received": total_received,
                    "total_processed": len(results),
                    "duplicates_removed": duplicates_removed,
                    "enrolled": counts["enrolled"],
                    "already_enrolled": counts["already_enrolled"],
                    "not_found": counts["not_found"],
                    "not_eligible": counts["not_eligible"],
                    "invalid": counts["invalid"],
                },
                "results": results,
            },
            status=status.HTTP_200_OK,
        )