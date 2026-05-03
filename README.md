# pdf-chunker

Microservicio Python/FastAPI que recibe un PDF editable en base64, extrae sus párrafos y
los entrega de forma paginada listos para vectorización en Oracle 26ai (RAG).

No hace OCR — solo procesa PDFs con texto seleccionable. Todo el procesamiento ocurre en
memoria; el PDF nunca se escribe a disco.

---

## Flujo de dos pasos

```
Cliente                        pdf-chunker
  │                                │
  │── POST /chunk (pdf_base64) ──► │  extrae párrafos, genera job_id
  │◄── { job_id, total_chunks } ───│
  │                                │
  │── GET /chunk/{job_id}?page=1 ►│
  │◄── { chunks[], has_next:true } │
  │  (repetir incrementando page)  │
  │── GET /chunk/{job_id}?page=N ►│
  │◄── { chunks[], has_next:false }│
  │                                │
  │── DELETE /chunk/{job_id} ────► │  libera memoria
  │◄── { status: "deleted" } ──────│
```

---

## Requisitos previos

- Docker ≥ 24 y Docker Compose v2
- Red Docker `oracle-ha-net` ya creada:
  ```bash
  docker network create oracle-ha-net
  ```

---

## Instalación

```bash
# 1. Clonar el repositorio
git clone <repo-url> pdf-chunker
cd pdf-chunker

# 2. Editar docker-compose.yml y asignar tu API_KEY
#    Buscar la línea:  - API_KEY=cambia_esto
#    Reemplazar con:  - API_KEY=tu_clave_segura

# 3. Levantar el servicio
docker compose up -d --build

# 4. Verificar que está saludable
curl http://localhost:8000/health
```

---

## Ejemplos con curl

### Health check (sin autenticación)
```bash
curl http://localhost:8000/health
```

### Paso 1 — Enviar PDF
```bash
PDF_B64=$(base64 -w 0 mi_documento.pdf)

curl -s -X POST http://localhost:8000/chunk \
  -H "X-API-Key: tu_api_key" \
  -H "Content-Type: application/json" \
  -d "{\"pdf_base64\": \"${PDF_B64}\"}"
```

Respuesta:
```json
{
  "job_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "ready",
  "total_chunks": 342,
  "total_pages_pdf": 400,
  "pages_skipped": [12, 45]
}
```

### Paso 2 — Consumir chunks (repetir incrementando page)
```bash
curl -s "http://localhost:8000/chunk/550e8400-e29b-41d4-a716-446655440000?page=1&page_size=100" \
  -H "X-API-Key: tu_api_key"
```

Respuesta:
```json
{
  "job_id": "550e8400-e29b-41d4-a716-446655440000",
  "page": 1,
  "page_size": 100,
  "total_chunks": 342,
  "total_pages_response": 4,
  "has_next": true,
  "chunks": [
    {
      "chunk_num": 1,
      "page_pdf": 3,
      "text": "texto limpio del párrafo...",
      "char_count": 412
    }
  ]
}
```

### Paso 3 — Liberar job
```bash
curl -s -X DELETE \
  "http://localhost:8000/chunk/550e8400-e29b-41d4-a716-446655440000" \
  -H "X-API-Key: tu_api_key"
```

---

## Pseudocódigo PL/SQL (ApiQuickServe / ORDS)

```sql
DECLARE
  l_job_id    VARCHAR2(36);
  l_has_next  BOOLEAN := TRUE;
  l_page      NUMBER  := 1;
  l_response  CLOB;
BEGIN
  -- Paso 1: POST con el PDF en base64
  l_response := apex_web_service.make_rest_request(
    p_url         => 'http://pdf-chunker:8000/chunk',
    p_http_method => 'POST',
    p_body        => '{"pdf_base64":"' || l_pdf_base64 || '"}',
    p_parm_name   => apex_util.string_to_table('X-API-Key'),
    p_parm_value  => apex_util.string_to_table(:API_KEY)
  );

  -- Guardar job_id del response
  apex_json.parse(l_response);
  l_job_id := apex_json.get_varchar2('job_id');

  -- Paso 2: consumir páginas hasta has_next = false
  WHILE l_has_next LOOP
    l_response := apex_web_service.make_rest_request(
      p_url         => 'http://pdf-chunker:8000/chunk/' || l_job_id
                       || '?page=' || l_page || '&page_size=100',
      p_http_method => 'GET',
      p_parm_name   => apex_util.string_to_table('X-API-Key'),
      p_parm_value  => apex_util.string_to_table(:API_KEY)
    );

    apex_json.parse(l_response);

    -- Iterar chunks e INSERT en tabla destino
    FOR i IN 1 .. apex_json.get_count('chunks') LOOP
      INSERT INTO rag_chunks (chunk_num, page_pdf, chunk_text, char_count)
      VALUES (
        apex_json.get_number('chunks[%d].chunk_num', i),
        apex_json.get_number('chunks[%d].page_pdf',  i),
        apex_json.get_varchar2('chunks[%d].text',    i),
        apex_json.get_number('chunks[%d].char_count',i)
      );
    END LOOP;

    l_has_next := apex_json.get_boolean('has_next');
    l_page     := l_page + 1;
  END LOOP;

  -- Paso 3: liberar job
  l_response := apex_web_service.make_rest_request(
    p_url         => 'http://pdf-chunker:8000/chunk/' || l_job_id,
    p_http_method => 'DELETE',
    p_parm_name   => apex_util.string_to_table('X-API-Key'),
    p_parm_value  => apex_util.string_to_table(:API_KEY)
  );

  COMMIT;
END;
```

---

## Variables de entorno

Se configuran directamente en la sección `environment` del [docker-compose.yml](docker-compose.yml):

```yaml
environment:
  - API_KEY=tu_clave_segura   # ← único valor obligatorio a cambiar
  - PORT=8000
  - LOG_LEVEL=INFO
  - JOB_TTL_MIN=30
  - MAX_JOBS=20
```

| Variable      | Requerida | Default | Descripción                                        |
|---------------|-----------|---------|----------------------------------------------------|
| `API_KEY`     | Sí        | —       | Clave de autenticación (`X-API-Key`)               |
| `PORT`        | No        | `8000`  | Puerto expuesto por el contenedor                  |
| `LOG_LEVEL`   | No        | `INFO`  | Nivel de logging (`DEBUG`, `INFO`, `WARNING`, ...) |
| `JOB_TTL_MIN` | No        | `30`    | Minutos hasta que un job sin consumir expira       |
| `MAX_JOBS`    | No        | `20`    | Máximo de jobs simultáneos en memoria              |

---

## Notas técnicas

- El PDF nunca se escribe a disco — se procesa íntegramente con `io.BytesIO`.
- Los jobs expirados se purgan automáticamente cada 5 minutos (APScheduler).
- El JSON de respuesta es compatible con `APEX_JSON` y `JSON_TABLE` de Oracle 19c+.
- Los campos `text` son escapados correctamente por Pydantic v2.
- El servicio es stateless entre reinicios; los jobs en memoria se pierden al reiniciar.
