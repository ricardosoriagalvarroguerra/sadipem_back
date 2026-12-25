# API Brasil SADIPEM

Backend (FastAPI + PostgreSQL + Redis) del tablero de operaciones de crédito de
SADIPEM. Lo consume el front en `https://sadipemfront-production.up.railway.app`
y está desplegado en Railway en `https://sadipemback-production.up.railway.app`.

## Endpoints

Todos son `GET` y devuelven JSON.

| Ruta | Qué devuelve |
|---|---|
| `/api/datos?region=&sector=` | Operaciones contratadas entre 2018 y 2024; filtros opcionales |
| `/api/datos_resumen` | Las mismas operaciones, solo con las 9 columnas que usa el front (mucho más liviano) |
| `/api/explorar` | Todas las operaciones, de cualquier año, con las 18 columnas del explorador de datos |
| `/api/explorar/descripciones` | `{id: descripcion}` de esas operaciones; va aparte porque los textos casi triplican el peso |
| `/api/valores_ente` | Total por ente (garantía soberana, plazo > 14, 2019–2024) con sus 5 principales financiadores y sectores |
| `/api/regiones` | Regiones disponibles, en orden alfabético |
| `/api/sectores` | Sectores disponibles, en orden alfabético |
| `/api/stats` | Totales en USD por región y por sector |
| `/api/interno_externo_sector/{year}` | Deuda interna y externa por sector para un año (1900–2100) |
| `/health` | Estado de la app y de la conexión a Postgres (lo usa Railway) |
| `/docs` | Documentación interactiva |

## Rendimiento y caché

- Cada respuesta se serializa y comprime una sola vez, con brotli (para los
  navegadores, que lo aceptan por HTTPS) y con gzip (para el resto), y se
  guarda en memoria y en Redis durante `CACHE_TTL_SECONDS` (1 hora por defecto).
- Las respuestas llevan `ETag`: si el navegador ya tiene la versión actual,
  recibe un 304 sin cuerpo. Con `stale-while-revalidate`, al volver a una
  página el navegador muestra al instante lo que tiene y revalida en segundo
  plano.
- Al arrancar, un hilo en segundo plano crea los índices si faltan y prepara
  las respuestas más usadas, que se recalculan antes de vencer.
- Redis es opcional (`REDISHOST`). En producción no se usa: la caché en
  memoria alcanza con un solo servidor y se rellena en ~1 s al arrancar. Si
  Redis no está configurado o no responde, la caché funciona solo en memoria.
- Si una respuesta vencida no se puede recalcular (por ejemplo, Postgres no
  responde por un momento), se sigue sirviendo la versión anterior durante
  hasta un día en vez de devolver un error.
- Los datos nuevos cargados en la base aparecen solos en, como mucho,
  `CACHE_TTL_SECONDS`. Para verlos enseguida, borra la caché con las variables
  del servicio (por ejemplo con `railway run`) y reinicia el servicio:

  ```bash
  python -c "import cache; cache.clear()"
  ```

## Desarrollo local

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env   # y completa los datos de tu Postgres local
uvicorn main:app --reload
```

Las variables disponibles están en [`.env.example`](.env.example).

## Tests

Los tests unitarios no necesitan servicios. Los de la API necesitan un Postgres
cuya base tenga "test" en el nombre, porque crean y borran la tabla
`datos_sadipem`:

```bash
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/sadipem_test pytest
```

Para incluir Redis, agrega `TEST_REDISHOST` y `TEST_REDISPORT`. GitHub Actions
corre todos los tests en cada pull request y en cada push a `main`
(`.github/workflows/tests.yml`).

## Despliegue

Railway despliega cada push a `main`. Comando de arranque: `Procfile`.
`railway.json` configura el healthcheck en `/health`: si un deploy nuevo no
arranca o no llega a Postgres, Railway no lo activa y deja funcionando el
anterior. También desactiva el modo Serverless (`sleepApplication: false`) para
que Railway no duerma el servicio; además, el back hace una consulta mínima a
Postgres cada 4 minutos, así nunca parece inactivo. `/health` informa cuándo
arrancó el proceso (`started_at`), lo que permite detectar reinicios.
