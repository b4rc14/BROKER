# Líderes mundiales

Estrategia de compra de empresas de todo el mundo, probada el 27 de diciembre de 2026. **El agente todavía no la usa.** El objetivo era superar al S&P 500 acertando al menos el 60 % de las compras.

## Las reglas

El código está en `strategies/long_term/leaders.py`.

1. **Una vez al mes** se miran las que más dinero mueven en Nueva York: 100 del S&P 500 y 50 extranjeras (`data/world.py`).
2. **Candidatas**: las que están por encima de su media de 200 sesiones y han subido en los últimos 12 meses, sin contar el último.
3. **Orden**: primero las que más han subido.
4. **Compra** las dos primeras, hasta llenar 24 huecos a partes iguales. Como mucho 5 por sector, 16 de EE. UU. y 2 de cada uno de los demás países.
5. **Vende** cuando cierra un 50 % por encima del precio de compra o, si no llega, a los dos años.
6. **El dinero libre** va a un fondo del S&P 500.

## Resultados

`run_world_leaders.py` (con `--only-home` antes de 2015), con un 0,15 % de coste por orden. Media de 24 fechas de inicio:

| Periodo | Líderes | S&P 500 | Al azar | Acierto (cerradas) | Acierto (con las abiertas) |
|---|---|---|---|---|---|
| 2015 – 2026 (examen) | **14,6 %** | 14,1 % | 12,5 % | 72 % | 66 % |
| 1997 – 2004 (examen) | **11,5 %** | 4,7 % | 8,3 % | 65 % | 68 % |
| 2005 – 2014 (con estos años se eligió) | 10,6 % | 7,8 % | 8,8 % | 68 % | 68 % |

- «Al azar» elige entre las mismas empresas, con las mismas ventas, topes y fondo.
- Antes de 2015 solo hay empresas del S&P 500: la lista de extranjeras es de 2014 y haría trampa.
- El S&P 500 de 2015-2026 es un 13,1 % empezando el 2 de enero de 2015; el 14,1 % es la media de las mismas 24 fechas.

Más detalle de 2015-2026:

| | Líderes | S&P 500 |
|---|---|---|
| Peor / mejor fecha de inicio | 12,5 % / 17,3 % | — |
| Fechas de inicio en que gana al índice | 17 de 24 | — |
| Peor caída | −32 % | −34 % |
| Sharpe | 0,74 | **0,83** |
| Solo con empresas del S&P 500 | 15,2 % | — |
| Sin el fondo | 12,4 % | — |
| Con acciones enteras y 10.000 $ | 14,8 % | — |
| Con el doble de costes | 14,2 % | — |
| Con un 20 % de impuestos | 11,6 % | **12,4 %** |

Las que aciertan ganan de media un 45 % y las que fallan pierden un 29 %.

Las filas de acciones enteras, costes e impuestos y la tabla de cambios de más abajo se calcularon aparte: el script no las saca.

## Hasta dónde fiarse

- **La ventaja de 2015-2026 es pequeña**: medio punto al año. No basta para descartar la suerte.
- **Faltan empresas que desaparecieron**, y eso favorece a cualquier estrategia. Comprar todo el S&P 500 a partes iguales con estos datos da 0,8 puntos más al año que el fondo real que hace lo mismo (RSP) en 2015-2026, y 1,9 más en 2005-2014. Es más que la ventaja de 2015-2026. En 1997-2004 falta la mitad del índice, así que ese 11,5 % está muy inflado.
- **Desde 2021 no gana**: 13,1 % al año frente al 13,8 % del índice.
- **Tiene más vaivenes que el índice** para una rentabilidad parecida (Sharpe más bajo), y en las crisis cae lo mismo: un 57 % en 2008.
- **Elegir por la subida mejora la ganancia, no el acierto**: al azar se acierta casi lo mismo (74 % en 2015-2026), pero se gana menos.
- **Depende de unas pocas que suben mucho**: sin Nvidia, AMD y AngloGold se queda en el 13,0 %.
- **Las extranjeras no han ayudado** en 2015-2026: sin ellas, 15,2 %. Se mantienen para no depender de un solo país.

### ¿Y si se cambian los números?

Cambiándolos de uno en uno sigue saliendo parecido, así que no depende de haber clavado ninguno. No se ha cambiado ninguno por esta tabla.

| Cambio | 2015-2026 | Acierto |
|---|---|---|
| Vender al 40 % / 60 % / 75 % | 15,4 / 14,4 / 14,1 | 77 / 72 / 69 % |
| Plazo de 1 / 1,5 / 2,5 años | 15,1 / 15,4 / 16,0 | 66 / 70 / 75 % |
| 16 / 20 / 30 huecos | 16,0 / 15,4 / 14,2 | 74 / 74 / 72 % |
| 1 / 4 compras al mes | 16,1 / 14,2 | 74 / 72 % |
| Las 50 / 75 / 150 / 200 más negociadas | 13,9 / 13,3 / 15,8 / 16,2 | 74 / 71 / 75 / 75 % |

**Vender al 25 %** acierta más (80 %, o 74 % con las abiertas) y da un 14,7 %. No se eligió porque desde 2021 pierde contra el índice en las 24 fechas de inicio (11,2 % frente a 13,8 %).

## Cómo se eligió

Se apunta todo lo que se probó, porque probar muchas cosas y enseñar solo la mejor engaña.

1. **Primera estrategia** (vender al 10 % o al año, 30 empresas, primero las que suben de forma más estable): acierto del 82 %, u 80 % con las abiertas, pero 11,7 % al año. No llegaba al índice.
2. **72 combinaciones** de empresas, orden, venta y número de huecos, mirando solo 2005-2014. Ganó mantener dos años.
3. **Era suerte del calendario**: empezando en 2005 solo se compraba en años impares. Repartiendo las compras por meses (32 combinaciones), esa ventaja desapareció y la mejor venta fue la del 50 % o dos años.
4. **Regla fijada por escrito** y, después, los dos exámenes. Se miraron una sola vez.

## Límites

- **No hay stop.** El agente exige uno; ponerlo cambiaría el resultado y habría que probarlo antes.
- **El acierto puede bajar del 60 % en una mala racha**: en la peor de las 24 fechas de 1997-2004 fue del 59 %.
- **Vende a menudo**, y cada venta con ganancias paga impuestos. Un fondo que no se toca solo los paga al final.
