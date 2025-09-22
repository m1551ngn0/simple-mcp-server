from datetime import datetime
from zoneinfo import ZoneInfo

from mcp.server import FastMCP

from .models import CONFIG, ServiceTool
from .api import API_CLIENT

mcp = FastMCP(
    name='Google Drive MCP',
    debug=True,
    host=CONFIG.MCP_HOST,
    port=CONFIG.MCP_PORT
)


@mcp.tool(title='Get current time')
def get_current_time() -> dict[str, str]:
    tz = ZoneInfo('UTC')
    return {"utc_now": datetime.now(tz).strftime('%Y-%m-%dT%H:%M:%S%Z')}


@mcp.tool(title='List available spreadsheets')
async def list_spreadsheets() -> list:
    """Получить список доступных таблиц в Google Drive."""
    return await API_CLIENT.list_spreadsheets()


@mcp.tool(title='Get spreadsheet metadata')
async def get_spreadsheet_metadata(file_id: str) -> dict:
    """Получить metadata конкретной таблицы в Google Drive."""
    return await API_CLIENT.sheets_get_metadata(file_id)


@mcp.tool(title='Read sheet')
async def read_sheet(
    file_id: str,
    sheet_title: str
) -> dict[str, list[ServiceTool]]:
    """Получить значения из определенного листа таблицы Google Drive."""
    values = await API_CLIENT.sheets_read_whole_sheet(
        spreadsheet_id=file_id,
        sheet_title=sheet_title,
        max_cols=26,
        max_rows=50
    )
    return {"values": values}


@mcp.tool(title='Get tool by cell')
async def get_tool_from_cell(column: str, row: int) -> ServiceTool:
    """Получить инструмент из определенной ячейки."""
    spreadsheets = await API_CLIENT.list_spreadsheets()
    return await API_CLIENT.get_cells_pair(
        spreadsheet_id=spreadsheets[0]['id'],
        sheet_title="Лист1",
        column=column,
        row=row
    )


@mcp.tool(title='Get service tools')
async def get_service_tools() -> dict[str, list[ServiceTool]]:
    """Получить список доступных инструментов веб-сервиса."""
    spreadsheets = await API_CLIENT.list_spreadsheets()
    values = await API_CLIENT.sheets_read_whole_sheet(
        spreadsheet_id=spreadsheets[0]['id'],
        sheet_title="Лист1",
        max_cols=26,
        max_rows=50
    )
    return {"service_tools": values}

if __name__ == "__main__":
    try:
        mcp.run(CONFIG.MCP_TRANSPORT)
    except Exception as exc:
        print(f'Error! MCP server throws: {exc}')
