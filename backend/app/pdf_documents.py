"""Bounded offline PDF rendering. Only escaped text, embedded fonts, no network or seals."""

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONTS = Path(__file__).resolve().parents[1] / "assets/fonts"
for name, filename in (("Support", "DejaVuSans.ttf"), ("SupportBold", "DejaVuSans-Bold.ttf")):
    pdfmetrics.registerFont(TTFont(name, FONTS / filename))
pdfmetrics.registerFontFamily("Support", normal="Support", bold="SupportBold")
INK, BRAND, MUTED = (
    colors.HexColor("#242830"),
    colors.HexColor("#a50f2d"),
    colors.HexColor("#536172"),
)
STYLE = ParagraphStyle(
    "body", fontName="Support", fontSize=9, leading=13, textColor=INK, spaceAfter=7
)
SMALL = ParagraphStyle("small", parent=STYLE, fontSize=7, leading=10)
HEAD = ParagraphStyle(
    "head", parent=STYLE, fontName="SupportBold", fontSize=19, leading=25, spaceAfter=14
)
RIGHT = ParagraphStyle("right", parent=SMALL, alignment=TA_RIGHT)


def p(text, style=STYLE):
    return Paragraph(escape(str(text)).replace("\n", "<br/>"), style)


def amount(value):
    from decimal import Decimal

    return f"{Decimal(value):,.2f}".replace(",", " ").replace(".", ",")


def unit_amount(value):
    from decimal import Decimal

    text = f"{Decimal(value):,.4f}".replace(",", " ").replace(".", ",")
    while text.endswith("0") and len(text.split(",")[1]) > 2:
        text = text[:-1]
    return text


def render_document(doc_id, kind, snapshot, buyer, created_at):
    target = BytesIO()
    pdf = SimpleDocTemplate(
        target,
        pagesize=(210 * mm, 297 * mm),
        leftMargin=17 * mm,
        rightMargin=17 * mm,
        topMargin=33 * mm,
        bottomMargin=24 * mm,
        title="Демонстрационный документ Softline",
        author="Локальный демонстрационный стенд",
    )
    title = "Коммерческое предложение" if kind == "proposal" else "Демонстрационный счёт"
    story = [
        p(title, HEAD),
        p("ЧЕРНОВИК - НЕ ДЛЯ ОПЛАТЫ"),
        p(f"№ {str(doc_id)[:8].upper()} от {created_at.strftime('%d.%m.%Y')}"),
        p("Кому: " + buyer["name"]),
    ]
    details = [
        label + ": " + buyer[key]
        for key, label in (("inn", "ИНН"), ("kpp", "КПП"), ("address", "Адрес"))
        if buyer.get(key)
    ]
    if details:
        story.append(p("\n".join(details)))
    story += [
        p(
            "Форма КП: ПАО «Софтлайн» (наименование из предоставленного шаблона). Фактический поставщик и его реквизиты требуют подтверждения менеджером.",
            SMALL,
        ),
        Spacer(1, 5 * mm),
    ]
    currency = snapshot["currency"]
    rows = [
        [
            p(x, SMALL)
            for x in (
                "Артикул / ID",
                "Наименование",
                "Кол-во",
                f"Цена, {currency}",
                f"Сумма, {currency}",
                "В т.ч. НДС",
            )
        ]
    ]
    for line in snapshot["lines"]:
        rows.append(
            [
                p(line["vendor_code"] or line["offer_id"], SMALL),
                p(line["name"] + "\n" + line["license_label"], SMALL),
                p(
                    str(line["quantity"])
                    + "\n"
                    + line["unit"].replace("лиц./пакет", "лиц. /\nпакет"),
                    SMALL,
                ),
                p(unit_amount(line["unit_price"]), RIGHT),
                p(amount(line["line_total"]), RIGHT),
                p("Уточняется", SMALL),
            ]
        )
    table = Table(
        rows,
        colWidths=[23 * mm, 63 * mm, 16 * mm, 25 * mm, 27 * mm, 22 * mm],
        repeatRows=1,
        splitInRow=1,
        hAlign="LEFT",
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f4edf0")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c5ccd4")),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story += [table, Spacer(1, 5 * mm)]
    totals = Table(
        [
            [p(label), p(value, RIGHT)]
            for label, value in (
                ("Исходная сумма", amount(snapshot["subtotal"]) + " " + currency),
                (
                    f"Скидка {snapshot['discount_percent']}%",
                    amount(snapshot["discount_amount"]) + " " + currency,
                ),
                ("Итого", amount(snapshot["total"]) + " " + currency),
            )
        ],
        colWidths=[125 * mm, 51 * mm],
    )
    totals.setStyle(
        TableStyle([("LINEABOVE", (0, 2), (-1, 2), 1, BRAND), ("TOPPADDING", (0, 2), (-1, 2), 10)])
    )
    story += [
        totals,
        Spacer(1, 6 * mm),
        p("Условия и ограничения", ParagraphStyle("sub", parent=STYLE, fontName="SupportBold")),
        p(
            "НДС: ставка и сумма в источнике не подтверждены. Это не означает «без НДС». Налог сверху не добавлен.",
            SMALL,
        ),
        p(
            "Условия оплаты: уточняются. Срок поставки: уточняется. Срок действия предложения: не установлен.",
            SMALL,
        ),
        p(
            "Цена проверена по активному локальному снимку каталога. Наличие, актуальность цены в магазине и применимость лицензии подтверждает менеджер. Другие скидки не суммируются.",
            SMALL,
        ),
    ]
    if kind == "invoice":
        story.append(
            p(
                "ДЕМОНСТРАЦИОННЫЙ СЧЁТ. Банковские реквизиты намеренно отсутствуют. Оплата по этому документу невозможна; реальный заказ и обязательство оплаты не создаются."
            )
        )
    else:
        story.append(
            p(
                "Черновик для обсуждения. Документ не является согласованной офертой; подпись и печать отсутствуют."
            )
        )
    story += [
        Spacer(1, 4 * mm),
        p("Источники", ParagraphStyle("sub2", parent=STYLE, fontName="SupportBold")),
        p("Версия каталога: " + snapshot["catalog_version"], SMALL),
    ]
    for line in snapshot["lines"]:
        story.append(
            p(f"ID {line['offer_id']}: {line['url'] or 'URL отсутствует в источнике'}", SMALL)
        )

    def page(canvas, document):
        canvas.saveState()
        canvas.setFillColor(BRAND)
        canvas.setFont("SupportBold", 20)
        canvas.drawString(17 * mm, 277 * mm, "softline")
        canvas.setFont("Support", 8)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(193 * mm, 279 * mm, "ЛОКАЛЬНАЯ ДЕМОНСТРАЦИЯ")
        canvas.drawRightString(193 * mm, 273 * mm, "ЧЕРНОВИК - НЕ ДЛЯ ОПЛАТЫ")
        canvas.setStrokeColor(colors.HexColor("#d7dce3"))
        canvas.line(17 * mm, 20 * mm, 193 * mm, 20 * mm)
        canvas.setFont("Support", 7)
        canvas.drawString(17 * mm, 15 * mm, "Без подписи и печати. Условия требуют согласования.")
        canvas.drawRightString(193 * mm, 15 * mm, f"Страница {document.page}")
        canvas.restoreState()

    pdf.build(story, onFirstPage=page, onLaterPages=page)
    return target.getvalue()
