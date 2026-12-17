const $=id=>document.getElementById(id), v=id=>$(id).value
let data,current,excluded=[],me=JSON.parse(sessionStorage.getItem('user')||'null')
const clock=t=>[Math.floor(t/60),t%60].map(n=>String(n).padStart(2,'0')).join(':')
const mins=s=>Number(s.slice(0,2))*60+Number(s.slice(3))
const msg=t=>$('notice').textContent=t
const action=(text,fn,parent=$('view'))=>{
  const b=document.createElement('button'); b.textContent=text;b.type='button'; b.onclick=fn;parent.append(b);return b
}
async function api(path,body,method=body?'POST':'GET'){
  const r=await fetch('/api/v1/'+path,{method,headers:{'Content-Type':'application/json',...(me?{Authorization:'Bearer '+me.token}:{})},body:JSON.stringify(body)})
  if(!r.ok)throw Error((await r.json()).detail||'Ошибка сервера')
  return r.json()
}
window.onunhandledrejection=e=>msg(e.reason.message)
function account(){ $('account').textContent=me?me.login+' · Выйти':'Войти' }
$('account').onclick=()=>{
  if(!me)return $('modal').showModal()
  me=null;sessionStorage.clear();account();catalog()
}
$('close').onclick=()=>$('modal').close()
$('auth').onsubmit=async e=>{
  e.preventDefault()
  try{
    me=await api(e.submitter.value,{login:v('username'),password:v('password')})
    sessionStorage.setItem('user',JSON.stringify(me));account();$('auth').reset();$('modal').close()
    msg('Вы вошли. Теперь можно сохранить маршрут или открыть свои планы.')
    if(me.editor)catalog()
  }catch(err){$('error').textContent=err.message}
}
function catalog(){
  msg('');$('view').innerHTML='<small>КАТАЛОГ</small><h2>Места для прогулки</h2><div class="grid" id="grid"></div>'
  for(const p of data.places){
    const c=document.createElement('div');c.className='card'
    c.innerHTML='<small>'+p.category+'</small><h3>'+p.name+'</h3><p>'+clock(p.opens)+' – '+clock(p.closes)+' · '+p.duration+' мин · '+p.price+' ₽</p>'
    action(excluded.includes(p.id)?'Вернуть':'Исключить',()=>{toggle(p.id);catalog()},c)
    if(me?.editor)action('Изменить',()=>edit(p),c)
    $('grid').append(c)
  }
}
function edit(p){
  $('view').innerHTML='<h2>'+p.name+'</h2><form id="edit">'+['Цена, ₽','Визит, мин','Открытие','Закрытие'].map((l,i)=>'<label>'+l+'<input required id="e'+i+'" type="'+(i<2?'number':'time')+'" value="'+[p.price,p.duration,clock(p.opens),clock(p.closes)][i]+'"></label>').join('')+'<button>Обновить</button></form>'
  $('edit').onsubmit=async e=>{
    e.preventDefault();Object.assign(p,await api('places/'+p.id,{price:+v('e0'),duration:+v('e1'),opens:mins(v('e2')),closes:mins(v('e3'))},'PUT'));catalog()
  }
}
function toggle(id){
  excluded=excluded.includes(id)?excluded.filter(x=>x!==id):[...excluded,id]
  $('excluded').replaceChildren()
  for(const x of excluded)action('× '+data.places.find(p=>p.id===x).name,()=>{toggle(x);catalog()},$('excluded'))
}
$('home').onclick=catalog
$('trip').onsubmit=async e=>{
  e.preventDefault();msg('Рассчитываем…')
  const interests=Array.from(document.querySelectorAll('#chips :checked'),x=>x.value)
  if(!interests.length)return msg('Выберите хотя бы один интерес')
  $('view').replaceChildren()
  try {
    current=await api('routes',{start:v('start'),finish:v('finish'),day:v('day'),begin:mins(v('begin')),end:mins(v('end')),budget:+v('budget'),count:+v('limit'),interests,exclude:excluded})
  } catch (err) {
    return msg(err.message)
  }
  show(current);$('view').scrollIntoView({block:'nearest'})
}
function scheme(p){
  const coords=[data.anchors[p.query.start],...p.stops.map(x=>[x.lat,x.lon]),data.anchors[p.query.finish]]
  const points=coords.map(([a,b])=>[Math.round(300+(b-37.62)*7700),Math.round(165-(a-55.75)*6400)])
  return '<svg viewBox="0 0 600 300" role="img" aria-label="Схема переходов"><polyline fill="none" stroke="#146452" stroke-width="4" stroke-dasharray="7 5" points="'+points.join(' ')+'"/>'+points.map(([x,y],i)=>'<circle cx="'+x+'" cy="'+y+'" r="14" fill="#134438"/><text x="'+x+'" y="'+(y+5)+'" text-anchor="middle" fill="white">'+(i===0?'С':i===points.length-1?'Ф':i)+'</text>').join('')+'</svg>'
}
function show(item){
  const p=item.plan,q=p.query;msg('')
  $('view').innerHTML='<small>'+q.day+' · '+p.stops.length+' МЕСТ</small><h2>'+clock(q.begin)+' — '+clock(p.finish)+' &nbsp; '+p.total+' ₽</h2>'+scheme(p)+'<p>Схема без привязки к улицам · '+q.start+' → '+q.finish+'</p><div id="steps"></div>'
  for(const [i,s] of p.stops.entries()){
    const c=document.createElement('div');c.className='card'
    c.innerHTML='<small>'+clock(s.visit)+' — '+clock(s.leave)+' · '+s.price+' ₽</small><h3>'+(i+1)+'. '+s.name+'</h3><p>Приход '+clock(s.arrival)+' · '+s.reason+'</p>'
    if(!item.id)action('Заменить',()=>{if(!excluded.includes(s.id))toggle(s.id);$('trip').requestSubmit()},c)
    $('steps').append(c)
  }
  if(!item.id)action('Сохранить маршрут',async()=>{
    if(!me)return $('modal').showModal()
    await api('saved-routes',item);msg('Маршрут сохранён в «Мои планы»')
  }).className='primary'
  else for(let n=1;n<=5;n++)action(n+' ★',async()=>{await api('saved-routes/'+item.id+'/rating',{value:n},'PUT');msg('Ваша оценка: '+n+' из 5')})
}
$('mine').onclick=async()=>{
  if(!me)return $('modal').showModal()
  const items=await api('saved-routes');msg('')
  $('view').innerHTML='<h2>Мои планы</h2>'+(items.length?'':'Пока нет сохранённых прогулок.')
  for(const x of items)action(x.plan.query.day+' · '+x.plan.stops[0].name+' · '+x.plan.total+' ₽ '+(x.rating?'★ '+x.rating:''),()=>show(x)).className='primary'
}
async function init(){
  account();data=await api('places')
  for(const key of Object.keys(data.anchors))for(const id of ['start','finish'])$(id).add(new Option(key,key))
  $('day').valueAsDate=new Date()
  $('chips').innerHTML=data.groups.map((g,i)=>'<label><input type="checkbox" '+(i<2?'checked':'')+' value="'+g+'">'+g+'</label>').join('')
  catalog()
}
init()
