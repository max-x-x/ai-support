// Refresh the organizer calculator with one measured synthetic server demo.
import fs from 'node:fs/promises';
import path from 'node:path';
import { FileBlob, SpreadsheetFile } from '@oai/artifact-tool';
const root=path.resolve(import.meta.dirname,'../..');
const out=path.join(root,'outputs/submission-2026-11-27');
await fs.mkdir(out,{recursive:true});
const workbook=await SpreadsheetFile.importXlsx(await FileBlob.load(path.join(root,'outputs/01a2190c-512c-7a11-8ac2-a76ace09cb3a/economics.xlsx')));
const economy=workbook.worksheets.getItem('Экономика');
const audit=workbook.worksheets.getItem('Замеры');
const template=workbook.worksheets.getItem('Расчёт');
if(process.argv.includes('--inspect')){
 console.log((await workbook.inspect({kind:'table',range:'Экономика!A3:F17',include:'values,formulas',tableMaxRows:15,tableMaxCols:6,maxChars:2500})).ndjson);
 const preview=await workbook.render({sheetName:'Экономика',range:'A1:F17',scale:1,format:'png'});
 await fs.writeFile(path.join(out,'economics-before.png'),new Uint8Array(await preview.arrayBuffer()));
 process.exit(0);
}
const measured=JSON.parse(await fs.readFile(path.join(root,'artifacts/submission/economics-measured.json'),'utf8'));
const samples=measured.samples.filter(s=>s.eligible);
if(samples.length!==1)throw Error('One explicitly rated synthetic server demo is required');
const requests=measured.requests.filter(r=>r.conversation_id===samples[0].conversation_id);
if(!requests.length||requests.length>6||requests.some(r=>r.cost_rub===null||r.mode!=='polza'||r.usage.prompt_tokens===null||r.usage.completion_tokens===null||r.usage.cached_tokens===null))throw Error('Incomplete model billing');
const snapshot=JSON.parse(await fs.readFile(path.join(root,'artifacts/submission/daily-budget.json'),'utf8'));
const templateFormulas=template.getRange('I8:I13').formulas;
const set=(s,a,v)=>{s.getRange(a).values=[[v]];};
audit.getRange('A5:H10').clear({applyTo:'contents'});
const turns=[...new Set(requests.map(r=>r.turn_id))];
for(const [index,r] of requests.entries()){
 audit.getRange(`A${index+5}:H${index+5}`).values=[[r.id,turns.indexOf(r.turn_id)+1,r.usage.prompt_tokens,r.usage.completion_tokens,r.usage.cached_tokens,Number(r.cost_rub),r.finished_at?(Date.parse(r.finished_at)-Date.parse(r.started_at))/1000:null,r.status]];
}
set(audit,'A1','Замер на публичном стенде · синтетический демонстрационный диалог');
set(audit,'A2','Синтетическая демонстрация на https://demo.itc-hub.ru/: выбор лицензии, скидка, документы и передача менеджеру. Это измерение расходов, не оценка качества на реальных клиентах.');
set(audit,'A3',`Полных обращений: 1; сообщений клиента: ${samples[0].customer_messages}; HTTP-вызовов модели: ${requests.length}. Все продолжения с инструментами включены.`);
set(audit,'A12','Итого');
set(audit,'A14','Источник: журнал нового стенда, API /api/staff/economics, 27.11.2026. Суммы — подтверждённые usage.cost_rub Polza в RUB. Клиентские тексты и секреты не выгружались.');
set(audit,'A15','Модель openai/gpt-6-luna-pro через Polza → OpenAI. Включён только финальный демонстрационный диалог. Репетиции и проверка размещения учтены в общем журнале стенда отдельно.');
set(audit,'A16',`Синтетический диалог: ${samples[0].conversation_id}; оценка клиента: ${samples[0].outcome}. После ответа ИИ показаны документы и помощь менеджера. Embeddings не вызываются.`);
set(economy,'B3',requests.length);set(economy,'B4',samples[0].customer_messages);set(economy,'B5',1);
set(economy,'A2','Замер выполнен на публичном HTTPS-стенде. Один синтетический диалог не доказывает точность или долю автоматизации. Сопровождение и стоимость часа не заданы.');
set(economy,'D13','Фактическая аренда нового сервера; без домена и сопровождения. Пусто означает, что цена не предоставлена.');
set(economy,'A39','Стенд: https://demo.itc-hub.ru/. Суточный лимит ИИ 150 ₽ по Москве — ограничение расходов, а не прогноз потребления. Сопровождение включает обновления, TLS, резервирование.');
set(economy,'A38','Тариф Polza → openai: https://polza.ai/api/v1/models?include_providers=true; снимок от 27.11.2026. Фактическое списание приведено отдельно от расчёта по прайсу.');
set(template,'A16','1 запрос = 1 сообщение клиента; продолжения с инструментами включены. Факт — один синтетический диалог на публичном HTTPS-стенде 27.11.2026.\nPolza → OpenAI, тариф RUB от 27.11.2026; F9 учитывает кэш по прайсу. USD/RUB не применяется.\nПустые расходы на хостинг, сопровождение и труд не заменяются нулём. Суточный лимит 150 ₽ не является прогнозом себестоимости.');
const hosting=process.env.SERVER_MONTHLY_RUB;
if(hosting){const value=Number(hosting);if(!Number.isFinite(value)||value<0)throw Error('Invalid hosting price');set(economy,'B13',value);}
set(economy,'A19','Хостинг за весь период');
economy.getRange('B19').formulas=[['=IF(ISNUMBER(B13),B13*B12,"Нет данных")']];
set(economy,'C19','₽');set(economy,'D19','Аренда × месяцы; отдельно от сопровождения и модели');
economy.getRange('B19').setNumberFormat('#,##0.00');
workbook.recalculate();
const actual=requests.reduce((sum,r)=>sum+Number(r.cost_rub),0);
if(Math.abs(economy.getRange('B6').values[0][0]-actual)>1e-8)throw Error('Cost reconciliation failed');
if(economy.getRange('B23').values[0][0]!=='Нет данных')throw Error('Missing maintenance must not become zero');
if(JSON.stringify(templateFormulas)!==JSON.stringify(template.getRange('I8:I13').formulas))throw Error('Organizer formulas changed');
const initial=economy.getRange('B21').values[0][0];set(economy,'B11',1000);workbook.recalculate();
if(Math.abs(economy.getRange('B21').values[0][0]-2*initial)>1e-8)throw Error('Volume sensitivity failed');
set(economy,'B11',500);workbook.recalculate();
console.log((await workbook.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!',options:{useRegex:true,maxResults:30},summary:'Formula error scan'})).ndjson);
for(const [name,range,file] of [['Расчёт','A1:I16','calculator'],['Замеры','A1:H16','measurements'],['Экономика','A1:F42','economics']]){
 const image=await workbook.render({sheetName:name,range,scale:1,format:'png'});
 await fs.writeFile(path.join(out,file+'.png'),new Uint8Array(await image.arrayBuffer()));
}
await (await SpreadsheetFile.exportXlsx(workbook)).save(path.join(out,'economics.xlsx'));
await fs.writeFile(path.join(out,'verification.json'),JSON.stringify({requests:requests.length,actual,forecast:economy.getRange('B21:B29').values,template:template.getRange('I13').values,templateFormulasPreserved:true,dailyCap:snapshot.permit.cap_rub},null,2));
console.log(JSON.stringify({requests:requests.length,actual,output:path.join(out,'economics.xlsx')}));
