// Regional rainfall screen. Never sends MAVLink commands or changes a mission.
(() => {
  const el = id => document.getElementById('rain' + id);
  const text = (id, s) => { el(id).textContent = s; };
  const node = (tag, content) => {
    const n = document.createElement(tag);
    if (content != null) n.textContent = content;
    return n;
  };
  const date = seconds => new Date((seconds + 25200) * 1000).toISOString().slice(0,16).replace('T',' ');
  const clock = t => date(t).slice(-5);
  const mm = total => total.toFixed(1) + ' mm';
  let map, dot, owner, key, history = [], version = 0, timer, expires, enabled = false;
  const active = () => appState.activeTab === 'flood' && appState.user?.authenticated && owner === appState.user.username;
  const coords = () => [el('Lat').valueAsNumber, el('Lon').valueAsNumber];
  // The demo uses a separate threshold and never writes to the live form or log.
  const trieuKhuc = [20.98059,105.80228];
  const catalog=[{"name": "Hoàn Kiếm", "lat": 21.03, "lon": 105.85}, {"name": "Ba Đình", "lat": 21.04, "lon": 105.82}, {"name": "Tây Hồ", "lat": 21.07, "lon": 105.82}, {"name": "Cầu Giấy", "lat": 21.03, "lon": 105.79}, {"name": "Đống Đa", "lat": 21.01, "lon": 105.83}, {"name": "Hai Bà Trưng", "lat": 21.0, "lon": 105.86}, {"name": "Thanh Xuân", "lat": 20.99, "lon": 105.81}, {"name": "Hoàng Mai", "lat": 20.97, "lon": 105.86}, {"name": "Long Biên", "lat": 21.04, "lon": 105.91}, {"name": "Hà Đông", "lat": 20.97, "lon": 105.78}, {"name": "Bắc Từ Liêm", "lat": 21.07, "lon": 105.76}, {"name": "Nam Từ Liêm", "lat": 21.01, "lon": 105.76}, {"name": "Triều Khúc", "lat": 20.98, "lon": 105.8}, {"name": "Văn Điển", "lat": 20.95, "lon": 105.85}, {"name": "Trâu Quỳ", "lat": 21.02, "lon": 105.94}, {"name": "Đông Anh", "lat": 21.14, "lon": 105.85}, {"name": "Sóc Sơn", "lat": 21.26, "lon": 105.85}, {"name": "Mê Linh", "lat": 21.18, "lon": 105.72}, {"name": "Đan Phượng", "lat": 21.09, "lon": 105.67}, {"name": "Hoài Đức", "lat": 21.07, "lon": 105.7}, {"name": "Phúc Thọ", "lat": 21.11, "lon": 105.54}, {"name": "Sơn Tây", "lat": 21.14, "lon": 105.5}, {"name": "Tây Đằng", "lat": 21.2, "lon": 105.42}, {"name": "Thạch Thất", "lat": 21.05, "lon": 105.58}, {"name": "Quốc Oai", "lat": 20.99, "lon": 105.64}, {"name": "Chúc Sơn", "lat": 20.92, "lon": 105.71}, {"name": "Kim Bài", "lat": 20.86, "lon": 105.77}, {"name": "Thường Tín", "lat": 20.87, "lon": 105.86}, {"name": "Phú Xuyên", "lat": 20.74, "lon": 105.91}, {"name": "Vân Đình", "lat": 20.73, "lon": 105.77}, {"name": "Đại Nghĩa", "lat": 20.68, "lon": 105.75}];
  catalog.forEach((p,i)=>el('District').add(new Option(p.name,i)));
  el('District').value='12';
  const scenarios=[
    {name:'Mưa nhẹ',rain:[1,2,3]},
    {name:'Mưa tăng dần',rain:[8,15,28]},
    {name:'Mưa dồn dập',rain:[45,65,25]},
    {name:'Mưa rồi tạnh',rain:[48,0,0]}
  ];
  let demo=false,stage=0,playback=null,previousView;
  const locationDemo=()=>catalog[Number(el('District').value)]||catalog[12];
  function pauseDemo(){
    clearInterval(playback);playback=null;text('Play','▶ Phát diễn biến');
  }
  function displayCase(index,announce=true){
    if(!demo||!active())return;
    stage=index;
    const step=scenarios[index],place=locationDemo();
    text('MapLabel',place.name+' · Mô phỏng');
    [...el('Cases').children].forEach((b,i)=>b.setAttribute('aria-pressed',String(i===stage)));
    if(!el('TestLimit').checkValidity()){
      pauseDemo();clear('MÔ PHỎNG · Nhập ngưỡng từ 0,1 đến 999 mm.');return;
    }
    const flow=Number(el('Drain').value),minute=Number(el('Minute').value);
    text('Flow',flow+' mm/giờ');
    let depth=0,peak=0,peakTime=0,acc=0,current=0,trend=0;
    const samples=[0];
    for(let i=1;i<=180;i++){
      const r=step.rain[Math.floor((i-1)/60)]/60;
      const prev=depth;
      depth=Math.max(0,depth+(0.8*r-flow/60)*5/10);
      if(depth>peak){peak=depth;peakTime=i;}
      if(i<=minute){acc+=r;current=depth;trend=depth-prev;}
      if(i%15===0)samples.push(depth);
    }
    const state=current<0.05?'Chưa đọng nước':trend>0?'Nước đang dâng':trend<0?'Nước đang rút':'Mực nước ổn định';
    text('Step','Phút '+minute+' / 180 · '+state);
    text('Depth',current.toFixed(1)+' cm');
    text('Balance','Mưa tích lũy '+mm(acc)+' · Đỉnh giả lập '+peak.toFixed(1)+' cm'+(peak?' ở phút '+peakTime:''));
    el('Curve').replaceChildren();
    samples.forEach((d,i)=>{
      const bar=node('button');bar.type='button';bar.style.height=(8+d/Math.max(peak,1)*70)+'px';
      bar.title='Phút '+i*15+' · '+d.toFixed(1)+' cm';bar.setAttribute('aria-label',bar.title);
      bar.setAttribute('aria-pressed',String(i*15===minute));
      bar.onclick=()=>{pauseDemo();el('Minute').value=i*15;displayCase(stage,false);};
      el('Curve').append(bar);
    });
    const now=Math.floor(Date.now()/1000);
    const hours=Array.from({length:24},(_,i)=>({end:(Math.floor(now/3600)+i+1)*3600,mm:step.rain[i]??0,chance:null}));
    render({hours,fetched:now},el('TestLimit').valueAsNumber,{...step,depth:Number(current.toFixed(1))},announce);
    const reached=acc+1e-8>=el('TestLimit').valueAsNumber;
    const color=current>=0.05?'#b91c40':reached?'#c05411':'#087e93';
    pin(color,false);
    el('Alert').style.setProperty('--ink',color);
    el('Alert').style.setProperty('--tint',current>=0.05?'#ffe4ea':reached?'#fff1df':'#e5f5f7');
    text('Alert','MÔ PHỎNG · '+state+' · '+(reached?'Đã đạt':'Chưa đạt')+' ngưỡng mưa tích lũy');
  }
  scenarios.forEach((step,i)=>{
    const b=node('button');b.type='button';
    b.append(node('strong',step.name),node('span',step.rain.join(' / ')+' mm'));
    b.onclick=()=>{pauseDemo();el('Minute').value=60;displayCase(i);};
    el('Cases').append(b);
  });
  for(const id of ['TestLimit','Minute','Drain','District'])el(id).oninput=()=>{
    pauseDemo();displayCase(stage,false);
  };
  el('Play').onclick=()=>{
    if(playback){pauseDemo();return;}
    if(!el('TestLimit').reportValidity())return;
    if(+el('Minute').value>=180)el('Minute').value=0;
    text('Play','Ⅱ Tạm dừng');
    playback=setInterval(()=>{
      if(!demo||!active()){pauseDemo();return;}
      el('Minute').value=Number(el('Minute').value)+15;
      displayCase(stage,false);
      if(+el('Minute').value>=180)pauseDemo();
    },1400);
    displayCase(stage,false);
  };
  // City data uses public reference points only. Individual GPS coordinates stay in the point form.
  let cityMap, pins, cityTimer, cityVersion=0, cityRows=[], cityUntil=0, citySource='';
  function stopCity(){
    cityVersion++;cityAbort?.abort();
    clearTimeout(cityTimer);
    el('CityRefresh').disabled=false;
  }
  function cityMapInit() {
    if(!window.L){text('CityMap','Không tải được bản đồ. Chọn khu vực trong bảng.');return;}
    if(cityMap){cityMap.invalidateSize();return;}
    cityMap=L.map('rainCityMap',{scrollWheelZoom:false}).setView([21.02,105.8],10);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{
      maxZoom:19,referrerPolicy:'strict-origin',
      attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>'
    }).addTo(cityMap);
    pins=L.layerGroup().addTo(cityMap);
  }
  const fold=s=>s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/đ/g,'d');
  const cityLimit=()=>el('Limit').checkValidity()?el('Limit').valueAsNumber:null;
  function chooseArea(row){
    if(!active() || demo) return;
    if(cityLimit()===null){el('Limit').reportValidity();return;}
    select(row.lat,row.lon);
    if(map) map.setView([row.lat,row.lon],13,{animate:false});
    if(row.hours && Date.now()<cityUntil) {
      enabled=true;
      render(row,cityLimit());
      stampArea(row);
    } else if(cityNotice.includes('đang tải')||cityNotice.startsWith('Đang cập nhật')){
      waitingArea=row.name;clear('Đang chờ dự báo '+row.name+' từ MET Norway…');
    } else {
      enabled=true;
      refresh();
    }
    text('MapLabel',row.name);
    drawCity();
    el('Form').scrollIntoView({block:'start',behavior:'smooth'});
  }
  function drawCity(){
    pins?.clearLayers();
    el('Areas').replaceChildren();
    if(!cityRows.length) return;
    const limit=cityLimit(), timedOut=Date.now()>=cityUntil;
    const valid=cityRows.filter(r=>r.hours && !timedOut);
    const exceeded=valid.filter(r=>limit!==null && r.totals[3]>=limit);
    text('CityStatus', cityNotice+(timedOut?'Chưa có dự báo còn hạn':limit===null?'Cần ngưỡng mưa hợp lệ':
      exceeded.length+' / '+valid.length+' điểm đạt ngưỡng '+mm(limit)+' trong 3 giờ'+
      (valid.length<cityRows.length?' · '+(cityRows.length-valid.length)+' điểm thiếu dữ liệu':'')));
    const term=fold(el('Find').value.trim());
    const sort=Number(el('Sort').value);
    const list=cityRows.filter(r=>fold(r.name).includes(term)).sort((a,b)=>
      (sort ? (b.totals?.[sort]??-1)-(a.totals?.[sort]??-1) : 0)||a.name.localeCompare(b.name,'vi'));
    const [lat,lon]=coords();
    for(const row of list){
      const ok=!!row.hours && !timedOut;
      const selected=lat===row.lat && lon===row.lon;
      const wet=ok && limit!==null && row.totals[3]>=limit;
      const tr=node('tr'), cell=node('td'), btn=node('button',row.name);
      tr.classList.toggle('wet',wet);
      tr.classList.toggle('selected',selected);
      btn.type='button';btn.onclick=()=>chooseArea(row);
      cell.append(btn);tr.append(cell);
      for(const count of [1,3,24]) tr.append(node('td',ok?row.totals[count].toFixed(1):'—'));
      el('Areas').append(tr);
      if(pins){
        const marker=L.circleMarker([row.lat,row.lon],{radius:selected?10:7,color:selected?'#10264a':'white',weight:2,fillOpacity:1,
          fillColor:!ok||limit===null?'#778292':wet?'#bd490e':'#087e93'});
        marker.bindTooltip(node('span',row.name+' · '+(ok?mm(row.totals[3])+' / 3 giờ':'Thiếu dữ liệu')));
        marker.on('click',()=>chooseArea(row)).addTo(pins);
      }
    }
    if(!list.length){
      const tr=node('tr'),td=node('td','Không tìm thấy khu vực. Có thể chọn tọa độ bên dưới.');
      td.colSpan=4;tr.append(td);el('Areas').append(tr);
    }
  }
  let radar,radarClock,radarAbort;
  function stopRadar(){
    clearTimeout(radarClock);radarAbort?.abort();radar?.remove();radar=null;
  }
  async function updateRadar(){
    stopRadar();
    if(!el('Radar').checked){text('RadarTime','');return;}
    if(!active()||demo||!cityMap)return;
    const control=radarAbort=new AbortController();
    const timeout=setTimeout(()=>control.abort(),6500);
    text('RadarTime','Đang lấy ảnh radar…');
    try{
      const res=await fetch('https://api.rainviewer.com/public/weather-maps.json',
        {signal:control.signal,credentials:'omit',referrerPolicy:'no-referrer',redirect:'error'});
      const data=await res.json(), frame=data.radar.past.at(-1);
      if(control!==radarAbort||!active()||demo||!el('Radar').checked)return;
      const age=Date.now()/1000-frame.time;
      if(!res.ok||!Number.isFinite(age)||age>1800||age< -300||
          data.host!=='https://tilecache.rainviewer.com'||!/^\/v2\/radar\/[a-z0-9]+$/i.test(frame.path)) throw Error();
      const layer=radar=L.tileLayer(data.host+frame.path+'/256/{z}/{x}/{y}/2/1_0.png',{
        maxNativeZoom:7,maxZoom:19,opacity:0.66,referrerPolicy:'no-referrer',
        attribution:'<a href="https://www.rainviewer.com/" target="_blank" rel="noopener">RainViewer</a>'});
      let failed=false;
      layer.on('tileerror',()=>{failed=true;if(layer===radar)text('RadarTime','Thiếu ảnh radar ở vùng đang xem.');});
      layer.on('load',()=>{if(!failed && layer===radar)text('RadarTime','Khung ảnh '+date(frame.time)+' · Giờ Việt Nam');});
      layer.addTo(cityMap);
    }catch{
      if(control===radarAbort && active() && !demo && el('Radar').checked)
        text('RadarTime','Ảnh radar quá cũ hoặc không tải được.');
    }finally{
      clearTimeout(timeout);
      if(control===radarAbort && active() && !demo && el('Radar').checked)
        radarClock=setTimeout(updateRadar,600000);
    }
  }
  el('Radar').onchange=updateRadar;
  let cityAbort, cityNotice='', backupUntil=0, waitingArea='';
  function installRows(rows,source){
    const first=rows.find(r=>r.hours?.length===24);
    if(!first) return false;
    const deadline=Math.min(first.fetched+900,first.hours[0].end)*1000;
    if(deadline<=Date.now()) return false;
    cityUntil=deadline;
    citySource=source;
    cityRows=rows.map(r=>({...r,totals:r.hours?Object.fromEntries([1,3,24].map(n=>[n,Math.round(r.hours.slice(0,n).reduce((v,h)=>v+h.mm,0)*100)/100])):null}));
    const updated=first.updated?' · Bản tin mẫu '+date(first.updated):' · Tải lúc '+date(first.fetched);
    text('CityTime',source+updated+' · Tính từ '+clock(first.hours[0].end-3600)+' giờ Việt Nam');
    drawCity();
    const match=cityRows.find(r=>r.name===waitingArea && r.hours);
    if(match && coords()[0]===match.lat && coords()[1]===match.lon){
      waitingArea='';enabled=true;render(match,cityLimit());stampArea(match);
    }
    return true;
  }
  function stampArea(row){
    el('Stamp').append(' · '+row.name+' · '+citySource);
    if(row.updated) text('Stamp',row.name+' · MET Norway · Bản tin '+date(row.updated)+' · Tải lúc '+date(row.received)+' · Giờ Việt Nam');
  }
  async function backup(seq){
    const valid=()=>seq===cityVersion && active() && !demo;
    const start=Date.now();
    let have=false;
    while(valid()){
      const control=new AbortController();
      cityAbort=control;
      const timer=setTimeout(()=>control.abort(),4500);
      let data;
      try{
        const first=cityRows.find(r=>fold(r.name)===fold(el('Find').value.trim()))?.name || 'Thanh Xuân';
        const result=await _k230AuthedFetch('/api/flood/backup?first='+encodeURIComponent(first),{signal:control.signal,cache:'no-store'});
        if(!result.ok)break;
        data=await result.json();
      }catch{break;}finally{clearTimeout(timer);}
      if(!valid())return;
      const more=data.pending>0 && Date.now()-start<28000;
      cityNotice='Open-Meteo tạm gián đoạn · MET Norway'+(more?' đang tải '+data.pending+' điểm':'')+' · ';
      have=installRows(data.rows,'MET Norway') || have;
      if(!have)drawCity();
      if(!more)break;
      await new Promise(done=>setTimeout(done,1800));
    }
    if(!valid())return;
    if(waitingArea){
      clear('Chưa nhận được dự báo cho '+waitingArea+'. Hãy thử Xem dự báo riêng cho điểm này.');
      waitingArea='';
    }
    cityNotice=have?'Nguồn dự phòng MET Norway · ':'Chưa lấy được dữ liệu từ cả hai nguồn · ';
    drawCity();
    if(!have && Date.now()>=cityUntil)text('CityTime','Có thể thử lấy trực tiếp bên dưới hoặc mở mô phỏng.');
    cityTimer=setTimeout(loadCity,have?Math.max(1000,cityUntil-Date.now()+600):300000);
  }
  async function loadCity(){
    if(demo || appState.activeTab!=='flood')return;
    if(!active()){
      text('CityStatus','Đang chờ đăng nhập để lấy dự báo Hà Nội…');
      clearTimeout(cityTimer);
      cityTimer=setTimeout(()=>{
        if(appState.activeTab!=='flood'||demo)return;
        if(appState.user?.authenticated)window.dsmartRainTab('flood');
        else text('CityStatus','Hãy đăng nhập và bấm Cập nhật Hà Nội.');
      },1200);
      return;
    }
    stopCity();
    const seq=cityVersion, direct=el('Direct').checked;
    cityMapInit();
    if(!cityRows.length || Date.now()>=cityUntil){
      cityRows=catalog;cityUntil=0;text('CityTime','');
    }
    cityNotice='Đang cập nhật Hà Nội · ';drawCity();fitCity();
    if(el('Radar').checked&&!radar&&!radarClock)updateRadar();
    el('CityRefresh').disabled=true;
    const controller=cityAbort=new AbortController(), timeout=setTimeout(()=>controller.abort(),8500);
    const opts={signal:controller.signal,cache:'no-store'};
    try {
      if(!direct && backupUntil>Date.now()){await backup(seq);return;}
      const response=await _k230AuthedFetch('/api/flood/hanoi'+(direct?'?catalog=true':''),opts);
      const data=await response.json();
      if(seq!==cityVersion || !active() || demo)return;
      if(!response.ok){
        const problem=Error(typeof data.detail==='string'?data.detail:'Không lấy được dự báo Hà Nội.');
        problem.auth=[401,403].includes(response.status);
        throw problem;
      }
      let rows=data;
      if(direct){
        const query='latitude='+data.map(p=>p.lat).join(',')+'&longitude='+data.map(p=>p.lon).join(',');
        const res=await fetch('https://api.open-meteo.com/v1/forecast?'+query+
          '&hourly=precipitation,precipitation_probability&forecast_days=3&timezone=Asia%2FHo_Chi_Minh&timeformat=unixtime',
          {...opts,credentials:'omit',referrerPolicy:'no-referrer',redirect:'error'});
        if(!res.ok)throw Error('Open-Meteo · HTTP '+res.status);
        const raw=await res.json();
        if(!Array.isArray(raw)||raw.length!==data.length)throw Error('Thiếu danh sách điểm dự báo.');
        rows=data.map((p,i)=>{
          try{
            if((raw[i]?.location_id??i)!==i)throw Error();
            return {...p,...directWindow(raw[i],p.lat,p.lon)};
          }catch{return {...p,hours:null};}
        });
      }
      if(seq!==cityVersion || !active() || demo)return;
      cityNotice='';
      if(!installRows(rows,direct?'Open-Meteo trực tiếp':'Open-Meteo qua D-Smart'))throw Error('Dữ liệu thiếu hoặc hết hạn.');
      if(waitingArea){waitingArea='';enabled=true;refresh();}
      cityTimer=setTimeout(loadCity,cityUntil-Date.now()+500);
    }catch(err){
      if(seq!==cityVersion || !active() || demo)return;
      if(!direct&&!err.auth){
        backupUntil=Date.now()+300000;
        await backup(seq);
      }else{
        if(waitingArea){waitingArea='';clear('Không tải được điểm đã chọn. Hãy thử lại sau.');}
        cityNotice=(err.name==='Error'?err.message:'Không tải được dự báo')+' · ';
        drawCity();cityTimer=setTimeout(loadCity,900000);
      }
    }finally{
      clearTimeout(timeout);
      if(seq===cityVersion)el('CityRefresh').disabled=false;
    }
  }
  function fitCity(){
    if(cityMap && pins.getLayers().length)
      cityMap.fitBounds(pins.getLayers().map(m=>m.getLatLng()),{padding:[18,18],maxZoom:13,animate:false});
  }
  el('Find').oninput=()=>{drawCity();fitCity();};
  el('Sort').onchange=drawCity;
  el('CityRefresh').onclick=loadCity;
  el('Direct').onchange=loadCity;
  function setDemo(on, resume=true) {
    ++version;
    clearTimeout(timer);clearTimeout(expires);pauseDemo();
    demo=on;waitingArea='';
    if(on){
      stopRadar();radarClock=null;
      const term=fold(el('Find').value.trim());
      const idx=catalog.findIndex(r=>term?fold(r.name)===term:r.lat===coords()[0]&&r.lon===coords()[1]);
      if(idx>=0 && (term||enabled))el('District').value=idx;
      el('Minute').value=0;
    }
    stopCity();
    el('').classList.toggle('testing',on);
    el('Scenarios').hidden=!on;
    el('Toggle').setAttribute('aria-expanded',String(on));
    text('Toggle',on?'Thoát mô phỏng':'Mô phỏng mưa ngập');
    text('Tag',on?'MÔ PHỎNG · DỮ LIỆU GIẢ LẬP':'THỬ CẢNH BÁO');
    text('ChartTitle',on?'Mưa mô phỏng · 24 giờ':'Lượng mưa theo giờ · 24 giờ');
    text('Legend',on?'Ba cột đầu là lượng mưa đặt sẵn. Các giờ còn lại giả định không mưa.':'Mỗi cột đại diện cho một giờ, bắt đầu từ giờ hiện tại.');
    text('MapLabel',on?'Triều Khúc · Mô phỏng':'Điểm theo dõi');
    if(on){
      if(map) {
        previousView=[map.getCenter(),map.getZoom()];
        map.setView(trieuKhuc,15,{animate:false});
      }
      el('TestLimit').value=el('Limit').checkValidity()?el('Limit').value:'30';
      displayCase(0);
    } else {
      if(map && previousView) map.setView(...previousView,{animate:false});
      el('Submit').disabled=false;
      clear('Chưa đánh giá · Bấm Xem dự báo');
      if (resume) loadCity();
      if (resume && enabled) refresh();
    }
  }
  el('Toggle').onclick=()=>setDemo(!demo);
  function pin(color, center) {
    const pair = demo ? [locationDemo().lat,locationDemo().lon] : coords();
    if (!pair.every(Number.isFinite) || Math.abs(pair[0]) > 90 || Math.abs(pair[1]) > 180) {
      text('Point', 'Tọa độ chưa hợp lệ');
      dot?.remove(); dot = null;
      return;
    }
    text('Point', pair.map(x => x.toFixed(4)).join(', '));
    if (!map) return;
    if (!dot) dot = L.circleMarker(pair,{radius:11,weight:3,color:'white',fillOpacity:1}).addTo(map);
    dot.setLatLng(pair).setStyle({fillColor:color});
    if (center) map.setView(pair, map.getZoom(), {animate:false});
  }
  function clear(message, center=false) {
    clearTimeout(expires);
    text('Alert', message);
    text('Pending', message.startsWith('Chưa đánh giá')
      ? 'Chọn điểm theo dõi rồi bấm Xem dự báo để hiển thị 24 cột lượng mưa.'
      : message);
    el('Alert').removeAttribute('style');
    el('Metrics').replaceChildren();
    el('Bars').replaceChildren();
    text('Stamp','');
    pin('#687b8e',center);
  }
  function changed() {
    version++;waitingArea='';
    enabled = false;
    text('MapLabel',cityRows.find(r=>r.lat===coords()[0] && r.lon===coords()[1])?.name || 'Điểm theo dõi');
    if(!demo)drawCity();
    el('Submit').disabled = false;
    clear('Chưa đánh giá · Bấm Xem dự báo',true);
  }
  function select(lat, lon) {
    el('Lat').value = lat.toFixed(5);
    el('Lon').value = lon.toFixed(5);
    changed();
  }
  function initMap() {
    if (map) { map.invalidateSize(); return; }
    if (!window.L) {
      text('Map','Không tải được bản đồ. Bạn vẫn có thể nhập tọa độ.');
      return;
    }
    text('Map','');
    map = L.map('rainMap',{scrollWheelZoom:false}).setView([21.03,105.85],12);
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{
      maxZoom:19, referrerPolicy:'strict-origin',
      attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>'
    });
    const note = el('MapNote').textContent;
    const retry = el('Retry');
    tiles.on('tileerror',()=>{
      retry.hidden=false;
      text('MapNote','Thiếu nền bản đồ. Bạn vẫn có thể nhập tọa độ và bấm Xem dự báo.');
    });
    tiles.on('load',()=>{
      const images = [...tiles.getContainer().querySelectorAll('img')];
      if (images.length && images.every(img=>img.naturalWidth>0)) {
        retry.hidden=true;
        text('MapNote',note);
      }
    });
    retry.onclick=()=>{retry.hidden=true; text('MapNote','Đang tải lại…'); tiles.redraw();};
    tiles.addTo(map);
    map.on('click',e=>{if(!demo) select(e.latlng.lat,e.latlng.lng);});
  }
  function renderLog() {
    el('Log').replaceChildren();
    for (const r of history) {
      const tr = node('tr');
      for (const s of [date(r.t), r.lat + ', ' + r.lon, mm(r.sum), mm(r.limit), r.label+' · '+(r.source==='MET Norway'?'MET Norway':'Open-Meteo')]) tr.append(node('td',s));
      el('Log').append(tr);
    }
    if (!history.length) {
      const tr = node('tr'), td = node('td','Chưa có bản ghi.');
      td.colSpan = 5;
      tr.append(td); el('Log').append(tr);
    }
    el('CSV').disabled = !history.length;
  }
  function remember(r) {
    if (!history.some(x=>x.t===r.t && x.lat===r.lat && x.lon===r.lon && x.limit===r.limit && x.sum===r.sum)) {
      history = [r,...history].slice(0,100);
      try { localStorage.setItem(key,JSON.stringify(history)); }
      catch { text('Storage','Không thể lưu lâu dài trên thiết bị. Hãy xuất CSV trước khi đóng.'); }
    }
    renderLog();
  }
  function render(data, limit, sample=null, announce=true) {
    const hours = data.hours;
    const validUntil = Math.min(data.fetched+900,hours[0].end)*1000;
    if (hours.length!==24 || validUntil<=Date.now()) throw Error('Dự báo đã hết hạn. Kiểm tra đồng hồ và tải lại.');
    const total = n=>Math.round(hours.slice(0,n).reduce((a,h)=>a+h.mm,0)*100)/100;
    const sum = total(3), high = sum>=limit;
    const peak = hours.reduce((a,h)=>a.mm>=h.mm?a:h);
    const label = high ? 'Đạt ngưỡng mưa' : 'Dưới ngưỡng mưa';
    const water = sample && sample.depth>0;
    const color = water ? '#b91c40' : high ? '#c05411' : '#087e93';
    text('Pending','');
    text('Alert',high ? 'Nguy cơ ngập do mưa · Kiểm tra thực địa' : 'Dự báo dưới ngưỡng mưa đã chọn');
    if(sample) text('Alert','MÔ PHỎNG · '+(water?'Còn nước trên mặt đường · ':'')+label.toLowerCase());
    el('Alert').style.setProperty('--ink',color);
    el('Alert').style.setProperty('--tint',water?'#ffe4ea':high?'#fff1df':'#e5f5f7');
    pin(color,true);
    const start = hours[0].end-3600;
    el('Metrics').replaceChildren();
    for (const [name,value] of [
      ['Mưa '+clock(start)+' – '+clock(hours[2].end),mm(sum)],
      sample ? ['Độ sâu nước giả lập',sample.depth+' cm'] : ['Xác suất mưa giờ hiện tại',hours[0].chance==null?'Chưa rõ':hours[0].chance+'%'],
      ['Tổng 24 giờ',mm(total(24))],
      [peak.mm ? 'Cao nhất '+date(peak.end-3600).slice(5) : 'Cao nhất trong 1 giờ',mm(peak.mm)]]) {
      const line = node('div'); line.append(node('span',name),node('strong',value)); el('Metrics').append(line);
    }
    text('Stamp','Lấy dữ liệu lúc '+date(data.fetched)+' · Giờ Việt Nam. Tổng 3 giờ tính từ đầu giờ hiện tại.');
    el('Bars').replaceChildren();
    for (const h of hours) {
      const col = node('div'), bar = node('i');
      bar.style.height = Math.max(2,96*h.mm/Math.max(peak.mm,0.1))+'px';
      if (!h.mm) bar.style.background='#cbd5e1';
      col.title=date(h.end-3600)+' · '+mm(h.mm)+(h.chance==null?'':' · '+h.chance+'%');
      col.append(node('b',h.mm),bar,node('span',clock(h.end-3600).slice(0,2)+'h'));
      el('Bars').append(col);
    }
    if(!sample){
      const sums=hours.slice(0,22).map((_,i)=>Math.round(hours.slice(i,i+3).reduce((a,h)=>a+h.mm,0)*100)/100);
      const best=sums.indexOf(Math.max(...sums));
      const range=date(hours[best].end-3600).slice(5)+' – '+clock(hours[best+2].end);
      const line=node('div');line.append(node('span','3 giờ mưa nhiều nhất · '+range),node('strong',mm(sums[best])));
      el('Metrics').append(line);
      if(!high && sums[best]>=limit){
        text('Alert','Dưới ngưỡng trong 3 giờ đầu · Dự kiến đạt ngưỡng lúc '+range);
        el('Alert').style.setProperty('--ink','#ac4707');el('Alert').style.setProperty('--tint','#fff1df');
      }
    }
    if(sample) {
      [...el('Bars').children].forEach((c,i)=>{c.lastChild.textContent='+'+i+'h';c.title='Giờ thứ '+(i+1)+' · '+mm(hours[i].mm);});
      el('Metrics').children[0].firstChild.textContent='Tổng kịch bản 3 giờ';
      el('Metrics').children[3].firstChild.textContent='Mưa lớn nhất trong 1 giờ';
      text('Stamp',locationDemo().name+' · '+sample.name+' · Ngưỡng thử '+mm(limit)+' trong 3 giờ. Không ghi lịch sử thật.');

      return;
    }
    remember({t:data.received||data.fetched,lat:data.lat,lon:data.lon,sum,limit,label,source:data.source||'Open-Meteo'});
    if (high) showToast('Mưa dự báo '+mm(sum)+' trong 3 giờ. Cần kiểm tra nguy cơ ngập.','warning');
    clearTimeout(expires);
    expires=setTimeout(()=>{ if(active() && enabled) refresh(); },validUntil-Date.now()+1000);
  }
  function directWindow(raw,lat,lon) {
    const now=Math.floor(Date.now()/1000), start=now-now%3600;
    const h=raw?.hourly;
    const idx=Array.isArray(h?.time)?h.time.indexOf(start+3600):-1;
    if(idx<0 || raw.hourly_units?.precipitation!=='mm')
      throw Error('Thiếu dữ liệu giờ hiện tại. Kiểm tra ngày giờ trên máy.');
    const hours=Array.from({length:24},(_,offset)=>{
      const i=idx+offset, end=start+(offset+1)*3600;
      const mm=h.precipitation?.[i], chance=h.precipitation_probability?.[i];
      if(h.time[i]!==end || !Number.isFinite(mm) || mm<0)
        throw Error('Open-Meteo không trả đủ 24 giờ mưa hợp lệ.');
      return {end,mm,chance:Number.isFinite(chance)&&chance>=0&&chance<=100?chance:null};
    });
    return {hours,lat:Number(lat),lon:Number(lon),fetched:now};
  }
  async function refresh() {
    if (demo || !active() || !enabled || !el('Form').checkValidity()) return;
    clearTimeout(timer);
    const request = ++version;
    const [lat,lon] = coords(), limit=el('Limit').valueAsNumber;
    el('Submit').disabled=true;
    clear('Đang lấy dự báo…',true);
    const direct=el('Direct').checked;
    const abort=new AbortController(), timeout=setTimeout(()=>abort.abort(),16000);
    try {
      const x=lat.toFixed(2), y=lon.toFixed(2);
      const hit=cityRows.find(r=>r.lat===lat&&r.lon===lon&&r.hours);
      if(hit&&Date.now()<cityUntil&&direct===(citySource==='Open-Meteo trực tiếp')){
        render(hit,limit);stampArea(hit);return;
      }
      if(!direct && cityNotice && (cityNotice.startsWith('Đang cập nhật')||cityNotice.includes('đang tải'))){
        const pending=catalog.find(r=>r.lat===lat&&r.lon===lon);
        if(pending){waitingArea=pending.name;clear('Đang cập nhật dự báo '+waitingArea+'…');return;}
      }
      const opts={signal:abort.signal,cache:'no-store'};
      // Never forward the GCS session token to the external service.
      const res=direct
        ? await fetch('https://api.open-meteo.com/v1/forecast?latitude='+x+'&longitude='+y+
          '&hourly=precipitation,precipitation_probability&forecast_days=3&timezone=Asia%2FHo_Chi_Minh&timeformat=unixtime',
          {...opts,credentials:'omit',referrerPolicy:'no-referrer',redirect:'error'})
        : await _k230AuthedFetch('/api/flood/forecast?lat='+x+'&lon='+y,opts);
      const raw=await res.json().catch(()=>null);
      if(request!==version || !active() || demo) return;
      if(res.status===429) throw Error('Giới hạn lượt truy cập. Hãy thử lại sau.');
      if(!res.ok) throw Error(!direct && typeof raw?.detail==='string'?raw.detail:'HTTP '+res.status+' khi lấy dự báo.');
      if(!raw) throw Error('Phản hồi dự báo không đúng định dạng.');
      const data=direct?directWindow(raw,x,y):raw;
      render(data,limit);
      el('Stamp').append(direct?' · Trực tiếp từ Open-Meteo':' · Qua máy chủ D-Smart');
    } catch (err) {
      if (request!==version || !active() || demo) return;
      const why=err.name==='AbortError'?'Hết thời gian chờ.':err.name==='Error'?err.message:'Không kết nối được. Kiểm tra mạng.';
      const help=!direct && !/Giới hạn|401|403/.test(why)?' Có thể chọn lấy trực tiếp rồi bấm Xem dự báo.':'';
      clear('Chưa xác định · '+why+help);
      timer=setTimeout(refresh,900000);
    } finally {
      clearTimeout(timeout);
      if(request===version) el('Submit').disabled=false;
    }
  }
  el('Form').addEventListener('input',changed);
  el('Form').addEventListener('submit',e=>{e.preventDefault();enabled=true;refresh();});
  el('Local').onclick=()=>select(...trieuKhuc);
  el('GPS').onclick=()=>{
    if (!apState.connected || apState.is_mock || !apState.link_alive || !apState.navigation_ready ||
        Date.now()-apLastTelemetry>3000 || !_apIsValidCoord(apState.lat,apState.lon))
      return showToast('Cần GPS 3D và vị trí UAV thật vừa cập nhật. Bạn có thể chọn điểm trên bản đồ.','warning');
    select(Number(apState.lat),Number(apState.lon));
  };
  el('CSV').onclick=()=>{
    const csv=['Gio VN,Vi do,Kinh do,Mua 3h (mm),Nguong (mm),Danh gia,Nguon',
      ...history.map(r=>[date(r.t),r.lat,r.lon,r.sum,r.limit,r.label,r.source==='MET Norway'?'MET Norway':'Open-Meteo'].join(','))].join('\r\n');
    const a=node('a'); a.href=URL.createObjectURL(new Blob(['\ufeff',csv],{type:'text/csv;charset=utf-8'}));
    a.download='du-bao-mua.csv'; a.click(); setTimeout(()=>URL.revokeObjectURL(a.href),3000);
  };
  el('Print').onclick=()=>{el('').classList.add('rain-print');try{window.print();}finally{el('').classList.remove('rain-print');}};
  function fitRainScreen(){
    if(appState.activeTab==='flood' && innerWidth<960 && !document.getElementById('geminiSidebar').classList.contains('hidden'))
      document.getElementById('btnCollapseSidebar').click();
  }
  window.addEventListener('resize',fitRainScreen);
  window.dsmartRainTab=tab=>{
    version++;clearTimeout(timer);clearTimeout(expires);
    stopCity();
    if (demo) setDemo(false,false);
    if (tab!=='flood'){stopRadar();radarClock=null;return;}
    if (owner!==appState.user.username) {
      owner=appState.user.username; key='dsmart.rain.v1.'+owner;
      enabled=false;history=[];cityRows=[];cityUntil=0;el('Radar').checked=false;
      el('Form').reset();
      el('Find').value='';
      try {
        const rows=JSON.parse(localStorage.getItem(key)||'[]');
        history=rows.filter(r=>r && [r.t,r.lat,r.lon,r.limit,r.sum].every(Number.isFinite) &&
          r.t>0 && r.t<1e11 && ['Đạt ngưỡng mưa','Dưới ngưỡng mưa'].includes(r.label)).slice(0,100);
      } catch {}
    }
    fitRainScreen();
    initMap();renderLog();loadCity();
    if(enabled) refresh();else changed();
  };
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden || !active() || demo)return;
    if(cityRows.length && Date.now()>=cityUntil)loadCity();
    if(enabled)refresh();
  });
})();
