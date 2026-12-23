import os
import sys

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from src.web_ui import run_app

if __name__ == "__main__":
    run_app()