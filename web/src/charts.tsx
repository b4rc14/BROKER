// Gráficas dibujadas en SVG, sin librerías.
import { useState, type KeyboardEvent, type PointerEvent } from "react";
import type { EquityPoint, Position, Summary } from "./api";
import { day, dayShort, money, month, moneyRound, signedEuros, signedMoney } from "./format";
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

/** Evolución de la cuenta frente al mismo dinero invertido en el S&P 500. */
export function EquityChart({ points }: { points: EquityPoint[] }) {
  const { ref, width } = useWidth();
  const [active, setActive] = useState<number | null>(null);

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

  // El cursor busca el día más cercano: no hace falta acertar en la línea.
  function follow(event: PointerEvent<SVGSVGElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const share = (event.clientX - box.left - MARGIN.left) / (right - MARGIN.left);
    setActive(Math.min(points.length - 1, Math.max(0, Math.round(share * (points.length - 1)))));
  }
  function move(event: KeyboardEvent) {
    const step = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
    if (!step) return;
    event.preventDefault();
    setActive((now) => Math.min(points.length - 1, Math.max(0, (now ?? points.length - 1) + step)));
  }

  const point = active === null ? undefined : points[active];
  const last = points.length - 1;
  const labelled = [0, Math.round(last / 3), Math.round((2 * last) / 3), last];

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
          onPointerMove={follow}
          onPointerLeave={() => setActive(null)}
          onFocus={() => setActive((now) => now ?? last)}
          onBlur={() => setActive(null)}
          onKeyDown={move}
        >
          {levels.map((level) => (
            <g key={level}>
              <line className="grid" x1={MARGIN.left} x2={right} y1={y(level)} y2={y(level)} />
              <text className="axis" x={MARGIN.left - 10} y={y(level) + 4} textAnchor="end">{moneyRound(level)}</text>
            </g>
          ))}
          {[...new Set(labelled)].map((index) => (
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
