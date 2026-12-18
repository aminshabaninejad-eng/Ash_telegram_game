const tg=window.Telegram?.WebApp;tg?.ready();tg?.expand();
const headers=()=>({'Content-Type':'application/json','X-Telegram-Init-Data':tg?.initData||''});let state=null,tab='home',busy=false;
const $=id=>document.getElementById(id);function toast(t){$('toast').textContent=t;setTimeout(()=>$('toast').textContent='',2500)}
async function api(url,opts={}){const r=await fetch(url,{...opts,headers:{...headers(),...(opts.headers||{})}});const d=await r.json();if(!r.ok)throw Error(d.detail||'خطا در ارتباط با سرور');return d}
function render(){if(!state)return;$('balance').textContent=Number(state.balance).toLocaleString('en-US');$('energyText').textContent=`${state.energy} / ${state.energy_max}`;$('energyBar').style.width=`${Math.max(0,state.energy/state.energy_max*100)}%`;$('income').textContent=state.hourly_income;$('taps').textContent=Number(state.total_taps).toLocaleString('en-US');$('refs').textContent=state.referrals;renderPanel()}
async function refresh(){try{state=await api('/api/me');render()}catch(e){toast(e.message)}}
async function tap(){if(busy||!state||state.energy<1)return;busy=true;try{const d=await api('/api/tap',{method:'POST',body:JSON.stringify({taps:1})});state.balance=d.balance;state.energy=d.energy;state.total_taps++;render()}catch(e){toast(e.message)}finally{busy=false}}
$('tap').addEventListener('click',tap);
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{tab=b.dataset.tab;document.querySelectorAll('nav button').forEach(x=>x.classList.toggle('active',x===b));renderPanel()});
function renderPanel(){const p=$('panel');if(tab==='home'){
if(tab==='home'){
p.innerHTML='<h3>به بازی ASH خوش آمدی</h3><p>با ضربه روی لوگو ASH جمع کن، کارت‌ها را ارتقا بده و دوستانت را دعوت کن.</p><div class="item"><div><b>ابزار آزمایشی</b><p>افزودن موجودی برای تست خرید ارتقا</p></div><button id="devAddBalance">افزودن ۱۰۰۰ ASH</button></div>';
$('devAddBalance').onclick=async()=>{
try{
const d=await api('/api/dev/add-balance',{method:'POST'});
toast('۱۰۰۰ ASH آزمایشی اضافه شد');
await refresh();
}catch(e){toast(e.message)}
};
return;
}
}
if(tab==='upgrade'){p.innerHTML='<h3>فروشگاه ارتقا</h3>'+state.upgrades.map(x=>`<div class="item"><div><b>${x.name}</b><p>${x.description} · مالکیت: ${x.owned}</p><small>${x.cost.toLocaleString()} ASH</small></div><button data-buy="${x.id}">خرید</button></div>`).join('');p.querySelectorAll('[data-buy]').forEach(b=>b.onclick=async()=>{try{await api('/api/upgrades/buy',{method:'POST',body:JSON.stringify({upgrade_id:b.dataset.buy})});toast('ارتقا خریداری شد');await refresh()}catch(e){toast(e.message)}});return}
if(tab==='friends'){api('/api/referral').then(d=>{p.innerHTML=`<h3>دعوت دوستان</h3><p>با دعوت دوستان، در نسخه بعدی پاداش معرفی فعال می‌شود.</p><div class="item"><small style="direction:ltr;overflow-wrap:anywhere">${d.link}</small><button id="copyLink">کپی لینک</button></div><p>تعداد دعوت موفق: ${d.referrals}</p>`;$('copyLink').onclick=()=>navigator.clipboard?.writeText(d.link).then(()=>toast('لینک کپی شد')).catch(()=>toast(d.link))}).catch(e=>toast(e.message));return}
if(tab==='tasks'){p.innerHTML='<h3>مأموریت‌ها</h3>'+state.tasks.map(x=>`<div class="item"><div><b>${x.title}</b><p>جایزه: ${x.reward} ASH</p></div><button data-task="${x.id}" ${x.claimed||!x.completed?'disabled':''}>${x.claimed?'دریافت شد':x.completed?'دریافت جایزه':'تکمیل نشده'}</button></div>`).join('');p.querySelectorAll('[data-task]').forEach(b=>b.onclick=async()=>{try{await api('/api/tasks/claim',{method:'POST',body:JSON.stringify({task_id:b.dataset.task})});toast('جایزه دریافت شد');await refresh()}catch(e){toast(e.message)}})}}
refresh();setInterval(refresh,15000);
