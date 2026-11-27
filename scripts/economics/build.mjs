// Rebuild the Phase 6 workbook from immutable inputs and the measured pilot.
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { FileBlob, SpreadsheetFile } from '@oai/artifact-tool';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const output = path.join(root, 'outputs/01a2190c-512c-7a11-8ac2-a76ace09cb3a');
await fs.mkdir(output, { recursive: true });
const workbook = await SpreadsheetFile.importXlsx(await FileBlob.load(path.join(root, 'data/raw/2026-11-26/economics.xlsx')));
const template = workbook.worksheets.getItemAt(0);
if (process.argv.includes('--inspect')) {
  console.log((await workbook.inspect({kind: 'workbook,sheet,table', maxChars: 3000, tableMaxRows: 4, tableMaxCols: 9})).ndjson);
  console.log((await workbook.inspect({kind: 'region', sheetId: template.name, range: 'A1:I16', maxChars: 7000})).ndjson);
  console.log(JSON.stringify({formulas: template.getRange('I8:I13').formulas, inputs: template.getRange('A8:I16').values}));
  const preview = await workbook.render({sheetName: template.name, range: 'A1:I16', scale: 1, format: 'png'});
  await fs.writeFile(path.join(output, 'template-before.png'), new Uint8Array(await preview.arrayBuffer()));
  process.exit(0);
}
const measured = JSON.parse(await fs.readFile(path.join(root, 'artifacts/phase6/economics-measured.json'), 'utf8'));
const pricing = JSON.parse(await fs.readFile(path.join(root, 'artifacts/phase6/model-pricing.json'), 'utf8'));
const rate = pricing.model.providers.find(p => p.name === 'openai').pricing;
if (rate.currency !== 'RUB') throw new Error('The authorized route must have RUB pricing');
const samples = measured.samples.filter(s => s.eligible);
const requests = measured.requests.filter(r => samples.some(s => s.conversation_id === r.conversation_id));
if (!requests.length || requests.some(r => r.cost_rub === null || ['prompt_tokens', 'completion_tokens', 'cached_tokens'].some(k => r.usage[k] === null))) throw new Error('Missing measurements: do not substitute zero');
if (requests.some(r => r.usage.prompt_tokens >= 272000 || r.model !== 'openai/gpt-6-luna-pro' || r.mode !== 'polza')) throw new Error('Different model or pricing tier needs a separate calculation');
const originalFormulas = template.getRange('I8:I13').formulas;
const audit = workbook.worksheets.add('Замеры');
const economy = workbook.worksheets.add('Экономика');
const last = 4 + requests.length;
const num = '#,##0.00000000;(#,##0.00000000);"—"';
const integer = '#,##0;(#,##0);"—"';
function cell(s, addr, value) { s.getRange(addr).values = [[value]]; }
function formula(s, addr, value) { s.getRange(addr).formulas = [[value]]; }
function band(s, range, title) {
  s.mergeCells(range); cell(s, range.split(':')[0], title);
  s.getRange(range).format = {fill: '#C91D3A', font: {bold: true, color: '#FFFFFF'}, rowHeight: 28};
}
function note(s, range, text) {
  s.mergeCells(range); cell(s, range.split(':')[0], text);
  s.getRange(range).format = {wrapText: true, verticalAlignment: 'center', rowHeight: 38, font: {color: '#505868', size: 10}};
}
audit.getRange(`A1:H${last + 8}`).format.font = {name: 'Arial', size: 11, color: '#202A36'};
audit.getRange('A:A').format.columnWidth = 41;
audit.getRange('B:E').format.columnWidth = 13;
audit.getRange('F:F').format.columnWidth = 17;
audit.getRange('G:G').format.columnWidth = 14;
audit.getRange('H:H').format.columnWidth = 18;
band(audit, 'A1:H1', 'Фактические вызовы · 27 ноября 2026');
note(audit, 'A2:H2', 'Синтетический пилот: подбор предложения со скидкой 5% и вопрос о закрывающих документах. Это измерение расходов, не оценка качества на реальных клиентах.');
note(audit, 'A3:H3', `Полных обращений: ${samples.length}; сообщений клиента: ${samples.reduce((n,s) => n+s.customer_messages,0)}; HTTP-вызовов модели: ${requests.length}. Все попытки и продолжения с инструментами включены.`);
audit.getRange('A4:H4').values = [['ID вызова', 'Ход', 'Вход, токены', 'Выход, токены', 'Кэш входа', 'Списано, ₽', 'Вызов, сек', 'Статус']];
audit.getRange('A4:H4').format = {fill: '#243346', font: {bold: true, color: '#FFFFFF'}, wrapText: true, rowHeight: 32};
const turns = [...new Set(requests.map(r => r.turn_id))];
audit.getRange(`A5:H${last}`).values = requests.map(r => [r.id, turns.indexOf(r.turn_id)+1, r.usage.prompt_tokens, r.usage.completion_tokens, r.usage.cached_tokens, Number(r.cost_rub), r.finished_at ? (Date.parse(r.finished_at)-Date.parse(r.started_at))/1000 : null, r.status]);
audit.getRange(`A5:H${last}`).format = {font: {color: '#1766AD'}, rowHeight: 25};
audit.getRange(`A5:A${last}`).format.font = {size: 9};
audit.getRange(`B5:E${last}`).setNumberFormat(integer);
audit.getRange(`F5:F${last}`).setNumberFormat(num);
audit.getRange(`G5:G${last}`).setNumberFormat('0.00');
cell(audit, `A${last+2}`, 'Итого');
for (const col of ['C','D','E','F']) formula(audit, `${col}${last+2}`, `=SUM(${col}5:${col}${last})`);
audit.getRange(`A${last+2}:H${last+2}`).format = {fill: '#EEF1F5', font: {bold: true}};
audit.getRange(`F${last+2}`).setNumberFormat(num);
audit.getRange(`C${last+2}:E${last+2}`).setNumberFormat(integer);
note(audit, `A${last+4}:H${last+4}`, 'Источник: локальный журнал provider_requests → artifacts/phase6/economics-measured.json. Суммы — usage.cost_rub Polza; валюта RUB. Платных embeddings нет: поиск PostgreSQL FTS + trigram.');
note(audit, `A${last+5}:H${last+5}`, 'Модель: openai/gpt-6-luna-pro; маршрут Polza → openai, без fallback. Идентификаторы вызовов позволяют сверить строки с журналом. Тексты, ключи и реквизиты в книгу не включены.');
note(audit, `A${last+6}:H${last+6}`, `Обращение: ${samples.map(s => s.conversation_id).join(', ')}. Исход ${samples.map(s => s.outcome).join(', ')} отмечен синтетическим клиентом после проверки ответов.`);

economy.getRange('A1:F43').format.font = {name: 'Arial', size: 11, color: '#202A36'};
economy.getRange('A:A').format.columnWidth = 40;
economy.getRange('B:B').format.columnWidth = 22;
economy.getRange('C:C').format.columnWidth = 14;
economy.getRange('D:F').format.columnWidth = 22;
economy.getRange('A1:F43').format.rowHeight = 25;
band(economy, 'A1:F1', 'Экономика · 500 обращений за 6 месяцев');
note(economy, 'A2:F2', 'Факты пилота и изменяемые допущения разделены. Маленькая выборка не доказывает долю автоматизации. Стоимость хостинга и труда ещё не задана.');
const rows = [
  [3,'Вызовов модели',requests.length,'вызовов','Каждая HTTP-попытка, включая продолжения с инструментами'],
  [4,'Сообщений клиента',samples.reduce((n,s)=>n+s.customer_messages,0),'сообщений','Один запрос в организаторском шаблоне = одна реплика клиента'],
  [5,'Полных обращений',samples.length,'диалогов','Включены все вызовы диалога; есть явная оценка клиента'],
  [6,'Расход пилота',null,'₽','Подтверждённые списания; неизвестные суммы не заменяются нулём'],
  [7,'Факт на сообщение',null,'₽ / сообщение','Расход пилота / сообщения клиента'],
  [8,'Факт на обращение',null,'₽ / диалог','Расход пилота / полные обращения'],
  [9,'Прайс минус списание',null,'₽ / сообщение','Есть расхождение. По usage.cost_rub дешевле; причина не установлена'],
  [11,'Обращений за весь период',500,'диалогов','Это 500 за полгода, не 500 каждый месяц'],
  [12,'Продолжительность',6,'месяцев','Допущение базового сценария'],
  [13,'Хостинг в месяц',null,'₽ / месяц','Не выбран. Пусто ≠ ноль; ввести оценку для полного TCO'],
  [14,'Сопровождение в месяц',null,'₽ / месяц','Не определено: обновления, резервирование, эксплуатация'],
  [15,'Стоимость часа сотрудника',null,'₽ / час','Не предоставлена; ввести полную стоимость часа'],
  [16,'Ручное время на обращение',20,'минут','Допущение внутри диапазона ТЗ 15–30 минут'],
  [17,'Предполагаемая автоматизация',0.30,'доля','Сценарное допущение, не результат измерения'],
  [18,'Стоимость embeddings',0,'₽','Факт: текущая реализация не вызывает embedding API'],
  [21,'Модель на весь период',null,'₽','Стоимость целого пилотного диалога × обращения'],
  [22,'Постоянные расходы за период',null,'₽','Хостинг + сопровождение, умноженные на месяцы'],
  [23,'Всего расходов за период',null,'₽','Модель + постоянные расходы; без стоимости разработки'],
  [24,'Ручная обработка без агента',null,'часов','Обращения × минуты / 60'],
  [25,'Условно высвобожденное время',null,'часов','Только если предполагаемая доля автоматизации подтвердится'],
  [26,'Условная стоимость времени',null,'₽','Не гарантированная денежная экономия или сокращение штата'],
  [27,'Условный эффект после расходов',null,'₽','Стоимость высвобожденного времени минус TCO'],
  [28,'Модель по прайсу, с кэшем пилота',null,'₽ / период','Альтернативный прогноз по опубликованным ставкам, не по списанию'],
  [29,'Модель по прайсу, без кэша',null,'₽ / период','Сценарий: тот же объём входа/выхода, кэш не используется'],
  [31,'Вход без кэша',Number(rate.prompt_per_million),'₽ / 1 млн','Официальный прайс выбранного маршрута openai, не flex'],
  [32,'Выход',Number(rate.completion_per_million),'₽ / 1 млн','Включая billed completion tokens'],
  [33,'Чтение кэша входа',Number(rate.input_cache_read_per_million),'₽ / 1 млн','Кэш берётся из usage.prompt_tokens_details.cached_tokens'],
  [34,'Валюта',rate.currency,'','Пересчёта USD/RUB нет'],
  [35,'Дата тарифа',pricing.as_of,'','Тариф может измениться; в пилоте вход меньше 272 000 токенов'],
  [36,'Курс USD/RUB','Не применяется','','I3 исходного шаблона оставлено пустым: все цены в RUB'],
];
for (const [r,label,value,unit,comment] of rows) {
  economy.getRange(`A${r}:C${r}`).values = [[label,value,unit]];
  economy.mergeCells(`D${r}:F${r}`); cell(economy, `D${r}`, comment);
  economy.getRange(`D${r}:F${r}`).format = {wrapText: true, font: {size: 10, color:'#505868'}};
  economy.getRange(`A${r}:F${r}`).format.rowHeight = 34;
}
for (const [r, title] of [[10,'Изменяемые допущения'],[20,'Прогноз на период'],[30,'Прайс · Polza → openai']]) band(economy, `A${r}:F${r}`, title);
economy.getRange('B11:B18').format = {fill:'#FFF2CC', font:{color:'#1766AD'}};
economy.getRange('B31:B35').format.font = {color:'#1766AD'};
economy.getRange('B6:B9').setNumberFormat(num);
economy.getRange('B13:B15').setNumberFormat('#,##0.00;(#,##0.00);"—"');
economy.getRange('B17').setNumberFormat('0.0%');
economy.getRange('A17:C17').format.font.italic = true;
economy.getRange('B21:B27').setNumberFormat('#,##0.00;(#,##0.00);"—"');
economy.getRange('B28:B29').setNumberFormat('#,##0.00;(#,##0.00);"—"');
economy.getRange('B31:B33').setNumberFormat('0.00000000');
const fspec = {
  B6:`=SUM('Замеры'!F5:F${last})`, B7:'=B6/B4', B8:'=B6/B5', B9:"='Расчёт'!I13-B7",
  B21:'=B8*B11+B18', B22:'=IF(COUNT(B13:B14)=2,SUM(B13:B14)*B12,"Нет данных")',
  B23:'=IF(ISNUMBER(B22),B21+B22,"Нет данных")', B24:'=B11*B16/60', B25:'=B11*B16*B17/60',
  B26:'=IF(ISNUMBER(B15),B25*B15,"Нет данных")', B27:'=IF(AND(ISNUMBER(B26),ISNUMBER(B23)),B26-B23,"Нет данных")',
  B28:"='Расчёт'!I13*B4/B5*B11", B29:`=(SUM('Замеры'!C5:C${last})*B31+SUM('Замеры'!D5:D${last})*B32)/1000000/B5*B11`,
};
for (const [addr, f] of Object.entries(fspec)) formula(economy, addr, f);
economy.getRange('B6').format.font.color = '#16733C';
economy.getRange('B9').conditionalFormats.add('cellIs', {operator:'greaterThan', formula:0.000001, format:{fill:'#FCE5E8', font:{color:'#AD1230',bold:true}}});
note(economy, 'A38:F38', 'Прайс: https://polza.ai/api/v1/models?include_providers=true (model=openai/gpt-6-luna-pro, provider=openai). Снимок: artifacts/phase6/model-pricing.json');
note(economy, 'A39:F39', 'Дополнительно при размещении: домен, TLS/reverse proxy, резервные копии и мониторинг; учесть их в хостинге/сопровождении. Отдельный поисковый кластер и брокер не требуются.');
note(economy, 'A40:F40', 'Разработка, внедрение, налоги и платные тарифы будущих каналов не оценены и не включены. Результат не является предложением хостинг-провайдера. Нагрузка на реальном потоке ещё не измерена.');
note(economy, 'A41:F41', 'Строка-пример 8 исходного шаблона исключена из I13. F9 — средневзвешенный тариф входа, рассчитанный из официальных ставок и фактической доли кэша, без подгонки к списанию.');
note(economy, 'A42:F42', 'Тесты fixture и исторические расходы разработки не входят в себестоимость этого пилота. Неуспешные HTTP-попытки внутри пилота включаются. При неизвестной стоимости требуется сверка, а не ноль.');

template.getRange('A9:B9').values = [['Ответ и инструменты', 'openai/gpt-6-luna-pro']];
formula(template, 'C9', "='Экономика'!B3/'Экономика'!B4");
formula(template, 'D9', `=SUM('Замеры'!C5:C${last})/'Экономика'!B3`);
formula(template, 'E9', `=SUM('Замеры'!D5:D${last})/'Экономика'!B3`);
formula(template, 'F9', `=((SUM('Замеры'!C5:C${last})-SUM('Замеры'!E5:E${last}))*'Экономика'!B31+SUM('Замеры'!E5:E${last})*'Экономика'!B33)/SUM('Замеры'!C5:C${last})`);
formula(template, 'G9', "='Экономика'!B32");
cell(template, 'H9', '₽');
template.getRange('A10:H10').values = [['Embeddings', 'Не вызываются', 0, 0, 0, 0, 0, '₽']];
template.getRange('A9:B10').format.wrapText = true;
template.getRange('A9:I10').format.rowHeight = 40;
template.getRange('C9:E10').setNumberFormat('0.00');
template.getRange('F9:G10').setNumberFormat('0.00000000');
template.getRange('I9:I13').setNumberFormat('0.00000000');
cell(template, 'A16', '1 запрос = 1 сообщение клиента; все продолжения с инструментами включены. Факт и TCO на 500 обращений за 6 месяцев — на листе «Экономика».\nPolza → openai, тариф RUB от 27.11.2026; F9 учитывает кэш по прайсу. USD/RUB не применяется; источник — лист «Экономика».\nПилот синтетический и малый. Хостинг, сопровождение и час сотрудника не заданы; пустые значения не считаются нулём.');
template.mergeCells('A16:I16');
template.getRange('A16:I16').format = {wrapText: true, verticalAlignment:'center', rowHeight: 66, font: {size: 10, color:'#505868', bold:false}};
template.mergeCells('A6:I6');
template.getRange('A6:I6').format = {wrapText:true, rowHeight:34};
if (JSON.stringify(originalFormulas) !== JSON.stringify(template.getRange('I8:I13').formulas)) throw new Error('Template formulas changed');
workbook.recalculate();
const cost = Number(measured.forecast.sample_cost_rub), unit = Number(measured.forecast.cost_per_conversation_rub);
if (Math.abs(economy.getRange('B6').values[0][0] - cost) > 1e-8 || Math.abs(economy.getRange('B8').values[0][0] - unit) > 1e-8) throw new Error('Measured cost does not reconcile');
if (economy.getRange('B23').values[0][0] !== 'Нет данных') throw new Error('Missing fixed cost must not become zero');
const initial = economy.getRange('B21').values[0][0];
cell(economy, 'B11', 1000); workbook.recalculate();
if (Math.abs(economy.getRange('B21').values[0][0]-initial*2)>1e-8) throw new Error('Volume sensitivity failed');
cell(economy, 'B11', 500);
cell(economy, 'B13', 1500); cell(economy, 'B14', 0); cell(economy, 'B15', 600); workbook.recalculate();
if (economy.getRange('B22').values[0][0] !== 9000 || economy.getRange('B26').values[0][0] !== 30000) throw new Error('Fixed cost or labor sensitivity failed');
for (const addr of ['B13','B14','B15']) cell(economy, addr, null);
workbook.recalculate();
const errors = [];
for (const [sheet, range] of [[template, 'A1:I16'], [audit, `A1:H${last+6}`], [economy, 'A1:F42']]) {
  for (const [r, row] of sheet.getRange(range).values.entries()) {
    for (const [c, value] of row.entries()) if (typeof value === 'string' && /^#(REF!|DIV\/0!|VALUE!|NAME\?|N\/A|NUM!)/.test(value)) errors.push({sheet:sheet.name, row:r+1, col:c+1, value});
  }
}
if (errors.length) throw new Error('Formula errors: '+JSON.stringify(errors));
const verification = {templateFormulasPreserved:true, row8Excluded:originalFormulas[5][0]==='=SUM(I9:I12)', sensitivityPassed:true, actual:cost, perMessage:economy.getRange('B7').values[0][0], template:template.getRange('I13').values[0][0], difference:economy.getRange('B9').values[0][0], forecast:economy.getRange('B21:B27').values, formulaErrors:errors};
await fs.writeFile(path.join(output, 'verification.json'), JSON.stringify(verification,null,2));
for (const [name, range, filename] of [['Расчёт','A1:I16','calculator'],['Замеры',`A1:H${last+6}`,'measurements'],['Экономика','A1:F42','economics']]) {
  const preview = await workbook.render({sheetName:name, range, scale:1.4, format:'png'});
  await fs.writeFile(path.join(output, filename+'.png'), new Uint8Array(await preview.arrayBuffer()));
}
await (await SpreadsheetFile.exportXlsx(workbook)).save(path.join(output, 'economics.xlsx'));
console.log(JSON.stringify(verification,null,2));
