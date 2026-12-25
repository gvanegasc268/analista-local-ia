# Entrenamiento del modelo especializado

Convierte Qwen3.5-0.8B en un traductor de preguntas a planes. El modelo aprende el modelo semántico, así que en uso recibe solo la pregunta y no el prompt largo que necesita un modelo general.

## 1. Generar los ejemplos

```bash
python -m entrenamiento.generar
```

Son 5.600 ejemplos. Primero se arma el plan y después se redacta la pregunta, de modo que la etiqueta es correcta por construcción. Las empresas, ciudades, departamentos y sectores salen de la base real. Se varían los sinónimos, el orden, la puntuación, las tildes y los errores de digitación. El generador descarta cualquier pregunta que esté en `evaluacion/preguntas.jsonl`.

Seis de cada diez son preguntas sueltas y el resto sigue a otra: «¿y en 2023?», «ahora por sector», «compárala con…». Entre las que siguen, una de cada cinco es una pregunta nueva, para que aprenda a soltar el tema anterior.

Dos ajustes salieron de medir el modelo a mitad de camino:

| Qué fallaba | Causa | Corrección |
|---|---|---|
| Respondía todo, también lo que no está en los datos | Había muy pocos ejemplos ajenos a los datos | Se subió la cantidad y la variedad de preguntas fuera de alcance |
| Rechazaba 24 de 100 preguntas sencillas, como «¿Cuántas empresas hay en Pasto?» | «¿Cuántas empresas hay en Perú?» estaba en los ejemplos, pero casi nunca su par válido | `directa`: preguntas cortas con municipios, empresas y años que sí están |

## 2. Entrenar

```bash
pip install torch transformers peft safetensors
python -m entrenamiento.entrenar --base <carpeta de Qwen3.5-0.8B> --destino fundido
```

LoRA de rango 16 sobre atención, atención lineal y MLP: 10,8 millones de parámetros entrenables. Cuatro decisiones lo hacen posible en un portátil:

- La pérdida se calcula solo sobre el plan, no sobre la pregunta.
- La capa de salida se recorta a los tokens que aparecen en los datos más 8.000 al azar, en lugar de los 248.000 del vocabulario.
- Los ejemplos se agrupan por largo para no gastar cómputo en relleno.
- Cada ejemplo pesa lo mismo en la pérdida, sin importar el largo de su plan. Si no, el plan corto de «fuera de alcance» casi no cuenta.

El estado se guarda cada 20 pasos. Si la corrida se corta, la misma orden sigue donde quedó.

El modelo publicado se entrenó en cuatro tramos, a medida que crecía el generador: unos 720 pasos de 16 ejemplos, cerca de 75 minutos en la gráfica integrada de un portátil (Radeon 760M). `--desde` continúa a partir de los pesos de otro tramo. Un quinto tramo mejoraba unas preguntas y dañaba otras, y se descartó.

En gráficas AMD con Windows se usó la versión de PyTorch con ROCm para la serie `gfx110X`, que incluye las integradas Radeon 760M y 780M.

## 3. Convertir y cuantizar

Con el código de [llama.cpp](https://github.com/ggml-org/llama.cpp) `b13710`:

```bash
python convert_hf_to_gguf.py fundido --outfile analista-0.8b-f16.gguf --outtype f16
llama-quantize analista-0.8b-f16.gguf analista-0.8b-q4_k_m.gguf Q4_K_M
```

El nombre debe empezar por `analista-`: así la aplicación sabe que puede usar el prompt corto.

## 4. Calibrar el rechazo

```bash
python -m evaluacion.calibrar --modelo modelos/analista-0.8b-q4_k_m.gguf
```

Un modelo pequeño duda con los nombres que no conoce y tiende a decir «no sé». En vez de aceptar cualquier rechazo, la aplicación mira cuánto prefiere el modelo «fuera de alcance» sobre «consulta» y exige un 95 % de certeza. Si no la tiene, le pide el plan sin la opción de rechazar.

## 5. Medir

```bash
python -m evaluacion.evaluar --modelo modelos/analista-0.8b-q4_k_m.gguf --conjunto prueba
python -m evaluacion.evaluar --modelo modelos/analista-0.8b-q4_k_m.gguf --conjunto nombres
```

El conjunto `ajuste` (50 preguntas) sirve para decidir. El conjunto `prueba` (100) se midió una sola vez, con el modelo y el umbral ya fijos.
