const $ = id => document.getElementById(id);
const fields = [
  ['weight','Насыщенность',300,800,1,500], ['width','Ширина, %',75,125,1,100],
  ['slant','Наклон, °',-12,12,1,0], ['tracking','Трекинг, ‰ em',-35,100,1,0],
  ['roundness','Скругление',0,1,.01,.25]
];
let imported = false, file = null, meta = null, version = 0, selection = 0;
let timer, liveFace, exportURL, note = '';
let bases = {}, familyEdited = false;
for (const [key,label,min,max,step,value] of fields) {
  const wrap = document.createElement('div');
  wrap.innerHTML = '<label for="'+key+'">'+label+'<output id="'+key+'-out"></output></label><input type="range" id="'+key+'">';
  $('sliders').append(wrap);
  Object.assign($(key), {min,max,step,value});
  $(key).oninput = schedule;
}
async function post(path, body, json=false) {
  const response = await fetch(path, {method:'POST',headers:json?{'Content-Type':'application/json'}:{},body:json?JSON.stringify(body):body});
  if (!response.ok) throw new Error((await response.json()).error || 'Ошибка сервера');
  return response;
}
function clearExport() {
  if(exportURL) URL.revokeObjectURL(exportURL);
  exportURL = null;
  $('save').disabled = $('print').disabled = true;
}
function schedule() {
  const current = ++version;
  clearTimeout(timer);
  clearExport();
  const params = {name:$('family').value.trim()};
  for (const [key] of fields) {
    const input = $(key);
    $(key+'-out').textContent = input.disabled ? '—' : input.value;
    if (!input.disabled) params[key] = Number(input.value);
  }
  if (imported && !file) return;
  if (!imported) {
    if (!bases[$('base').value]) return;
    params.base = $('base').value;
  }
  $('status').textContent = 'Собираем образец…';
  const uploadedFile = file;
  timer = setTimeout(async () => {
    try {
      const response = uploadedFile ? await post('/api/transform?'+new URLSearchParams(params),uploadedFile) : await post('/api/generate',params,true);
      const blob = await response.blob();
      if(current !== version) return;
      const font = await new FontFace('Specimen'+current,await blob.arrayBuffer()).load();
      if(current !== version) return;
      document.fonts.add(font);
      if(liveFace) document.fonts.delete(liveFace);
      liveFace = font;
      $('specimen').style.fontFamily = $('alphabet').style.fontFamily = font.family;
      exportURL = URL.createObjectURL(blob);
      $('save').disabled = $('print').disabled = false;
      $('status').textContent = note;
    } catch (err) {
      if(current === version) $('status').textContent = err.message;
    }
  },160);
}
function configureControls() {
  const base = bases[$('base').value];
  const weight = $('weight');
  const axis = imported ? meta?.weight : base && {min:base.weightMin, max:base.weightMax};
  const oldWeight = Number(weight.value);
  weight.min = axis?.min ?? 300;
  weight.max = axis?.max ?? 800;
  weight.value = Math.min(Number(weight.max), Math.max(Number(weight.min), oldWeight));
  weight.disabled = !axis || Number(weight.min) === Number(weight.max);
  $('roundness').disabled = imported || !base?.supportsRoundness;
}

function setInputs(params) {
  if (!imported) $('base').value = params.base || 'display';
  configureControls();
  for (const [key,,,,,value] of fields) {
    $(key).value = params[key] ?? (key === 'weight' && imported ? meta?.weight?.default ?? value : value);
  }
  if (!familyEdited) $('family').value = params.name || 'Litera Studio';
  schedule();
}

$('base').onchange = () => {
  configureControls();
  for (const variant of $('variants').children) variant.setAttribute('aria-pressed','false');
  schedule();
};
async function match(preview = false) {
  const current = ++selection;
  $('match').disabled = true;
  $("status").textContent = "Подбираем параметры по описанию…";
  try {
    const result = await (await post('/api/style',{prompt:$('prompt').value,preview},true)).json();
    if(current !== selection) return;
    const sources = {
      ollama: 'Стиль подобран моделью Ollama.',
      api: 'Стиль подобран через OpenAI API.',
      rules: 'Стиль подобран по локальным правилам.'
    };
    const usesApi = result.provider === 'api';
    $('match').textContent = usesApi ? 'Подобрать через OpenAI API' : 'Подобрать варианты';
    note = preview && usesApi
      ? 'Начальный образец собран локально. Кнопка подбора отправит описание в OpenAI.'
      : [sources[result.mode], ...result.warnings].join(' ');
    bases = result.bases;
    const options = Object.entries(bases).map(([id, base]) => new Option(base.title, id));
    $('base').replaceChildren(...options);
    $('base-control').hidden = !options.length;
    $('variants').replaceChildren();
    for(const variant of result.variants) {
      const b = document.createElement('button');
      b.textContent = variant.title;
      b.title = bases[variant.params.base]?.title || variant.title;
      b.onclick = () => {
        for(const sibling of $('variants').children) sibling.setAttribute('aria-pressed',String(sibling===b));
        setInputs(variant.params);
      };
      $('variants').append(b);
    }
    $('variants').firstChild.click();
  } catch(err) {
    if(current === selection) $('status').textContent = err.message;
  } finally {
    if(current === selection) $('match').disabled = false;
  }
}
function switchMode(isFile) {
  ++selection; ++version; clearTimeout(timer); clearExport();
  imported=isFile; file=null; meta=null; note=''; bases={}; familyEdited=false;
  $('base-control').hidden=true; $('base').replaceChildren();
  if(liveFace) {document.fonts.delete(liveFace);liveFace=null;}
  $('file').value=''; $('details').textContent=''; $('variants').replaceChildren();
  $('new').setAttribute('aria-pressed',String(!isFile)); $('import').setAttribute('aria-pressed',String(isFile));
  $('prompts').hidden=isFile; $('uploads').hidden=!isFile;
  $('status').textContent=isFile?'Выберите исходный шрифт.':'';
  if(isFile) setInputs({}); else match(true);
}
$('file').onchange = async () => {
  const current = ++selection, candidate = $('file').files[0];
  ++version;clearTimeout(timer);clearExport();file=null;meta=null;$('details').textContent='';
  if(liveFace){document.fonts.delete(liveFace);liveFace=null;}
  if(!candidate){$('status').textContent='Выберите исходный шрифт.';return;}
  try {
    if(candidate.size>4194304) throw new Error('Файл больше 4 МиБ.');
    const info = await (await post('/api/import',candidate)).json();
    if(current!==selection) return;
    file=candidate; meta=info; familyEdited=false;
    $('details').textContent=info.family+' · '+info.glyphCount+' глифов';
    note=info.missing.length?'Отсутствуют символы: '+info.missing.join(' '):'Все символы проектного набора присутствуют.';
    setInputs({name:(info.family.slice(0,48)+' Studio')});
  } catch(err) {if(current===selection) $('status').textContent=err.message;}
};
$('new').onclick=()=>switchMode(false); $('import').onclick=()=>switchMode(true);
$('match').onclick=()=>match(); $('family').oninput=()=>{familyEdited=true;schedule();};
$('save').onclick=()=>{if(exportURL){const a=document.createElement('a');a.href=exportURL;a.download=$('family').value+'.ttf';a.click();}};
switchMode(false);
$('print').onclick=()=>window.print();
