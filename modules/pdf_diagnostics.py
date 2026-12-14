"""Local diagnostics for tuning PDFs; no database, environment secrets or customer data."""
import importlib
import io
import platform
import sqlite3
import sys
from pathlib import Path


def error_message(error):
    detail = str(error).strip() or 'Исключение без описания'
    message = f'Не удалось сформировать PDF. Причина: {type(error).__name__}: {detail[:1200]}'
    if isinstance(error, ImportError):
        name = getattr(error, 'name', '') or ''
        package = {'fitz': 'PyMuPDF', 'pymupdf': 'PyMuPDF', 'reportlab': 'reportlab', 'PIL': 'Pillow'}.get(name.split('.')[0])
        if package:
            message += f'. Требуется пакет {package} (модуль {name}).'
        message += f' Python приложения: {sys.executable}. Установите requirements.txt именно в это окружение и перезапустите приложение.'
    return message


def diagnose(root=None):
    root = Path(root or Path(__file__).resolve().parents[1])
    result = {'python': sys.executable, 'python_version': platform.python_version(),
              'sqlite_version': sqlite3.sqlite_version, 'checks': []}
    modules = {}
    def check(name, action):
        try:
            detail = action()
            result['checks'].append({'name': name, 'ok': True, 'detail': str(detail)})
        except Exception as error:
            result['checks'].append({'name': name, 'ok': False, 'detail': error_message(error)})
    def load(name):
        module = importlib.import_module(name); modules[name] = module
        return getattr(module, '__version__', getattr(module, 'VersionBind', 'импорт успешен'))
    for name in ('reportlab', 'fitz', 'PIL'):
        check(name, lambda name=name: load(name))
    for font in ('open-sans-400.ttf', 'open-sans-700.ttf'):
        def font_check(font=font):
            path = root / 'static' / 'fonts' / font
            with path.open('rb') as stream:
                if not stream.read(4): raise ValueError('Пустой файл шрифта: ' + str(path))
            return str(path)
        check(font, font_check)
    def smoke():
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        pdfmetrics.registerFont(TTFont('TuningPdfDiagnostic', str(root/'static/fonts/open-sans-400.ttf')))
        buf=io.BytesIO();canvas=Canvas(buf);canvas.setFont('TuningPdfDiagnostic',12)
        canvas.drawString(40,800,'Проверка формирования договора');canvas.save()
        fitz=modules['fitz']
        with fitz.open(stream=buf.getvalue(),filetype='pdf') as source:
            with fitz.open() as merged:
                merged.insert_pdf(source);merged.insert_pdf(source)
                data=merged.tobytes()
        with fitz.open(stream=data,filetype='pdf') as verified:
            if len(verified)!=2:raise ValueError('Неверное количество страниц после объединения')
            if 'Проверка' not in verified[0].get_text():raise ValueError('Не читается кириллица')
        return 'Создание PDF, кириллица и объединение двух страниц работают'
    if 'reportlab' in modules and 'fitz' in modules:
        check('PDF: создание и объединение',smoke)
    else:
        result['checks'].append({'name':'PDF: создание и объединение','ok':False,'detail':'Не выполнено: отсутствует reportlab или fitz'})
    result['ok']=all(c['ok'] for c in result['checks'])
    return result
