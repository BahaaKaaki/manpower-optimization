"""Print the hash for a new app password (the launch-screen password).

    python scripts/set_app_password.py

It asks for the password twice (nothing is echoed or written to disk) and prints a line
like ``pbkdf2_sha256$600000$...``. Then either:

* desktop app: replace ``DEFAULT_PASSWORD_HASH`` in ``manpower_api/auth.py`` with it and
  rebuild the installer, or
* web / Docker / Azure: set it as the ``MANPOWER_PASSWORD_HASH`` environment variable and
  restart the app (no rebuild).

Share the password itself only through a private channel; never commit it.
"""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from manpower_api.auth import hash_password  # noqa: E402


def main() -> int:
    password = getpass.getpass("New app password: ")
    if len(password) < 10:
        print("Use at least 10 characters.", file=sys.stderr)
        return 1
    if getpass.getpass("Repeat it: ") != password:
        print("The two entries differ. Nothing changed.", file=sys.stderr)
        return 1
    print(hash_password(password))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
