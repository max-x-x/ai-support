"""Generate the plugin contract from server validators. No model/network calls."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.agent_tools import INPUTS

DESCRIPTIONS = {
    "support_catalog_search": "Найти реальные предложения по короткому названию/артикулу. Возвращает до 5 точных вариантов и ref. Редакции не подменяются.",
    "support_product": "Получить параметры конкретного offer ID из текущего каталога и ref. Неизвестные значения не выдумывать.",
    "support_knowledge_search": "Найти инструкции указанного продукта: store по умолчанию, lk только для ЛК, id только для Softline ID. Не проверяет реальный заказ.",
    "support_remember": "Сохранить буквальные требования клиента с точной цитатой и seq. value должен присутствовать в evidence_text, а цитата — в сообщении клиента.",
    "support_quote": "Предварительный расчёт только просмотренных в этом ходе offer ID. quantity — число лицензий/пакетов, НЕ пользователей в пакете. Для quantity>1 нужен seq явного подтверждения количества лицензий. discount=true даёт ровно 5%, только если клиент запросил скидку; сервер считает Decimal. Возвращает quote_id; не переписывай цены/итог текстом.",
    "support_handoff": "Немедленно передать разговор менеджеру с краткой причиной. После успеха сервер сам уведомляет клиента, дальнейший ответ ИИ не публикуется.",
}


def expand(value, definitions):
    if isinstance(value, dict):
        if "$ref" in value:
            return expand(definitions[value["$ref"].split("/")[-1]], definitions)
        return {
            k: expand(v, definitions)
            for k, v in value.items()
            if k not in ("$defs", "title")
        }
    if isinstance(value, list):
        return [expand(v, definitions) for v in value]
    return value


specs = []
for name, model in INPUTS.items():
    schema = model.model_json_schema()
    specs.append(
        {
            "name": name,
            "label": name,
            "description": DESCRIPTIONS[name],
            "parameters": expand(schema, schema.get("$defs", {})),
        }
    )
path = ROOT / "infra/agent/plugin/tools.json"
path.write_text(json.dumps(specs, ensure_ascii=False, indent=2) + "\n")
print("Exported", len(specs), "tool contracts")
