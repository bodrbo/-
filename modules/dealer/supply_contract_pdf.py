"""Printable boat supply contract and the handover act attached to it."""

import io
from decimal import Decimal
from xml.sax.saxutils import escape

from .supply_contract import BOAT_FIELDS, display_date, money


BLANK = "________________________"


def build_pdf(data, values, register_fonts, requisites, amount_words):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        CondPageBreak, LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, TableStyle,
    )

    register_fonts()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=19 * mm, rightMargin=19 * mm, topMargin=17 * mm,
        bottomMargin=17 * mm, title=data["title"], author="ООО «Бодрый Боцман»",
    )
    width = 171
    ink = colors.HexColor("#172737")
    navy = colors.HexColor("#1F496C")
    body = ParagraphStyle("supply-body", fontName="OpenSans", fontSize=9, leading=12,
                          textColor=ink, spaceAfter=5, splitLongWords=True)
    title = ParagraphStyle("supply-title", parent=body, fontName="OpenSans-Bold", alignment=TA_CENTER,
                           fontSize=14, leading=18, spaceAfter=8)
    heading = ParagraphStyle("supply-heading", parent=body, fontName="OpenSans-Bold",
                             fontSize=10.5, leading=14, spaceBefore=8, keepWithNext=True)
    cell = ParagraphStyle("supply-cell", parent=body, spaceAfter=0)
    table_header = ParagraphStyle("supply-table-header", parent=cell, textColor=colors.white,
                                  fontName="OpenSans-Bold")

    def p(value, style=body):
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)

    def table(headers, rows, widths):
        contents = [[p(value, table_header) for value in headers]]
        contents.extend([p(value, cell) for value in row] for row in rows)
        grid = LongTable(contents, colWidths=[w * mm for w in widths], repeatRows=1, splitInRow=1, hAlign="LEFT")
        grid.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), navy),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#EDF3F7")]),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CAD6DF")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        return [grid, Spacer(1, 3 * mm)]

    def value(key):
        return values.get(key) or BLANK

    def page(canvas, _doc):
        canvas.saveState()
        canvas.setFont("OpenSans", 8)
        canvas.setFillColor(colors.HexColor("#525D67"))
        canvas.drawRightString(A4[0] - 19 * mm, A4[1] - 10 * mm,
                               "ООО «Бодрый Боцман»  |  Договор поставки")
        canvas.drawRightString(A4[0] - 19 * mm, 10 * mm, f"Страница {canvas.getPageNumber()}")
        canvas.restoreState()

    date = display_date(values["contract_date"])
    ref = f"№ {values['number']} от {date}"
    buyer = values["customer_name"]
    company = dict(requisites)
    passport = (
        f"паспорт {value('passport_series')} № {value('passport_number')}, "
        f"выдан {value('passport_issued_by')} {display_date(values.get('passport_issue_date')) or BLANK}, "
        f"код подразделения {value('passport_code')}"
    )
    delivery = []
    for stop in data["deliveries"]:
        prefix = stop["prefix"]
        origin = values.get(prefix + "origin")
        route = f"{origin} - {stop['destination']}" if origin else stop["destination"]
        delivery.append((route, value(prefix + "address"), money(stop["amount"])))
    handover = ", ".join(dict.fromkeys(stop["destination"] for stop in data["deliveries"])) or value("pickup_place")
    flow = [
        p(data["title"], title),
        p(f"Договор {ref}\nМесто заключения: {values['signing_place']}\nМесто передачи: {handover}"),
        p(f"{company['Полное наименование']}, ОГРН {company['ОГРН']}, ИНН {company['ИНН / КПП'].split(' / ')[0]}, "
          "в лице генерального директора Жмаева Даниила Евгеньевича, действующего "
          f"на основании устава, далее Поставщик, и {buyer}, {passport}, далее Покупатель, "
          "совместно именуемые Стороны, заключили настоящий договор."),
    ]

    def section(name, *paragraphs):
        flow.append(p(name, heading))
        flow.extend(p(paragraph) for paragraph in paragraphs)

    section("1. Предмет договора",
            "1.1. Поставщик обязуется передать Покупателю новую лодку или лодки, согласованную "
            "комплектацию и иное имущество по спецификации, а Покупатель обязуется оплатить "
            "и принять товар. Порядок передачи определён в разделе 3.",
            "1.2. Модели, характеристики и комплектация товара указаны в спецификации.")
    for boat in data["boats"]:
        prefix = boat["prefix"]
        flow.append(p(f"{boat['model']} · {boat['quantity']:g} шт.", heading))
        specs = [(label, value(prefix + key)) for key, label, *_ in BOAT_FIELDS
                 if key not in ("hin", "specifications")]
        specs.append(("HIN или заводской номер", values.get(prefix + "hin") or "Указывается в акте"))
        for line in values.get(prefix + "specifications", "").splitlines():
            if line.strip():
                label, sep, detail = line.partition(":")
                specs.append((label.strip(), detail.strip()) if sep else ("Характеристика", line))
        specs.append(("Доп. опции", "\n".join(boat["options"]) or "По заказу не предусмотрены"))
        flow.extend(table(("Параметр", "Согласованное значение"), specs, (62, width - 62)))
    if data["motors"]:
        flow.extend(table(("Мотор", "Количество", "Серийный номер"), [
            (m["name"], f"{m['quantity']:g}", m["serial"] or "Указывается в акте") for m in data["motors"]
        ], (90, 26, 55)))
    flow.extend([
        p("1.3. Модель, согласованные характеристики и состав комплектации изменяются по письменному соглашению Сторон."),
        p("1.4. Товар передаётся новым, свободным от прав и притязаний третьих лиц."),
    ])

    section("2. Цена и порядок оплаты",
            f"2.1. Общая цена договора составляет {money(data['total'])} ({amount_words(data['total'])}).")
    totals = [(line["name"] + (f" ({line['parent']})" if line["parent"] else ""), f"{line['quantity']:g}",
               money(line["price"]), money(line["amount"])) for line in data["prices"]]
    discount = Decimal(str(data["subtotal"])) - Decimal(str(data["total"]))
    totals.append(("Сумма позиций", "", "", money(data["subtotal"])))
    if discount > 0:
        totals.append(("Скидка на весь заказ", "", "", "−" + money(discount)))
    totals.append(("Итого по договору", "", "", money(data["total"])))
    flow.extend(table(("Наименование", "Кол-во", "Цена за ед.", "Сумма"), totals, (83, 16, 36, 36)))
    flow.extend([
        p("2.2. " + values["payment"]),
        p("2.3. Цена включает перечисленные в спецификации расходы. Дополнительные товары, работы "
          "и изменение цены согласуются Сторонами письменно."),
        p("2.4. Оплата считается внесённой в день поступления средств Поставщику. "
          "Поставщик передаёт Покупателю предусмотренные платёжные документы."),
    ])

    section("3. Срок и порядок передачи", "3.1. Срок передачи товара: " + values["term"])
    if delivery:
        flow.append(p("3.2. Поставщик организует доставку. Стоимость, указанная ниже, включена в цену договора."))
        flow.extend(table(("Направление", "Адрес передачи", "Стоимость доставки"), delivery, (68, 65, 38)))
        flow.append(p("3.3. Покупатель сообщает точный адрес и условия подъезда не позднее чем за пять "
                      "календарных дней до предполагаемой даты доставки. Поставщик уведомляет о дате "
                      "и времени прибытия не позднее чем за два рабочих дня."))
    else:
        flow.extend([p(f"3.2. Передача товара осуществляется в согласованном месте: {handover}."),
                     p("3.3. Поставщик уведомляет Покупателя о готовности товара к передаче.")])
    flow.extend([
        p("3.4. Право собственности и риск случайной гибели или повреждения переходят к Покупателю "
          "при фактической передаче товара и подписании акта приёма-передачи."),
        p("3.5. Досрочная передача допускается с согласия Покупателя. Стороны фиксируют "
          "подтверждённую задержку, если передача не состоялась из-за отсутствия Покупателя, "
          "несообщения адреса или невозможности подъезда к месту разгрузки."),
    ])
    section("4. Передача и приёмка",
            "4.1. Передача оформляется актом приёма-передачи по форме Приложения № 1. В акте "
            "фиксируются идентификационный номер, комплектность, состояние, документы и замечания.",
            "4.2. Покупатель проверяет модель, характеристики, видимые повреждения, комплектность "
            "и работу согласованного оборудования в пределах, доступных при передаче.",
            "4.3. Несоответствия и видимые недостатки указываются в акте. Подписание акта без замечаний "
            "не ограничивает права Покупателя в отношении скрытых недостатков.",
            "4.4. Поставщик передаёт документы изготовителя, инструкции, гарантийные документы, "
            "документы о продаже и документы, необходимые для регистрации, если она требуется.")
    section("5. Качество и гарантия",
            "5.1. Качество товара, комплектующих и согласованных работ должно соответствовать "
            "договору, требованиям безопасности и документации изготовителя.",
            "5.2. Гарантия изготовителя определяется его документами. Поставщик отвечает "
            "за согласованные работы в пределах и сроки, установленные законом и договором.",
            "5.3. Права Покупателя при обнаружении недостатков определяются законодательством "
            "о защите прав потребителей. Условия о гарантии изготовителя этих прав не ограничивают.",
            "5.4. Покупатель соблюдает правила эксплуатации и ограничения изготовителя.")
    section("6. Права и обязанности Сторон",
            "6.1. Поставщик формирует заказ, обеспечивает сохранность товара до передачи, выполняет "
            "согласованные работы и уведомляет Покупателя о готовности товара.",
            "6.2. Поставщик вправе привлекать изготовителя, перевозчика и иных исполнителей, сохраняя "
            "ответственность перед Покупателем за исполнение договора.",
            "6.3. Покупатель оплачивает товар, предоставляет необходимые для передачи контактные "
            "данные, осматривает и принимает товар, соответствующий договору.",
            "6.4. Покупатель вправе получать сведения о ходе заказа, товаре и предполагаемой дате передачи.")
    section("7. Ответственность и изменение заказа",
            "7.1. Ответственность за нарушение срока передачи предварительно оплаченного товара "
            "и требования Покупателя определяются законодательством о защите прав потребителей.",
            "7.2. За нарушение иных обязательств Стороны отвечают в соответствии с законодательством РФ.",
            "7.3. Изменение товара, состава заказа, цены, срока или места передачи фиксируется "
            "письменно, в том числе сообщением, позволяющим установить отправителя и содержание соглашения.",
            "7.4. Сторона уведомляет другую Сторону об обстоятельствах непреодолимой силы, "
            "препятствующих исполнению, и предоставляет подтверждающие документы.")
    section("8. Персональные данные и сообщения",
            "8.1. Поставщик обрабатывает персональные данные Покупателя в объёме, необходимом "
            "для заключения и исполнения договора, учёта и гарантийных обязательств.",
            "8.2. Сообщения направляются по указанным в разделе 10 контактам. Стороны сообщают "
            "об изменении реквизитов в течение трёх рабочих дней.")
    section("9. Разрешение споров и заключительные положения",
            "9.1. Стороны стремятся решить разногласия путём переговоров и письменной претензии. "
            "Требования потребителя рассматриваются в сроки, предусмотренные законом.",
            "9.2. Покупатель вправе обратиться в суд по правилам подсудности, предусмотренным для потребителя.",
            "9.3. Договор вступает в силу при подписании и действует до полного исполнения обязательств. "
            "Приложение № 1 является его неотъемлемой частью.",
            "9.4. Договор составлен в двух экземплярах равной юридической силы, по одному для каждой стороны.")

    seller_details = "\n".join(f"{label}: {detail}" for label, detail in requisites) + "\nЭл. почта: info@bodrbo.ru"
    buyer_details = (
        f"{buyer}\nДата рождения: {display_date(values.get('birth_date')) or BLANK}\n"
        f"Место рождения: {value('birth_place')}\n{passport}\nАдрес: {value('customer_address')}\n"
        f"Телефон: {value('phone')}\nЭл. почта: {value('email')}"
    )
    flow.extend([CondPageBreak(50 * mm), p("10. Реквизиты и подписи", heading)])
    flow.extend(table(("Поставщик", "Покупатель"), (
        (seller_details + "\n\n____________ / Д. Е. Жмаев", buyer_details + f"\n\n____________ / {buyer}"),
    ), (85.5, 85.5)))

    flow.extend([PageBreak(), p(f"Приложение № 1 к договору {ref}"),
                 p(f"Акт приёма-передачи. {data['models']}", title),
                 p(f"Место передачи: {handover}\nДата ____________   Время ____________   Адрес {BLANK}")])
    section("1. Товар и его состояние",
            f"Поставщик передал, а {buyer} принял товар и согласованную комплектацию.")
    act_rows = []
    for boat in data["boats"]:
        prefix = boat["prefix"]
        info = [values[prefix + key] for key in ("material", "thickness", "length", "width", "hull_config", "colour")
                if values.get(prefix + key)]
        act_rows.append((boat["model"], f"{boat['quantity']:g}", values.get(prefix + "hin") or BLANK,
                         ", ".join(info) or BLANK))
    for motor in data["motors"]:
        act_rows.append((motor["name"], f"{motor['quantity']:g}", motor["serial"] or BLANK, BLANK))
    flow.extend(table(("Модель", "Кол-во", "HIN / номер", "Характеристики"), act_rows, (52, 16, 40, 63)))
    section("2. Комплектность")
    components = [(f"Лодка {boat['model']}", f"{boat['quantity']:g}", "") for boat in data["boats"]]
    components.extend(
        (f"{option} ({boat['model']})", f"{boat['quantity']:g}", "")
        for boat in data["boats"] for option in boat["options"]
    )
    components.extend((m["name"], f"{m['quantity']:g}", "") for m in data["motors"])
    flow.extend(table(("Позиция", "Кол-во", "Передано / замечания"), components, (105, 16, 50)))
    flow.extend([
        p("3. Переданные документы: " + BLANK),
        p("4. Внешнее состояние и проверка установленного оборудования: " + BLANK),
        p("5. Замечания Покупателя: " + BLANK),
        p("6. Срок устранения согласованных замечаний: " + BLANK),
        p("7. Подписание акта не ограничивает права Покупателя в отношении скрытых недостатков."),
    ])
    flow.extend(table(("Товар передал Поставщик", "Товар принял Покупатель"), (
        ("ООО «Бодрый Боцман»\n____________ / Д. Е. Жмаев", f"{buyer}\n____________"),
    ), (85.5, 85.5)))
    doc.build(flow, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()
