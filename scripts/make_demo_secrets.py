"""Generate fresh high-entropy Streamlit demo secrets without printing values.

Builds the TOML secrets block matching `.streamlit/secrets.toml.example` and
`streamlit_app.map_st_secrets_to_env()`, writes ONLY the demo viewer/reviewer
credentials to a local file outside the repository (e.g.
`~/wifisense_demo_credentials.local.txt`), and copies the TOML block directly to
the clipboard (or holds it in memory when called from Python).

Never prints secret keys, passwords, or TOML contents to stdout/stderr.
"""

from __future__ import annotations

import argparse
import os
import secrets
import string
import subprocess
import sys
from pathlib import Path
from typing import Optional


def _generate_strong_password(length: int = 22) -> str:
    """Generate a high-entropy URL/TOML-safe password without quotes or backslashes."""
    safe_punct = "!@#%^&*-_=+"
    alphabet = string.ascii_letters + string.digits + safe_punct
    required = [
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.digits),
        secrets.choice(safe_punct),
    ]
    rest = [secrets.choice(alphabet) for _ in range(max(12, length) - len(required))]
    chars = required + rest
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def build_demo_secrets(
    *,
    viewer_user: str = "demo_viewer",
    reviewer_user: str = "demo_reviewer",
) -> tuple[str, dict[str, str]]:
    """Build fresh demo secrets in memory; return `(toml_text, credentials_dict)`."""
    signing_key = secrets.token_hex(32)
    totp_key = secrets.token_hex(32)
    while totp_key == signing_key:
        totp_key = secrets.token_hex(32)

    viewer_pw = _generate_strong_password(22)
    reviewer_pw = _generate_strong_password(22)
    while reviewer_pw == viewer_pw:
        reviewer_pw = _generate_strong_password(22)

    toml_text = "\n".join(
        [
            'WIFISENSE_DEMO_MODE = "true"',
            "",
            f'WIFISENSE_SECRET_KEY = "{signing_key}"',
            f'WIFISENSE_TOTP_ENCRYPTION_KEY = "{totp_key}"',
            "",
            f'WIFISENSE_DEMO_VIEWER_USER = "{viewer_user}"',
            f'WIFISENSE_DEMO_VIEWER_PASSWORD = "{viewer_pw}"',
            f'WIFISENSE_DEMO_REVIEWER_USER = "{reviewer_user}"',
            f'WIFISENSE_DEMO_REVIEWER_PASSWORD = "{reviewer_pw}"',
            "",
        ]
    )
    creds = {
        "viewer_user": viewer_user,
        "viewer_password": viewer_pw,
        "reviewer_user": reviewer_user,
        "reviewer_password": reviewer_pw,
    }
    return toml_text, creds


def _copy_to_clipboard(text: str) -> bool:
    """Copy `text` to the OS clipboard silently; return True on success."""
    if sys.platform == "win32":
        res = subprocess.run(
            ["clip"],
            input=text,
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return res.returncode == 0
    if sys.platform == "darwin":
        res = subprocess.run(
            ["pbcopy"],
            input=text,
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return res.returncode == 0
    for cmd in (["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
        try:
            res = subprocess.run(
                cmd,
                input=text,
                text=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if res.returncode == 0:
                return True
        except FileNotFoundError:
            continue
    return False


def write_credentials_file(creds: dict[str, str], out_path: Path) -> Path:
    """Write ONLY demo viewer and reviewer credentials outside the repository."""
    repo_root = Path(__file__).resolve().parent.parent.resolve()
    resolved = out_path.expanduser().resolve()
    if resolved == repo_root or repo_root in resolved.parents:
        raise ValueError("Refusing to write credentials file inside the repository directory.")

    resolved.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(
        [
            "Wi-FiSense Streamlit Community Cloud Demo Credentials (LOCAL ONLY - DO NOT COMMIT)",
            f"viewer_user: {creds['viewer_user']}",
            f"viewer_password: {creds['viewer_password']}",
            f"reviewer_user: {creds['reviewer_user']}",
            f"reviewer_password: {creds['reviewer_password']}",
            "",
        ]
    )
    resolved.write_text(body, encoding="utf-8")
    try:
        os.chmod(resolved, 0o600)
    except OSError:
        pass
    return resolved


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate fresh Wi-FiSense Streamlit Cloud demo secrets silently."
    )
    parser.add_argument(
        "--credentials-file",
        default=str(Path.home() / "wifisense_demo_credentials.local.txt"),
        help="Path outside the repository to store demo viewer/reviewer credentials.",
    )
    parser.add_argument(
        "--no-clipboard",
        action="store_true",
        help="Generate in memory only without copying the TOML block to the clipboard.",
    )
    args = parser.parse_args(argv)

    toml_text, creds = build_demo_secrets()
    cred_path = write_credentials_file(creds, Path(args.credentials_file))
    copied = False if args.no_clipboard else _copy_to_clipboard(toml_text)

    if not args.no_clipboard and not copied:
        print(
            f"ERROR: Credentials saved to {cred_path}, but failed to copy secrets TOML to clipboard.",
            file=sys.stderr,
        )
        return 1

    clip_msg = "TOML secrets copied to clipboard" if copied else "TOML secrets built in memory"
    print(f"Credentials saved outside repo to: {cred_path} ({clip_msg}; secret values withheld).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
