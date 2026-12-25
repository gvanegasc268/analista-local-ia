# Analista local

![pruebas](https://github.com/gvanegasc268/analista-local-ia/actions/workflows/pruebas.yml/badge.svg)

Preguntas en español sobre los datos de una empresa, respondidas por un modelo de lenguaje que corre en el mismo equipo. Cada respuesta trae la cifra, la tabla, la gráfica y el SQL con el que se calculó. Ningún dato sale del computador.

Está pensado para empresas que quieren consultar su información sin depender de quien sabe SQL y que no pueden, o no quieren, enviarla a un servicio externo.

<img src="docs/img/demo.gif" width="860" alt="Tres preguntas seguidas en la aplicación: la evolución de un margen, un top 10 y «¿y en 2022?», con la gráfica, la tabla y el SQL de cada respuesta">

Funciona con datos públicos reales: los estados financieros de 2021 a 2025 de **36.504 empresas colombianas** vigiladas por la Superintendencia de Sociedades.

## Resultados

Una respuesta cuenta como correcta solo si, ejecutada contra la base, da el mismo resultado que la consulta de referencia.

| Modelo | En disco | 100 preguntas reservadas | 120 con nombres nuevos | Tiempo por pregunta |
|---|---|---|---|---|
| **Especializado, 0,8B** | **547 MB** | **94** | **113** | **0,6 s** |
| Qwen3.5-4B | 2,7 GB | 70 | 74 | 3,6 s |
| Qwen3.5-2B | 1,3 GB | 55 | | 2,0 s |
| Qwen3.5-0.8B, antes del ajuste | 0,5 GB | 7 | | 1,5 s |

- **100 reservadas:** variadas, y 20 de ellas siguen una conversación. El especializado se midió una sola vez, con todo ya fijo.
- **120 con nombres nuevos:** sencillas, con empresas y municipios que no se usaron para entrenar.
- **Tiempo:** mediana en un portátil sin tarjeta gráfica dedicada, un Ryzen 5 8640HS con la Radeon 760M integrada.
- Los modelos generales reciben en cada pregunta el prompt completo, con métricas, reglas y ejemplos.

El plan también ayuda a un modelo general. En las 80 preguntas sueltas, el de 4B acierta 43 si escribe el SQL y 56 si llena el plan. El especializado acierta 76.

Las seis que falla el especializado, tal como quedaron en `evaluacion/resultados/`:

- Confunde el nombre: toma «los pasivos de Santander» por una empresa y «activos de Cerrejón» por una ciudad.
- Pierde un matiz: «de cada 100 pesos vendidos, ¿cuánto queda?» pide el margen y devuelve la utilidad.
- Al seguir la conversación: en «compárala con Postobón» suma las dos empresas, y en «¿y si miramos todo el país?» suelta el sector.
- Responde algo que no está en los datos: «¿Cuánto IVA pagó Bavaria por producto?».

## Cómo funciona

El modelo de lenguaje no escribe SQL ni cifras. Solo llena un formulario: qué métrica, qué filtros, qué años.

```
pregunta ──► modelo local ──► plan (JSON) ──► validación ──► SQL ──► DuckDB ──► frase, tabla y gráfica
              llama.cpp        limitado por      Pydantic     compilador          redactadas por código
                               una gramática                  determinista
```

La pregunta «¿Cuántas constructoras de Antioquia vendieron más de 100 mil millones en 2025?» se convierte en:

```json
{
  "alcance": "consulta",
  "metricas": ["numero_empresas"],
  "filtros": [
    {"campo": "sector", "valores": ["Construcción"]},
    {"campo": "departamento", "valores": ["Antioquia"]}
  ],
  "anios": [2025],
  "umbrales": [{"metrica": "ingresos", "operador": ">", "valor": 100, "unidad": "miles_de_millones"}]
}
```

y ese plan siempre produce el mismo SQL. Si después se pregunta «¿y en 2023?» o «ahora por ciudad», el modelo recibe el plan anterior y devuelve uno completo con el cambio.

Si el modelo entiende mal, el error se ve en el plan y en los filtros de la respuesta, no escondido dentro de una consulta que parece correcta.

## Decisiones de diseño

| Riesgo de un asistente de datos | Cómo se controla |
|---|---|
| Inventar una cifra | El modelo nunca escribe números de la respuesta: la frase, la tabla y la gráfica salen del resultado de la consulta |
| Inventar una columna o una fórmula | Cada métrica se define una sola vez en `semantica.py`. De ahí salen el prompt, la gramática, el SQL y la ayuda de la pantalla |
| Responder lo que no sabe | Existe el plan `fuera_de_alcance`: empleados, proyecciones, otros países u otros años reciben un «no puedo responder eso» |
| Dar por hecho algo sin decirlo | Cada supuesto se muestra: el año usado, qué empresa se eligió cuando varias se llaman igual, si la lista se cortó |
| Comparar peras con manzanas | El crecimiento solo cuenta las empresas que reportaron en los dos años. Los márgenes se calculan sobre sumas, no como promedio de porcentajes |
| Dañar o filtrar los datos | Base en modo de solo lectura, sin acceso a archivos ni a red, valores como parámetros y tope de 15 segundos por consulta |
| Enviar datos afuera | Motor y pantalla escuchan solo en `127.0.0.1` y rechazan peticiones con otro nombre de servidor. La página no carga nada de internet, y una política de contenido lo impide |

## Instalación

Windows, Linux o macOS con Python 3.11 o superior, 8 GB de memoria y unos 2 GB libres en disco. No necesita tarjeta gráfica dedicada.

```bash
git clone https://github.com/gvanegasc268/analista-local-ia.git
cd analista-local-ia
```

- **Windows:** doble clic en `iniciar.bat`.
- **Linux y macOS:** `bash iniciar.sh`.

La primera vez crea el entorno, descarga el motor, el modelo y los datos, verifica las huellas SHA-256 y construye la base. Después abre directo en `http://127.0.0.1:8080` y funciona sin conexión.

También desde la terminal:

```bash
python -m analista preguntar "Top 5 de empresas del Huila por ingresos" "¿y en 2023?"
python -m analista verificar        # controles de calidad de la base
python -m analista abrir --modelo modelos/otro.gguf --capas-gpu 0
```

## Los datos

Tres conjuntos de Supersociedades en [datos.gov.co](https://www.datos.gov.co): balance, resultados y carátula. Vienen como se radicaron, con problemas que cambian los totales. Esto es lo que se corrige al construir la base:

| Problema en la fuente | Qué se hace |
|---|---|
| El corte 2022 está publicado con todas las filas duplicadas | Una fila por empresa y año, la del último radicado |
| Grupos que reportan su estado propio y el consolidado | Se descarta el consolidado para no contar dos veces la misma venta |
| Empresas que radicaron en pesos y no en miles: cifras mil veces más grandes | Se detectan contra la cifra comparativa que la misma empresa reportó al año siguiente o al anterior. Son 60 estados y quedan en la tabla `correcciones` |
| Tildes y eñes perdidas (`COMPA�IA`) | Se reparan con un vocabulario. Lo que no se reconoce queda marcado con `·`, sin adivinar |

Los controles corren al final. Dos estados tienen una utilidad bruta que no cuadra con sus ingresos menos costos: así los radicó la empresa y así se dejan.

## El modelo especializado

Qwen3.5-0.8B ajustado con LoRA para una sola tarea: convertir la pregunta en un plan. Pesa 547 MB y se descarga del [release](https://github.com/gvanegasc268/analista-local-ia/releases/tag/modelo-v1.0.0).

- **Ejemplos correctos por construcción.** Primero se arma el plan y después se redacta la pregunta, con nombres de la base real, sinónimos y errores de digitación. Ninguna pregunta de la evaluación entra al entrenamiento.
- **Entrenado en un portátil.** Unos 75 minutos en la gráfica integrada.
- **Prompt corto.** Un modelo general necesita leer todas las métricas y reglas en cada pregunta. Este ya las aprendió.
- **Rechaza solo con certeza.** Si duda entre responder y decir «no sé», se le exige un 95 % de certeza para rechazar.

El proceso completo, con lo que falló y cómo se corrigió, está en [`entrenamiento/README.md`](entrenamiento/README.md).

## Usarlo con otros datos

1. Cargar las tablas en DuckDB (`base.py`).
2. Describir métricas y dimensiones en `semantica.py`.
3. Con eso ya responde un modelo general con el prompt largo. Para el modelo especializado, ajustar las frases de `entrenamiento/frases.py`, generar ejemplos y entrenar.

## Estructura

```
analista/
  semantica.py    métricas y dimensiones: la única definición
  plan.py         el plan que llena el modelo y sus validaciones
  prompt.py       prompt y gramática, generados desde la semántica
  motor.py        arranque y uso de llama-server
  compilador.py   de plan a SQL
  almacen.py      DuckDB en solo lectura y búsqueda de empresas
  respuesta.py    redacción y formato colombiano
  fuente.py, base.py, texto.py    descarga, limpieza y construcción de la base
  api.py, web/    API y pantalla
evaluacion/       banco de preguntas con su plan de referencia y la medición
entrenamiento/    generador de ejemplos y ajuste fino con LoRA
tests/            pytest sobre una muestra real de la fuente
```

## Pruebas

```bash
pip install -e ".[desarrollo]"
python -m pytest -q
```

116 pruebas. La base de prueba se construye con filas reales de nueve empresas escogidas porque traen los casos difíciles: consolidados, duplicados, un estado radicado en pesos y tildes dañadas. Corren en Linux y Windows, sin descargar el modelo. Otro flujo instala todo desde cero en Linux, Windows y macOS, con el modelo y los datos reales, y hace dos preguntas encadenadas.

## Límites

- Responde sobre las métricas y dimensiones definidas. No hace proyecciones ni explica causas.
- Recuerda solo la última respuesta: «¿y en 2023?» funciona, «vuelve a la primera» no.
- Supersociedades vigila sobre todo empresas medianas y grandes. Los totales no representan a toda la economía.
- Atiende una pregunta a la vez. Para varios usuarios simultáneos hace falta un servidor con más capacidad.

## Licencias

Código bajo licencia [MIT](LICENSE). El modelo especializado parte de [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B), con licencia Apache 2.0. Los datos son públicos y pertenecen a la Superintendencia de Sociedades.

---

Gonzalo Vanegas · [gvanegasc268.github.io](https://gvanegasc268.github.io)
