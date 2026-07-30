"""Единые пути проекта и локальных пользовательских данных."""

from pathlib import Path


PROJECT_DIRECTORY = Path(__file__).resolve().parents[2]
LOCAL_DATA_DIRECTORY = PROJECT_DIRECTORY / ".local"

ITEMS_FILE = LOCAL_DATA_DIRECTORY / "items.json"
SETTINGS_FILE = LOCAL_DATA_DIRECTORY / "settings.json"
SECRETS_FILE = LOCAL_DATA_DIRECTORY / "config" / "secrets.json"