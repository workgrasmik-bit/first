import datetime as dt
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from lidogen.model import dedupe_key, format_phone, is_valid_phone, score, validate
from lidogen.plan import build_plan
from lidogen.store import Store
from lidogen.xlsx import export


class PhoneTests(unittest.TestCase):
    def test_городской_с_четырёхзначным_кодом(self):
        self.assertEqual(format_phone("7-8672-303325"), "8 (8672) 30-33-25")

    def test_плюс_убирается(self):
        self.assertEqual(format_phone("+7 (495) 123-45-67"), "8 (495) 123-45-67")

    def test_пятизначный_код(self):
        self.assertEqual(format_phone("7-86141-59846"), "8 (86141) 5-98-46")

    def test_пустой(self):
        self.assertEqual(format_phone(""), "")
        self.assertEqual(format_phone(None), "")

    def test_формат_проверяется(self):
        self.assertTrue(is_valid_phone("8 (495) 123-45-67"))
        self.assertFalse(is_valid_phone("+7 495 123-45-67"))
        self.assertFalse(is_valid_phone(""))


class LeadTests(unittest.TestCase):
    def base(self, **kw):
        lead = {
            "org": "АДМИНИСТРАЦИЯ ТЕСТОВОГО ОКРУГА",
            "inn": "5001000000",
            "phone": "8 (495) 000-00-00",
            "source_url": "https://example.org/item/1",
            "stage": "Новый",
        }
        lead.update(kw)
        return lead

    def test_валидный_лид_без_замечаний(self):
        self.assertEqual(validate(self.base()), [])

    def test_нет_источника_и_инн(self):
        problems = validate(self.base(source_url="", inn=""))
        self.assertEqual(len(problems), 2)

    def test_телефон_с_плюсом_не_проходит(self):
        self.assertTrue(any("телефон" in p for p in validate(self.base(phone="+7 495 000-00-00"))))

    def test_дедуп_по_инн_и_закупке(self):
        a = self.base(tender_no="001")
        b = self.base(org="ДРУГОЕ НАЗВАНИЕ", tender_no="001")
        self.assertEqual(dedupe_key(a), dedupe_key(b))

    def test_приоритет_подрядчика_и_пожара(self):
        cold = self.base(role="заказчик", sum=0)
        hot = self.base(role="подрядчик", sum=0, hot=True)
        self.assertGreater(score(hot), score(cold))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "leads.json"
        self.store = Store(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_дубль_не_добавляется(self):
        lead = {"org": "ООО ТЕСТ", "inn": "7700000001", "phone": "8 (495) 111-11-11",
                "source_url": "https://example.org/a", "stage": "Новый"}
        self.assertTrue(self.store.add(lead)[0])
        added, why = self.store.add(dict(lead))
        self.assertFalse(added)
        self.assertIn("дубль", why)
        self.assertEqual(len(self.store.leads), 1)

    def test_телефон_приводится_к_формату(self):
        self.store.add({"org": "ООО ТЕСТ", "inn": "7700000002", "phone": "+7-495-222-33-44",
                        "source_url": "https://example.org/b", "stage": "Новый"})
        self.assertEqual(self.store.leads[0]["phone"], "8 (495) 222-33-44")

    def test_итог_звонка_меняет_стадию(self):
        self.store.add({"org": "ООО ТЕСТ", "inn": "7700000003", "source_url": "https://e.org",
                        "stage": "Новый"})
        self.store.log_call("L-0001", "кп", "отправил КП", "2026-12-15")
        self.assertEqual(self.store.leads[0]["stage"], "КП")
        self.assertEqual(self.store.leads[0]["next_date"], "2026-12-15")
        self.assertEqual(len(self.store.leads[0]["history"]), 1)


class PlanTests(unittest.TestCase):
    def test_закрытые_и_будущие_не_попадают_в_план(self):
        store = Store(Path(tempfile.mkdtemp()) / "x.json")
        today = dt.date(2026, 12, 8)
        store.leads.extend([
            {"id": "A", "org": "A", "stage": "Новый", "inn": "1", "source_url": "u"},
            {"id": "B", "org": "B", "stage": "Отказ", "inn": "2", "source_url": "u"},
            {"id": "C", "org": "C", "stage": "Новый", "inn": "3", "source_url": "u",
             "next_date": "2026-12-20"},
            {"id": "D", "org": "D", "stage": "Дозвон", "inn": "4", "source_url": "u",
             "last_call": "2026-12-07"},
        ])
        ids = [l["id"] for l in build_plan(store, today)]
        self.assertIn("A", ids)
        self.assertNotIn("B", ids)
        self.assertNotIn("C", ids)
        self.assertNotIn("D", ids)  # звонили вчера — кулдаун 3 дня

    def test_порядок_по_приоритету(self):
        store = Store(Path(tempfile.mkdtemp()) / "y.json")
        today = dt.date(2026, 12, 8)
        store.leads.extend([
            {"id": "мелкий", "org": "X", "stage": "Новый", "inn": "5", "source_url": "u",
             "sum": 100000, "role": "заказчик"},
            {"id": "жирный", "org": "Y", "stage": "Новый", "inn": "6", "source_url": "u",
             "sum": 40000000, "role": "подрядчик"},
        ])
        self.assertEqual(build_plan(store, today)[0]["id"], "жирный")


class ExportTests(unittest.TestCase):
    def test_шесть_листов(self):
        store = Store(Path(tempfile.mkdtemp()) / "z.json")
        store.leads.append({"id": "L-0001", "org": "ООО ТЕСТ", "inn": "7700000009",
                            "stage": "Новый", "source_url": "https://e.org",
                            "phone": "8 (495) 000-00-00", "sum": 1000000})
        store.tenders.append({"no": "001", "title": "Объект", "sum": 2000000,
                              "url": "https://e.org"})
        out = Path(tempfile.mkdtemp()) / "test.xlsx"
        export(store, out, build_plan(store, dt.date(2026, 12, 8)), dt.date(2026, 12, 8))
        wb = load_workbook(out)
        self.assertEqual(wb.sheetnames,
                         ["Воронка", "Сегодня", "Закупки", "История", "Конкуренты", "Выезды"])
        self.assertEqual(wb["Воронка"]["B2"].value, "ООО ТЕСТ")


if __name__ == "__main__":
    unittest.main()


class SheetIOTests(unittest.TestCase):
    def test_плюс_в_телефоне_убирается(self):
        from lidogen.sheetio import strip_plus
        self.assertEqual(strip_plus("тел. +74924422402 Елена"), "тел. 8 4924422402 Елена")
        self.assertNotIn("+", strip_plus("+7 495 442-24-02"))
        self.assertEqual(strip_plus(""), "")

    def test_tsv_семь_колонок_и_переносы_внутри_ячейки(self):
        from lidogen.sheetio import to_tsv
        row = {"due": "08.12", "who": "Город\nОбл · Контакт", "task": "Позвонить",
               "contact": "+74951112233"}
        line = to_tsv([row]).strip("\n")
        self.assertEqual(len(line.split("\t")), 7)
        self.assertNotIn("\n", line)          # иначе Sheets порежет ячейку
        self.assertIn("Город • Обл", line)
        self.assertNotIn("+", line)
