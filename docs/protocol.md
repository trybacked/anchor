# HTTP contract

Default origin `http://localhost:8000`; prefix `/v1`. Bearer `ANCHOR_API_KEY`, `ANCHOR_BASE_URL` override. Reject redirects and non-loopback plaintext. Responses include `X-Request-ID`. Errors `{error:{code,message,request_id}}`. No automatic retries. All IDs are strings. Lists `{items:[],total,skip,limit}` use skip=0 limit=50 (1..100).

- GET `/health` anonymous `{status:"ok"}`; GET `/readiness` authenticated `{ready:boolean,build_id:string|null}` (published ontology).
- POST `/sources` JSON `{url}` returns 201 `{id,host,port,database,status}`; GET `/sources` paged, GET `/sources/{id}`, DELETE `/sources/{id}` 204. One trusted workspace.
- POST `/builds` JSON `{source_id}` optional `Idempotency-Key` returns 202 `{id,source_id,status,error:string|null,digest:string|null}`; GET `/builds/{id}` same shape. DELETE `/builds/{id}` requests cancellation, returns same shape. `queued`, `ingesting`, `compiling`, `validating`, `ready`, `failed`, `cancelled`. Wait until terminal or caller timeout.
- GET `/ontology` full native document JSON. GET `/ontology/terms` paged and `/ontology/terms/{id}` returns term `{id,name,description,represents:string[],columns_attributes:object[],metrics:object[],generation_status,...}`; `/ontology/relationships` paged `{kind,...native fields}`.
- POST `/search` JSON `{query,limit}` returns ranked terms as a page (total is number of returned hits).
- POST `/ask` JSON `{question,stream:false}` returns `{answer,sql:string|null,rows,terms:[],sources:[],metadata:{}}`. With stream=true, SSE `data: <JSON>\n\n` events `{type:"progress",stage}`, `{type:"result",...answer fields}`, `{type:"error",message}` then `data: [DONE]\n\n`. No thoughts.
- POST `/export` JSON `{}` or `{digest}` returns raw YAML bytes, `X-Content-SHA256` header. No import. Local snapshots may be compared without network.
