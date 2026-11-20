from django.contrib.auth.models import User
from django.db import transaction
from rest_framework import serializers
from .models import Teacher, Student, Administrator, Subject, Exam, Question, AnswerOption, SubjectEnrollment, StudentAnswer, ExamAttempt
from django.utils import timezone

#Serializador para obtener los datos completos de un usuario
class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "first_name", "last_name", "email")

#Serializador para obtener los datos completos de un administrador
class AdministratorSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    class Meta:
        model = Administrator
        fields = ('id', 'user', 'id_admin', 'department', 'creation', 'update')
        read_only_fields = ('id', 'creation', 'update')

#Serializador para obtener los datos completos de un maestro
class TeacherSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    class Meta:
        model = Teacher
        fields = ('id', 'user', 'id_teacher', 'faculty', 'creation', 'update')
        read_only_fields = ('id', 'creation', 'update')

#Serializador para obtener los datos completos de un alumno
class StudentSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    class Meta:
        model = Student
        fields = ('id', 'user', 'id_student', 'career', 'semester', 'creation', 'update')
        read_only_fields = ('id', 'creation', 'update')

#Serializador para obtener todas las materias que tiene un maestro 
class SubjectListSerializer(serializers.ModelSerializer):
    # Campos calculados al vuelo (Solo lectura)
    teacher_name = serializers.SerializerMethodField()
    teacher_id = serializers.IntegerField(source='created_by.id', read_only=True)
    created_by = serializers.IntegerField(source='created_by.id', read_only=True)
    students_count = serializers.SerializerMethodField()
    exams_count = serializers.SerializerMethodField()
    has_active_exam = serializers.SerializerMethodField()

    class Meta:
        model = Subject
        fields = (
            'id',
            'name',
            'code', 
            'color',
            'department', 
            'teacher_name', 
            'teacher_id',
            'created_by',
            'students_count', 
            'exams_count',
            'has_active_exam'
        )
        # Protegemos los campos que no deben enviarse en el POST
        read_only_fields = ('id', 'created_by', 'teacher_id', 'teacher_name', 'students_count', 'has_active_exam')

    def get_teacher_name(self, obj):
        # Une el nombre y apellido del creador
        return f"{obj.created_by.first_name} {obj.created_by.last_name}"
    
    def get_students_count(self, obj):
        # Verifica si la relación 'students' ya existe en el modelo Subject
        if hasattr(obj, 'students'):            
            return obj.students.count()
        
        return 10
    def get_exams_count(self, obj):
        if hasattr(obj, 'exams'):
            return obj.exams.count()
        
        return 0
        
    def get_has_active_exam(self, obj):
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return False
            
        try:
            student = request.user.student_profile
        except AttributeError:
            return False
            
        now = timezone.now()
        
        active_exam = obj.exams.filter(
            status__in=['scheduled', 'published'],
            start_date__lte=now,
            end_date__gte=now
        ).exclude(
            attempts__student=student,
            attempts__status__in=['completed', 'needs_grading', 'annulled_by_fraud', 'annulled']
        ).exists()
        
        return active_exam
    
#Serializador para obtener los detalles de una materia
class SubjectDetailSerializer(serializers.ModelSerializer):
    # Calculamos los datos extra que tu Angular está esperando
    teacher_name = serializers.SerializerMethodField()
    teacher_id = serializers.IntegerField(source='created_by.id', read_only=True)
    created_by = serializers.IntegerField(source='created_by.id', read_only=True)
    students_count = serializers.SerializerMethodField()
    exams_count = serializers.SerializerMethodField()

    class Meta:
        model = Subject
        # Asegúrate de que los nombres de los campos coincidan con la interfaz de tu Angular
        fields = [
            'id', 
            'name', 
            'code', 
            'color', 
            'department', 
            'teacher_name', 
            'teacher_id',
            'created_by',
            'students_count', 
            'exams_count'
        ]

    # Funciones para calcular los campos dinámicos:
    def get_teacher_name(self, obj):
        if obj.created_by:
            # Asumiendo que teacher tiene relación con el modelo User
            return f"{obj.created_by.first_name} {obj.created_by.last_name}"
        return "Sin profesor asignado"

    def get_students_count(self, obj):
        # Verifica si la relación 'students' ya existe en el modelo Subject
        if hasattr(obj, 'students'):            
            return obj.students.count()
        
        return 0

    def get_exams_count(self, obj):
        # Verifica si la relación 'exams' ya existe en el modelo Subject
        if hasattr(obj, 'exams'):
            return obj.exams.count()
        
        # Si aún no existe la tabla/relación, devolvemos 0 de forma segura
        return 0
    

#Serializador para obtener las opciones de respuesta de un examen
class AswerQuestionSerializer(serializers.ModelSerializer):

    id = serializers.IntegerField(required=False, allow_null=True)
    question = serializers.PrimaryKeyRelatedField(read_only=True)
    class Meta:
        model = AnswerOption
        fields = [
            'id', 
            'question', 
            'text', 
            'is_correct', 
            'partial_points'
        ]

#Serializador para obtener las preguntas de un examen
class QuestionSerializer(serializers.ModelSerializer):

    id = serializers.IntegerField(required=False, allow_null=True)
    options = AswerQuestionSerializer(many=True, required=False)
    exam = serializers.PrimaryKeyRelatedField(read_only=True)
    class Meta:
        model = Question
        fields = [
            'id',
            'exam',
            'question_type',
            'prompt',
            'points',
            'order',
            'metadata',
            'options'
        ]

#Serializador para obtener los detalles de un examen y poder editarlo o crearlo (maestro y admin)
class ExamDetailSerializer(serializers.ModelSerializer):
    questions = QuestionSerializer(many=True, read_only=False)

    class Meta:
        model = Exam
        fields = [
            'id',
            'title',
            'subject',
            'description',
            'start_date',
            'end_date',
            'total_score',
            'status',
            'duration_minutes',
            'questions'
        ]

    @transaction.atomic #si falla una pregunta, no se guarda el examen a medias
    def create(self, validated_data):

        # 2. Extraemos el arreglo de preguntas del paquete de datos
        questions_data = validated_data.pop('questions', [])

        # 3. Creamos la metadata del Examen
        exam = Exam.objects.create(**validated_data)
        
        # 4. Iteramos sobre las preguntas y las creamos enlazándolas al examen
        for question_data in questions_data:

            print(question_data)

            options_data = question_data.pop('options', [])
            
            question = Question.objects.create(exam=exam, **question_data)

            for option_data in options_data:
                AnswerOption.objects.create(question=question, **option_data)
            
        # 5. Devolvemos el examen recién creado (Django se encargará de responder con el JSON)
        return exam

    @transaction.atomic
    def update(self, instance, validated_data):
        #Extraemos las preguntas
        questions_data = validated_data.pop('questions', None)

        #Actualizamos el examen
        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        instance.save()

        #Actualizamos las preguntas
        if questions_data is not None:
            #Lista para guardar los ids de las preguntas que vienen en el paquete
            incoming_questions_ids = []

            #Iteramos sobre las preguntas
            for q_data in questions_data:
                q_id = q_data.get('id')
                options_data = q_data.pop('options', [])

                #Si la pregunta tiene id, la actualizamos
                if q_id:
                    question = Question.objects.get(id=q_id, exam=instance)
                    for attr, value in q_data.items():
                        setattr(question, attr, value)
                    question.save()

                    incoming_questions_ids.append(question.id)

                else:
                    #Si la pregunta no tiene id, la creamos
                    question = Question.objects.create(exam=instance, **q_data)
                    incoming_questions_ids.append(question.id)

                #Lista para guardar los ids de las opciones
                incoming_options_ids = []
                for opt_data in options_data:
                    opt_id = opt_data.get('id', None)
                
                    #Si la opción tiene id, la actualizamos
                    if opt_id:
                        option = AnswerOption.objects.get(id=opt_id, question=question)
                        for attr, value in opt_data.items():
                            setattr(option, attr, value)
                        option.save()
                        incoming_options_ids.append(option.id)
                    else:
                            #Si la opción no tiene id, la creamos
                        option = AnswerOption.objects.create(question=question, **opt_data)
                        incoming_options_ids.append(option.id)

                #Eliminamos las opciones que no vienen en el paquete
                question.options.exclude(id__in=incoming_options_ids).delete()
            
            #Eliminamos las preguntas que no vienen en el paquete
            instance.questions.exclude(id__in=incoming_questions_ids).delete()
            
        return instance
                    
                    



#Serializador para listar los exámenes
class ExamListSerializer(serializers.ModelSerializer):
    questions_count = serializers.SerializerMethodField()
    total_students = serializers.SerializerMethodField()
    submitted_students = serializers.SerializerMethodField()

    status = serializers.CharField(source='current_status', read_only=True)

    class Meta:
        model = Exam
        fields = [
            'id',
            'title',
            'description',
            'start_date',
            'end_date',
            'duration_minutes',
            'status',
            'questions_count',
            'total_students',
            'submitted_students'
        ]

    def get_questions_count(self, obj):
        if hasattr(obj, 'questions'):
            return obj.questions.count()
        return 0

    def get_total_students(self, obj):
        # Total de alumnos inscritos en la materia del examen
        if obj.subject:
            return obj.subject.students.count()
        return 0

    def get_submitted_students(self, obj):
        # Alumnos que ya tienen un intento completado/enviado para este examen
        from app_evalpro_api.models import ExamAttempt
        return obj.attempts.filter(
            status__in=['completed', 'needs_grading', 'annulled_by_fraud', 'annulled']
        ).values('student').distinct().count()
    
#Serializador para obtener todos los usuarios
class UserListSerializer(serializers.ModelSerializer):

    complete_name = serializers.SerializerMethodField()
    email = serializers.EmailField(read_only=True)
    status = serializers.BooleanField(source='is_active', read_only=True)
    role = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id',
            'complete_name',
            'email',
            'role',
            'status'
        ]
        read_only_fields = ('id', 'complete_name', 'email', 'role', 'status')

    def get_complete_name(self, obj):
        return f"{obj.first_name} {obj.last_name}"

    def get_role(self, obj):
        grupo = obj.groups.first()
        if grupo:
            return grupo.name
        return "Sin Rol"


#Serializador para obtener los docentes pendientes de aprobación
class PendingTeacherSerializer(serializers.ModelSerializer):

    id = serializers.IntegerField(source='user.id', read_only=True)

    #Campos del modelo User
    complete_name = serializers.SerializerMethodField()
    email = serializers.CharField(source='user.email', read_only=True)
    role = serializers.SerializerMethodField()
    date_joined = serializers.DateTimeField(source='user.date_joined', read_only=True)
    

    class Meta:
        #Modelo Teacher
        model = Teacher
        fields = [
            'id',
            'complete_name',
            'email',
            'faculty',
            'id_teacher',
            'role',
            'date_joined',
            'status',
        ]

    #Método para obtener el nombre completo del usuario
    def get_complete_name(self, obj):
        user = obj.user
        return f"{user.first_name} {user.last_name}"

    #Método para obtener el rol del usuario
    def get_role(self, obj):
        user = obj.user
        grupo = user.groups.first()
        if grupo:
            return grupo.name
        return "Sin Rol"

#Serializador para obtener los alumnos inscritos
class EnrolledStudentSerializer(serializers.ModelSerializer):
    #debe pasar por 'student' primero
    id = serializers.CharField(source='student.id', read_only=True)
    email = serializers.EmailField(source='student.user.email', read_only=True)

    name = serializers.SerializerMethodField()

    def get_name(self, obj):
        return f"{obj.student.user.first_name} {obj.student.user.last_name}"

    date_enrolled = serializers.DateTimeField(
        read_only=True, 
        format="%Y-%m-%d %H:%M"
    )

    class Meta:
        model = SubjectEnrollment
        fields = ['id', 'name', 'email', 'date_enrolled']


#Serializador para obtener los exámenes pendientes de un alumno
class StudentPendingExamSerializer(serializers.ModelSerializer): 
    # usamos 'source' para renombrarlos al momento de enviar la respuesta.
    dueDate = serializers.DateTimeField(source='end_date', format="%Y-%m-%dT%H:%M:%S", read_only=True) 
    duration = serializers.IntegerField(source='duration_minutes', read_only=True) 

    questions = serializers.SerializerMethodField()

    status = serializers.SerializerMethodField()

    class Meta:
        model = Exam

        fields = ['id', 'title', 'dueDate', 'description', 'duration', 'questions', 'status']

    # --- Funciones para los campos calculados ---

    def get_questions(self, obj):
        # Cuenta cuántas preguntas están vinculadas a este examen.
        return obj.questions.count()

    def get_status(self, obj):
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            try:
                from .models import Student, ExamAttempt
                student = Student.objects.get(user=request.user)
                attempt = ExamAttempt.objects.filter(exam=obj, student=student).first()
                if attempt:
                    if attempt.status == ExamAttempt.AttemptStatus.ANNULLED_BY_FRAUD:
                        return 'annulled'
                    return attempt.status
            except Student.DoesNotExist:
                pass

        status = obj.current_status
        if status == 'published':
            return 'available'
        if status == 'closed':
            return 'overdue'
        
        return status
            

#Serializador de opciones de examen para alumnos 
class StudentOptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnswerOption
        fields = ['id','question','text'] 

#Serializador de preguntas para alumnos 
class StudentQuestionSerializer(serializers.ModelSerializer):
    # Anidamos las opciones seguras
    options = StudentOptionSerializer(many=True, read_only=True)

    class Meta:
        model = Question
        # Mandamos el texto y valor, pero nada de justificaciones o configuraciones del maestro
        fields = ['id', 'prompt', 'question_type', 'points', 'metadata', 'options']

#Serializador de examen para alumnos 
class StudentExamDetailSerializer(serializers.ModelSerializer):
    # Anidamos las preguntas seguras
    questions = StudentQuestionSerializer(many=True, read_only=True)

    status = serializers.CharField() 

    class Meta:
        model = Exam
        fields = ['id', 'title', 'description', 'start_date', 'end_date', 'total_score', 'duration_minutes', 'questions','status']


#Serializador para cada respuesta individual
class SubmitAnswerSerializer(serializers.Serializer):
    question_id = serializers.IntegerField()
    selected_option_id = serializers.IntegerField(allow_null=True, required=False)
    text_response = serializers.CharField(allow_null=True, required=False, allow_blank=True)

#Serializador que agrupa el arreglo completo
class SubmitExamSerializer(serializers.Serializer):
    answers = SubmitAnswerSerializer(many=True)
    is_auto_submitted = serializers.BooleanField(default=False)

#Serializador para cada respuesta individual de la revisión
class ReviewAnswerSerializer(serializers.ModelSerializer):
    # Traemos información útil de la pregunta original para poder mostrarla en la vista de revisión
    question_prompt = serializers.CharField(source='question.prompt', read_only=True)
    question_type = serializers.CharField(source='question.question_type', read_only=True)
    
    # Traemos el texto de la opción seleccionada si es que fue de opción múltiple
    selected_option_text = serializers.CharField(source='selected_option.text', read_only=True, default=None)

    class Meta:
        model = StudentAnswer
        fields = [
            'id',
            'question_id', 
            'question_prompt', 
            'question_type',
            'selected_option_id', 
            'selected_option_text', 
            'text_response', 
            'is_correct', 
            'points_earned', 
            'needs_manual_review'
        ]

#Serializador principal de la hoja de resultados
class ExamAttemptReviewSerializer(serializers.ModelSerializer):
    exam_title = serializers.CharField(source='exam.title', read_only=True)
    # Anidamos las respuestas
    answers = ReviewAnswerSerializer(many=True, read_only=True)

    class Meta:
        model = ExamAttempt
        fields = ['id', 'exam_title', 'start_time', 'end_time', 'status', 'score', 'answers']

# Serializador para las calificaciones del alumno (pestaña "Mis Calificaciones")
class StudentGradeSerializer(serializers.ModelSerializer):
    exam_title = serializers.CharField(source='exam.title', read_only=True)
    exam_id = serializers.IntegerField(source='exam.id', read_only=True)
    submitted_at = serializers.DateTimeField(source='end_time', format="%Y-%m-%dT%H:%M:%S", read_only=True)
    duration = serializers.IntegerField(source='exam.duration_minutes', read_only=True)
    questions_count = serializers.SerializerMethodField()

    class Meta:
        model = ExamAttempt
        fields = ['id', 'exam_id', 'exam_title', 'status', 'score', 'submitted_at', 'duration', 'questions_count']

    def get_questions_count(self, obj):
        return obj.exam.questions.count()