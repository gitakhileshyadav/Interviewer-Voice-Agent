"""
run.py
======
Main entrypoint launcher for the Minimalist Engineering Interview Coach.
"""

import sys
import os
import logging

# Set up logging to stdout & a log file in data
os.makedirs("data", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("data/coach.log", encoding="utf-8")
    ]
)

# Silence noisy third-party logging
logging.getLogger("chromadb").setLevel(logging.WARNING)
logging.getLogger("chromadb.telemetry.product.posthog").setLevel(logging.CRITICAL + 1)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

logger = logging.getLogger("Launcher")

try:
    # Add project root to python path to prevent import issues
    sys.path.append(os.path.dirname(os.path.abspath(__file__)))
    
    from ui.ui import InterviewCoachUI
    logger.info("Starting Interview Coach UI application...")
    
    app = InterviewCoachUI()
    app.mainloop()
    
except ImportError as e:
    logger.critical(f"Failed to start: missing dependencies. Please ensure requirements.txt is installed. Error: {e}")
    print("\nError: Missing required packages. Run: pip install -r requirements.txt\n")
except Exception as e:
    logger.critical(f"Unexpected error starting application: {e}", exc_info=True)
