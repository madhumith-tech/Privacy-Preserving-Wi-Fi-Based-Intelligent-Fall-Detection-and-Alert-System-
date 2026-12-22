# Deploying the Wi-FiSense Public Demo on Streamlit Community Cloud

> **Demo build notice:** This branch (`demo/streamlit-cloud`) runs strictly in **SIMULATED signal-only demo mode** (`"Demo build: simulated data only. Not a medical or emergency device."`). It is a research prototype demonstration, not a medical or emergency alerting system.

## 1. Deployment Architecture

- **Entrypoint:** [`streamlit_app.py`](../streamlit_app.py) at the repository root.
- **Process layout:** Inside the single Streamlit Community Cloud container, `streamlit_app.py` maps `st.secrets` to `WIFISENSE_*` environment variables (without logging secret values), starts the FastAPI backend once (`@st.cache_resource`) on `127.0.0.1` over HTTP, verifies `GET /health`, and launches `frontend.app.main()`.
- **Thin-client boundary:** The Streamlit frontend communicates exclusively with FastAPI over localhost HTTP (`127.0.0.1`) and never opens SQLite directly or imports/runs the detection pipeline in the UI layer.
- **Ephemeral database (shared across visitors):** When `WIFISENSE_DEMO_MODE=true`, `@st.cache_resource` launches one FastAPI backend instance per running container, creating a single temporary SQLite database under the OS temporary directory (`tempfile.mkdtemp(prefix="wifisense_demo_")`) and seeding only fictional placeholder entities (`DEMO_RESIDENT_01`, `Demo Living Room (Simulated)`, `Demo Guardian (Fictional Placeholder)`), `viewer` and `reviewer` accounts, and one initial simulated replay session. Because `@st.cache_resource` is shared across Streamlit sessions in the same container, **all concurrent visitors share that single temporary database** (replays, acknowledgements, and reviews performed by one visitor are visible to others until the container sleeps or reboots). Nothing is written inside the repository directory.
- **Signal-only mode:** Trained `.joblib` model bundles and raw/public datasets are not committed to Git, so the demo automatically runs in `signal_only` mode (`signal_only_demo`) and displays this status in the UI.

## 2. Exact Streamlit Community Cloud Settings

When creating the app in [Streamlit Community Cloud](https://share.streamlit.io/):

| Field | Value |
| --- | --- |
| **Repository** | Your fork or repository URL |
| **Branch** | `demo/streamlit-cloud` |
| **Main file path** | `streamlit_app.py` |
| **Advanced settings -> Python version** | **Explicitly select `3.13`** at deploy time (do not rely on `.python-version`) |

> **Important (Python 3.13 requirement):** The pinned scientific stack in `requirements.txt` (`numpy==2.5.5`, `scipy==1.18.1`, `scikit-learn==1.10.0`) requires `Python >= 3.12`. During deployment setup, click **Advanced settings** and explicitly choose **Python 3.13**. Do not rely solely on `.python-version` to select the runtime.

### Verify Python Version in the Build Log

Immediately after clicking **Deploy**:

1. Open **Manage app** (bottom-right) -> view the streaming **Build logs**.
2. Confirm that the environment setup lines explicitly show **Python `3.13`** (for example `Python 3.13.x` / `python3.13`) before package installation begins.
3. If the build log shows an older version such as `3.11` or `3.12`, delete and recreate the app with **Python 3.13** selected under **Advanced settings**, because package installation will fail or fall back inconsistently on older runtimes.

## 3. Secrets Configuration

Copy the structure from [`.streamlit/secrets.toml.example`](../.streamlit/secrets.toml.example), replace every `CHANGE_ME_*` placeholder with newly generated high-entropy values, and paste the TOML into **Streamlit Community Cloud -> Manage app -> Settings -> Secrets**.

Generate two distinct 64-character hex keys locally first:

```bash
python -c "import secrets; print('WIFISENSE_SECRET_KEY =', secrets.token_hex(32)); print('WIFISENSE_TOTP_ENCRYPTION_KEY =', secrets.token_hex(32))"
```

Example TOML to paste (with **your own** random keys and demo passwords):

```toml
WIFISENSE_DEMO_MODE = "true"

WIFISENSE_SECRET_KEY = "<paste-64-char-hex-key-1>"
WIFISENSE_TOTP_ENCRYPTION_KEY = "<paste-64-char-hex-key-2>"

WIFISENSE_DEMO_VIEWER_USER = "demo_viewer"
WIFISENSE_DEMO_VIEWER_PASSWORD = "<choose-viewer-password>"
WIFISENSE_DEMO_REVIEWER_USER = "demo_reviewer"
WIFISENSE_DEMO_REVIEWER_PASSWORD = "<choose-reviewer-password>"
```

Never commit `.streamlit/secrets.toml` to Git (it is listed in `.gitignore`).

## 4. What Demo Mode Locks Down

When `WIFISENSE_DEMO_MODE=true`:

- **No admin role:** No `admin` account is created, `admin` logins fail (`401`), and any forged `admin` bearer token is rejected (`403`).
- **Simulated replay only:** Only `mode="simulated_demo"` (`SIMULATED` source type) is permitted; file playback and public dataset replay return HTTP `403`.
- **No external calls:** SMTP email, OSM Overpass searches, hospital lookups, and guardian response links are disabled and return HTTP `403` before touching the network.
- **No hardware, file uploads, or destructive actions:** Serial hardware probing/streaming, dataset uploads/previews/exports/labeling/deletions, retention purge, DB backup, model switching/rollback, environment/settings edits, user creation, location recording, and 2FA setup all return HTTP `403`.

## 5. Rebooting the App

1. Open your deployed app in Streamlit Community Cloud while signed in as the app owner.
2. Click **Manage app** (bottom-right) -> **...** menu -> **Reboot app** (or reboot from the Streamlit workspace dashboard).
3. Wait for the container to restart. Because demo mode stores SQLite inside an ephemeral temp folder, every reboot discards prior demo alerts/reviews and re-seeds a clean baseline automatically.

## 6. Making the App Private to Named Viewers

1. Open **Manage app -> Settings -> Sharing** (or **Share** from the top bar).
2. Change app visibility from **Public** to **Private (Only specific people can access)**.
3. Add the email addresses of the specific team members or evaluators who should access the URL.
4. Distribute `WIFISENSE_DEMO_VIEWER_*` credentials to read-only viewers and reserve `WIFISENSE_DEMO_REVIEWER_*` credentials for authorized reviewers testing replay -> acknowledge -> review.

## 7. Known Limitations

- **Shared temporary demo database:** All visitors accessing the same deployed container share the single `@st.cache_resource` FastAPI instance and its temporary SQLite database. Any demo replay, alert acknowledgement, review, or simulated "Are you okay?" response is shared across concurrent visitors until reset.
- **App hibernation & resets:** Streamlit Community Cloud puts idle free-tier apps to sleep and resets ephemeral temp files when containers restart or redeploy. Any demo reviews or acknowledgements performed during a session will reset on the next cold start.
- **No live hardware:** Cloud containers cannot access local USB serial ports or ESP32-S3 CSI streams.
- **Signal-only fallback:** Because model `.joblib` artifacts and datasets are omitted from Git, all simulated events are evaluated using `signal_only` rules rather than ML classifiers.
- **Platform verification boundary:** Live Debian container build speed, Cloud dependency installation, and `*.streamlit.app` TLS/proxy routing can only be confirmed after deploying this branch to Streamlit Community Cloud.
