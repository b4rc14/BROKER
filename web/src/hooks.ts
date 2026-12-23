import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "./api";

const REFRESH_MS = 10_000;

/**
 * Pide datos a la API y los refresca cada 10 segundos.
 * Si un refresco falla, conserva los últimos datos y devuelve además el error.
 */
export function useApi<T>(path: string, onExpired: () => void) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  // En una referencia para que cambiar la función no reinicie el temporizador.
  const expired = useRef(onExpired);
  expired.current = onExpired;

  const reload = useCallback(async () => {
    try {
      setData(await api<T>(path));
      setError(null);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) expired.current();
      else setError(cause instanceof Error ? cause.message : "Error desconocido");
    }
  }, [path]);

  useEffect(() => {
    void reload();
    // Con la pestaña oculta no se pide nada.
    const timer = setInterval(() => {
      if (!document.hidden) void reload();
    }, REFRESH_MS);
    return () => clearInterval(timer);
  }, [reload]);

  return { data, error, reload };
}

/** Ancho de un elemento, para dibujar las gráficas a su tamaño real. */
export function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!ref.current) return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry?.contentRect.width ?? 0));
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}
