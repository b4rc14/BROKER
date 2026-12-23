# web/ — Panel de control

Interfaz web del agente, en React y TypeScript. Se comunica con la API de `src/broker/api/`.

| Archivo | Qué hace |
|---|---|
| `src/App.tsx` | Login, pestañas, estado del agente y botón de parada |
| `src/views/` | Una pantalla por archivo |
| `src/charts.tsx` | Gráficas en SVG |
| `src/ui.tsx` | Piezas comunes (tablas, paneles…) |
| `src/api.ts` | Llamadas a la API y tipos de los datos |
| `src/format.ts` | Formato de números y fechas, y nombres en español |

```bash
npm ci          # instalar dependencias (la primera vez)
npm run build   # compilar en web/dist, que es lo que sirve `broker panel`
npm run dev     # desarrollo: recarga al guardar (con `broker demo` abierto en otra terminal)
```
