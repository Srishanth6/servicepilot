"""`python -m servicepilot` starts the console on http://127.0.0.1:8000 ."""
import os

import uvicorn


def main() -> None:
    uvicorn.run("servicepilot.app:create_app", factory=True, host=os.getenv("HOST", "127.0.0.1"),
                port=int(os.getenv("PORT", "8000")), log_level="info")


if __name__ == "__main__":
    main()
