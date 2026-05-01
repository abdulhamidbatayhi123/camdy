"""Set up Google Application Default Credentials (ADC) for cam-cad.

Primary flow (recommended):
  - Uses the official gcloud command:
      gcloud auth application-default login

Fallback flow (legacy):
  - Uses OAuth browser login and writes an ADC JSON file directly.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


CLIENT_ID = "32555940559.apps.googleusercontent.com"
CLIENT_SECRET = "ZmssLNjJy2998hD4CTg2ejr2"
SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]


def _adc_file_path() -> Path:
    if os.name == "nt":
        appdata = os.getenv("APPDATA", "").strip()
        if not appdata:
            raise RuntimeError("APPDATA is not set; cannot resolve ADC path on Windows")
        return Path(appdata) / "gcloud" / "application_default_credentials.json"
    return Path.home() / ".config" / "gcloud" / "application_default_credentials.json"


def _run_official_adc_login(project: str | None) -> bool:
    gcloud = shutil.which("gcloud")
    if not gcloud:
        print("gcloud CLI not found on PATH.")
        return False

    cmd = [
        gcloud,
        "auth",
        "application-default",
        "login",
        "--scopes=https://www.googleapis.com/auth/cloud-platform",
    ]
    if project:
        cmd.extend(["--project", project])

    print("Running official ADC login via gcloud...")
    try:
        subprocess.run(cmd, check=True)
    except subprocess.CalledProcessError as exc:
        print(f"gcloud ADC login failed with exit code {exc.returncode}.")
        return False

    return True


def _run_legacy_fallback() -> bool:
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        print("Legacy fallback requires google-auth-oauthlib.")
        print("Install it with: pip install google-auth-oauthlib")
        return False

    print("Running legacy OAuth fallback...")
    client_config = {
        "installed": {
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    }

    flow = InstalledAppFlow.from_client_config(client_config, SCOPES)
    credentials = flow.run_local_server(port=0)

    adc_file = _adc_file_path()
    adc_file.parent.mkdir(parents=True, exist_ok=True)
    adc_data = {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "refresh_token": credentials.refresh_token,
        "type": "authorized_user",
    }
    adc_file.write_text(json.dumps(adc_data, indent=2), encoding="utf-8")

    print(f"Legacy ADC credentials saved to: {adc_file}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Set up Google ADC for cam-cad")
    parser.add_argument(
        "--legacy-only",
        action="store_true",
        help="Skip gcloud and force legacy OAuth fallback",
    )
    parser.add_argument(
        "--project",
        default="",
        help="Optional Google Cloud project to pass to gcloud login",
    )
    args = parser.parse_args()

    print("Setting up Application Default Credentials (ADC) for cam-cad...")

    if not args.legacy_only:
        if _run_official_adc_login(args.project or None):
            adc_file = _adc_file_path()
            if adc_file.exists():
                print(f"ADC is ready: {adc_file}")
                return 0
            print("gcloud completed, but ADC file was not found at the expected location.")

    if _run_legacy_fallback():
        return 0

    print("ADC setup failed. Install gcloud and run:")
    print("  gcloud auth application-default login")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
