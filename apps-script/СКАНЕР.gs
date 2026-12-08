/***********************************************************************
 * СКАНЕР НОВЫХ ЛИДОВ — Google Apps Script внутри вашей таблицы
 * ---------------------------------------------------------------------
 * Что делает: каждый день сам ищет закупки по нашим темам в наших
 * регионах, отбирает от 1 млн ₽, выкидывает школы и детские сады,
 * вытаскивает из карточки телефон, e-mail и ИНН, и дописывает новые
 * строки на лист «Новые». Повторов не бывает: проверка по номеру
 * закупки. Вам остаётся только звонить.
 *
 * Как поставить: Extensions → Apps Script → вставить этот файл →
 * сохранить → выполнить setupOnce() → разрешить доступ.
 * Подробно — docs/СКАНЕР-КАК-ПОСТАВИТЬ.md
 ***********************************************************************/

/* ======================= НАСТРОЙКИ ======================= */

var HEADERS = [
  '№ закупки', 'Дата', 'Заказчик', 'ИНН', 'Предмет', 'Сумма, ₽',
  'Регион', 'Срок подачи', 'Ссылка', 'Телефон', 'E-mail',
  'Найдено', 'Статус', 'Комментарий'
];

var CFG = {
  листНовых: 'Новые',
  листДиагностики: 'Диагностика',
  минСумма: 1000000,          // меньше 1 млн ₽ не берём
  максНовыхЗаПрогон: 40,      // сколько максимум дописать за один прогон
  максКарточек: 25,           // сколько карточек открыть ради телефонов
  днейНазад: 30,              // искать то, что опубликовано за последние N дней
  регионы: ['Москва', 'Московская область', 'Ярославская область',
            'Владимирская область', 'Ивановская область', 'Костромская область'],
  // коды регионов ЕИС: 77 Москва, 50 МО, 76 Ярославская, 33 Владимирская, 37 Ивановская, 44 Костромская
  кодыРегионов: '77,50,76,33,37,44',
  ключи: [
    'детская площадка',
    'детские игровые площадки',
    'игровое оборудование',
    'малые архитектурные формы',
    'благоустройство детской площадки',
    'воркаут',
    'спортивная площадка',
    'резиновое покрытие',
    'резиновая крошка'
  ],
  // если заказчик похож на одно из этих слов — не берём (школы, сады и прочее)
  стопСловаЗаказчика: [
    'школ', 'лицей', 'гимнази', 'детский сад', 'детского сада', 'детскому саду',
    'мбдоу', 'мадоу', 'сош', 'доу', 'колледж', 'техникум', 'интернат',
    'больниц', 'поликлиник', 'библиотек', 'музыкальн', 'художественн',
    'детский дом', 'университет', 'институт', 'академи'
  ]
};

/* ======================= МЕНЮ ======================= */

function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu('Лиды')
    .addItem('Проверить на одной странице', 'проверитьНаОднойСтранице')
    .addItem('Найти новые лиды сейчас', 'scanDaily')
    .addItem('Диагностика источников', 'diagnose')
    .addItem('Включить ежедневный поиск', 'installTriggers')
    .addItem('Выключить автопоиск', 'removeTriggers')
    .addToUi();
}

/* ======================= ГЛАВНОЕ ======================= */

/**
 * Полная установка: создать листы, включить ежедневный триггер.
 */
function setupOnce() {
  ensureSheet_(CFG.листНовых, HEADERS);
  ensureSheet_(CFG.листДиагностики, ['Когда', 'Источник', 'Код', 'Байт', 'Найдено', 'Начало ответа']);
  installTriggers();
  var res = scanDaily();
  log_('setupOnce: готово, добавлено ' + res.добавлено);
  return res;
}

/**
 * Основной ежедневный прогон. Возвращает статистику (её видно в логе).
 */
function scanDaily() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(60000)) {
    log_('scanDaily: другой прогон ещё идёт, пропускаю');
    return { добавлено: 0, найдено: 0, пропущено: 0 };
  }
  try {
    var sheet = ensureSheet_(CFG.листНовых, HEADERS);
    var ужеЕсть = seenNumbers_(sheet);
    var собрано = [];

    // 1) ЕИС: по одному запросу на каждый ключ, регионы заданы фильтром
    for (var i = 0; i < CFG.ключи.length; i++) {
      try {
        var items = sourceEIS_(CFG.ключи[i]);
        собрано = собрано.concat(items);
      } catch (e) {
        log_('ЕИС, ключ «' + CFG.ключи[i] + '»: ' + e);
      }
      Utilities.sleep(800);
    }

    // 2) ПоискТендеров: запасной источник по региональным страницам
    try {
      собрано = собрано.concat(sourcePoiskTenderov_());
    } catch (e) {
      log_('ПоискТендеров: ' + e);
    }

    // 3) фильтры и дедупликация
    var годные = [];
    var пропущено = 0;
    собрано.forEach(function (t) {
      if (!t || !t.номер) { return; }
      if (ужеЕсть[t.номер]) { пропущено++; return; }
      ужеЕсть[t.номер] = true;
      if (!(t.сумма >= CFG.минСумма)) { пропущено++; return; }
      if (этоШколаИлиСад_(t.заказчик + ' ' + t.предмет)) { пропущено++; return; }
      годные.push(t);
    });

    // сортировка: сначала дорогие
    годные.sort(function (a, b) { return b.сумма - a.сумма; });
    if (годные.length > CFG.максНовыхЗаПрогон) {
      годные = годные.slice(0, CFG.максНовыхЗаПрогон);
    }

    // 4) обогащение: телефон, e-mail, ИНН, срок подачи из карточки
    for (var k = 0; k < Math.min(годные.length, CFG.максКарточек); k++) {
      try { enrich_(годные[k]); } catch (e) { log_('карточка ' + годные[k].номер + ': ' + e); }
      Utilities.sleep(400);
    }

    // 5) запись
    var now = new Date();
    годные.forEach(function (t) {
      sheet.appendRow([
        t.номер, t.дата || '', t.заказчик || '', t.инн || '', t.предмет || '',
        t.сумма, t.регион || '', t.срок || '', t.ссылка || '',
        (t.телефоны || []).join(' · '), t.почта || '',
        Utilities.formatDate(now, 'Europe/Moscow', 'dd.MM.yyyy HH:mm'),
        'Новый', ''
      ]);
    });
    оформление_(sheet);

    var res = { найдено: собрано.length, добавлено: годные.length, пропущено: пропущено };
    log_('scanDaily: ' + JSON.stringify(res));
    return res;
  } finally {
    lock.releaseLock();
  }
}

/** Ручная проверка: одна страница, подробный отчёт в лог. Для первого запуска. */
function проверитьНаОднойСтранице() {
  var html = fetch_('https://zakupki.gov.ru/epz/order/extendedsearch/results.html'
    + '?searchString=' + encodeURIComponent('детская площадка')
    + '&morphology=on&fz44=on&fz223=on&af=on&ca=on&pc=on&pa=on&currencyIdGeneral=-1'
    + '&sortBy=UPDATE_DATE&sortDirection=false&recordsPerPage=_50&pageNumber=1');
  var items = parseEIS_(html);
  log_('Проверка: код ' + html.код + ', байт ' + html.тело.length + ', разобрано закупок ' + items.length);
  if (items.length) {
    log_('Пример: ' + JSON.stringify(items[0]));
  } else {
    log_('Ничего не разобрано. Начало ответа: ' + html.тело.slice(0, 400));
  }
  recordDiag_('ЕИС (проверка)', html, items.length);
}

/** Диагностика: показать по каждому источнику код ответа и сколько разобрано. */
function diagnose() {
  var rows = [];
  var t1 = fetch_('https://zakupki.gov.ru/epz/order/extendedsearch/results.html'
    + '?searchString=' + encodeURIComponent('детская площадка')
    + '&morphology=on&fz44=on&fz223=on&recordsPerPage=_50&pageNumber=1');
  rows.push(['ЕИС', t1, parseEIS_(t1).length]);

  var t2 = fetch_('https://poisktenderov.ru/region/Jaroslavskaja_obl/detskie-ploshchadki/');
  rows.push(['ПоискТендеров', t2, parsePoiskTenderov_(t2.тело).length]);

  rows.forEach(function (r) { recordDiag_(r[0], r[1], r[2]); });
  log_('diagnose: ' + rows.map(function (r) { return r[0] + '=' + r[1].код + '/' + r[2]; }).join(', '));
  SpreadsheetApp.getActive().toast('Диагностика записана на лист «' + CFG.листДиагностики + '»', 'Сканер', 8);
}

/* ======================= ИСТОЧНИКИ ======================= */

function sourceEIS_(ключ) {
  var dto = new Date();
  var dfrom = new Date(Date.now() - CFG.днейНазад * 864e5);
  var url = 'https://zakupki.gov.ru/epz/order/extendedsearch/results.html'
    + '?searchString=' + encodeURIComponent(ключ)
    + '&morphology=on'
    + '&fz44=on&fz223=on'
    + '&af=on&ca=on&pc=on&pa=on'
    + '&currencyIdGeneral=-1'
    + '&regions=' + encodeURIComponent(CFG.кодыРегионов)
    + '&publishDateFrom=' + fmt_(dfrom) + '&publishDateTo=' + fmt_(dto)
    + '&sortBy=UPDATE_DATE&sortDirection=false&recordsPerPage=_50&pageNumber=1';
  var r = fetch_(url);
  if (r.код !== 200) { log_('ЕИС вернул ' + r.код + ' по ключу ' + ключ); return []; }
  recordDiag_('ЕИС: ' + ключ, r, parseEIS_(r.тело).length);
  return parseEIS_(r.тело);
}

function parseEIS_(html) {
  var out = [];
  if (!html) { return out; }
  var рег = /(\d{11,25})/;
  var blocks = html.split('search-registry-entry-block');
  for (var i = 1; i < blocks.length; i++) {
    var b = blocks[i];
    var номер = (b.match(/registry-entry__header-mid__number[\s\S]{0,300}?(\d{11,25})/) || [])[1]
      || (b.match(/regNumber=(?:%22|")?(\d{11,25})/) || [])[1];
    if (!номер) { continue; }

    var предмет = clean_((b.match(/registry-entry__body-value[^>]*>([\s\S]{0,700}?)<\/div>/) || [])[1] || '');
    var заказчик = clean_((b.match(/registry-entry__body-href[^>]*>([\s\S]{0,500}?)<\/a>/) || [])[1] || '');
    var цена = (b.match(/price-block__value[^>]*>([\s\S]{0,60}?)<\/div>/) || [])[1] || '';
    var даты = b.match(/\d{2}\.\d{2}\.\d{4}/g) || [];
    var ссылка = (b.match(/href="([^"]*regNumber=\d{11,25}[^"]*)"/) || [])[1] || '';

    out.push({
      номер: номер,
      заказчик: заказчик,
      предмет: предмет,
      сумма: money_(цена),
      дата: даты[0] || '',
      регион: регионПо_((b.match(/registry-entry__body-block[^>]*>([\s\S]{0,300}?)<\/div>/) || [])[1] || ''),
      ссылка: ссылка ? ('https://zakupki.gov.ru' + ссылка.replace(/&amp;/g, '&')) : ('https://zakupki.gov.ru/epz/order/notice/printForm/view.html?regNumber=' + номер)
    });
  }
  return out;
}

function sourcePoiskTenderov_() {
  var слаги = {
    'Москва': 'Moskva',
    'Московская область': 'Moskovskaja_obl',
    'Ярославская область': 'Jaroslavskaja_obl',
    'Владимирская область': 'Vladimirskaja_obl',
    'Ивановская область': 'Ivanovskaja_obl',
    'Костромская область': 'Kostromskaja_obl'
  };
  var темы = ['detskie-ploshchadki', 'blagoustroystvo', 'rezinovoe-pokrytie'];
  var out = [];
  Object.keys(слаги).forEach(function (регион) {
    темы.forEach(function (тема) {
      try {
        var r = fetch_('https://poisktenderov.ru/region/' + слаги[регион] + '/' + тема + '/');
        if (r.код === 200) {
          parsePoiskTenderov_(r.тело).forEach(function (t) { t.регион = регион; out.push(t); });
        }
      } catch (e) { /* источник необязательный */ }
      Utilities.sleep(600);
    });
  });
  return out;
}

function parsePoiskTenderov_(html) {
  var out = [];
  if (!html) { return out; }
  // карточки вида <a href="/tender/0171200001925002894">…</a> — берём номер и текст рядом
  var re = /href="[^"]*\/(?:tender|zakupka)\/(\d{11,25})[^"]*"[\s\S]{0,400}?<\/a>/g;
  var m;
  while ((m = re.exec(html)) !== null) {
    var кусок = m[0];
    out.push({
      номер: m[1],
      заказчик: '',
      предмет: clean_(кусок.replace(/<[^>]+>/g, ' ')).slice(0, 200),
      сумма: money_(кусок),
      ссылка: 'https://poisktenderov.ru/tender/' + m[1]
    });
  }
  return out;
}

/* ======================= КАРТОЧКА ЗАКУПКИ ======================= */

function enrich_(t) {
  var r = fetch_('https://zakupki.gov.ru/epz/order/notice/printForm/view.html?regNumber=' + t.номер);
  if (r.код !== 200) { return; }
  var txt = r.тело.replace(/<[^>]+>/g, ' ').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ');

  if (!t.инн) {
    var инн = txt.match(/ИНН[^0-9]{0,30}(\d{10,12})/);
    if (инн) { t.инн = инн[1]; }
  }
  var телефоны = [];
  var reTel = /(?:\+7|8)[\s\-\(]*\d{3,4}[\s\-\)]*\d{2,3}[\s\-]?\d{2}[\s\-]?\d{2}/g;
  var mt;
  while ((mt = reTel.exec(txt)) !== null && телефоны.length < 3) {
    var p = нормаТелефона_(mt[0]);
    if (телефоны.indexOf(p) < 0) { телефоны.push(p); }
  }
  t.телефоны = телефоны;
  var почта = txt.match(/[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,6}/);
  if (почта) { t.почта = почта[0]; }
  var срок = txt.match(/(?:Окончание подачи заявок|Дата и время окончания подачи заявок)[^0-9]{0,60}(\d{2}\.\d{2}\.\d{4})/);
  if (срок) { t.срок = срок[1]; }
  if (!t.заказчик) {
    var з = txt.match(/(?:Наименование заказчика|Заказчик)[^А-Яа-яA-Za-z]{0,20}([А-ЯA-Z][^,;]{5,120})/);
    if (з) { t.заказчик = clean_(з[1]); }
  }
}

/* ======================= ТРИГГЕРЫ ======================= */

function installTriggers() {
  removeTriggers();
  ScriptApp.newTrigger('scanDaily').timeBased().atHour(7).nearMinute(30).everyDays(1).create();
  ScriptApp.newTrigger('scanDaily').timeBased().atHour(14).nearMinute(30).everyDays(1).create();
  log_('installTriggers: ежедневно 07:30 и 14:30');
}

function removeTriggers() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'scanDaily') { ScriptApp.deleteTrigger(t); }
  });
}

/* ======================= ВСПОМОГАТЕЛЬНОЕ ======================= */

function fetch_(url) {
  var res = { код: 0, тело: '' };
  try {
    var r = UrlFetchApp.fetch(url, {
      muteHttpExceptions: true,
      followRedirects: true,
      headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36',
        'Accept-Language': 'ru-RU,ru;q=0.9'
      }
    });
    res.код = r.getResponseCode();
    res.тело = r.getContentText('UTF-8');
  } catch (e) {
    res.код = -1;
    res.тело = String(e);
  }
  return res;
}

function ensureSheet_(имя, заголовки) {
  var ss = SpreadsheetApp.getActive();
  var sh = ss.getSheetByName(имя);
  if (!sh) {
    sh = ss.insertSheet(имя);
    sh.appendRow(заголовки);
    sh.setFrozenRows(1);
    sh.getRange(1, 1, 1, заголовки.length).setFontWeight('bold').setBackground('#f1f3f4');
  }
  return sh;
}

function seenNumbers_(sheet) {
  var map = {};
  var last = sheet.getLastRow();
  if (last < 2) { return map; }
  var vals = sheet.getRange(2, 1, last - 1, 1).getValues();
  vals.forEach(function (r) { if (r[0]) { map[String(r[0]).trim()] = true; } });
  return map;
}

function оформление_(sheet) {
  var last = sheet.getLastRow();
  if (last < 2) { return; }
  sheet.getRange(2, 1, last - 1, HEADERS.length).setVerticalAlignment('top');
  sheet.getRange(2, 6, last - 1, 1).setNumberFormat('# ##0 ₽');
  sheet.getRange(2, 9, last - 1, 1).setNumberFormat('@'); // ссылки не превращать в даты
  sheet.getRange(2, 1, last - 1, 1).setNumberFormat('@');
  var widths = [150, 80, 220, 90, 300, 100, 130, 80, 90, 150, 160, 110, 90, 200];
  widths.forEach(function (w, i) { sheet.setColumnWidth(i + 1, w); });
}

function recordDiag_(имя, r, найдено) {
  try {
    var sh = ensureSheet_(CFG.листДиагностики, ['Когда', 'Источник', 'Код', 'Байт', 'Найдено', 'Начало ответа']);
    sh.appendRow([
      Utilities.formatDate(new Date(), 'Europe/Moscow', 'dd.MM.yyyy HH:mm'),
      имя, r.код, r.тело ? r.тело.length : 0, найдено,
      String(r.тело || '').replace(/\s+/g, ' ').slice(0, 180)
    ]);
  } catch (e) { log_('recordDiag: ' + e); }
}

function log_(msg) {
  console.log(msg);
}

function clean_(s) {
  return String(s || '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/\s+/g, ' ')
    .trim();
}

function money_(s) {
  var t = String(s || '').replace(/<[^>]+>/g, ' ').replace(/&nbsp;/g, ' ');
  var m = t.match(/(\d[\d\s\u00a0]{2,}(?:[.,]\d{1,2})?)/);
  if (!m) { return 0; }
  return Number(m[1].replace(/[\s\u00a0]/g, '').replace(',', '.')) || 0;
}

function fmt_(d) {
  var dd = ('0' + d.getDate()).slice(-2);
  var mm = ('0' + (d.getMonth() + 1)).slice(-2);
  return dd + '.' + mm + '.' + d.getFullYear();
}

function нормаТелефона_(raw) {
  var s = String(raw);
  var m = s.match(/[+8]?\s*\((\d{3,5})\)\s*(.*)/);
  if (m) { return форматТелефона_(m[1], m[2].replace(/\D/g, '')); }
  var d = s.replace(/\D/g, '');
  if (d.length === 11 && d.charAt(0) === '8') { d = '7' + d.slice(1); }
  if (d.length === 11 && d.charAt(0) === '7') { return форматТелефона_(d.slice(1, 4), d.slice(4)); }
  return '';
}

function форматТелефона_(код, ост) {
  if (ост.length === 7) { return '8 (' + код + ') ' + ост.slice(0, 3) + '-' + ост.slice(3, 5) + '-' + ост.slice(5); }
  if (ост.length === 6) { return '8 (' + код + ') ' + ост.slice(0, 2) + '-' + ост.slice(2, 4) + '-' + ост.slice(4); }
  if (ост.length === 5) { return '8 (' + код + ') ' + ост.slice(0, 1) + '-' + ост.slice(1, 3) + '-' + ост.slice(3); }
  return ост ? '8 (' + код + ') ' + ост : '';
}

function регионПо_(s) {
  var t = String(s || '').toLowerCase();
  if (t.indexOf('московская') >= 0) { return 'Московская область'; }
  if (t.indexOf('москва') >= 0) { return 'Москва'; }
  if (t.indexOf('ярослав') >= 0) { return 'Ярославская область'; }
  if (t.indexOf('владимир') >= 0) { return 'Владимирская область'; }
  if (t.indexOf('иванов') >= 0) { return 'Ивановская область'; }
  if (t.indexOf('костром') >= 0) { return 'Костромская область'; }
  return '';
}

function этоШколаИлиСад_(текст) {
  var t = String(текст || '').toLowerCase();
  for (var i = 0; i < CFG.стопСловаЗаказчика.length; i++) {
    if (t.indexOf(CFG.стопСловаЗаказчика[i]) >= 0) { return true; }
  }
  return false;
}
