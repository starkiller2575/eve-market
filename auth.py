"""EVE SSO OAuth 2.0 Authorization Code Flow с защитой PKCE."""

import base64
import hashlib
import json
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import requests


PROJECT_DIRECTORY = Path(__file__).resolve().parent
SETTINGS_FILE = PROJECT_DIRECTORY / "settings.json"
SECRETS_FILE = PROJECT_DIRECTORY / "config" / "secrets.json"

AUTHORIZE_URL = "https://login.eveonline.com/v2/oauth/authorize/"
TOKEN_URL = "https://login.eveonline.com/v2/oauth/token"
VERIFY_URL = "https://login.eveonline.com/oauth/verify"
DEFAULT_REDIRECT_URI = "http://localhost:8765/callback"
STRUCTURES_SCOPE = "esi-universe.read_structures.v1"
REQUEST_TIMEOUT = 15
CALLBACK_TIMEOUT = 180


class EveSso:
    """Авторизация персонажа EVE и автоматическое обновление access token."""

    def __init__(self) -> None:
        self.settings = self._load_json(SETTINGS_FILE)
        self.tokens = self._load_json(SECRETS_FILE)

    @property
    def client_id(self) -> str:
        """Вернуть публичный Client ID зарегистрированного приложения."""
        return str(self.settings.get("eve_sso_client_id", "")).strip()

    @property
    def redirect_uri(self) -> str:
        """Вернуть callback URI, который должен совпадать с настройкой CCP."""
        return str(
            self.settings.get("eve_sso_redirect_uri", DEFAULT_REDIRECT_URI)
        ).strip()

    @property
    def character_name(self) -> str:
        """Вернуть имя последнего авторизованного персонажа."""
        return str(self.tokens.get("character_name", "")).strip()

    @property
    def is_configured(self) -> bool:
        """Проверить, сохранён ли Client ID."""
        return bool(self.client_id)

    @property
    def has_session(self) -> bool:
        """Проверить наличие refresh token предыдущего входа."""
        return bool(self.tokens.get("refresh_token"))

    def configure(self, client_id: str) -> None:
        """Сохранить публичный Client ID и локальный callback URI."""
        normalized_id = client_id.strip()
        if not normalized_id:
            raise RuntimeError("Client ID не может быть пустым")
        if any(character.isspace() for character in normalized_id):
            raise RuntimeError("Client ID не должен содержать пробелы")

        self.settings["eve_sso_client_id"] = normalized_id
        self.settings["eve_sso_redirect_uri"] = DEFAULT_REDIRECT_URI
        self._save_json(SETTINGS_FILE, self.settings)

    def login(self) -> str:
        """Открыть браузер, принять callback и сохранить OAuth-токены."""
        if not self.is_configured:
            raise RuntimeError("Сначала сохраните Client ID приложения")

        callback = urlparse(self.redirect_uri)
        if callback.scheme != "http" or callback.hostname not in {
            "localhost",
            "127.0.0.1",
        }:
            raise RuntimeError(
                "Redirect URI должен быть локальным HTTP-адресом localhost"
            )

        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).rstrip(b"=").decode("ascii")

        callback_result: dict[str, str] = {}
        callback_event = threading.Event()
        expected_path = callback.path or "/"

        class CallbackHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 — имя задано HTTPServer.
                requested_url = urlparse(self.path)
                if requested_url.path != expected_path:
                    self.send_error(404)
                    return

                query = parse_qs(requested_url.query)
                for key in ("code", "state", "error", "error_description"):
                    if query.get(key):
                        callback_result[key] = query[key][0]

                success = bool(callback_result.get("code"))
                title = "Авторизация завершена" if success else "Ошибка входа"
                body = (
                    "Можно закрыть эту вкладку и вернуться в EVE Market Analyzer."
                    if success
                    else "Вернитесь в приложение и повторите вход."
                )
                page = (
                    "<!doctype html><meta charset='utf-8'>"
                    f"<title>{title}</title>"
                    "<style>body{font:18px Segoe UI;margin:60px;"
                    "background:#101923;color:#e6edf3}</style>"
                    f"<h1>{title}</h1><p>{body}</p>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                callback_event.set()

            def log_message(self, _format: str, *args: Any) -> None:
                return

        port = callback.port or 80
        try:
            server = HTTPServer((callback.hostname or "localhost", port), CallbackHandler)
        except OSError as error:
            raise RuntimeError(
                f"Не удалось открыть локальный callback на порту {port}: {error}"
            ) from error

        server.timeout = 1
        authorize_query = urlencode(
            {
                "response_type": "code",
                "redirect_uri": self.redirect_uri,
                "client_id": self.client_id,
                "scope": STRUCTURES_SCOPE,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": state,
            }
        )
        webbrowser.open(f"{AUTHORIZE_URL}?{authorize_query}")

        deadline = time.monotonic() + CALLBACK_TIMEOUT
        try:
            while not callback_event.is_set() and time.monotonic() < deadline:
                server.handle_request()
        finally:
            server.server_close()

        if not callback_event.is_set():
            raise RuntimeError("Время ожидания входа истекло. Повторите попытку")
        if callback_result.get("state") != state:
            raise RuntimeError("Проверка безопасности state не пройдена")
        if callback_result.get("error"):
            description = callback_result.get(
                "error_description",
                callback_result["error"],
            )
            raise RuntimeError(f"EVE SSO отклонил вход: {description}")

        code = callback_result.get("code")
        if not code:
            raise RuntimeError("EVE SSO не вернул код авторизации")

        token_data = self._request_token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "client_id": self.client_id,
                "code_verifier": verifier,
                "redirect_uri": self.redirect_uri,
            }
        )
        self._store_tokens(token_data)
        self.tokens["character_name"] = self._get_character_name(
            str(self.tokens["access_token"])
        )
        self._save_json(SECRETS_FILE, self.tokens)
        return self.character_name

    def get_access_token(self) -> str | None:
        """Вернуть действующий access token, обновив его при необходимости."""
        access_token = str(self.tokens.get("access_token", ""))
        expires_at = float(self.tokens.get("expires_at", 0))
        if access_token and expires_at > time.time() + 60:
            return access_token

        refresh_token = str(self.tokens.get("refresh_token", ""))
        if not refresh_token or not self.is_configured:
            return None

        token_data = self._request_token(
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": self.client_id,
            }
        )
        self._store_tokens(token_data, fallback_refresh_token=refresh_token)
        return str(self.tokens["access_token"])

    def logout(self) -> None:
        """Удалить локальные токены, не удаляя Client ID."""
        self.tokens = {}
        try:
            SECRETS_FILE.unlink(missing_ok=True)
        except OSError as error:
            raise RuntimeError(f"Не удалось удалить локальную сессию: {error}") from error

    def _request_token(self, form_data: dict[str, str]) -> dict[str, Any]:
        """Обменять authorization code или refresh token на OAuth-токены."""
        try:
            response = requests.post(
                TOKEN_URL,
                data=form_data,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=REQUEST_TIMEOUT,
            )
            response.raise_for_status()
            token_data = response.json()
            if not isinstance(token_data, dict) or not token_data.get("access_token"):
                raise ValueError("ответ не содержит access_token")
            return token_data
        except (requests.RequestException, ValueError) as error:
            detail = ""
            if isinstance(error, requests.HTTPError) and error.response is not None:
                detail = f" — {error.response.text[:300]}"
            raise RuntimeError(f"Не удалось получить токен EVE SSO: {error}{detail}") from error

    def _store_tokens(
        self,
        token_data: dict[str, Any],
        *,
        fallback_refresh_token: str = "",
    ) -> None:
        """Сохранить токены и абсолютное время истечения access token."""
        self.tokens["access_token"] = str(token_data["access_token"])
        self.tokens["refresh_token"] = str(
            token_data.get("refresh_token") or fallback_refresh_token
        )
        self.tokens["expires_at"] = time.time() + int(token_data.get("expires_in", 1200))
        self._save_json(SECRETS_FILE, self.tokens)

    def _get_character_name(self, access_token: str) -> str:
        """Получить имя персонажа, которому принадлежит access token."""
        try:
            response = requests.get(
                VERIFY_URL,
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=REQUEST_TIMEOUT,
            )
            response.raise_for_status()
            data = response.json()
            return str(data.get("CharacterName", "Авторизованный персонаж"))
        except (requests.RequestException, ValueError):
            return "Авторизованный персонаж"

    @staticmethod
    def _load_json(file_path: Path) -> dict[str, Any]:
        """Прочитать необязательный JSON-файл; пустой файл считать настройками."""
        if not file_path.exists() or file_path.stat().st_size == 0:
            return {}
        try:
            with file_path.open(encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(f"Не удалось прочитать {file_path.name}: {error}") from error
        if not isinstance(data, dict):
            raise RuntimeError(f"{file_path.name} должен содержать JSON-объект")
        return data

    @staticmethod
    def _save_json(file_path: Path, data: dict[str, Any]) -> None:
        """Сохранить JSON в UTF-8, создав служебный каталог при необходимости."""
        try:
            file_path.parent.mkdir(parents=True, exist_ok=True)
            with file_path.open("w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=4)
                file.write("\n")
        except OSError as error:
            raise RuntimeError(f"Не удалось сохранить {file_path.name}: {error}") from error