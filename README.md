# EvalPro — Backend API (`app_evalpro_api`)

API REST del sistema **EvalPro** para la gestión académica de materias, exámenes en línea con temporizador sincronizado en servidor, calificación automática/manual, control de acceso basado en roles (**Administrador**, **Maestro**, **Alumno**) y verificación de cuentas mediante código OTP de 6 dígitos.

---

## 1. Stack Técnico

- **Lenguaje:** Python 3.12+
- **Framework Web:** Django 5.0.2
- **API REST:** Django REST Framework 3.16.1 (`djangorestframework`)
- **Autenticación:** DRF Token Authentication (`rest_framework.authtoken`) + `BearerTokenAuthentication` (acepta encabezados `Authorization: Bearer <token>` y `Authorization: Token <token>`) y `SessionAuthentication`
- **Base de Datos:** MySQL 8.x / MariaDB vía `PyMySQL` (registrado como `MySQLdb` en `app_evalpro_api/__init__.py`) + `cryptography`
- **CORS y Filtros:** `django-cors-headers` 4.7.0 (preconfigurado para `http://localhost:4200`) y `django-filter`
- **Utilidades:** `Pillow`, `python-dateutil`, `requests`
- **Verificación de Correo (OTP):** Envío de códigos de 6 dígitos (`EmailBackend` en consola por defecto en desarrollo)

---

## 2. Prerrequisitos

Antes de comenzar, asegúrate de contar con:

- **Python 3.12 o superior** con `pip` y `venv` disponibles en tu `PATH`.
- **MySQL Server 8.x** o **MariaDB** (por ejemplo, a través de **XAMPP**, WAMP, Laragon o una instalación nativa de MySQL).
- **Git** (opcional, para clonar el repositorio).

---

## 3. Clonación y Configuración del Entorno Virtual

Sitúate en el directorio raíz del backend (`app_evalpro_api/`, donde se encuentra `manage.py`):

```bash
git clone <URL_DEL_REPOSITORIO>
cd <CARPETA_DEL_PROYECTO>/app_evalpro_api
```

### Windows (PowerShell)

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

> **Nota:** En Windows PowerShell utiliza siempre `python` (no `python3`) y activa el entorno con `.\venv\Scripts\Activate.ps1`. Si PowerShell bloquea la ejecución de scripts, consulta la sección [Solución de problemas comunes](#8-solución-de-problemas-comunes).

### Linux / macOS (Bash / Zsh)

```bash
python3 -m venv venv
source venv/bin/activate
```

Una vez activado el entorno virtual, el prefijo `(venv)` aparecerá en tu terminal y `python` apuntará al intérprete del entorno en ambos sistemas operativos.

---

## 4. Instalación de Dependencias

Con el entorno virtual activo, instala las dependencias declaradas en `requirements.txt`:

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

---

## 5. Base de Datos MySQL y Configuración del Entorno

### 5.1 Crear la base de datos en MySQL

Inicia tu servicio de MySQL (o el módulo **MySQL** en XAMPP), conéctate desde la consola de MySQL o phpMyAdmin y ejecuta:

```sql
CREATE DATABASE app_evalpro_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;
```

### 5.2 Configurar `my.cnf`

El archivo `app_evalpro_api/settings.py` carga las credenciales de conexión a MySQL desde un archivo `my.cnf` ubicado en la raíz del proyecto backend (`app_evalpro_api/my.cnf`, junto a `manage.py`) mediante `read_default_file`.

Crea o edita `my.cnf` con la siguiente plantilla reemplazando los valores de ejemplo por tus credenciales locales:

```ini
[client]
host = 127.0.0.1
port = 3306
database = app_evalpro_db
user = tu_usuario_mysql
password = tu_password_mysql
default-character-set = utf8mb4
```

> **Advertencia de seguridad:** Nunca subas contraseñas reales de `my.cnf` a un repositorio compartido ni utilices usuarios sin contraseña fuera de un entorno estrictamente local.

### 5.3 Variables de entorno y ajustes locales (`settings.py` / `.env`)

> **Nota importante:** Actualmente `app_evalpro_api/settings.py` define estos parámetros de forma estática para desarrollo local y **no** carga archivos `.env` ni lee `os.environ` automáticamente. Antes de desplegar a producción, adapta `settings.py` para leer las claves sensibles desde variables de entorno (por ejemplo con `os.environ.get(...)` o `python-dotenv`/`django-environ`) y asegúrate de mantener tanto `my.cnf` como `.env` excluidos en `.gitignore`.

En desarrollo local, revisa los siguientes parámetros en `app_evalpro_api/settings.py`:

| Parámetro | Valor típico en local | Recomendación para producción |
| --- | --- | --- |
| `SECRET_KEY` | Clave local de desarrollo | Leer desde variable de entorno (ej. `cambia-esta-clave-secreta-aleatoria-de-50-caracteres`) |
| `DEBUG` | `True` | `False` |
| `ALLOWED_HOSTS` | `["localhost", "127.0.0.1"]` | Dominios/IPs permitidos explícitamente |
| `CORS_ALLOWED_ORIGINS` | `["http://localhost:4200"]` | URL exacta del frontend Angular en producción |
| `EMAIL_BACKEND` | `django.core.mail.backends.console.EmailBackend` | `django.core.mail.backends.smtp.EmailBackend` |
| `DEFAULT_FROM_EMAIL` | `no-reply@ejemplo.com` | Remitente verificado de tu servidor SMTP |

Cuando adaptes `settings.py` para producción (o para enviar correos OTP reales mediante SMTP en lugar de imprimirlos en consola), puedes definir tus variables de entorno externas (por ejemplo en un `.env` ignorado por `.gitignore`) usando valores propios:

```ini
# Ejemplo de variables de entorno tras adaptar settings.py (NO subir valores reales al repositorio)
DJANGO_SECRET_KEY=cambia-esta-clave-secreta
DJANGO_DEBUG=False
EMAIL_HOST=smtp.ejemplo.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=usuario_smtp@ejemplo.com
EMAIL_HOST_PASSWORD=tu_password_smtp_segura
```

---

## 6. Migraciones y Creación del Administrador Inicial

### 6.1 Aplicar migraciones

Con el entorno virtual activo (y MySQL en ejecución), ejecuta:

```bash
python manage.py migrate
```

> *(Si ejecutas fuera del entorno virtual en Linux/macOS, recuerda usar `python3`; dentro del `venv` activo, `python` funciona tanto en Windows como en Linux/macOS).*

### 6.2 Crear el Administrador inicial (`create_admin`)

EvalPro **no** expone ningún endpoint web para registrar administradores ni incluye credenciales hardcodeadas. El administrador inicial debe crearse manualmente desde la terminal mediante el comando personalizado `create_admin`.

Este comando:
- Es **idempotente y atómico**: verifica si ya existe un administrador, un superusuario, el correo, el `username` o el `id_admin` antes de escribir nada.
- Valida el formato del correo electrónico y la fortaleza de la contraseña mediante los validadores de Django.
- Configura automáticamente todo lo necesario para iniciar sesión en la API (`/login/`) y en Django Admin (`/admin/`):
  - `User` con contraseña hasheada, `is_active=True`, `is_staff=True`, `is_superuser=True`.
  - Membresía en el grupo `'administrador'`.
  - Perfil relacionado `Administrator` (`id_admin`, `faculty`).
  - Registro `EmailVerification` con `is_email_verified=True`.

#### Opción A: Modo interactivo (recomendado)

**Windows (PowerShell) y Linux/macOS (Bash/Zsh):**

```bash
python manage.py create_admin
```

El comando solicitará paso a paso: correo electrónico, nombre(s), apellido(s), ID de administrador (ej. `ADM001`), facultad/área y la contraseña oculta con confirmación.

#### Opción B: Modo no interactivo con variables de entorno (`--no-input`)

> **Advertencia de seguridad:** Reserva `--no-input` para automatización, contenedores o pipelines de CI/CD integrados con un gestor de secretos. **Evita escribir contraseñas reales como texto literal en una terminal interactiva**, ya que quedan guardadas en el historial del shell (`ConsoleHost_history.txt` en PowerShell, `~/.bash_history` en Bash o `~/.zsh_history` en Zsh). Para uso manual en consola, utiliza siempre la **Opción A** (modo interactivo con contraseña oculta).

Variables de entorno soportadas:
- `EVALPRO_ADMIN_EMAIL` (obligatoria)
- `EVALPRO_ADMIN_PASSWORD` (obligatoria)
- `EVALPRO_ADMIN_FIRST_NAME` (obligatoria)
- `EVALPRO_ADMIN_LAST_NAME` (obligatoria)
- `EVALPRO_ADMIN_ID` (obligatoria, máx. 50 caracteres)
- `EVALPRO_ADMIN_FACULTY` (obligatoria, máx. 255 caracteres)
- `EVALPRO_ADMIN_USERNAME` (opcional; si se omite, se usa `EVALPRO_ADMIN_EMAIL`)

**Windows (PowerShell):**

```powershell
$env:EVALPRO_ADMIN_EMAIL = "admin@ejemplo.com"
$env:EVALPRO_ADMIN_FIRST_NAME = "Nombre"
$env:EVALPRO_ADMIN_LAST_NAME = "Apellido"
$env:EVALPRO_ADMIN_ID = "ADM001"
$env:EVALPRO_ADMIN_FACULTY = "Facultad de Ingenieria"
$env:EVALPRO_ADMIN_PASSWORD = "TuPasswordSegura!2026"

python manage.py create_admin --no-input

# Limpiar variables sensibles de la sesión al terminar
Remove-Item Env:EVALPRO_ADMIN_PASSWORD, Env:EVALPRO_ADMIN_EMAIL, Env:EVALPRO_ADMIN_FIRST_NAME, Env:EVALPRO_ADMIN_LAST_NAME, Env:EVALPRO_ADMIN_ID, Env:EVALPRO_ADMIN_FACULTY -ErrorAction SilentlyContinue
```

**Linux / macOS (Bash / Zsh):**

```bash
EVALPRO_ADMIN_EMAIL="admin@ejemplo.com" \
EVALPRO_ADMIN_FIRST_NAME="Nombre" \
EVALPRO_ADMIN_LAST_NAME="Apellido" \
EVALPRO_ADMIN_ID="ADM001" \
EVALPRO_ADMIN_FACULTY="Facultad de Ingenieria" \
EVALPRO_ADMIN_PASSWORD="TuPasswordSegura!2026" \
python manage.py create_admin --no-input
```

Para consultar la ayuda completa del comando:

```bash
python manage.py create_admin --help
```

### 6.3 Otros Management Commands disponibles

Los comandos personalizados se ubican en `app_evalpro_api/management/commands/`:

| Comando | Descripción | Uso recomendado |
| --- | --- | --- |
| `python manage.py create_admin` | Crea de forma segura e idempotente el Administrador inicial con su perfil `Administrator` y rol `'administrador'`. | Desarrollo, staging y producción |
| `python manage.py seed_test_data` | Puebla datos ficticios de prueba (10 alumnos, 1 materia `TEST101` y 3 exámenes publicados con preguntas de ejemplo). | **Solo desarrollo local / pruebas** (no ejecutar en producción) |

---

## 7. Ejecución del Servidor Local y Endpoints Principales

Con el entorno virtual activo, inicia el servidor de desarrollo de Django:

```bash
python manage.py runserver
```

La API quedará disponible en:

- **Base URL:** `http://127.0.0.1:8000/`
- **Django Admin:** `http://127.0.0.1:8000/admin/`

### Resumen de rutas principales

| Ruta | Descripción |
| --- | --- |
| `POST /login/` | Autenticación de usuario (devuelve token, roles y datos del perfil) |
| `GET /logout/` | Cierre de sesión y revocación del token activo |
| `POST /students/` | Registro público de alumnos (asigna rol `alumno` y envía OTP) |
| `POST /teachers/` | Registro público de maestros (asigna rol `maestro`, estado `pending` y envía OTP) |
| `POST /verify-email/` (o `/api/auth/verify-email/`) | Verificación de correo electrónico mediante código OTP de 6 dígitos |
| `POST /resend-otp/` (o `/api/auth/resend-otp/`) | Reenvío de código OTP para cuentas activas aún no verificadas |
| `/users/` | Gestión de usuarios y aprobación de docentes (solo `administrador`) |
| `/subjects/` | Gestión de materias, inscripciones y consultas por rol |
| `/exams/`, `/questions/`, `/options/` | Creación, edición, aplicación (`take_exam`, `submit`) y revisión de exámenes |
| `/student-answers/` | Calificación manual de preguntas abiertas/código (`grade`) |
| `GET /student/stats/` | Estadísticas de rendimiento del estudiante autenticado |
| `GET /teacher/performance-stats/` | Estadísticas de desempeño para las materias del docente autenticado |

---

## 8. Solución de Problemas Comunes

### 1. Error al activar `venv` en Windows PowerShell (`running scripts is disabled`)
Si PowerShell impide ejecutar `.\venv\Scripts\Activate.ps1`, habilita scripts locales para tu usuario actual y vuelve a intentar:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
.\venv\Scripts\Activate.ps1
```

### 2. Error de conexión a MySQL (`Can't connect to MySQL server on '127.0.0.1'`)
- Verifica que el servicio **MySQL** esté iniciado (por ejemplo en el Panel de Control de **XAMPP** o en Servicios de Windows / `systemctl status mysql`).
- Confirma que el puerto en `my.cnf` coincide con el de tu servidor MySQL (por defecto `3306`).
- Asegúrate de haber creado la base de datos `app_evalpro_db` y de que `my.cnf` se encuentra en la raíz de `app_evalpro_api/` junto a `manage.py`.

### 3. Error de autenticación `cryptography is required for sha256_password or caching_sha2_password`
Asegúrate de tener el entorno virtual activo y las dependencias instaladas desde `requirements.txt` (que incluye `cryptography`).

### 4. ¿Dónde ver el código OTP de verificación en desarrollo?
Por defecto, `EMAIL_BACKEND` está configurado como `django.core.mail.backends.console.EmailBackend`. Al registrar un usuario o solicitar un reenvío de OTP, el correo con el código de 6 dígitos se imprimirá directamente en la consola donde se ejecuta `python manage.py runserver`.

### 5. Error `404 No se encontró el perfil para este usuario` al iniciar sesión como Admin
Ocurre si el superusuario fue creado con `python manage.py createsuperuser` en lugar de `python manage.py create_admin`, ya que el login de EvalPro requiere un perfil `Administrator` (`admin_profile`) y la membresía en el grupo `'administrador'`. Utiliza siempre `python manage.py create_admin`.
