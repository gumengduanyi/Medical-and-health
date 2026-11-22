"""Write the configured metrics token to the local, Git-ignored Compose secret file."""
import os
from pathlib import Path

from dotenv import dotenv_values


def main():
    root = Path(__file__).resolve().parents[2]
    config = dotenv_values(root / ".env")
    token = os.environ.get("METRICS_TOKEN", config.get("METRICS_TOKEN", ""))
    if not isinstance(token, str) or len(token) < 32 or token.startswith("<"):
        raise ValueError("Configure a generated METRICS_TOKEN of at least 32 characters in the root .env")
    output = root / "backend/runtime/monitoring/metrics-token"
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        if output.read_text() != token:
            raise ValueError("Existing monitoring secret differs; rotate it during the maintenance window")
    else:
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as stream:
            stream.write(token)
    print("Monitoring token file ready; secret value is not printed")


if __name__ == "__main__":
    main()
