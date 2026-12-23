# deploy/ — Despliegue en la nube

Configuración para tener el agente funcionando 24/7 en un servidor Linux con systemd (Ubuntu o Debian). **Todavía no se ha probado en un servidor real.**

| Archivo | Para qué sirve |
|---|---|
| `broker.service` | Arranca el agente con el servidor y lo reinicia si se cae |
| `broker-panel.service` | Sirve el panel de control, solo dentro del servidor |
| `broker-backup.service` | Hace una copia del diario en `data/backups/` |
| `broker-backup.timer` | Lanza esa copia cada noche |

## Primera instalación

```bash
# 1. Usuario sin privilegios y código
sudo useradd --system --create-home --shell /usr/sbin/nologin broker
sudo git clone https://github.com/b4rc14/BROKER.git /opt/broker
sudo chown -R broker:broker /opt/broker
cd /opt/broker

# 2. Dependencias, sin las de desarrollo. Hace falta tener uv en /usr/local/bin.
#    Python se instala dentro de /opt/broker: el servicio no puede leer /home.
sudo -u broker env UV_PYTHON_INSTALL_DIR=/opt/broker/.python uv sync --locked --no-dev

# 3. Configuración: rellenar el token de Telegram y dejarla legible solo por el agente
sudo -u broker cp .env.example .env
sudo -u broker chmod 600 .env
sudo -u broker nano .env

# 4. Servicios
sudo cp deploy/broker*.service deploy/broker-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now broker.service broker-backup.timer
```

## Panel de control con HTTPS

El panel solo escucha dentro del servidor (127.0.0.1). Para abrirlo desde fuera hace falta un dominio y [Caddy](https://caddyserver.com), que se encarga del certificado HTTPS.

```bash
# 1. Compilar el panel (hace falta Node 24). También se puede compilar en otro equipo y copiar web/dist
cd /opt/broker/web && sudo -u broker npm ci && sudo -u broker npm run build

# 2. En .env: PANEL_DOMAIN=broker.midominio.es. Y crear un usuario:
cd /opt/broker && sudo -u broker .venv/bin/broker user

# 3. En /etc/caddy/Caddyfile:
#      broker.midominio.es {
#          reverse_proxy 127.0.0.1:8000
#      }
sudo systemctl enable --now broker-panel
sudo systemctl reload caddy
```

Sin dominio, se puede abrir con un túnel SSH: `ssh -L 8000:127.0.0.1:8000 usuario@servidor` y después http://127.0.0.1:8000.

## Uso diario

```bash
journalctl -u broker -f                                    # ver los logs en directo
cd /opt/broker && sudo -u broker .venv/bin/broker status   # estado de la cuenta
sudo -u broker .venv/bin/broker stop                       # botón de parada (o /parar en Telegram)
```

## Actualizar sin perder el diario

```bash
cd /opt/broker
sudo -u broker .venv/bin/broker backup
sudo systemctl stop broker
sudo -u broker git pull
sudo -u broker env UV_PYTHON_INSTALL_DIR=/opt/broker/.python uv sync --locked --no-dev
sudo systemctl start broker   # al arrancar aplica las migraciones de la base de datos
```

Las copias se quedan en el propio servidor y no se borran solas: conviene descargarlas de vez en cuando.
