# Troubleshooting

Start with `docker compose ps -a`, then `curl --fail http://127.0.0.1:8000/v1/health` and `anchor doctor` in your configured environment. Bootstrap exiting successfully is normal. Do not paste `.env`, resolved Compose output, SQL or credentials into tickets.

- **Import fails or `Anchor` is missing:** npm 0.6.0 is the old client. Install the [local tarball](typescript.md) or the [local Python distribution](python.md) in a fresh environment.
- **Configuration error:** check which process receives [both variables](configuration.md). Remove stale endpoint overrides. Test keys need an explicit non-production endpoint; Cloud is not available yet.
- **401:** check the Compose project and [reload the mounted key](quickstart.md#get-api-key). After rotation recreate the API before using the new credential. Restart MCP clients to pick up environment changes.
- **422 on registration:** check the [allowlist, URL encoding and reader grants](sources.md). The hostname must resolve inside the container. `localhost` there is not your host.
- **Healthy but `ready:false`:** authentication succeeded; no build has published. Register a source, configure providers, run `anchor build` and inspect `anchor status BUILD_ID`. A previous publication can stay ready after a failed rebuild.
- **503 `models_disabled`:** review [provider settings](engine-install.md#configure-inference-at-runtime) and recreate the API. Enabling models can cost money. Restarting alone does not refresh environment variables.
- **Timeout, 429 or incomplete stream:** check job state and [limits](configuration.md). Disable proxy buffering, check idle deadlines and avoid replaying a potentially billable question automatically.
- **Missing state after deployment:** verify project name, metadata volume and secret mounts. Stop writes and [restore the complete matching backup](self-host.md#persistence-and-recovery). Do not reset volumes to fix an authentication error.

For support record the operation, HTTP status, `X-Request-ID` and `X-Anchor-Version`. See [error semantics](api-reference.md#errors).
