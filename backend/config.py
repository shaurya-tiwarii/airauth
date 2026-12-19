"""Central configuration for AirAuth.

Every magic number lives here. Nothing in security.py or server.py
should hardcode thresholds, weights, or sizes.
"""

# --- Enrollment -----------------------------------------------------------
ENROLL_PASSES: int = 3          # passes fused into one master template
TARGET_POINTS: int = 64         # resampled trajectory length
DBA_ITERATIONS: int = 6         # DTW Barycenter Averaging refinement rounds

# --- Matching -------------------------------------------------------------
DTW_BAND: int = 14              # Sakoe-Chiba constraint band width
FUSION_W_SHAPE: float = 0.70    # score-level fusion weights (must sum to 1)
FUSION_W_BEHAVIOR: float = 0.30
BEHAVIOR_SCALE: float = 15.0    # scales cosine distance into DTW range

# Decision threshold on the fused cost. Calibrate with backend/eval.py
# against real genuine/impostor attempts instead of guessing.
THRESHOLD: float = 16.5

# --- Input validation -----------------------------------------------------
MIN_POINTS: int = 8             # hard floor for feature extraction
MIN_KINEMATICS: int = 6        # hard floor for behavioral profile
UI_MIN_POINTS: int = 12         # frontend "long enough" gate before capture

# --- Signing recordings ---------------------------------------------------
# Video captured in the browser during the signing verification draw.
# Stored AES-256-GCM encrypted (same master key as the template vault),
# SHA-256 bound to the verification code. Retention 0 keeps recordings
# until the document is deleted.
import os as _os
RECORDING_MAX_BYTES: int = 25 * 1024 * 1024
RECORDING_MAX_DURATION_MS: int = 120_000
RECORDING_RETENTION_DAYS: int = int(
    _os.environ.get("AIRAUTH_RECORDING_RETENTION_DAYS", "90"))
RECORDING_CONTENT_TYPES = ("video/webm", "video/mp4")
