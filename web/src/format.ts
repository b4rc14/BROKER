// Formato de números, fechas y nombres. Todo pasa por aquí para que sea igual en cada pantalla.

const number2 = new Intl.NumberFormat("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: "always" });
const number1 = new Intl.NumberFormat("es-ES", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const integer = new Intl.NumberFormat("es-ES", { maximumFractionDigits: 0, useGrouping: "always" });
const dayFormat = new Intl.DateTimeFormat("es-ES", { day: "numeric", month: "short", year: "numeric" });
const shortDay = new Intl.DateTimeFormat("es-ES", { day: "numeric", month: "short" });
const momentFormat = new Intl.DateTimeFormat("es-ES", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});
const monthFormat = new Intl.DateTimeFormat("es-ES", { month: "short", year: "2-digit" });

/** Añade «+» a los positivos. Usa el signo menos tipográfico, que mide lo mismo que el más. */
function signed(value: number, text: string): string {
  return `${value > 0 ? "+" : value < 0 ? "−" : ""}${text}`;
}

export const money = (value: number) => `${number2.format(value).replace("-", "−")} $`;
export const moneyRound = (value: number) => `${integer.format(value).replace("-", "−")} $`;
export const signedMoney = (value: number) => signed(value, `${number2.format(Math.abs(value))} $`);
export const signedEuros = (value: number | null) =>
  value === null ? "—" : signed(value, `${number2.format(Math.abs(value))} €`);
export const signedPercent = (value: number) => signed(value, `${number2.format(Math.abs(value))} %`);
export const percent = (value: number) => `${number1.format(value)} %`;
export const score = (value: number) => number1.format(value);
export const count = (value: number) => integer.format(value);

/** «2026-12-22» es un día, no un instante: se interpreta en hora local para que no se desplace. */
export function parse(value: string): Date {
  return new Date(value.length === 10 ? `${value}T00:00:00` : value);
}
export const day = (value: string) => dayFormat.format(parse(value));
export const dayShort = (value: string) => shortDay.format(parse(value));
export const moment = (value: string) => momentFormat.format(parse(value));
export const month = (value: string) => monthFormat.format(parse(`${value}-01`));

const names: Record<string, string> = {
  // Estrategias
  breakout: "Ruptura",
  momentum: "Momentum",
  auto: "Decide el agente",
  none: "No comprar",
  manual: "Orden tuya",
  fundamental: "Largo plazo",
  // Partes del capital
  short: "Corto plazo",
  long: "Largo plazo",
  // Motivos de venta
  stop: "Stop-loss",
  target: "Objetivo",
  time: "Plazo máximo",
  thesis: "Tesis invalidada",
  allocation: "Cambio de reparto",
  // Perfiles de riesgo
  conservative: "Conservador",
  moderate: "Moderado",
  aggressive: "Agresivo",
  // Componentes de la puntuación
  simulation: "Simulación",
  replay: "Regla en el pasado",
  reward_risk: "Beneficio / riesgo",
  liquidity: "Liquidez",
  news: "Noticias",
  // Ajustes
  risk_profile: "Perfil de riesgo",
  trading_enabled: "Operar",
  breakout_enabled: "Estrategia de ruptura",
  momentum_enabled: "Estrategia de momentum",
  long_term_enabled: "Estrategia de largo plazo",
  long_share_pct: "Capital para largo plazo (%)",
  transition_days: "Días para mover el dinero",
  fund_enabled: "Dinero parado en el S&P 500",
  strategy_share_pct: "Dinero para las estrategias (%)",
  min_cash_pct: "Efectivo mínimo (%)",
  stopped: "Botón de parada",
  watchlist: "Lista de seguimiento",
  version: "Versión",
  breakout_window: "Ventana del máximo",
  trend_window: "Media de tendencia",
  rsi_window: "Ventana del RSI",
  max_rsi: "RSI máximo",
  volume_window: "Ventana del volumen",
  min_relative_volume: "Volumen relativo mínimo",
  atr_window: "Ventana del ATR",
  stop_atr: "Distancia al stop",
  target_atr: "Distancia al objetivo",
  max_holding_days: "Plazo máximo",
  // Valores de sí o no del historial de cambios
  True: "Sí",
  False: "No",
};
/** Nombre en español de un identificador interno. Si no lo conoce, lo deja como está. */
export const label = (name: string) => {
  // «stop:META:12» es el stop puesto a mano en una posición de META.
  const [level, ticker] = name.split(":");
  if (ticker && level === "strategy") return `Estrategia de ${ticker}`;
  if (ticker) return `${level === "stop" ? "Stop" : "Objetivo"} de ${ticker}`;
  return names[name.replace(/^breakout\./, "")] ?? name;
};
