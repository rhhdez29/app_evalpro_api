from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from rest_framework.routers import DefaultRouter

# Importamos nuestras vistas refactorizadas
from .views.bootstrap import VersionView
from .views.teachers import TeachersView
from .views.students import StudentsView
from .views.subjects import SubjectViewSet
from .views.exams import ExamViewSet, QuestionViewSet, AnswerOptionViewSet, StudentAnswerViewSet
from .views.users import UserListViewSet
from .views.auth import CustomAuthToken, Logout, VerifyEmailView, ResendOtpView, ChangePasswordView
from .views.student_stats import StudentStatsView
from .views.teacher_stats import TeacherPerformanceStatsView

# Creamos el enrutador de DRF
router = DefaultRouter()

router.register(r'subjects', SubjectViewSet, basename='subject')
router.register(r'exams', ExamViewSet, basename='exam');
router.register(r'questions', QuestionViewSet, basename='question')
router.register(r'options', AnswerOptionViewSet, basename='option')
router.register(r'users', UserListViewSet, basename='user')
router.register(r'student-answers', StudentAnswerViewSet, basename='student-answer')

# para obtener los examenes de una materia
# {{http}}://{{host}}/exams/?subject=4
# para obtener un examen por id
# {{http}}://{{host}}/exams/10/
# para obtener todos los examenes
# {{http}}://{{host}}/exams/
# para tomar un examen
# {{http}}://{{host}}/exams/24/take_exam/ 
# para enviar el examen
# {{http}}://{{host}}/exams/24/submit/ 
# para ver el resultado del examen
# {{http}}://{{host}}/exams/24/my_result/ 
# para eliminar la respuesta del estudiante
# {{http}}://{{host}}/exams/24/reset_attempt/ 

urlpatterns = [
    
    path('', include(router.urls)),

    path('admin/', admin.site.urls),

    # Endpoints para Maestros
    path("teachers/", TeachersView.as_view(), name="teacher-register"),
    
    # Endpoints para Alumnos
    path("students/", StudentsView.as_view(), name="student-register"),

    #login
    path("login/", CustomAuthToken.as_view(), name="login"),
    
    path("logout/", Logout.as_view(), name="logout"),
    
    # Verificación de email y cambio de contraseña
    path("api/auth/verify-email/", VerifyEmailView.as_view(), name="verify-email-api"),
    path("verify-email/", VerifyEmailView.as_view(), name="verify-email"),
    path("api/auth/resend-otp/", ResendOtpView.as_view(), name="resend-otp-api"),
    path("resend-otp/", ResendOtpView.as_view(), name="resend-otp"),
    path("api/auth/change-password/", ChangePasswordView.as_view(), name="change-password-api"),

    # Estadísticas del alumno
    path("api/student/stats/", StudentStatsView.as_view(), name="student-stats-api"),
    path("student/stats/", StudentStatsView.as_view(), name="student-stats"),

    # Estadísticas del profesor
    path("api/teacher/performance-stats/", TeacherPerformanceStatsView.as_view(), name="teacher-performance-stats-api"),
    path("teacher/performance-stats/", TeacherPerformanceStatsView.as_view(), name="teacher-performance-stats"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)