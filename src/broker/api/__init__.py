"""API para el panel de control (v3).

Sirve para exponer el diario, la cartera y la configuración al panel web, con login.
No opera ni descarga precios: lee lo que el agente guarda en el diario y solo escribe
los ajustes y el botón de parada.

- `app.py`: rutas y seguridad.
- `auth.py`: inicio de sesión.
- `security.py`: ZONA DE SEGURIDAD, contraseñas y parámetros del login.
- `queries.py`: prepara los datos que muestra cada pantalla.
"""
