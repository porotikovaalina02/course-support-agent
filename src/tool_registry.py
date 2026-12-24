from src import tools
from src.database import DB_PATH

def describe(name, description, parameter=None):
    properties = {}
    if parameter == "order_id":
        properties["order_id"] = {"type": "string", "description": "Номер заказа из сообщения клиента, например A-102."}
    elif parameter == "query":
        properties["query"] = {"type": "string", "description": "Вопрос покупателя с названием курса, если оно указано."}
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(properties),
                "additionalProperties": False
            }
        }
    }

TOOLS = [
    describe("get_order", "Узнать статус, сумму и прогресс по одному заказу.", "order_id"),
    describe("list_orders", "Показать заказы текущего покупателя. Почту подставит приложение."),
    describe("check_refund", "Узнать, возможен ли возврат, и проверить сумму.", "order_id"),
    describe("refund_order", "Подготовить возврат по просьбе покупателя. Требует отдельного подтверждения.", "order_id"),
    describe("issue_certificate", "Проверить возможность выдачи сертификата и запросить подтверждение.", "order_id"),
    describe("search_documents", "Найти правила магазина или описание курса. Проверь, есть ли в тексте ответ.", "query")
]

PARAMETERS = {
    tool["function"]["name"]: tool["function"]["parameters"]["required"]
    for tool in TOOLS
}

ORDER_TOOLS = {
    "get_order": tools.get_order,
    "check_refund": tools.check_refund,
    "refund_order": tools.refund_order,
    "issue_certificate": tools.issue_certificate
}

def execute_tool(name: str, arguments: dict, *, email: str | None = None, db_path=DB_PATH) -> dict:
    """arguments приходит от модели. email и db_path передаёт только приложение."""
    if not isinstance(name, str) or name not in PARAMETERS:
        return {"action": "unknown_tool"}
    if not isinstance(arguments, dict) or set(arguments) != set(PARAMETERS[name]):
        return {"action": "invalid_arguments"}
    if any(not isinstance(value, str) or not value.strip() for value in arguments.values()):
        return {"action": "invalid_arguments"}
    if name == "search_documents":
        return tools.search_documents(arguments["query"])
    if name == "list_orders":
        return tools.list_orders(email=email, db_path=db_path)
    order_id = arguments["order_id"].strip().upper()
    return ORDER_TOOLS[name](order_id, email=email, db_path=db_path)
