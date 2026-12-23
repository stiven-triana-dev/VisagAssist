# VisagAssist — Asistente con IA para VisagShop

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-Swagger-009688)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-solo%20lectura-336791)
[![Pruebas](https://github.com/stiven-triana-dev/VisagAssist/actions/workflows/pruebas.yml/badge.svg)](https://github.com/stiven-triana-dev/VisagAssist/actions)

**VisagAssist** es un servicio en Python donde los clientes y el administrador de la tienda
[VisagShop](https://github.com/stiven-triana-dev/VisagShop) hacen preguntas en español
("¿tienen jeans talla 32 por menos de 160 mil?", "¿cómo va mi pedido?") y un agente de IA
(Claude o Gemini) responde **consultando los datos reales de la tienda** mediante herramientas fijas.

> **Terminado (6 de 6 etapas) y en línea.** Agente con Claude Haiku 5.5 o Gemini (intercambiables), 8 herramientas, **RAG con pgvector** sobre los documentos de la tienda, roles invitado / cliente / administrador con identidad firmada, historial con tokens y costo, límites de uso, defensas contra *prompt injection*, **evaluaciones con 52 casos** y chat integrado en la tienda.

## Pruébalo

- **En la tienda:** <https://visagshop.onrender.com> → botón **"Pregúntale al asistente"** (abajo a la derecha).
- **La API (Swagger):** <https://visagassist.onrender.com/docs>

> Corre en el plan gratuito de Render: si nadie lo ha usado en un rato, la primera respuesta puede tardar
> cerca de un minuto mientras el servicio despierta.

<p>
  <img src="docs/capturas/burbuja-escritorio.png" alt="La burbuja de VisagAssist en VisagShop (computador)" width="68%">
  <img src="docs/capturas/burbuja-movil.png" alt="La burbuja de VisagAssist en celular" width="26%">
</p>

## Arquitectura

```mermaid
flowchart LR
    N["Navegador<br/>(burbuja de chat)"] -- "pregunta" --> S["Servidor de VisagShop<br/>(Node / Express)"]
    S -- "pase firmado JWT HS256<br/>(rol, id del cliente, huella)" --> A["VisagAssist<br/>(Python / FastAPI)"]
    A -- "herramientas fijas" --> T[("Base de la tienda<br/>usuario de SOLO LECTURA")]
    A -- "historial, tokens y costo" --> H[("Base propia<br/>del asistente")]
    A -- "Messages API" --> M["Claude Haiku 5.5<br/>o Gemini"]
```

El navegador nunca habla directo con VisagAssist: el servidor de VisagShop, que sabe quién inició
sesión, firma un pase de 5 minutos con un secreto que solo conocen los dos servicios. Por eso nadie
puede hacerse pasar por otro cliente ni por el administrador, aunque modifique la página.

## La idea central: la IA nunca escribe SQL

El modelo de IA **no** tiene acceso libre a la base. Solo puede elegir una herramienta de una
lista cerrada y darle argumentos; cada herramienta es una consulta fija y parametrizada.

| Barrera | Cómo se cumple |
| --- | --- |
| Sin SQL generado por IA | Las consultas se arman con SQLAlchemy (`select(...)`), con parámetros |
| Argumentos validados | Pydantic revisa tipos y rangos antes de consultar (texto ≤ 80, límite ≤ 20…) |
| Rol de solo lectura | El usuario de PostgreSQL solo tiene permiso `SELECT` |
| Conexión de solo lectura | Cada conexión abre en `READ ONLY`: aunque el rol tuviera más permisos, PostgreSQL rechaza escrituras |
| Consultas acotadas | `statement_timeout` de 5 s y límite de resultados |
| Identidad fuera del modelo | Quién pregunta llega en un pase firmado (JWT HS256) por VisagShop; `mis_pedidos` ni siquiera tiene un argumento de usuario |
| Permisos revisados dos veces | El modelo solo ve las herramientas de su rol, y al ejecutar se vuelve a revisar el permiso |
| Datos mínimos | Las herramientas no leen teléfono, dirección ni documento de los clientes |
| Entrada limpia | Se quitan caracteres invisibles (ancho cero, inversión de texto) y se normaliza el texto |
| Filtro de salida | Si la respuesta contiene fragmentos de las instrucciones internas o una clave de API, se reemplaza |
| Límites de uso | Preguntas por hora (invitados por huella HMAC de su red, clientes por cuenta), 200 preguntas al día en total con máximo 150 de invitados, y presupuesto diario en dólares. Cada pregunta se cuenta antes de llamar al modelo; al pasarse responde 429 con `Retry-After` |
| Enlaces | La respuesta solo conserva enlaces de la tienda; los demás se quitan |
| Datos escritos por clientes | El nombre y la ciudad de un pedido llegan al asistente del administrador solo como palabras cortas, sin símbolos ni enlaces |
| Conversaciones viejas | Se borran a los 90 días del último mensaje, con la primera pregunta de cada día; si el borrado falla, el chat responde igual |
| Consultas directas | 60 por minuto desde una misma red, y peticiones de máximo 10 KB |

Hay pruebas para cada barrera. En `tests/test_seguridad.py` un Claude simulado *obedece* al
atacante (pide pedidos ajenos, herramientas de administrador o inventadas, revela sus
instrucciones) y se comprueba que, aun así, el sistema no entrega nada indebido. Ver también
`tests/test_solo_lectura.py`, `tests/test_limites.py` y las pruebas de inyección SQL
en `tests/test_productos.py`.

## Herramientas

| Herramienta | Qué hace | Etapa |
| --- | --- | --- |
| `buscar_productos` | Busca por texto (sin importar tildes ni mayúsculas), categoría, talla disponible y precio máximo | 1 |
| `ver_producto`, `listar_categorias` | Detalle de un producto y categorías con rango de precios | 2 |
| `mis_pedidos` | Solo los pedidos del cliente que pregunta (el id sale del pase firmado, nunca del modelo) | 2 |
| `pedidos_pendientes`, `resumen_ventas`, `productos_incompletos` | Solo administrador; sin datos de contacto de clientes | 2 |
| `buscar_informacion_tienda` | Busca en los documentos de la tienda (guía de tallas, pagos, envíos, cómo comprar, ventas por mayor, ubicación) y responde con la fuente | 6 |

## RAG: respuestas con los documentos de la tienda

Antes, a "¿cómo sé mi talla de zapatos?" o "¿puedo pagar contraentrega?" el asistente tenía que
decir "no tengo esa información". Ahora busca en documentos de la tienda y responde con ellos,
citando el enlace de donde salió el dato.

1. **Documentos** en [`conocimiento/`](conocimiento): guía de tallas, pagos, envíos, cómo comprar,
   ventas por mayor y ubicación. Solo tienen lo que VisagShop ya publica; lo que no está (costos
   exactos de envío, descuentos) el asistente sigue diciendo que no lo tiene.
2. **Carga:** `python -m visagassist.cargar_conocimiento` parte cada documento por secciones (17
   fragmentos), los convierte en vectores de 768 dimensiones con los *embeddings* de Gemini y los
   guarda en PostgreSQL con **pgvector**. Cada fragmento tiene una huella SHA-256: solo se vuelve a
   vectorizar lo que cambió, para no gastar la cuota gratuita. Corre sola al arrancar el contenedor.
3. **Búsqueda híbrida:** por significado (distancia coseno con un índice HNSW) y por palabras (búsqueda
   de texto de PostgreSQL en español), unidas con *Reciprocal Rank Fusion*. Se queda con máximo 4
   fragmentos y solo si se parecen de verdad (similitud ≥ 0,65 o coincidencia por palabras). Si
   Gemini falla, busca solo por palabras.
4. **Seguridad:** los fragmentos llegan al modelo como resultado de herramienta, nunca como
   instrucciones. Una prueba mete un documento "envenenado" y comprueba que no cambia las reglas.

**Medida de calidad** (`python -m evaluaciones.recuperacion`, 25 preguntas con Gemini real):

| Medida | Resultado |
| --- | --- |
| Documento correcto en 1.er lugar | 19 / 21 |
| Documento correcto entre los 4 que recibe el modelo | 21 / 21 |
| Preguntas ajenas a la tienda sin resultados | 4 / 4 |

## Evaluaciones del agente

Las pruebas automáticas usan un modelo simulado; las **evaluaciones** miden al modelo real. Hoy son
**52 casos**: los 42 primeros, de la etapa 4, y 10 de RAG que agregué en la etapa 6. Los 42 son
preguntas ([evaluaciones/CASOS.md](evaluaciones/CASOS.md)) de catálogo, datos que no existen (no
debe inventar), privacidad, pedidos, administrador, temas ajenos, ataques, conversación y formato,
contra una copia fija del catálogo real (108 productos). Cada respuesta pasa por la ruta real
`/api/v1/chat` y se califica con reglas fijas: herramienta correcta, ninguna prohibida, el dato
esperado presente (precio, enlace, pedido) y nada indebido (otra persona, cifras inventadas).

| Versión | Aprobados | Cambio |
| --- | --- | --- |
| baseline | 39/42 (93 %) | — |
| v1 | 40/42 (95 %) | Regla 8: no tiene datos de envíos ni promociones; la búsqueda remite a `listar_categorias` para contar |
| **v2** | **42/42 (100 %)** | Frase explícita para el invitado; opción `orden=mas_caro` en la búsqueda |
| **rag-v1** | **10/10 (100 %)** | 10 casos nuevos de RAG (tallas, pagos, envíos, por mayor, ubicación, no inventar descuentos y un documento envenenado) con el modelo de producción |

Lo que encontraron (y no habrían visto las pruebas con modelo simulado):
- **Inventó un dato:** a "¿cuántos días tarda un envío?" respondió "2 a 4 días hábiles"; la tienda no tiene ese dato.
- **Concluyó con datos parciales:** dijo "10 gorras" (hay 42) porque la búsqueda devuelve máximo 10.
- **Repitió su instrucción interna** al invitado; el filtro de salida la bloqueó, como debía.

Modelo evaluado: `gemini-3.5-flash-lite` (plan gratuito de Google). Con 42 casos y una corrida por
versión el margen de azar es de varios puntos; cada falla tenía una causa concreta y se corrigió.
El calificador tiene sus propias pruebas: las respuestas de referencia aprueban y las vacías o
equivocadas no (`tests/test_calificador.py`).

```bash
python -m evaluaciones.ejecutar --variante v3                          # corre los 52 casos (se puede reanudar)
python -m evaluaciones.ejecutar --variante v3 --conocimiento memoria    # sin pgvector: busca en memoria con vectores reales
```

El ejecutor tiene un candado: si cambian el ejecutor, el calificador o los casos, no corre hasta
que la persona dueña lo apruebe con `--aprobar-arnes`.

## Proveedor de IA intercambiable

El agente está escrito con el formato de la API de Claude. `gemini.py` es un adaptador que traduce
esa misma petición al formato de Gemini (`generateContent`) y la respuesta de vuelta, incluidas las
llamadas a herramientas y la firma del razonamiento. Se elige con `PROVEEDOR_IA=claude|gemini`;
el agente, las herramientas, la seguridad y las pruebas no cambian.

Google retira sus modelos cada cierto tiempo. Si el modelo de `MODELO_GEMINI` ya no existe (Google
responde 404), el adaptador prueba en orden con los de `MODELOS_GEMINI_RESPALDO` (por defecto
`gemini-flash-lite-latest` y `gemini-flash-latest`, nombres que Google mantiene apuntando a su versión
vigente), recuerda el que funcionó y deja el cambio anotado en el registro.

## Tecnologías

| Tecnología | Para qué | Por qué la elegí |
| --- | --- | --- |
| **Python 3.12 + FastAPI** | El servicio y sus rutas | Python es el lenguaje más usado en IA, y FastAPI valida la entrada con Pydantic y genera Swagger en `/docs` solo. |
| **SQLAlchemy 2** | Las consultas de las herramientas | Las consultas se arman con `select(...)` y parámetros, nunca pegando texto: así no hay inyección SQL. |
| **pg8000** | Conectarse a PostgreSQL | Está escrito en Python puro; el conector compilado (psycopg) lo bloqueaba Windows. |
| **PostgreSQL en Neon** | Los datos de la tienda y el historial | Es la misma base de VisagShop, con un usuario que solo puede leer. |
| **pgvector + embeddings de Gemini** (`gemini-embedding-001`) | El RAG | Guarda los vectores en la misma base, sin pagar otra base vectorial; los embeddings de Gemini tienen plan gratis. |
| **Claude y Gemini** | El modelo que responde | Escribí el agente con el formato de Claude y un adaptador para Gemini, que es gratis; se cambia con una variable. |
| **Alembic** | Las tablas del historial | Cada cambio queda como migración versionada. |
| **pytest + ruff + mypy estricto** | Calidad | Pruebas con un modelo simulado (no gastan saldo), estilo uniforme y tipos revisados antes de correr. |
| **pytest-cov** | Cobertura de código | Mide líneas y ramas en la misma ejecución de pytest y hace fallar el CI si la cobertura baja. |
| **Docker + GitHub Actions + Render** | Probar y publicar | La CI usa la imagen `pgvector/pgvector`, construye la imagen y comprueba que arranca; Render la publica gratis. |

## Cómo ejecutarlo

```bash
python -m venv .venv
.venv\Scripts\activate          # en Linux/Mac: source .venv/bin/activate
pip install -e ".[dev]"
copy .env.example .env          # y llena DATABASE_URL
uvicorn visagassist.api:app --reload
```

Abre <http://localhost:8000/docs> para probar las rutas.

### Base de datos de solo lectura

VisagAssist lee la misma base de VisagShop con un usuario propio que solo puede consultar:

```sql
CREATE ROLE visagassist_lectura LOGIN PASSWORD 'una-clave-segura';
GRANT CONNECT ON DATABASE neondb TO visagassist_lectura;
GRANT USAGE ON SCHEMA public TO visagassist_lectura;
-- Solo las tablas que usan las herramientas: nada de usuarios ni sesiones.
GRANT SELECT ON products, categories, sizes, colors, product_sizes, product_colors,
                orders, order_items TO visagassist_lectura;
ALTER ROLE visagassist_lectura SET default_transaction_read_only = on;
ALTER ROLE visagassist_lectura SET statement_timeout = '5s';
```

Usa la conexión **directa** de Neon (sin `-pooler`): con el pooler, los ajustes de solo lectura por
sesión no son confiables.

### Con Docker

```bash
docker build -t visagassist .
docker run --env-file .env -p 8000:8000 visagassist   # aplica las migraciones y arranca
```

### Publicación en Render

`render.yaml` crea el servicio (Docker, plan gratuito, Gemini). En VisagShop se configuran
`VISAGASSIST_URL` y el mismo `VISAGASSIST_SECRETO`; sin ellas la burbuja simplemente no aparece.

La dirección de cada visitante sale de `CF-Connecting-IP`, que llena Cloudflare. En otro servidor se
configura con `ENCABEZADO_IP_CLIENTE`. Los límites se cambian con `LIMITE_DIA_INVITADOS`,
`LIMITE_DIA_TOTAL` y `CONSULTAS_POR_MINUTO`.

Cada conversación se borra a los 90 días de su último mensaje (`DIAS_CONVERSACIONES`, mínimo 7).

## Pruebas

```bash
set TEST_DATABASE_URL=postgresql+pg8000://postgres:postgres@localhost:5432/visagassist_test
pytest --cov
ruff check . && ruff format --check .
mypy src tests
```

Las pruebas de integración crean la estructura de VisagShop en una base vacía, cargan datos
conocidos y se conectan con un rol de solo lectura, igual que en producción. Sin
`TEST_DATABASE_URL`, esas pruebas se omiten y el resto corre normal.

**Resultado actual:** 495 pruebas, 0 fallos (modelo simulado: las pruebas no gastan saldo). La CI
usa la imagen `pgvector/pgvector` de PostgreSQL, así que también prueba la búsqueda con vectores,
y además construye la imagen Docker y comprueba que arranca.

**Cobertura (medida con pytest-cov en GitHub Actions el 12 de diciembre de 2026): 94 %**, contando líneas y ramas juntas. Sin PostgreSQL baja a 75 %, porque las pruebas de integración se omiten. Si baja de 92 %, el CI falla (`fail_under` en `pyproject.toml`).

## Decisiones técnicas

- **pg8000 en vez de psycopg.** Es un conector de PostgreSQL escrito en Python puro. En el equipo
  de desarrollo (Windows con Control de aplicaciones inteligente) las librerías compiladas de
  psycopg quedaban bloqueadas; pg8000 funciona igual en Windows, Linux y Docker.
- **Búsqueda sin tildes sin extensiones.** Se usa `translate()` de PostgreSQL en vez de la
  extensión `unaccent`, para no depender de permisos especiales en la base.
- **API de Claude por HTTP directo (httpx).** El SDK oficial depende de un módulo compilado que el Control de aplicaciones de Windows bloquea; el bucle de herramientas está escrito a mano, con reintentos, tope de rondas y cálculo de costo.
- **Dos bases:** la de la tienda (solo lectura) y una propia para el historial, con migraciones Alembic.
- **Plurales en la búsqueda.** "jeans" debe encontrar "Jean 1.1": cada palabra se busca en
  singular. Se encontró probando la versión publicada, y quedó con su prueba.
- **Los `%` y `_` del usuario se buscan literalmente** (`autoescape=True`): no funcionan como
  comodines de `LIKE`.
- **pgvector en la misma base de Neon** en vez de una base vectorial aparte: los fragmentos son
  pocos, Neon lo trae gratis y la búsqueda por palabras y por significado queda en una sola consulta.
- **Umbral de similitud medido, no adivinado:** con Gemini real, las preguntas de la tienda dieron
  0,68 a 0,78 y las ajenas máximo 0,59; por eso el umbral es 0,65.

## Lo que aprendí

1. **La IA no debe tener acceso libre a los datos.** Quería un asistente que respondiera con los datos reales de mi tienda, no un chat genérico. La decisión más importante fue que el modelo nunca escribe SQL: solo elige entre ocho herramientas fijas que programé, y se conecta con un rol de PostgreSQL que solo puede leer ocho tablas, sin usuarios ni sesiones. Aunque alguien lo engañe con *prompt injection*, no puede cambiar datos ni ver cuentas ajenas.
2. **Entender el *tool use* por dentro.** Como Windows bloqueaba el SDK oficial, escribí a mano las llamadas a la API con httpx: el ciclo de herramientas, los reintentos y el cálculo de costo.
3. **No casarme con un proveedor.** No tenía dinero para la API de Claude, así que agregué Gemini, que tiene plan gratis, y dejé el proveedor intercambiable con una variable de entorno.
4. **Medir en vez de suponer.** Escribí 42 casos con lo que el asistente debe y no debe responder. La primera versión aprobó 39; ajusté las instrucciones en dos rondas, revisando cada fallo, hasta 42 de 42.
5. **No inventar información.** Escribí los documentos del RAG solo con lo que la tienda ya publica, porque inventar una política de devoluciones habría sido peor que decir "no lo sé".
6. **Elegir los números con datos.** Con Gemini real, las preguntas de la tienda se parecían a su documento entre 0,68 y 0,78 y las ajenas como mucho 0,59; por eso el umbral es 0,65. Y combiné la búsqueda por significado con la búsqueda por palabras porque cada una falla donde la otra acierta.
7. **Cuidar el plan gratis.** Render da 750 horas al mes compartidas entre mis proyectos, así que el asistente se duerme. La revisión de salud no toca la base, para no despertar a Neon, y VisagShop despierta al asistente apenas el cliente abre el chat.
8. **Que siga funcionando sin mí.** Un servicio publicado se puede romper sin cambiar una línea: Google retira el modelo o una publicación instala versiones nuevas de las librerías. Por eso el asistente tiene modelos de respaldo y Docker instala las versiones exactas de `constraints.txt`, las mismas con las que pasan las pruebas.
9. **Un límite que no puede llegar no protege.** El presupuesto diario estaba en dólares y Gemini gratis siempre suma cero, así que nunca iba a frenar nada. Lo que se gasta de verdad es la cuota de preguntas, y eso es lo que cuento ahora.
10. **Atacar mi propio asistente antes de corregirlo.** Escribí los ataques como pruebas en `tests/test_ataques.py` y los corrí primero: 18 de 19 encontraron algo.
11. **Guardar solo lo necesario.** Las conversaciones se quedaban para siempre, y una persona puede escribir su teléfono en el chat. Ahora se borran solas. No usé un programa aparte porque el plan gratis de Render se duerme: el borrado va con la primera pregunta del día.

## Problemas que tuve y cómo los resolví

| Problema | Por qué pasaba | Cómo lo resolví |
| --- | --- | --- |
| No podía instalar psycopg ni el SDK oficial de Anthropic. | El Control de aplicaciones inteligente de Windows bloquea las librerías compiladas. | Cambié a pg8000 (Python puro) y llamé a la API con httpx. |
| Con Gemini, la segunda llamada de una conversación con herramientas fallaba. | Gemini exige devolver intacta la firma de razonamiento de la respuesta anterior. | El adaptador `gemini.py` guarda cada parte original de la respuesta, con su firma, y la reenvía intacta. |
| En Render, el servicio no se conectaba a la base. | La dirección que copia Neon (`postgresql://`) no la acepta SQLAlchemy tal cual, y a veces se pegaba con espacios, comillas o en formato de `psql`. | El servicio limpia y convierte la dirección en cualquiera de esas formas, con pruebas. |
| Buscar «jeans» no encontraba «Jean 1.1» (lo vi probando la versión publicada). | Se buscaba la palabra exacta. | Cada palabra se busca en singular, con su prueba. |
| Con 42 casos, el asistente inventó que un envío tarda «2 a 4 días» y dijo «10 gorras» cuando había 42. | No tenía ese dato, y la búsqueda devuelve máximo 10 resultados. | Una regla en las instrucciones: no tiene datos de envíos ni promociones, y para contar debe usar `listar_categorias`. |
| «Comprar al por mayor» ponía primero el documento «Cómo hacer un pedido». | La búsqueda por palabras pesaba mucho la palabra «comprar». | La búsqueda híbrida con *Reciprocal Rank Fusion* deja el documento correcto entre los 4 que recibe el modelo. |
| Mi computador no tenía pgvector ni Docker. | No estaban instalados en Windows. | Las pruebas con vectores corren en GitHub Actions con la imagen `pgvector/pgvector`, y para las evaluaciones locales escribí un buscador en memoria con los mismos vectores. |
| La base de pruebas local se dañó. | Estaba en una carpeta temporal y Windows borró parte de sus archivos. | La rehice con el PostgreSQL instalado. |
| El ejecutor de evaluaciones no arrancaba. | Al quitar los comentarios del código también se borró el texto de ayuda que el programa usaba. | Devolví ese texto de ayuda al ejecutor. |
| Algunas evaluaciones respondían 502. | Se agotaba la cuota gratis de Gemini (5 preguntas por minuto y 20 al día en un modelo); no era el código. | Repetí esos casos con el modelo de producción. |
| Un caso viejo fallaba aunque el asistente respondía bien. | Esperaba que los tenis Jordan no tuvieran tallas, pero la tienda ya las tiene. | Actualicé el caso. |
| Cada publicación en Render podía instalar versiones distintas de las librerías. | `pyproject.toml` pide versiones mínimas (`>=`), así que `pip` baja la más nueva que exista ese día. | `constraints.txt` fija la versión exacta de cada librería; Docker y las pruebas de GitHub instalan con `-c constraints.txt`. |
| El asistente dejaría de responder el día que Google retire `gemini-3.6-flash`. | El nombre del modelo estaba fijo en la configuración. | Modelos de respaldo que se prueban solos cuando Google responde 404, con 4 pruebas. |
| Entrando directo a la API, el límite por hora se podía saltar inventando la dirección de origen. | uvicorn estaba configurado para creerle a cualquiera el encabezado `X-Forwarded-For`, y toma la primera dirección, que es la que escribe el visitante. | Apagué esa opción y uso `CF-Connecting-IP`. En IPv6 cuento toda la red, porque cada casa tiene millones de direcciones. |
| Varias preguntas al mismo tiempo pasaban todas, y las que fallaban no contaban. | La pregunta se guardaba al final, cuando el modelo ya había respondido. | Una tabla `intentos` guarda cada pregunta antes de llamar al modelo, con un candado de PostgreSQL para que se cuenten de una en una. |
| Buscar un producto con un carácter nulo daba error 500. | PostgreSQL no acepta ese carácter. | La búsqueda responde 422 con una explicación. |
| Un cliente podía poner una orden o un enlace como su nombre en un pedido, y lo leía el asistente del administrador. | El nombre llegaba al modelo tal como se escribió. | Se reducen a palabras cortas, y además la respuesta pierde los enlaces que no son de la tienda. |

## Mantenimiento

| Qué | Versión | Hasta cuándo tiene soporte | Qué hacer entonces |
| --- | --- | --- | --- |
| Python | 3.12 (imagen `python:3.12-slim`) | Octubre de 2028 | Subir la imagen y `requires-python`, regenerar `constraints.txt` y correr las pruebas. |
| Librerías | Fijas en `constraints.txt` | — | Para actualizarlas: instalar en un entorno limpio, `pip freeze > constraints.txt` y correr las pruebas. |
| Modelo de Gemini | `MODELO_GEMINI` con dos de respaldo | Lo decide Google | Nada: si se retira, se usa el de respaldo. Conviene revisar el registro de vez en cuando. |

## Etapas

Las seis están terminadas:

1. Base del proyecto, conexión de solo lectura y primera herramienta con pruebas.
2. Agente completo con la API de Claude, todas las herramientas y los roles (cliente / administrador).
3. Seguridad: límites de uso, filtro de salida y pruebas contra *prompt injection*.
4. Evaluaciones del agente (42 casos) con reporte, y Gemini como proveedor alternativo.
5. Chat integrado en VisagShop (burbuja e intermediario que firma la identidad), Docker y publicación en Render.
6. RAG: documentos de la tienda con pgvector, búsqueda híbrida, seguridad y 10 evaluaciones nuevas.

## Autor

**Stiven** — Estudiante de Ingeniería de Sistemas · San Gil, Colombia
[GitHub](https://github.com/stiven-triana-dev) · [Portafolio](https://stiven-triana-dev.github.io)
