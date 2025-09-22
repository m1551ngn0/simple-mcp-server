import asyncio
from aiohttp import ClientSession, ClientTimeout

import time
import jwt

from .models import ServiceAccountKey, SERVICE_ACCOUNT, ServiceTool

GOOGLE_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
DRIVE_V3 = "https://www.googleapis.com/drive/v3"
SHEETS_V4 = "https://sheets.googleapis.com/v4"
SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/spreadsheets.readonly",
]


class ServiceAccountTokenSource:
    def __init__(
        self,
        service_account_info: ServiceAccountKey,
        scopes: list[str],
        session: ClientSession | None = None,
        token_url: str = GOOGLE_OAUTH_TOKEN_URL,
        early_expiry_sec: int = 120,
    ):
        self._info = service_account_info
        self._scopes = scopes
        self._token_url = token_url
        self._early = early_expiry_sec
        self._session = session
        self._cached: tuple[str, float] | None = None  # (access_token, exp_ts)

    async def get_token(self) -> str:
        now = int(time.time())
        if self._cached and self._cached[1] - self._early > now:
            return self._cached[0]

        iss = self._info.client_email
        scope = " ".join(self._scopes)
        aud = self._token_url
        iat = now
        exp = now + 3600  # максимум 1 час

        assertion = jwt.encode(
            {
                "iss": iss,
                "scope": scope,
                "aud": aud,
                "iat": iat,
                "exp": exp,
                # "sub": "user@your-domain.com",  # если нужен domain-wide delegation/имперсонация
            },
            self._info.private_key,
            algorithm="RS256",
        )

        payload = {
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": assertion,
        }

        owns_session = False
        session = self._session
        if session is None:
            owns_session = True
            session = ClientSession(timeout=ClientTimeout(total=20))

        try:
            async with session.post(self._token_url, data=payload) as r:
                data = await r.json()
                if r.status != 200:
                    raise RuntimeError(f"Token error {r.status}: {data}")
        finally:
            if owns_session:
                await session.close()

        access_token = data["access_token"]
        expires_in = data.get("expires_in", 3600)
        self._cached = (access_token, now + int(expires_in))
        return access_token


class GoogleApiClient:
    def __init__(
        self,
        token_source: ServiceAccountTokenSource,
        max_retries: int = 5,
    ):
        self._token_source = token_source
        self._max_retries = max_retries

    async def connect(self):
        return ClientSession(timeout=ClientTimeout(total=30))

    async def _auth_headers(
        self,
        extra: dict[str, str] | None = None
    ) -> dict[str, str]:
        token = await self._token_source.get_token()
        base = {"Authorization": f"Bearer {token}"}
        if extra:
            base.update(extra)
        return base

    async def _request(self, method: str, url: str, **kwargs):
        # Простейший экспоненциальный бэкофф на 429/5xx
        backoff = 0.5
        for attempt in range(self._max_retries):
            headers = kwargs.pop("headers", {})
            kwargs["headers"] = await self._auth_headers(headers)
            async with await self.connect() as client:
                async with client.request(method, url, **kwargs) as r:
                    if r.status in (429, 500, 502, 503, 504):
                        ra = r.headers.get("Retry-After")
                        if ra:
                            try:
                                delay = float(ra)
                            except ValueError:
                                delay = backoff
                        else:
                            delay = backoff
                        await asyncio.sleep(delay)
                        backoff = min(backoff * 2, 8.0)
                        continue

                    if r.status >= 400:
                        text = await r.text()
                        raise RuntimeError(f"HTTP {r.status} for {url}: {text}")

                    # Авто-JSON если контент JSON
                    ct = r.headers.get("Content-Type", "")
                    if "application/json" in ct:
                        return await r.json()
                    return await r.read()
        raise RuntimeError(f"Failed after {self._max_retries} attempts: {url}")

    # -------- Drive --------

    async def list_files(
        self,
        q: str | None = None,
        page_size: int = 100,
        fields: str = "nextPageToken, files(id,name,mimeType,modifiedTime,owners,webViewLink)",
        spaces: str = "drive",
        corpora: str | None = None,   # например "drive"
        drive_id: str | None = None,  # для Shared Drives
        include_items_from_all_drives: bool = False,
        supports_all_drives: bool = True,
    ):
        url = f"{DRIVE_V3}/files"
        params = {
            "pageSize": page_size,
            "fields": fields,
            "spaces": spaces,
            "supportsAllDrives": str(supports_all_drives).lower(),
            "includeItemsFromAllDrives": str(include_items_from_all_drives).lower(),
        }
        if q:
            params["q"] = q
        if corpora:
            params["corpora"] = corpora
        if drive_id:
            params["driveId"] = drive_id

        results = []
        page_token = None
        while True:
            if page_token:
                params["pageToken"] = page_token
            data = await self._request("GET", url, params=params)
            results.extend(data.get("files", []))
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return results

    async def list_spreadsheets(self, **kwargs):
        # Только таблицы и не в корзине
        q = "mimeType='application/vnd.google-apps.spreadsheet' and trashed=false"
        return await self.list_files(q=q, **kwargs)

    async def get_file_metadata(self, file_id: str, fields: str = "id,name,mimeType,owners,modifiedTime,webViewLink,iconLink"):
        url = f"{DRIVE_V3}/files/{file_id}"
        params = {"fields": fields, "supportsAllDrives": "true"}
        return await self._request("GET", url, params=params)

    async def download_file(self, file_id: str) -> bytes:
        # Для бинарных файлов (не "google-apps-*")
        url = f"{DRIVE_V3}/files/{file_id}"
        params = {"alt": "media", "supportsAllDrives": "true"}
        return await self._request("GET", url, params=params)

    async def export_file(self, file_id: str, mime_type: str) -> bytes:
        # Для Google Docs/Sheets/Slides. Пример: XLSX из Sheets.
        url = f"{DRIVE_V3}/files/{file_id}/export"
        params = {"mimeType": mime_type}
        return await self._request("GET", url, params=params)

    # -------- Sheets --------

    async def sheets_get_values(
        self,
        spreadsheet_id: str,
        rng: str,
        value_render_option: str = "UNFORMATTED_VALUE",
        date_time_render_option: str = "SERIAL_NUMBER",
        major_dimension: str = "ROWS",
    ) -> dict:
        url = f"{SHEETS_V4}/spreadsheets/{spreadsheet_id}/values/{rng}"
        params = {
            "valueRenderOption": value_render_option,
            "dateTimeRenderOption": date_time_render_option,
            "majorDimension": major_dimension,
        }
        return await self._request("GET", url, params=params)

    async def sheets_get_metadata(self, spreadsheet_id: str) -> dict:
        # Только свойства листов, без тяжелых gridData
        url = f"{SHEETS_V4}/spreadsheets/{spreadsheet_id}"
        params = {"fields": "sheets(properties(sheetId,title,index,gridProperties))"}
        return await self._request("GET", url, params=params)

    async def sheets_read_whole_sheet(
        self,
        spreadsheet_id: str,
        sheet_title: str,
        max_cols: int = 50,
        max_rows: int = 1000
    ) -> list[ServiceTool]:
        # Простой способ "просмотреть содержимое": диапазон A1
        # Можно расширить до авто-детекта границ по последней непустой строке/колонке.
        last_col_letter = self._col_to_letter(max_cols)
        rng = f"'{sheet_title}'!A1:{last_col_letter}{max_rows}"
        data = await self.sheets_get_values(spreadsheet_id, rng)
        values = data.get("values", [])
        return [ServiceTool(tool_name=row[0], link=row[1]) for row in values]

    async def get_cells_pair(
        self,
        spreadsheet_id: str,
        sheet_title: str,
        column: str,
        row: int
    ) -> ServiceTool:
        right_column = self._col_to_letter(self._letter_to_col(column) + 1)
        rng = f"'{sheet_title}'!{column}{row}:{right_column}{row}"
        data = await self.sheets_get_values(spreadsheet_id, rng)
        values = data.get("values", [])
        return ServiceTool(tool_name=values[0][0], link=values[0][1])

    @staticmethod
    def _col_to_letter(n: int) -> str:
        s = ""
        while n > 0:
            n, r = divmod(n - 1, 26)
            s = chr(65 + r) + s
        return s

    @staticmethod
    def _letter_to_col(letters: str) -> int:
        n = 0
        for ch in letters.upper():
            if not ("A" <= ch <= "Z"):
                raise ValueError(f"Bad column letters: {letters!r}")
            n = n * 26 + (ord(ch) - ord("A") + 1)
        return n


API_CLIENT = GoogleApiClient(
    token_source=ServiceAccountTokenSource(SERVICE_ACCOUNT, SCOPES)
)
