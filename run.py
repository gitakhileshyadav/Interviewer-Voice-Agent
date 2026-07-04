"""
run.py
======
Main entrypoint launcher for the AI Interview Coach dashboard.
"""

import sys
import os
import logging

os.makedirs("data", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("data/coach.log", encoding="utf-8"),
    ],
)

# Silence noisy third-party logging
logging.getLogger("chromadb").setLevel(logging.WARNING)
logging.getLogger("chromadb.telemetry.product.posthog").setLevel(logging.CRITICAL + 1)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

logger = logging.getLogger("Launcher")

try:
    sys.path.append(os.path.dirname(os.path.abspath(__file__)))

    # Install admin log handler (writes to data/admin_logs.db)
    try:
        from admin.log_handler import AdminLogHandler
        admin_handler = AdminLogHandler()
        logging.getLogger().addHandler(admin_handler)
        logger.info("Admin log handler installed.")
    except Exception as e:
        logger.warning("Could not install admin log handler: %s", e)

    from ui.dashboard import DashboardApp
    logger.info("Starting Dashboard application...")

    app = DashboardApp()
    app.mainloop()

except ImportError as e:
    logger.critical("Failed to start: missing dependencies. Error: %s", e)
    print("\nError: Missing required packages. Run: pip install -r requirements.txt\n")
except Exception as e:
    logger.critical("Unexpected error starting application: %s", e, exc_info=True)
