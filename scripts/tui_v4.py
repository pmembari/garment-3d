"""V4 TUI: streamed stdout/stderr; progress and GPU live only, not dashboard log spam."""
import os
from tui_v3 import main

if __name__ == "__main__":
    os.environ.setdefault("MOUHER_RUNNER_SCRIPT", "scripts/run_v4.sh")
    os.environ.setdefault("MOUHER_LOG_PRODUCT",
                          os.environ.get("V4_PRODUCT", "mouher-shirt-001-test-v4-dense"))
    raise SystemExit(main())
