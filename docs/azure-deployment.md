# Azure deployment (Study Mate / AK)

This deployment keeps the existing FastAPI backend and Baileys WhatsApp adapter
in one container. The Node adapter stays on localhost:3001; only FastAPI port
8000 is exposed publicly.

## Important runtime data

Before the first production deployment, configure Azure Files mounts on the
Azure Container App:

| Container path | Purpose |
| --- | --- |
| `/app/storage` | SQLite database, ChromaDB, and downloaded study-material PDFs |
| `/app/adapters/baileys/auth` | Baileys multi-file WhatsApp login credentials |

Do not deploy a live WhatsApp session without persistent storage. Container
revisions can be replaced during deployments; data kept only in the container
filesystem can be lost.

Use one active replica for this initial SQLite + Baileys deployment. Do not
enable scale-to-zero: the WhatsApp connection must remain running. Configure
HTTP ingress to target port 8000 and an HTTP health probe at `/health`.

## Container App environment variables

Add the application's existing values from your local `.env` as Container App
secrets/environment variables. Never commit `.env`, API keys, the Google
service-account JSON, or WhatsApp auth files.

At minimum configure the values required by your existing app:
- `BOT_NUMBER`
- `ADAPTER_SHARED_SECRET` (same value for backend and Node adapter)
- `GROQ_API_KEY`
- `OWNER_NUMBER` and `MASTER_OWNER_ID` where used
- `DRIVE_API_KEY` and `DRIVE_FOLDER_ID`, or the service-account file configuration
- `DATABASE_URL=sqlite:////app/storage/study_mate.db`
- `SQLITE_JOURNAL_MODE=DELETE` (the default; never use `WAL` on an Azure Files mount)
- `UPLOADS_DIR=/app/storage/uploads`
- `CHROMA_PATH=/app/storage/chroma`
- `BACKEND_URL=http://127.0.0.1:8000`
- `ADAPTER_PORT=3001`
- `ADAPTER_ALLOW` with the actions your existing bot needs

For Google service-account authentication, mount the JSON key from a protected
secret/volume and set `GOOGLE_SERVICE_ACCOUNT_FILE` to its container path. Do
not put the JSON contents in GitHub.

## GitHub Actions configuration

The workflow `.github/workflows/deploy-azure.yml` deploys on pushes to `main`.
It uses OIDC (no Azure client secret) and expects these GitHub repository secrets:

- `AZURE_CLIENT_ID`
- `AZURE_TENANT_ID`
- `AZURE_SUBSCRIPTION_ID`

And these GitHub repository variables:

- `AZURE_RESOURCE_GROUP`
- `AZURE_ACR_NAME`
- `AZURE_ACR_LOGIN_SERVER` (for example, `myregistry.azurecr.io`)
- `AZURE_CONTAINER_APP_NAME`

The Entra application/service principal used by GitHub Actions needs a federated
credential for:
- Organization/owner: `AkashaAI01`
- Repository: `Study-Mate`
- Subject: `repo:AkashaAI01/Study-Mate:ref:refs/heads/main`
- Issuer: `https://token.actions.githubusercontent.com`
- Audience: `api://AzureADTokenExchange`

Grant the deployment identity permission to run ACR builds (AcrPush/AcrBuild
permissions appropriate to the registry) and update the target Container App.
Configure the Container App's managed identity with AcrPull on the registry.

## First deployment sequence

1. Create the resource group, Azure Container Registry, Container Apps
   environment, Azure Files shares, and Container App.
2. Configure persistent mounts, environment variables, ingress, one replica,
   and the /health probe as described above.
3. Add the GitHub secrets and variables listed above and configure OIDC/RBAC.
4. Merge the reviewed deployment branch into main. The first push to main
   triggers the GitHub Actions deployment workflow.
5. Test the public HTTPS endpoint and WhatsApp connection before inviting users.

The workflow updates the image only. It does not create Azure resources, change
secrets, or modify persistent volume mounts.

## If AK crashes at start with "sqlite3.OperationalError: locking protocol"

The database on the Azure Files share was last used in WAL mode, which cannot work on
network storage. Convert it once:

1. Stop the app: set min and max replicas to 0 (or `az containerapp revision deactivate`
   every old revision). Only ONE revision with ONE replica may ever use the database.
2. Download `study_mate.db` and, if they exist, `study_mate.db-wal` and `study_mate.db-shm`
   from the share (Azure portal > Storage account > File shares, or `az storage file download`).
3. On your computer: `python scripts/fix_sqlite_wal.py study_mate.db study_mate.fixed.db`
4. On the share: delete `study_mate.db-wal` and `study_mate.db-shm`, rename the old
   `study_mate.db` to `study_mate.db.bak`, upload the fixed file as `study_mate.db`.
5. Set replicas back to 1.