import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from modules import pdf_diagnostics
from support import application_module as appmod
from test_tuning_goods_price import _GoodsFixture

class PdfDiagnosticsTests(unittest.TestCase):
    def test_missing_dependency_names_exact_module_and_package(self):
        error=ModuleNotFoundError("No module named 'fitz'",name='fitz')
        message=pdf_diagnostics.error_message(error)
        self.assertIn('ModuleNotFoundError',message)
        self.assertIn('PyMuPDF',message)
        self.assertIn('fitz',message)
        self.assertIn('Python приложения',message)

    def test_import_binary_failure_keeps_original_reason(self):
        self.assertIn('undefined symbol: TEST_SYMBOL',pdf_diagnostics.error_message(ImportError('undefined symbol: TEST_SYMBOL')))

    def test_diagnostics_detect_missing_module_and_fonts_without_database(self):
        real=pdf_diagnostics.importlib.import_module
        def load(name):
            if name=='fitz':raise ModuleNotFoundError("No module named 'fitz'",name='fitz')
            return real(name)
        with tempfile.TemporaryDirectory() as root,patch.object(pdf_diagnostics.importlib,'import_module',side_effect=load):
            report=pdf_diagnostics.diagnose(root)
        self.assertFalse(report['ok'])
        failed={c['name'] for c in report['checks'] if not c['ok']}
        self.assertIn('fitz',failed)
        self.assertIn('open-sans-400.ttf',failed)
        self.assertNotIn('SECRET_KEY',json.dumps(report))

    def test_local_environment_creates_and_merges_cyrillic_pdf(self):
        self.assertTrue(pdf_diagnostics.diagnose()['ok'])

class PdfErrorMessageTests(_GoodsFixture,unittest.TestCase):
    MARK='pdf-diagnostic-errors'
    def test_save_shows_exact_import_error_and_keeps_data(self):
        error=ModuleNotFoundError("No module named 'fitz'",name='fitz')
        with patch.object(appmod,'_build_repair_contract_pdf',side_effect=error),self.assertLogs(appmod.app.logger,level='ERROR'):
            response=self.client.post(f'/tuning/{self.order_id}/repair-contract',data={'customer_name':'Проверка сохранности'})
        self.assertEqual(response.status_code,400)
        text=response.get_data(as_text=True)
        self.assertIn('ModuleNotFoundError',text);self.assertIn('PyMuPDF',text)
        self.assertIn('Проверка сохранности',text)

    def test_runtime_failure_is_escaped_in_form(self):
        with patch.object(appmod,'_build_repair_contract_pdf',side_effect=RuntimeError('<script>error</script>')),self.assertLogs(appmod.app.logger,level='ERROR'):
            response=self.client.post(f'/tuning/{self.order_id}/repair-contract',data={})
        self.assertEqual(response.status_code,400)
        text=response.get_data(as_text=True)
        self.assertIn('RuntimeError',text);self.assertIn('&lt;script&gt;error',text)
        self.assertNotIn('<script>error</script>',text)

    def test_legacy_pdf_download_exposes_reason_as_plain_text_only(self):
        with appmod.app.app_context():
            db=appmod.get_db()
            db.execute('INSERT INTO tuning_repair_contracts (order_id,data_json,updated_at) VALUES (?,?,?)',
                       (self.order_id,'{}','2026-12-14'))
            db.commit()
        error=ImportError('cannot import name test_symbol <script>test</script>')
        with patch.object(appmod,'_build_repair_contract_pdf',side_effect=error),self.assertLogs(appmod.app.logger,level='ERROR'):
            response=self.client.get(f'/tuning/{self.order_id}/repair-contract.pdf')
        self.assertEqual(response.status_code,503)
        self.assertEqual(response.mimetype,'text/plain')
        self.assertIn('cannot import name test_symbol',response.get_data(as_text=True))
