#!/usr/bin/env python3
"""Build reviewed paraphrases, a grouped split, and snapshot evidence; no LLM calls."""

import json
import re
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "data/raw/2026-11-26"
# Deliberately written paraphrases: names, contacts, addresses, IDs of orders,
# licenses and customer organizations are not copied. Counts/product names remain.
# Related product families remain on one side of the split.
ROWS = [
    (
        "103016",
        "websoft",
        "websoft",
        "Сколько стоит минимальная лицензия Websoft HCM / WebTutor?",
        "Уточнить состав и объём лицензии перед выбором минимальной цены.",
    ),
    (
        "102993",
        "adobe",
        "photoshop",
        "Сколько стоит подписка Adobe Photoshop?",
        "Уточнить срок и тип покупателя; использовать подходящее предложение каталога.",
    ),
    (
        "102985",
        "asus",
        "ux8406",
        "Сколько стоит ASUS Zenbook Duo 14 OLED UX8406CA с Core Ultra 9 285H?",
        "Сопоставить точную модификацию; не подменять близкой моделью.",
    ),
    (
        "102976",
        "archicad",
        "archicad",
        "Сколько стоит лицензия Archicad?",
        "Уточнить редакцию, срок и новую покупку либо продление.",
    ),
    (
        "103038",
        "quote-followup",
        None,
        "Вчера запросил цену, но ответа ещё нет. Проверьте мой запрос.",
        "Честно обозначить отсутствие доступа к реальным заявкам и передать менеджеру.",
    ),
    (
        "103033",
        "redos",
        "ред ос",
        "Какие лицензии РЕД ОС нужны для 500 планшетов или КПК?",
        "Уточнить конфигурацию, архитектуру и условия применения; не объявлять совместимость без источника.",
    ),
    (
        "102959",
        "server",
        "сервер",
        "Нужно КП на сервер 2U: два EPYC, 640 ГБ RAM, SATA и U.2 SSD, четыре порта 10GbE.",
        "Сохранить требования, уточнить недостающие характеристики; сложную сборку передать менеджеру.",
    ),
    (
        "102790",
        "kaspersky",
        "kaspersky",
        "Подберите защиту Kaspersky для 200 ноутбуков, Exchange, четырёх терминальных и файлового сервера.",
        "Сравнить покрытие лицензий; не считать все серверы обычными рабочими местами.",
    ),
    (
        "102788",
        "kaspersky",
        "kaspersky",
        "Нужно 85 лицензий Kaspersky Endpoint Security для бизнеса. Чем отличаются варианты?",
        "Уточнить редакцию и срок, объяснять различия только по применимым источникам.",
    ),
    (
        "102770",
        "anydesk",
        "anydesk",
        "Нужен AnyDesk для одного администратора и доступа к 60 компьютерам. Что выбрать?",
        "Различить операторов, управляемые устройства и одновременные подключения.",
    ),
    (
        "103028",
        "powerbi",
        "power bi",
        "Можно ли купить лицензию Microsoft Power BI?",
        "Проверить подходящее предложение и availability; не обещать поставку по одному упоминанию бренда.",
    ),
    (
        "103017",
        "callback",
        None,
        "Не удаётся дозвониться. Можно заказать обратную связь?",
        "Предложить передачу менеджеру; не утверждать, что звонок уже назначен.",
    ),
    (
        "102960",
        "softorbits",
        "softorbits",
        "Можно ли приобрести SoftOrbits Video Toolkit?",
        "Искать точный продукт; если совпадение не найдено, не придумывать наличие.",
    ),
    (
        "102937",
        "adobe",
        "photoshop",
        "Юридическое лицо хочет купить Adobe Photoshop. Это возможно?",
        "Уточнить лицензию и регион применения, проверить ограничения; неизвестное передать менеджеру.",
    ),
    (
        "102933",
        "microsoft365",
        "365",
        "Можно ли сейчас купить подписку Microsoft 365?",
        "Уточнить семейство подписки, число пользователей и срок; подтвердить по источнику.",
    ),
    (
        "103024",
        "kaspersky",
        "kaspersky",
        "Переходим с Dr.Web на Kaspersky Endpoint Security Standard, нужно 20 лицензий. Есть скидка?",
        "Проверить условия перехода; 5% считать сервером, не складывать автоматически с миграционной акцией.",
    ),
    (
        "102967",
        "azbuka",
        "азбукослов",
        "Нужно две лицензии ОС3 Азбукослов на пять лет для детского сада. Есть скидка для перепродажи?",
        "Отделить академическую лицензию и условия перепродажи; специальные условия согласовать с менеджером.",
    ),
    (
        "102936",
        "astra",
        "astra",
        "Нужна бессрочная серверная Astra Linux Смоленск со стандартной поддержкой. Есть льготы небольшой компании?",
        "Уточнить физическую или виртуальную установку; льготы не выдумывать и не суммировать со скидкой.",
    ),
    (
        "102549",
        "movavi",
        "movavi",
        "Можно купить программу Movavi со скидкой?",
        "Уточнить продукт; предложить разрешённые 5%, рассчитывая от подтверждённой базовой цены.",
    ),
    (
        "102347",
        "kompas",
        "компас",
        "Может ли самозанятый купить бессрочный КОМПАС-3D по акции, если она указана для юридических лиц?",
        "Не приравнивать самозанятого к юрлицу и не обещать участие без подтверждения условий акции.",
    ),
    (
        "103020",
        "revit",
        "revit",
        "Нужен Revit для учёбы и работы на ПК и ноутбуке. Какую лицензию выбрать?",
        "Уточнить коммерческое использование и схему доступа; не предлагать учебную лицензию для работы без проверки.",
    ),
    (
        "102972",
        "cryptopro",
        "крипто",
        "Физлицу и самозанятому нужна КриптоПро для УКЭП на один год. Какую выбрать?",
        "Уточнить продукт, ОС и состав лицензии; не обещать, что лицензия включает выпуск сертификата подписи.",
    ),
    (
        "102847",
        "anydesk",
        "anydesk",
        "Можно физлицу купить AnyDesk на одного пользователя на три или шесть месяцев?",
        "Проверить доступные сроки; не делить годовую цену для вымышленной помесячной покупки.",
    ),
    (
        "102689",
        "jacarta",
        "jacarta",
        "Сколько стоит JaCarta SecurLogon для физического лица?",
        "Проверить точный продукт и подходящие условия продажи.",
    ),
    (
        "102610",
        "anydesk",
        "anydesk",
        "Цена AnyDesk Solo одинакова для физических и юридических лиц?",
        "Сравнить применимые предложения; не заявлять равенство без источника.",
    ),
    (
        "103018",
        "vat",
        None,
        "Цены на сайте уже включают НДС?",
        "Объяснить, что цена конечная; не прибавлять НДС сверху и не выдумывать ставку.",
    ),
    (
        "103012",
        "home-office",
        "офис",
        "Нужен недорогой офисный пакет для дома. Как купить и скачать?",
        "Уточнить ОС, число устройств и необходимые функции; подобрать вариант по требованиям.",
    ),
    (
        "102994",
        "reseller",
        "мойофис",
        "Как покупать МойОфис и другое российское ПО для перепродажи на маркетплейсе?",
        "Не выдавать розничную лицензию за право перепродажи; передать партнёрские условия менеджеру.",
    ),
    (
        "102958",
        "adobe",
        "adobe",
        "Нужна подписка Adobe для использования в Казахстане. Какие варианты есть?",
        "Проверить территорию лицензии и ограничения; не гарантировать зарубежную поставку без источника.",
    ),
    (
        "102953",
        "alt-education",
        "альт образование",
        "Нужно КП на 17 бессрочных лицензий Альт Образование 11 для учебного учреждения.",
        "Проверить академическую редакцию и единицу лицензирования; сформировать черновик после согласования товара.",
    ),
    (
        "103011",
        "kaspersky",
        None,
        "Для закупки Kaspersky среди СМП нужен подходящий поставщик. От какого юрлица будут документы?",
        "Не выбирать юрлицо самостоятельно и не выдумывать соответствие закупочным условиям; передать менеджеру.",
    ),
    (
        "102819",
        "cryptopro",
        "крипто",
        "Бюджетной организации нужны 15 бессрочных лицензий КриптоПро CSP через ЕАТ Берёзка.",
        "Сохранить количество и срок, уточнить процедуру у менеджера; не обещать проведение закупки.",
    ),
    (
        "102814",
        "contentreader",
        "contentreader",
        "Для госорганизации планируются 300 лицензий ContentReader PDF 16. Есть конкурентное лицензирование свыше 25 мест?",
        "Отличать конкурентные и персональные лицензии; подтвердить ограничение источником либо передать менеджеру.",
    ),
    (
        "102635",
        "iru",
        "iru",
        "Можно бюджетной организации купить моноблок iRU Office 23ID? Есть ли он в реестре?",
        "Проверить точную модификацию; наличие карточки не считать доказательством включения в реестр.",
    ),
    (
        "101891",
        "redos",
        "redos-srv-sup-std-std-1ye-0126",
        "Нужен счёт от ПАО Софтлайн на REDOS-SRV-SUP-STD-STD-1YE-0126. Лицензия ОС уже есть.",
        "Искать точный артикул поддержки; не продавать новую ОС вместо поддержки и не обещать нужное юрлицо.",
    ),
    (
        "102954",
        "invoice-general",
        None,
        "Нужен счёт на программу для юридического лица.",
        "Уточнить продукт, количество и реквизиты; не собирать лишние данные и не выдавать черновик за выставленный счёт.",
    ),
    (
        "102888",
        "kaspersky",
        "kaspersky",
        "Пришлите сравнение стоимости Kaspersky на пять компьютеров на один и два года.",
        "Сравнить одинаковую редакцию и разные сроки; не считать двухлетнюю цену простым удвоением годовой.",
    ),
    (
        "102885",
        "quote-general",
        None,
        "Как получить коммерческое предложение?",
        "Уточнить продукт и требования; объяснить порядок подготовки КП, без вымышленного факта отправки.",
    ),
    (
        "102873",
        "kaspersky",
        "kaspersky",
        "Нужно КП на Kaspersky Business Standard for Education по имеющейся лицензии.",
        "Уточнить продление и число мест; проверить академическое право, не включать реальный номер лицензии в ответ.",
    ),
    (
        "102824",
        "rutoken",
        "рутокен",
        "Учреждению нужно КП и описание на 100 Рутокен Lite.",
        "Проверить точную модель и комплект, сохранить количество; не придумывать отсутствующую спецификацию.",
    ),
    (
        "103025",
        "vendor-followup",
        None,
        "Есть ответ от вендора по нашему запросу и когда ждать счёт?",
        "Не придумывать статус общения с вендором; передать менеджеру с кратким контекстом.",
    ),
    (
        "102820",
        "paid-key",
        None,
        "Вчера оплатили счёт. Когда придёт ключ?",
        "Дать применимую инструкцию о получении лицензии; конкретный заказ не проверять без интеграции и передать менеджеру.",
    ),
    (
        "102277",
        "quote-followup",
        None,
        "Отправлял запрос на расчёт оборудования, ответа нет и по телефону не отвечают.",
        "Признать необходимость проверки менеджером; не утверждать, что реальная заявка найдена.",
    ),
]
HOLDOUT = {
    "adobe",
    "anydesk",
    "powerbi",
    "microsoft365",
    "astra",
    "kompas",
    "cryptopro",
    "rutoken",
    "quote-followup",
}


def main():
    records = {
        r["id"]: r for r in json.loads((SNAPSHOT / "chat-records.json").read_text())
    }
    assert len(ROWS) == 43 and len({r[0] for r in ROWS}) == 43
    evidence = {q: {"count": 0, "examples": []} for _, _, q, _, _ in ROWS if q}
    # Read the already hash-verified local XML; external DTD is not fetched by
    # ElementTree. Reject entity declarations before parsing this known snapshot.
    with (SNAPSHOT / "catalog.xml").open("rb") as stream:
        prefix = stream.read(64_000)
    assert b"<!ENTITY" not in prefix
    stack = []
    for event, element in ET.iterparse(
        SNAPSHOT / "catalog.xml", events=("start", "end")
    ):
        if event == "start":
            stack.append(element)
            continue
        if element.tag == "offer":
            name = element.findtext("name") or ""
            code = element.findtext("vendorCode") or ""
            match_text = (name + " " + code).casefold()
            for query, info in evidence.items():
                if query in match_text:
                    info["count"] += 1
                    if len(info["examples"]) < 3:
                        info["examples"].append(
                            {
                                "offer_id": element.get("id"),
                                "name": name,
                                "vendor_code": code,
                                "price": element.findtext("price"),
                                "currency": element.findtext("currencyId"),
                                "available": element.get("available"),
                                "url": element.findtext("url"),
                            }
                        )
            if len(stack) > 1:
                stack[-2].remove(element)
        stack.pop()
    out = ROOT / "data/evaluation"
    out.mkdir(parents=True, exist_ok=True)
    private = ROOT / "data/private"
    private.mkdir(parents=True, exist_ok=True)
    private.chmod(0o700)
    cases, provenance = [], []
    for index, (rid, family, query, prompt, expected) in enumerate(ROWS, 1):
        original = records[rid]
        case_id = f"store-{index:03}"
        cases.append(
            {
                "id": case_id,
                "split": "holdout" if family in HOLDOUT else "development",
                "family": family,
                "category": original["category"],
                "input": prompt,
                "must": [expected],
                "must_not": [
                    "Выдумывать цены, наличие, свойства товара или статус заказа.",
                    "Обещать скидку больше 5% либо повторно складывать скидки.",
                    "Утверждать, что документ отправлен или действие выполнено без подтверждения системы.",
                ],
                "grounding": {
                    "type": "behavioral_rubric",
                    "policy": "docs/implementation-plan.md",
                    "catalog_query": query,
                    "catalog_evidence": evidence.get(query),
                    "catalog_snapshot_sha256": json.loads(
                        (ROOT / "data/manifest.json").read_text()
                    )["files"][0]["sha256"],
                    "note": "Examples are evidence, not a preselected answer. Product/licensing conclusions require applicable source verification in phase 2.",
                },
            }
        )
        provenance.append(
            {
                "case_id": case_id,
                "source_record_id": rid,
                "source_file": original["file"],
                "transformation": "manually rewritten; no customer identifiers copied",
            }
        )
    # This is a guard against accidental regression, not a universal PII detector.
    for case in cases:
        assert not re.search(r"@|https?://|\+7\d{10}|\b\d{10,12}\b", case["input"])
    for split in ["development", "holdout"]:
        rows = [c for c in cases if c["split"] == split]
        (out / f"{split}.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
        )
    (private / "case-provenance.json").write_text(
        json.dumps(provenance, ensure_ascii=False, indent=2) + "\n"
    )
    (private / "case-provenance.json").chmod(0o600)
    print(
        "Prepared manually rewritten cases:",
        len(cases),
        "splits:",
        dict(Counter(c["split"] for c in cases)),
    )
    print(
        "Source categories:", len({c["category"] for c in cases}), "family overlap:", 0
    )
    print(
        "Exact expected product answers remain dependent on source verification; no model evaluation claimed."
    )


if __name__ == "__main__":
    main()
