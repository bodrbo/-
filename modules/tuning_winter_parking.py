"""Private order contract data, local ship-ticket extraction and PDF rendering."""

import datetime as dt
import io
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape


LOCATION = ('Ленинградская область, Ломоносовский район, Низинское сельское поселение, '
            'производственно-административная зона Порзолово, 7')
EXECUTOR = ('Общество с ограниченной ответственностью «Бодрый Боцман», ИНН 7843019417, '
            'именуемое в дальнейшем «Исполнитель», в лице генерального директора '
            'Жмаева Даниила Евгеньевича, действующего на основании устава Исполнителя')
GROUPS = (
    ('Договор и период стоянки', (
        ('number', 'Номер договора', 'text', True), ('contract_date', 'Дата договора', 'date', True),
        ('start_date', 'Начало стоянки', 'date', True), ('end_date', 'Окончание стоянки', 'date', True),
        ('place', 'Ангар и место', 'text', True), ('amount', 'Стоимость за весь период, ₽', 'text', True),
        ('payment', 'Порядок оплаты', 'text', True))),
    ('Заказчик', (
        ('customer_name', 'ФИО заказчика полностью', 'text', True),
        ('passport_series', 'Серия паспорта', 'text', True), ('passport_number', 'Номер паспорта', 'text', True),
        ('passport_issued_by', 'Кем выдан паспорт', 'text', True),
        ('passport_issue_date', 'Дата выдачи паспорта', 'date', True),
        ('passport_code', 'Код подразделения', 'text', True),
        ('customer_address', 'Адрес регистрации', 'text', True),
        ('phone', 'Телефон', 'text', True), ('email', 'Электронная почта', 'email', False))),
    ('Сведения о лодке', (
        ('boat_name', 'Наименование судна', 'text', True), ('boat_model', 'Тип, марка и модель', 'text', True),
        ('hull_number', 'Идентификационный номер корпуса (HIN)', 'text', True),
        ('registration_number', 'Регистрационный бортовой номер', 'text', True),
        ('year', 'Год постройки', 'text', True), ('material', 'Материал корпуса', 'text', True),
        ('length', 'Длина, м', 'text', True), ('width', 'Ширина, м', 'text', True),
        ('engine', 'Двигатель: марка, модель и номер', 'text', True))),
    ('Акт размещения', (
        ('condition', 'Общее состояние', 'text', True), ('defects', 'Видимые повреждения и дефекты', 'text', True),
        ('supports', 'Способ установки и опоры', 'text', True), ('fuel', 'Количество топлива', 'text', True),
        ('battery', 'Аккумуляторные батареи', 'text', True), ('cover', 'Защитный тент или чехол, состояние', 'text', True))),
)
FIELDS = {key: (label, kind, required) for _, fields in GROUPS for key, label, kind, required in fields}
BOAT_FIELDS = {'boat_name', 'boat_model', 'hull_number', 'registration_number', 'year', 'material', 'length', 'width', 'engine'}
LABELS = {
    'boat_name': ('наименование судна', 'название судна'),
    'boat_model': ('тип, марка и модель', 'марка и модель судна', 'марка и модель', 'модель судна', 'модель лодки'),
    'hull_number': ('идентификационный номер корпуса', 'идентификационный номер', 'заводской номер корпуса', 'hin'),
    'registration_number': ('регистрационный бортовой номер', 'регистрационный номер', 'бортовой номер'),
    'year': ('год постройки', 'год выпуска'), 'material': ('материал корпуса',),
    'length': ('наибольшая длина', 'длина корпуса', 'длина, м', 'длина'),
    'width': ('наибольшая ширина', 'ширина корпуса', 'ширина, м', 'ширина'),
    'engine': ('двигатель марка модель номер', 'двигатель: марка, модель и номер', 'двигатель'),
}


def parse_ticket_text(text):
    """Only labelled, unambiguous fields. Never treat a registration as a HIN."""
    lines = [re.sub(r'\s+', ' ', x).strip() for x in text.splitlines() if x.strip()]
    found = {key: set() for key in LABELS}
    all_labels = tuple(s for aliases in LABELS.values() for s in aliases)
    for i, line in enumerate(lines):
        for key, aliases in LABELS.items():
            for label in sorted(aliases, key=len, reverse=True):
                match = re.match(re.escape(label) + r'\s*(?:[:：|–—-]\s*|$)(.*)$', line, re.I)
                if not match:
                    continue
                value = match.group(1).strip()
                if not value and i + 1 < len(lines):
                    value = lines[i + 1]
                if value and not any(value.casefold().startswith(s) for s in all_labels):
                    if not re.fullmatch(r'[_\s.\-]+', value):
                        found[key].add(value[:1000])
                break
    registrations = set(re.findall(r'(?<!\w)[А-ЯA-Z]{2}\s*\d{4}\s*RUS\s*\d{2,3}(?!\d)', text, re.I))
    if not found['registration_number'] and len(registrations) == 1:
        found['registration_number'] = {re.sub(r'\s+', '', registrations.pop()).upper()}
    values = {k: next(iter(v)) for k, v in found.items() if len(v) == 1}
    if 'hull_number' in values and re.fullmatch(r'[А-ЯA-Z]{2}\s*\d{4}\s*RUS\s*\d{2,3}', values['hull_number'], re.I):
        values.setdefault('registration_number', values.pop('hull_number'))
    for key in ('length', 'width'):
        if key in values:
            m = re.fullmatch(r'(\d+(?:[.,]\d+)?)\s*(?:м|m)?', values[key], re.I)
            if m:
                values[key] = m.group(1).replace(',', '.')
            else:
                del values[key]
    if 'year' in values and not re.fullmatch(r'(?:19|20)\d{2}', values['year']):
        del values['year']
    return values


def _ocr(image_bytes):
    """Local OCR only; never upload private ship tickets to an external API."""
    executable = shutil.which('tesseract')
    if not executable:
        raise ValueError('Для чтения сканов требуется локальное распознавание Tesseract с языками rus и eng. Заполните недостающие поля вручную.')
    with tempfile.TemporaryDirectory(prefix='ship-ticket-') as directory:
        image = Path(directory) / 'page.png'
        image.write_bytes(image_bytes)
        result = subprocess.run([executable, str(image), 'stdout', '-l', 'rus+eng'],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=True)
        return result.stdout.decode('utf-8', errors='replace')


def extract_ticket_text(path):
    path = Path(path)
    if path.stat().st_size > 30 * 1024 * 1024:
        raise ValueError('Судовой билет больше 30 МБ. Заполните сведения вручную.')
    if path.suffix.lower() == '.docx':
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo('word/document.xml')
            if info.file_size > 5 * 1024 * 1024:
                raise ValueError('Слишком большой текст судового билета.')
            xml = ElementTree.fromstring(archive.read(info))
        ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
        return '\n'.join(''.join(p.itertext()) for p in xml.findall('.//w:p', ns))
    if path.suffix.lower() == '.doc':
        raise ValueError('Для автоматического чтения сохраните судовой билет как PDF или DOCX либо заполните поля вручную.')
    if path.suffix.lower() not in {'.pdf'}:
        from PIL import Image
        with Image.open(path) as image:
            if image.width * image.height > 25_000_000:
                raise ValueError('Слишком большое изображение судового билета. Заполните сведения вручную.')
            output = io.BytesIO()
            image.convert('RGB').save(output, format='PNG')
            return _ocr(output.getvalue())
    import fitz
    with fitz.open(str(path)) as document:
        if document.needs_pass:
            raise ValueError('Судовой билет защищён паролем. Заполните поля вручную.')
        if len(document) > 12:
            raise ValueError('В судовом билете больше 12 страниц. Заполните поля вручную.')
        texts = []
        for page in document:
            text = page.get_text()
            if len(text.strip()) < 30:
                if page.rect.width * page.rect.height > 10_000_000:
                    raise ValueError('Слишком большая страница судового билета. Заполните сведения вручную.')
                text = _ocr(page.get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes('png'))
            texts.append(text)
        return '\n'.join(texts)


def prefill(order, profile, client, motors, tickets, tickets_dir, ticket_texts=None):
    order, profile, client = dict(order), dict(profile or {}), dict(client or {})
    today = dt.date.today().isoformat()
    values = {k: '' for k in FIELDS}
    values.update(number=f"ЗС-{order['id']}", contract_date=today,
                  customer_name=client.get('client_name') or order.get('client_name', ''),
                  phone=client.get('phone') or order.get('phone', ''), email=client.get('email', ''),
                  boat_model=order.get('boat_model', ''), registration_number=order.get('boat_registration_number', ''),
                  amount=str(order.get('total') or ''), payment='Ежемесячно равными долями.')
    sources = {k: 'Из заказа / карточки клиента' for k in values if values[k] and k in {'customer_name', 'phone', 'email', 'boat_model', 'registration_number', 'amount'}}
    for key, column in (('length', 'length_m'), ('width', 'width_m')):
        if profile.get(column):
            values[key] = str(profile[column]); sources[key] = 'Из каталога модели'
    specs = parse_ticket_text(profile.get('specifications', ''))
    for key in ('material', 'length', 'width'):
        if not values[key] and specs.get(key):
            values[key] = specs[key]; sources[key] = 'Из каталога модели'
    engine = '; '.join(' '.join(str(m.get(k) or '') for k in ('motor_model', 'motor_serial_number')).strip() for m in map(dict, motors))
    if not engine:
        engine = ' '.join(str(order.get(k) or '') for k in ('motor_model', 'motor_serial_number')).strip()
    if engine:
        values['engine'] = engine; sources['engine'] = 'Из заказа'
    warnings, ticket_values = [], {}
    for ticket in tickets:
        try:
            filename = Path(ticket['filename']).name
            text = extract_ticket_text(Path(tickets_dir) / filename)
            if ticket_texts is not None:
                ticket_texts.append((ticket, text))
            data = parse_ticket_text(text)
            if not data:
                warnings.append('Не удалось уверенно определить поля судового билета. Проверьте и заполните сведения о лодке вручную.')
            for key, value in data.items():
                if key not in ticket_values:
                    ticket_values[key] = value
                    sources[key] = 'Из судового билета: ' + ticket['original_filename']
        except Exception as error:
            warnings.append(str(error) if isinstance(error, ValueError) else 'Не удалось прочитать один из судовых билетов. Заполните недостающие поля вручную.')
    values.update(ticket_values)
    return values, sources, list(dict.fromkeys(warnings))


def validate(form):
    values = {key: str(form.get(key, '')).strip() for key in FIELDS}
    errors = []
    for key, (label, kind, required) in FIELDS.items():
        value = values[key]
        if required and not value:
            errors.append('Заполните поле «' + label + '».')
        if len(value) > (2000 if key in {'defects', 'condition', 'payment'} else 1000):
            errors.append('Слишком длинное значение: «' + label + '».')
        if value and kind == 'date':
            try: dt.date.fromisoformat(value)
            except ValueError: errors.append('Некорректная дата: «' + label + '».')
    if values['start_date'] and values['end_date'] and values['end_date'] < values['start_date']:
        errors.append('Окончание стоянки не может быть раньше начала.')
    for key in ('length', 'width', 'amount'):
        try:
            value = Decimal(values[key].replace(' ', '').replace(',', '.'))
            if not value.is_finite() or value < 0 or (key != 'amount' and value == 0) or value > Decimal('999999999'):
                raise InvalidOperation
            if key == 'amount' and value != value.quantize(Decimal('.01')):
                raise InvalidOperation
            values[key] = str(value)
        except (InvalidOperation, ValueError):
            errors.append('Укажите корректное число: «' + FIELDS[key][0] + '».')
    for key, pattern in [('passport_series', r'\d{4}'), ('passport_number', r'\d{6}'), ('passport_code', r'\d{3}-?\d{3}')]:
        values[key] = re.sub(r'\s+', '', values[key])
        if values[key] and not re.fullmatch(pattern, values[key]):
            errors.append('Проверьте поле «' + FIELDS[key][0] + '».')
    if values['passport_issue_date'] > dt.date.today().isoformat():
        errors.append('Дата выдачи паспорта не может быть в будущем.')
    if values['year'] and (not re.fullmatch(r'\d{4}', values['year']) or not 1800 <= int(values['year']) <= dt.date.today().year + 1):
        errors.append('Проверьте год постройки.')
    return values, errors


def build_pdf(values, register_fonts, requisites, amount_words):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, PageBreak
    register_fonts()
    output = io.BytesIO()
    doc = SimpleDocTemplate(output, pagesize=(210*mm, 297*mm), rightMargin=18*mm, leftMargin=18*mm,
                            topMargin=16*mm, bottomMargin=18*mm, title='Договор зимней стоянки', author='ООО «Бодрый Боцман»')
    body = ParagraphStyle('body', fontName='OpenSans', fontSize=8.5, leading=11.5, spaceAfter=4, alignment=TA_JUSTIFY)
    title = ParagraphStyle('title', parent=body, fontName='OpenSans-Bold', fontSize=11, leading=14.5, alignment=TA_CENTER, spaceAfter=9)
    heading = ParagraphStyle('heading', parent=body, fontName='OpenSans-Bold', fontSize=9.5, leading=12, spaceBefore=8, keepWithNext=True)
    cell_style = ParagraphStyle('cell', parent=body, fontSize=7.7, leading=10, alignment=0, spaceAfter=2)
    story = []
    def p(text, style=body): return Paragraph(escape(str(text)).replace('\n', '<br/>'), style)
    def date(key): return dt.date.fromisoformat(values[key]).strftime('%d.%m.%Y')
    def table(rows, widths=None):
        item = Table([[p(c, cell_style) for c in row] for row in rows], colWidths=widths or [62*mm,112*mm], hAlign='LEFT')
        item.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('BOX',(0,0),(-1,-1),.4,colors.grey),('INNERGRID',(0,0),(-1,-1),.3,colors.lightgrey),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]))
        return item
    story += [p('ДОГОВОР № ' + values['number'], title), p('предоставления места для зимней стоянки маломерного судна', title), p('Ленинградская область, ' + date('contract_date'))]
    passport = ('паспорт РФ ' + values['passport_series'] + ' № ' + values['passport_number'] + ', выдан ' + values['passport_issued_by'] + ' ' + date('passport_issue_date') + ', код подразделения ' + values['passport_code'])
    story.append(p(EXECUTOR + ', с одной стороны, и ' + values['customer_name'] + ', ' + passport + ', именуемый в дальнейшем «Заказчик», с другой стороны, совместно именуемые «Стороны», заключили настоящий договор о нижеследующем.'))
    sections = json.loads((Path(__file__).with_name('tuning_winter_parking_clauses.json')).read_text(encoding='utf-8'))
    for section in sections:
        story.append(p(section['title'], heading))
        for text in section['paragraphs']:
            if text.startswith('1.2.'):
                text = '1.2. Адрес ангара: ' + LOCATION + '. Номер, границы или описание места указываются в Акте размещения судна (Приложение № 1).'
            elif text.startswith('1.4.'):
                text = f"1.4. Период стоянки: с {date('start_date')} по {date('end_date')} включительно. Фактические даты размещения и освобождения места фиксируются в соответствующих актах."
            elif text.startswith('2.4.'):
                text = text.replace('____________________', values['fuel'])
            elif text.startswith('2.5.'):
                text = '2.5. Аккумуляторные батареи: ' + values['battery'] + '. Ключи и документы на Судно Исполнителю не передаются, если иное отдельно не согласовано Сторонами.'
            story.append(p(text))
    customer = '\n'.join([values['customer_name'], passport, 'Адрес: ' + values['customer_address'], 'Телефон: ' + values['phone'], 'E-mail: ' + (values['email'] or 'не указан'), '\n_______________ / ' + values['customer_name']])
    executor = '\n'.join(label + ': ' + value for label,value in requisites) + '\n\n_______________ / Д. Е. Жмаев'
    story += [p('10 Реквизиты и подписи сторон', heading), table([['ЗАКАЗЧИК','ИСПОЛНИТЕЛЬ'],[customer,executor]], [87*mm,87*mm]), PageBreak()]
    story += [p('Приложение № 1\nк Договору № ' + values['number'] + ' от ' + date('contract_date')),p('АКТ РАЗМЕЩЕНИЯ МАЛОМЕРНОГО СУДНА НА ЗИМНЕЙ СТОЯНКЕ',title),p('и согласования стоимости услуг по предоставлению места',title),p('Ленинградская область, ' + date('start_date'))]
    story.append(p(values['customer_name'] + ' разместил, а ООО «Бодрый Боцман» предоставило место для зимней стоянки следующего маломерного судна. Настоящий Акт не подтверждает передачу Судна на хранение или во владение Исполнителю.'))
    story += [p('1 Сведения о судне', heading),table([(FIELDS[k][0],values[k]) for k in ('boat_name','boat_model','hull_number','registration_number','year','material','length','width','engine')]),p('2 Состояние и параметры размещения',heading),table([(FIELDS[k][0],values[k]) for k in ('condition','defects','supports','fuel','battery','cover')])]
    story += [p('3 Фиксация состояния и места',heading),p('3.1. Состояние Судна и границы предоставленного места при размещении фиксируются настоящим Актом. При наличии фото- и видеоматериалов они размещаются в личном кабинете Заказчика.'),p('4 Условия размещения',heading),p('4.1. Место предоставлено по адресу: ' + LOCATION + '. ' + values['place']),p(f"4.3. Период стоянки: с {date('start_date')} по {date('end_date')}."),p('4.4. Согласованная стоимость ' + values['amount'] + ' ₽ (' + amount_words(float(values['amount'])) + '). ' + values['payment']),p('4.5. Стороны подтверждают, что сведения в настоящем Акте соответствуют состоянию Судна и места на момент размещения. Владение Судном и контроль его состояния сохраняются за Заказчиком. Акт составлен в двух экземплярах, по одному для каждой Стороны.'),p('5 Подписи сторон',heading),table([['Заказчик разместил Судно','Исполнитель предоставил место'],['_______________ / '+values['customer_name'],'ООО «Бодрый Боцман»\n_______________ / Д. Е. Жмаев']],[87*mm,87*mm])]
    def footer(canvas, document):
        canvas.setFont('OpenSans',8); canvas.drawCentredString(105*mm,10*mm,'Страница ' + str(document.page))
    doc.build(story,onFirstPage=footer,onLaterPages=footer)
    return output.getvalue()
