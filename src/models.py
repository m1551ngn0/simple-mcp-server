import json
from pathlib import Path

from pydantic_settings import BaseSettings
from pydantic import BaseModel


def json_config_settings_source() -> dict:
    path = Path(__file__).parent.parent / 'service-account.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    return {}


class ServiceTool(BaseModel):
    tool_name: str
    link: str


class ServiceConfig(BaseSettings):
    MCP_PORT: int
    MCP_HOST: str = '0.0.0.0'
    MCP_TRANSPORT: str = 'streamable-http'

    class Config:
        env_file = '.env'


class ServiceAccountKey(BaseSettings):
    type: str
    project_id: str
    private_key_id: str
    private_key: str
    client_email: str
    client_id: str
    auth_uri: str
    token_uri: str
    auth_provider_x509_cert_url: str
    client_x509_cert_url: str
    universe_domain: str

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls,
        init_settings,
        env_settings,
        dotenv_settings,
        file_secret_settings
    ):
        # Добавляем наш custom source (json) — будет высшим приоритетом:
        return (
            json_config_settings_source,
            env_settings,
            dotenv_settings,
            file_secret_settings,
            init_settings,
        )


CONFIG = ServiceConfig()
SERVICE_ACCOUNT = ServiceAccountKey()
