// Gráficas dibujadas en SVG, sin librerías.
import { useState, type KeyboardEvent, type PointerEvent } from "react";
import type { EquityPoint, Position, PriceBar, Summary } from "./api";
import { count, day, dayShort, money, month, moneyRound, signedEuros, signedMoney } from "./format";
import { useWidth } from "./hooks";

const HEIGHT = 260;
const MARGIN = { top: 12, right: 12, bottom: 26, left: 66 };

/** Valores redondos (1, 2 o 5 × 10ⁿ) para las líneas del eje vertical. */
function ticks(low: number, high: number, amount = 4): number[] {
  const rough = (high - low || 1) / amount;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough) ?? rough;
  const result: number[] = [];
  for (let value = Math.floor(low / step) * step; value < high + step; value += step) result.push(value);
  return result;
}

/** Días que se escriben en el eje horizontal: el primero, el último y dos intermedios. */
const labelledDays = (last: number) => [...new Set([0, Math.round(last / 3), Math.round((2 * last) / 3), last])];

/** Día señalado con el ratón o con las flechas del teclado. */
function useCursor(amount: number, right: number) {
  const [active, setActive] = useState<number | null>(null);
  const last = amount - 1;
  const limit = (index: number) => Math.min(last, Math.max(0, index));
  return {
    active,
    handlers: {
      // Busca el día más cercano: no hace falta acertar en la línea.
      onPointerMove(event: PointerEvent<SVGSVGElement>) {
        const box = event.currentTarget.getBoundingClientRect();
        const share = (event.clientX - box.left - MARGIN.left) / (right - MARGIN.left);
        setActive(limit(Math.round(share * last)));
      },
      onPointerLeave: () => setActive(null),
      onFocus: () => setActive((now) => now ?? last),
      onBlur: () => setActive(null),
      onKeyDown(event: KeyboardEvent) {
        const step = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
        if (!step) return;
        event.preventDefault();
        setActive((now) => limit((now ?? last) + step));
      },
    },
  };
}

/** Evolución de la cuenta frente al mismo dinero invertido en el S&P 500. */
export function EquityChart({ points }: { points: EquityPoint[] }) {
  const { ref, width } = useWidth();

  const values = points.flatMap((point) => [point.account, point.benchmark]);
  const levels = ticks(Math.min(...values), Math.max(...values));
  const low = levels[0] ?? 0;
  const high = levels.at(-1) ?? 1;
  const right = Math.max(width - MARGIN.right, MARGIN.left + 1);
  const x = (index: number) => MARGIN.left + (index / Math.max(points.length - 1, 1)) * (right - MARGIN.left);
  const y = (value: number) =>
    MARGIN.top + ((high - value) / (high - low)) * (HEIGHT - MARGIN.top - MARGIN.bottom);
  const line = (key: "account" | "benchmark") =>
    points.map((point, index) => `${index ? "L" : "M"}${x(index).toFixed(1)},${y(point[key]).toFixed(1)}`).join("");

  const { active, handlers } = useCursor(points.length, right);
  const point = active === null ? undefined : points[active];
  const last = points.length - 1;

  return (
    <div className="chart" ref={ref}>
      <div className="legend">
        <span><i className="key account" />Tu cuenta</span>
        <span><i className="key benchmark" />Lo mismo en el S&amp;P 500</span>
      </div>
      {width > 0 && (
        <svg
          width={width}
          height={HEIGHT}
          role="img"
          tabIndex={0}
          aria-label="Evolución de la cuenta comparada con el S&P 500. Usa las flechas para recorrer los días."
          {...handlers}
        >
          {levels.map((level) => (
            <g key={level}>
              <line className="grid" x1={MARGIN.left} x2={right} y1={y(level)} y2={y(level)} />
              <text className="axis" x={MARGIN.left - 10} y={y(level) + 4} textAnchor="end">{moneyRound(level)}</text>
            </g>
          ))}
          {labelledDays(last).map((index) => (
            <text
              key={index}
              className="axis"
              x={x(index)}
              y={HEIGHT - 6}
              textAnchor={index === 0 ? "start" : index === last ? "end" : "middle"}
            >
              {dayShort(points[index]?.day ?? "")}
            </text>
          ))}
          <path className="line benchmark" d={line("benchmark")} />
          <path className="line account" d={line("account")} />
          {point && active !== null && (
            <g>
              <line className="crosshair" x1={x(active)} x2={x(active)} y1={MARGIN.top} y2={HEIGHT - MARGIN.bottom} />
              <circle className="dot benchmark" cx={x(active)} cy={y(point.benchmark)} r={5} />
              <circle className="dot account" cx={x(active)} cy={y(point.account)} r={5} />
            </g>
          )}
        </svg>
      )}
      {point && active !== null && (
        <div className={`tooltip ${x(active) > width / 2 ? "left" : ""}`} style={{ left: x(active) }} role="status">
          <p>{day(point.day)}</p>
          <p><i className="key account" /><strong>{money(point.account)}</strong> tu cuenta</p>
          <p><i className="key benchmark" /><strong>{money(point.benchmark)}</strong> S&amp;P 500</p>
        </div>
      )}
    </div>
  );
}

export interface ChartEvent {
  day: string;
  kind: "buy" | "sell";
  price: number;
  quantity: number;
}

export interface Levels {
  entry: number;
  stop: number;
  target: number;
}

/** Precio de una acción, en línea o en velas, con las compras, las ventas y los niveles de venta. */
export function StockChart(props: {
  ticker: string;
  prices: PriceBar[];
  events: ChartEvent[];
  /** Niveles que se dibujan: los guardados o los que se están eligiendo. */
  levels: Levels | null;
  /** Niveles antes de moverlos: con ellos se fija la escala. */
  saved: Levels | null;
  /** «Entrada» si ya se ha comprado; «Comprar» si es una orden. */
  entryLabel: string;
  movable: (keyof Levels)[];
  onMove: (name: keyof Levels, price: number) => void;
  candles: boolean;
}) {
  const { prices, events, saved, candles } = props;
  const { ref, width } = useWidth();
  const height = 340;
  const levels: [name: string, key: keyof Levels, price: number][] = props.levels
    ? [["Objetivo", "target", props.levels.target], [props.entryLabel, "entry", props.levels.entry], ["Stop", "stop", props.levels.stop]]
    : [];
  const seen = prices.flatMap((bar) => (candles ? [bar.low, bar.high] : [bar.close]));
  // También cuentan los niveles guardados: así la escala no se mueve mientras se arrastra.
  const values = [...seen, ...(saved ? [saved.entry, saved.stop, saved.target] : []), ...levels.map(([, , price]) => price)].filter(Number.isFinite);
  const steps = ticks(Math.min(...values), Math.max(...values), 5);
  const low = steps[0] ?? 0;
  const high = steps.at(-1) ?? 1;
  // A la derecha se deja sitio para el nombre de los niveles.
  const right = Math.max(width - (levels.length ? 68 : MARGIN.right), MARGIN.left + 1);
  const last = prices.length - 1;
  const x = (index: number) => MARGIN.left + (index / Math.max(last, 1)) * (right - MARGIN.left);
  const y = (value: number) => MARGIN.top + ((high - value) / (high - low)) * (height - MARGIN.top - MARGIN.bottom);
  const { active, handlers } = useCursor(prices.length, right);
  const thick = Math.max(1, Math.min(12, ((right - MARGIN.left) / prices.length) * 0.65));
  const bar = active === null ? undefined : prices[active];

  /** Altura del rótulo de un nivel. Si está muy cerca de la entrada, se aparta para no pisarla. */
  function labelY(price: number) {
    const entry = y(props.levels?.entry ?? price);
    const gap = y(price) - entry;
    if (gap === 0 || Math.abs(gap) >= 14) return y(price) + 4;
    return entry + Math.sign(gap) * 14 + 4;
  }
  /** Mueve el nivel hasta la altura del puntero, redondeado a céntimos. */
  function drag(event: PointerEvent<SVGLineElement>, name: keyof Levels) {
    event.stopPropagation(); // sin esto se movería también el cursor del gráfico
    const box = event.currentTarget.ownerSVGElement?.getBoundingClientRect();
    if (!box || !event.currentTarget.hasPointerCapture(event.pointerId)) return;
    const share = (event.clientY - box.top - MARGIN.top) / (height - MARGIN.top - MARGIN.bottom);
    const price = high - Math.min(1, Math.max(0, share)) * (high - low);
    props.onMove(name, Math.round(price * 100) / 100);
  }

  return (
    <div className="chart" ref={ref}>
      <div className="legend">
        {!candles && <span><i className="key account" />Precio al cierre</span>}
        <span><svg className="mark buy" width="12" height="10" aria-hidden="true"><path d="M6 0l6 10H0z" /></svg>Compra</span>
        <span><svg className="mark sell" width="12" height="10" aria-hidden="true"><path d="M1 1h10L6 9z" /></svg>Venta</span>
      </div>
      {width > 0 && (
        <svg
          width={width}
          height={height}
          role="img"
          tabIndex={0}
          aria-label={`Precio de ${props.ticker} del ${day(prices[0]?.day ?? "")} al ${day(prices[last]?.day ?? "")}. Usa las flechas para recorrer los días.`}
          {...handlers}
        >
          {steps.map((step) => (
            <g key={step}>
              <line className="grid" x1={MARGIN.left} x2={right} y1={y(step)} y2={y(step)} />
              {/* Con céntimos solo si hacen falta para distinguir las líneas. */}
              <text className="axis" x={MARGIN.left - 10} y={y(step) + 4} textAnchor="end">
                {Number.isInteger(step) ? moneyRound(step) : money(step)}
              </text>
            </g>
          ))}
          {labelledDays(last).map((index) => (
            <text key={index} className="axis" x={x(index)} y={height - 6} textAnchor={index === 0 ? "start" : index === last ? "end" : "middle"}>
              {dayShort(prices[index]?.day ?? "")}
            </text>
          ))}
          {levels.filter(([, , price]) => Number.isFinite(price)).map(([name, className, price]) => (
            <g key={name}>
              <line className={`level ${className}`} x1={MARGIN.left} x2={right} y1={y(price)} y2={y(price)} />
              <text className="axis" x={right + 8} y={labelY(price)}>{name}</text>
            </g>
          ))}
          {candles ? (
            prices.map((item, index) => {
              const top = y(Math.max(item.open, item.close));
              const size = Math.max(1, Math.abs(y(item.open) - y(item.close)));
              return (
                <g key={item.day} className={`candle ${item.close >= item.open ? "gain" : "loss"}`}>
                  <line x1={x(index)} x2={x(index)} y1={y(item.high)} y2={y(item.low)} />
                  <rect x={x(index) - thick / 2} y={top} width={thick} height={size} />
                </g>
              );
            })
          ) : (
            <path
              className="line account"
              d={prices.map((item, index) => `${index ? "L" : "M"}${x(index).toFixed(1)},${y(item.close).toFixed(1)}`).join("")}
            />
          )}
          {events.map((event) => {
            const index = prices.findIndex((item) => item.day === event.day);
            const item = prices[index];
            // Fuera del periodo elegido no se dibuja.
            if (!item) return null;
            const buy = event.kind === "buy";
            // Compras por debajo del precio y ventas por encima, para no taparlo.
            const tip = buy ? y(candles ? item.low : item.close) + 7 : y(candles ? item.high : item.close) - 7;
            return (
              <path
                key={`${event.kind}${event.day}`}
                className={`mark ${event.kind}`}
                d={buy ? `M${x(index)},${tip}l6,10h-12z` : `M${x(index)},${tip}l-6,-10h12z`}
              />
            );
          })}
          {/* Franjas invisibles, más anchas que la línea, para poder agarrarla. */}
          {levels.map(
            ([name, key, price]) =>
              props.movable.includes(key) &&
              Number.isFinite(price) && (
                <line
                  key={name}
                  className="handle"
                  x1={MARGIN.left}
                  x2={width}
                  y1={y(price)}
                  y2={y(price)}
                  // Sin esto, al agarrar la línea el gráfico se queda seleccionado con un recuadro.
                  onMouseDown={(event) => event.preventDefault()}
                  onPointerDown={(event) => event.currentTarget.setPointerCapture(event.pointerId)}
                  onPointerMove={(event) => drag(event, key)}
                />
              ),
          )}
          {bar && active !== null && (
            <g pointerEvents="none">
              <line className="crosshair" x1={x(active)} x2={x(active)} y1={MARGIN.top} y2={height - MARGIN.bottom} />
              {!candles && <circle className="dot account" cx={x(active)} cy={y(bar.close)} r={5} />}
            </g>
          )}
        </svg>
      )}
      {bar && active !== null && (
        <div className={`tooltip ${x(active) > width / 2 ? "left" : ""}`} style={{ left: x(active) }} role="status">
          <p>{day(bar.day)}</p>
          <p><strong>{money(bar.close)}</strong> cierre</p>
          {candles && <p>apertura {money(bar.open)}</p>}
          {candles && <p>entre {money(bar.low)} y {money(bar.high)}</p>}
          {events.filter((event) => event.day === bar.day).map((event) => (
            <p key={event.kind}>
              <strong>{event.kind === "buy" ? "Compra" : "Venta"}</strong> de {count(event.quantity)} a {money(event.price)}
            </p>
          ))}
        </div>
      )}
    </div>
  );
}

/** Ganancia o pérdida de cada mes: hacia arriba si se gana y hacia abajo si se pierde. */
export function MonthlyBars({ rows }: { rows: Summary[] }) {
  const { ref, width } = useWidth();
  const [active, setActive] = useState<number | null>(null);
  const height = 200;
  const values = rows.map((row) => row.pnl);
  const levels = ticks(Math.min(0, ...values), Math.max(0, ...values), 3);
  const low = levels[0] ?? 0;
  const high = levels.at(-1) ?? 1;
  const y = (value: number) => 10 + ((high - value) / (high - low)) * (height - 36);
  const slot = (width - MARGIN.left - MARGIN.right) / rows.length;
  const thick = Math.min(24, slot * 0.6);
  const centre = (index: number) => MARGIN.left + slot * (index + 0.5);
  // Con muchos meses no caben todas las etiquetas: se salta alguna.
  const every = Math.max(1, Math.ceil(52 / slot));
  const row = active === null ? undefined : rows[active];

  return (
    <div className="chart" ref={ref}>
      {width > 0 && (
        <svg width={width} height={height} role="group" aria-label="Resultado de las operaciones cerradas cada mes">
          {levels.map((level) => (
            <g key={level}>
              <line className={level === 0 ? "baseline" : "grid"} x1={MARGIN.left} x2={width - MARGIN.right} y1={y(level)} y2={y(level)} />
              <text className="axis" x={MARGIN.left - 10} y={y(level) + 4} textAnchor="end">{moneyRound(level)}</text>
            </g>
          ))}
          {rows.map((item, index) => {
            const size = Math.abs(y(item.pnl) - y(0));
            const radius = Math.min(4, size);
            const left = centre(index) - thick / 2;
            const tip = y(item.pnl);
            const inner = tip + (item.pnl >= 0 ? radius : -radius);
            return (
              <g
                key={item.key}
                tabIndex={0}
                role="img"
                aria-label={`${month(item.key)}: ${signedMoney(item.pnl)}, ${item.trades} operaciones`}
                className={`bar ${item.pnl >= 0 ? "gain" : "loss"}`}
                onPointerEnter={() => setActive(index)}
                onPointerLeave={() => setActive(null)}
                onFocus={() => setActive(index)}
                onBlur={() => setActive(null)}
              >
                <rect className="hit" x={centre(index) - slot / 2} y={0} width={slot} height={height} />
                {/* Redondeada solo en la punta; recta en la línea del cero. */}
                <path
                  d={`M${left},${y(0)}V${inner}Q${left},${tip} ${left + radius},${tip}H${left + thick - radius}Q${left + thick},${tip} ${left + thick},${inner}V${y(0)}Z`}
                />
                {index % every === 0 && (
                  <text className="axis" x={centre(index)} y={height - 4} textAnchor="middle">{month(item.key)}</text>
                )}
              </g>
            );
          })}
        </svg>
      )}
      {row && active !== null && (
        <div className={`tooltip ${centre(active) > width / 2 ? "left" : ""}`} style={{ left: centre(active) }} role="status">
          <p>{month(row.key)}</p>
          <p><strong>{signedMoney(row.pnl)}</strong> {signedEuros(row.pnl_eur)}</p>
          <p>{row.wins} ganadoras de {row.trades}</p>
        </div>
      )}
    </div>
  );
}

/** Dónde está el precio entre el stop (izquierda) y el objetivo (derecha). */
export function RangeTrack({ position }: { position: Position }) {
  const { stop, target, entry_price: entry, price } = position;
  // Si el precio se ha salido del tramo, se dibuja en el borde.
  const at = (value: number) => Math.min(100, Math.max(0, ((value - stop) / (target - stop)) * 100));
  const [from, to] = [at(entry), at(price)].sort((a, b) => a - b) as [number, number];
  return (
    <div
      className="range"
      role="img"
      aria-label={`Precio ${money(price)}, entre el stop de ${money(stop)} y el objetivo de ${money(target)}. Entrada a ${money(entry)}.`}
    >
      <div className="range-bar">
        <span className={`range-fill ${price >= entry ? "gain" : "loss"}`} style={{ left: `${from}%`, width: `${to - from}%` }} />
        <span className="range-entry" style={{ left: `${at(entry)}%` }} />
        <span className="range-price" style={{ left: `${at(price)}%` }} />
      </div>
      <div className="range-ends">
        <span>{money(stop)}</span>
        <span>{money(target)}</span>
      </div>
    </div>
  );
}
