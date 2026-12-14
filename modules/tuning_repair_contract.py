"""Order repair contract and handover appendix; boat extraction shared with winter parking."""
import datetime as dt
import io
import json
import base64
import warnings
import re
from decimal import Decimal, ROUND_HALF_UP
from xml.sax.saxutils import escape
from . import tuning_winter_parking as winter

GROUPS = (
    ('Договор', (('number','Номер договора','text',True),('contract_date','Дата договора','date',True),
                  ('term','Срок исполнения работ','text',True),('warranty','Срок гарантии на работы','text',True),
                  ('handover_date','Дата приёма-передачи','date',True))),
    winter.GROUPS[1], winter.GROUPS[2],
    ('Дополнительные данные судового билета', tuple((k,label,'text',True) for k,label in (
        ('country','Страна постройки'),('registry','Номер регистрационной записи в реестре'),
        ('mass','Масса укомплектованного судна'),('navigation','Категория района плавания'),
        ('owner','Собственник по судовому билету'),('registration_dates','Даты регистрации и освидетельствования')))),
    ('Акт приёма-передачи',tuple((k,label,'text',True) for k,label in (
        ('equipment','Комплектация и имущество'),('condition','Состояние и способ его фиксации'),('remarks','Замечания сторон')))),
)
GROUPS = tuple((title, tuple((key,label,kind,False) for key,label,kind,_ in fields)) for title,fields in GROUPS)
FIELDS = {k:(label,kind,required) for _,fields in GROUPS for k,label,kind,required in fields}
LOCATION = winter.LOCATION


def prefill(*args):
    texts=[]
    values,sources,warnings=winter.prefill(*args,ticket_texts=texts)
    aliases={'country':'Страна постройки','registry':'Номер регистрационной записи в реестре',
             'mass':'Масса укомплектованного судна','navigation':'Категория сложности района плавания',
             'owner':'Собственник','registration_dates':'Дата регистрации судна / освидетельствования'}
    for ticket,text in texts:
        for key,label in aliases.items():
            matches=re.findall(r'^'+re.escape(label)+r'(?: \(по судовому билету\))?\s*[:：]\s*([^\n]+)',text,re.I|re.M)
            if len(set(matches))==1 and not values.get(key):
                values[key]=matches[0].strip();sources[key]='Из судового билета: '+ticket['original_filename']
    order=dict(args[0]);values['number']='ПР-'+str(order['id'])
    values['term']=('До '+order['deadline_date']) if order.get('deadline_date') else ''
    values['handover_date']=order.get('acceptance_date') or ''
    return {k:values.get(k,'') for k in FIELDS},sources,warnings


def normalize_photo(photo):
    """Store only decoded, resized JPEG pixels; never accept paths or remote URLs."""
    from PIL import Image, ImageOps
    if not isinstance(photo, str) or len(photo) > 4200000 or not photo.startswith(('data:image/jpeg;base64,', 'data:image/png;base64,', 'data:image/webp;base64,')):
        raise ValueError('Допустимы фотографии JPEG, PNG или WebP до 3 МБ.')
    try:
        raw = base64.b64decode(photo.split(',', 1)[1], validate=True)
        if len(raw) > 3 * 1024 * 1024: raise ValueError()
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image:
                if image.width * image.height > 20000000: raise ValueError()
                image = ImageOps.exif_transpose(image)
                image.thumbnail((1600, 1600))
                result = Image.new('RGB', image.size, 'white')
                if image.mode in ('RGBA', 'LA'):
                    result.paste(image, mask=image.getchannel('A'))
                else:
                    result.paste(image.convert('RGB'))
                output = io.BytesIO()
                result.save(output, format='JPEG', quality=85)
        return 'data:image/jpeg;base64,' + base64.b64encode(output.getvalue()).decode('ascii')
    except Exception as error:
        raise ValueError('Не удалось прочитать фотографию. Используйте JPEG, PNG или WebP до 3 МБ.') from error


def validate(form):
    data={k:str(form.get(k,'')).strip() for k in FIELDS}
    errors=[]
    for key,(label,kind,_) in FIELDS.items():
        value=data[key]
        if len(value)>1000:errors.append('Слишком длинное значение: «'+label+'».')
        if not value:continue
        if kind=='date':
            try:dt.date.fromisoformat(value)
            except ValueError:errors.append('Проверьте дату: '+label)
        if key in ('length','width'):
            try:
                number=Decimal(value.replace(',','.'))
                if not number.is_finite() or not 0<number<10000:raise ValueError
                data[key]=str(number)
            except (ValueError,ArithmeticError):errors.append('Проверьте число: '+label)
    raw = form.get('clauses_json')
    if raw is not None or 'custom_clauses' in form:
        try:
            clauses = json.loads(raw) if raw is not None else form.get('custom_clauses')
            if not isinstance(clauses, list) or len(clauses)>100:
                raise ValueError
            if any(not isinstance(text,str) or len(text)>12000 for text in clauses):
                raise ValueError
            if sum(len(text) for text in clauses)>150000:
                raise ValueError
            data['custom_clauses'] = clauses
        except (ValueError,TypeError):
            errors.append('Проверьте пункты договора: максимум 100 пунктов, до 12 000 символов каждый.')
    raw_photos = form.get('photos_json')
    if raw_photos is not None or 'clause_photos' in form:
        try:
            if raw_photos is not None and len(raw_photos) > 20000000: raise ValueError()
            photos = json.loads(raw_photos) if raw_photos is not None else form.get('clause_photos')
            if not isinstance(photos, list) or len(photos) != len(data.get('custom_clauses', [])): raise ValueError()
            if any(not isinstance(group, list) or len(group) > 5 for group in photos): raise ValueError()
            if sum(len(group) for group in photos) > 30: raise ValueError()
            data['clause_photos'] = [[normalize_photo(photo) for photo in group] for group in photos]
        except (ValueError, TypeError):
            errors.append('Проверьте фотографии: JPEG, PNG или WebP до 3 МБ; до 5 на пункт и 30 на договор.')
    return data,errors


def terms_text(terms,total):
    if not terms:return 'Условия оплаты не указаны.'
    if terms['type']=='schedule':
        return 'Оплата по графику:\n'+'\n'.join(dt.date.fromisoformat(p['date']).strftime('%d.%m.%Y')+' — '+p['amount']+' руб.' for p in terms['payments'])
    percent=Decimal(terms['percent']);total=Decimal(str(total)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
    advance=(total*percent/100).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
    return f'Предоплата {percent}% от общей стоимости заказа: {advance:.2f} руб.. Остаток к оплате: {total-advance:.2f} руб..'


def default_clauses(values, order, terms, items, goods, amount_words):
    v = {key: (value or '________________') for key, value in values.items() if key in FIELDS}
    work=sum(Decimal(str(i['price'])) for i in items)
    products=sum(Decimal(str(g['quantity']))*Decimal(str(g['unit_price'])) for g in goods)
    total=Decimal(str(order['total'])).quantize(Decimal('.01'))
    clauses=[
        '1. Заказчик поручает и обязуется принять и оплатить, а Исполнитель принимает на себя и обязуется выполнить работы по комплексному ремонту маломерного судна «'+v['boat_name']+'» марки '+v['boat_model']+', бортовой номер '+v['registration_number']+', длиной '+v['length']+' м, шириной '+v['width']+' м, материал корпуса — '+v['material']+' (далее — Катер).',
        f'2. Стоимость работ по Смете составляет {work:.2f} руб.. Состав работ указан в Смете (Приложение № 2) и в заказе № {order["id"]} в CRM-системе business.bodrbo.ru.',
        f'3. Стоимость покупных товаров по Смете составляет {products:.2f} руб.. Общая стоимость заказа с учётом скидок: {total:.2f} руб. ({amount_words(float(total))}). Условия оплаты для всей стоимости заказа: '+terms_text(terms,total),
        '4. Срок исполнения работ: '+v['term']+'.',
        '5. Заказчик передаёт Катер свободным от личных вещей. Исполнитель примет меры к сохранению, но не несёт ответственности за личные вещи Заказчика, случайно оставшиеся на Катере.',
        '6. Гарантия на работы: '+v['warranty']+'.',
        '7. Производство работ силами Заказчика в помещении Тюнинга не допускается, но Заказчик имеет право посещать Тюнинг по предварительному согласованию с Исполнителем и вести фото- и видеосъёмку.',
        '8. Исполнитель приложит максимальные профессиональные усилия для наилучшего выполнения работ. При обнаружении необходимости произвести дополнительные работы Исполнитель предварительно согласует с Заказчиком их стоимость и сроки либо получит отказ Заказчика их производить.',
        '9. Передача Катера Исполнителю для производства работ оформляется Актом приёма-передачи маломерного судна (Приложение № 1). Приложения № 1 и № 2 являются неотъемлемой частью Договора.',
        '10. Договор составлен в двух экземплярах, имеющих одинаковую юридическую силу, по одному для каждой стороны. Во всём, что не предусмотрено Договором, стороны руководствуются действующим законодательством РФ.',
    ]
    return [re.sub(r'^\d+\.\s*', '', text).replace('руб..', 'руб.') for text in clauses]


def build_pdf(v,register_fonts,requisites,amount_words,order,terms,items,goods):
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.enums import TA_CENTER,TA_JUSTIFY
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate,Paragraph,Table,TableStyle,PageBreak,Image as PDFImage,Spacer
    from reportlab.lib import colors
    v={k:((value or '________________') if k in FIELDS else value) for k,value in v.items()}
    for key in (k for k,(_,kind,_) in FIELDS.items() if kind=='date'):
        if v[key]=='________________':v[key]=''
    register_fonts();buf=io.BytesIO()
    doc=SimpleDocTemplate(buf,pagesize=(210*mm,297*mm),leftMargin=18*mm,rightMargin=18*mm,topMargin=16*mm,bottomMargin=18*mm,title='Договор подряда',author='ООО «Бодрый Боцман»')
    body=ParagraphStyle('repair-body',fontName='OpenSans',fontSize=9,leading=11,spaceAfter=5,alignment=TA_JUSTIFY)
    title=ParagraphStyle('repair-title',parent=body,fontName='OpenSans-Bold',fontSize=9,leading=11,alignment=TA_CENTER,spaceAfter=7)
    cell=ParagraphStyle('repair-cell',parent=body,fontSize=9,leading=11,alignment=0,spaceAfter=2)
    def p(text,style=body):return Paragraph(escape(str(text)).replace('\n','<br/>'),style)
    def date(key):return dt.date.fromisoformat(v[key]).strftime('%d.%m.%Y') if v[key] else '________________'
    def table(rows,widths=(62,112)):
        t=Table([[p(x,cell) for x in row] for row in rows],colWidths=[x*mm for x in widths],hAlign='LEFT')
        t.setStyle(TableStyle([('GRID',(0,0),(-1,-1),.4,colors.grey),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6),('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]));return t
    ref='№ '+v['number']+' от '+date('contract_date')
    customer=v['customer_name']+', паспорт '+v['passport_series']+' № '+v['passport_number']+', выдан '+v['passport_issued_by']+' '+date('passport_issue_date')+', код '+v['passport_code']
    work=sum(Decimal(str(i['price'])) for i in items);products=sum(Decimal(str(g['quantity']))*Decimal(str(g['unit_price'])) for g in goods)
    total=Decimal(str(order['total'])).quantize(Decimal('.01'))
    signatures=[['Заказчик','Исполнитель'],[v['customer_name']+'\n'+customer+'\nАдрес: '+v['customer_address']+'\nТелефон: '+v['phone']+'\n'+v['email']+'\n\n____________ / '+v['customer_name'],'\n'.join(k+': '+value for k,value in requisites)+'\n\n____________ / Д. Е. Жмаев']]
    clauses = v.get('custom_clauses') if 'custom_clauses' in v else default_clauses(v, order, terms, items, goods, amount_words)
    flow=[p('ДОГОВОР ПОДРЯДА '+ref,title),p('на комплексный ремонт маломерного судна',title),p('Санкт-Петербург, '+date('contract_date')),p(customer+', далее — Заказчик, с одной стороны, и '+winter.EXECUTOR+', далее — Исполнитель, с другой стороны, заключили настоящий договор о нижеследующем.')]
    for number, text in enumerate(clauses, 1):
        flow.append(p(str(number)+'. '+text))
        photos = v.get('clause_photos', [])
        for photo in photos[number-1] if number <= len(photos) else []:
            picture = PDFImage(io.BytesIO(base64.b64decode(photo.split(',', 1)[1])))
            scale = min(80*mm/picture.imageWidth, 65*mm/picture.imageHeight, 1)
            picture.drawWidth = picture.imageWidth*scale
            picture.drawHeight = picture.imageHeight*scale
            picture.hAlign = 'LEFT'
            flow.extend([picture, Spacer(1, 3*mm)])
    flow+=[p(str(len(clauses)+1)+'. Реквизиты и подписи сторон'),table(signatures,(87,87)),PageBreak(),p('Приложение № 1 к Договору '+ref),p('АКТ ПРИЁМА-ПЕРЕДАЧИ МАЛОМЕРНОГО СУДНА',title),p('Санкт-Петербург, '+date('handover_date')),p(v['customer_name']+' передал, а ООО «Бодрый Боцман» приняло для производства работ Катер со следующими данными:')]
    keys=['boat_name','boat_model','registration_number','hull_number','year','country','registry','material','length','width','mass','engine','navigation','owner','registration_dates']
    flow+=[table([(FIELDS[k][0],v[k]) for k in keys]),p('2. Комплектация и имущество: '+v['equipment']),p('3. Состояние Катера и фиксация состояния: '+v['condition']),p('4. Дополнительные замечания: '+v['remarks']),p('5. Катер передан свободным от личных вещей, за исключением перечисленных в пункте 2 настоящего Акта.'),p('6. Стороны подтверждают приём-передачу Катера на указанных в настоящем Акте условиях.'),p('7. Настоящий Акт является Приложением № 1 к Договору '+ref+' и составлен в двух экземплярах, по одному для каждой стороны.'),table([['Заказчик (передал)','Исполнитель (принял)'],[v['customer_name']+'\n____________','ООО «Бодрый Боцман»\n____________ / Д. Е. Жмаев']],(87,87))]
    doc.build(flow);return buf.getvalue()
