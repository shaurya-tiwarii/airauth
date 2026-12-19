# AirAuth

**Live demo:** https://airauth-web.vercel.app/

Air-signature biometric authentication plus document signing for teams.

**Core:** draw a gesture in the air (webcam + MediaPipe hand tracking) and AirAuth checks two things: the *shape* of your trajectory (normalized, resampled, turning-angle features matched with Sakoe-Chiba DTW) and the *behavior* (velocity, acceleration and tilt stats from the motion kinematics).

**Service:** businesses register, employees enroll one air signature each, and documents are signed with a single verification draw. Every signed PDF gets a mandatory "Verified by AirAuth" seal plus a unique code on every page (the drawn signature itself is optional). Each code is bound to the document's SHA-256 fingerprint, so the public verification portal can prove the file is unchanged since signing.

Roles: platform admin, employer admin (business), employee, individual user.

**Signing video:** with the signer's consent, the browser records the webcam plus the live signature trail during the air-signing verification draw (visible REC indicator, timestamp burned in). The recording is uploaded only after a successful sign, stored AES-256-GCM encrypted under the vault master key, and its SHA-256 is bound to the verification code. The public portal shows that a recording exists and its fingerprint, never the video; playback is restricted to the signer, their employer admin, and the platform admin. Draw-mode signings, opt-outs, and browsers without MediaRecorder are marked "unavailable" on the record instead of staying silent. Recordings expire after `AIRAUTH_RECORDING_RETENTION_DAYS` (default 90; 0 keeps them until the document is deleted): expiry destroys the video bytes and keeps the fingerprint on record. Deleting a document deletes its recordings.

Three enrollment passes are fused into one master template via DTW Barycenter Averaging, stored AES-256-GCM encrypted in SQLite. Verification is 70/30 score-level fusion against a calibrated threshold.

FastAPI backend + React/Vite frontend.

## Run backend

```powershell
cd backend
py -3.10 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirement.txt
cd ..
python -m uvicorn backend.server:app --host 127.0.0.1 --port 8000 --reload
```

Backend test: http://127.0.0.1:8000/health

### Master key

The template vault is encrypted with AES-256-GCM. The key is **never in source code**:

1. Set `AIRAUTH_MASTER_KEY` (64 hex chars, recommended), or
2. On first run the backend generates one and stores it in `backend/.airauth_key` (0600 perms, git-ignored).

Back it up: lose the key and enrolled templates are unrecoverable (by design).

### Service setup

Environment (all optional except in production):

- `AIRAUTH_MASTER_KEY`: 64 hex chars for the biometric vault (else a key file is generated)
- `AIRAUTH_JWT_SECRET`: 32+ chars for login tokens (else a key file is generated)
- `AIRAUTH_ADMIN_EMAIL` / `AIRAUTH_ADMIN_PASSWORD`: seeds the platform admin on first boot. If unset, no admin is created (fail closed).
- `AIRAUTH_CORS_ORIGINS`: comma-separated allowed frontend origins (default `http://localhost:3000,http://127.0.0.1:3000`)
- `AIRAUTH_RATE_LIMIT_N` / `AIRAUTH_RATE_LIMIT_WINDOW`: max auth attempts per IP per window in seconds (default 30 per 60)
- `AIRAUTH_RECORDING_RETENTION_DAYS`: days a signing video is kept before its bytes are destroyed (default 90; 0 keeps until document deletion)

### Service flows

- **Individual:** register, enroll signature once (3 passes), upload PDF, sign with one verification draw, download the stamped PDF.
- **Business:** register as a business (creates it + an invite code), employees join with the code, employer admin manages the team and sees every signature. The admin assigns documents to employees; employees only see and sign their assigned documents plus their own uploads. Employer admins can also sign.
- **Verification (public, no login):** open the verify page, enter the code from the PDF. Upload the original file or the stamped signed PDF to confirm it is unchanged since signing. The result also states whether a signing video exists for the code and shows its fingerprint; the video itself is never public.
- **Home page:** sun/moon toggle switches the sky video between day and night.

## Run frontend

Open a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open the Vite URL, normally http://localhost:3000.

Point the frontend at a non-local backend with `VITE_API_BASE`:

```powershell
$env:VITE_API_BASE="http://192.168.1.10:8000"; npm run dev
```

## Evaluate (don't guess the threshold)

```powershell
cd backend
# Pipeline smoke test on synthetic gestures (not a real evaluation):
python eval.py --synthetic
# Real evaluation on recorded attempts:
python eval.py attempts.json
```

`attempts.json` is a list of `{"user_id", "points", "kinematics", "label": "genuine"|"impostor"}`. Enroll each user first, then record genuine and impostor attempts. The harness prints the FAR/FRR sweep so you can set `config.THRESHOLD` from data instead of guessing.

## Tests

```powershell
cd backend
python -m pytest tests/ -q
```

## UI assets

The home page sky background uses the video at `frontend/public/foundable-sky.mp4`.

## Deploy

The live frontend runs on Vercel at https://airauth-web.vercel.app/ and talks to the FastAPI backend on Render. The frontend build uses `VITE_API_BASE` to point at the API service.

The repo also ships a `render.yaml` blueprint for the backend service:

- `airauth-api`: the FastAPI backend (free plan)

`AIRAUTH_JWT_SECRET` and `AIRAUTH_MASTER_KEY` are generated by Render on first deploy. Set `AIRAUTH_ADMIN_EMAIL` and `AIRAUTH_ADMIN_PASSWORD` in the dashboard after the first deploy to create the platform admin (nothing is seeded without them). Set `AIRAUTH_CORS_ORIGINS` to include the Vercel frontend origin.

Note on the free plan: disks are ephemeral, so the SQLite database and uploaded PDFs reset on redeploys and restarts. Treat the live instance as a demo, not permanent storage. A persistent disk or managed Postgres is the next step before real use.

Signing recordings follow the same rule. Encrypted recording bytes live as a BLOB in the database (local SQLite for dev, Turso when configured), alongside the PDFs. That survives Render restarts only when Turso is configured, and Turso is not blob storage: a 25MB-capped video per signing will outgrow it quickly. Production use needs object storage (for example S3 or Cloudflare R2) holding the ciphertext, with only the fingerprint and metadata in the database. Until then, recordings on the live demo should be treated as short-lived audit evidence, not an archive.

## Threat model & limitations

- **Signing video is evidence, not identity proof.** It shows who was in front of the camera during the draw and is hash-sealed to the code, but there is no face recognition or liveness check on it yet, and a determined attacker with account access could attach a staged recording. It also does not make AirAuth a legally certified e-signature service.
- **No liveness detection.** A video recording of your gesture, or shoulder-surfing, can defeat shape matching. Behavioral features raise the bar but are not evaluated against skilled forgeries here.
- **Biometrics are irrevocable.** You cannot rotate your hand motion like a password. If a template is ever decrypted, the user must pick a completely new gesture. Cancelable-biometric transforms are future work.
- **Prototype scope.** Auth attempts are rate limited per IP (configurable with `AIRAUTH_RATE_LIMIT_N` and `AIRAUTH_RATE_LIMIT_WINDOW`) and CORS is restricted to the origins in `AIRAUTH_CORS_ORIGINS`, but there is no account lockout, and the vault and key file still assume a trusted host.
- **Threshold is a starting point.** `config.THRESHOLD = 16.5` is a prior, not a measurement. Run `eval.py` on real attempts and set the operating point from the FAR/FRR curve for your users.
