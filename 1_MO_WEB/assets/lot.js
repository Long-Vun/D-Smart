document.getElementById('rainCity').insertAdjacentHTML('beforebegin',`<details class="box" id="sky"><summary>Ảnh mây vệ tinh · Himawari-9 / NASA GIBS</summary>
<div class="skyGrid"><div id="skyImage"><img id="skyPic" hidden alt="Ảnh hồng ngoại khu vực Bắc Bộ"><span>Hà Nội</span></div>
<div><small>HỒNG NGOẠI · KÊNH 13</small><h3 id="skyState" role="status">Chưa tải ảnh</h3>
<p>Ảnh khu vực Bắc Bộ, chấm cam tại Hà Nội. Tự tìm ảnh mới mỗi 10 phút khi mở mục này. Có độ trễ công bố. Ảnh mây không đo độ sâu ngập hoặc xác nhận mưa tại bãi.</p>
<p>JMA / Himawari-9 AHI qua NASA EOSDIS GIBS · <a href="https://worldview.earthdata.nasa.gov/?v=101,18,111,24&amp;l=Himawari_AHI_Band13_Clean_Infrared" target="_blank" rel="noopener noreferrer">Mở NASA Worldview ↗</a></p>
<p><a href="https://gis.earthdata.nasa.gov/portal/home/item.html?id=598df0e6fd674ab7855f448f7f6f0e39" target="_blank" rel="noopener noreferrer">Xem mưa vệ tinh NASA IMERG ↗</a> · Lưới khoảng 10 km, trễ khoảng 4 giờ.</p>
<button id="skyAgain">Tải lại ảnh</button></div></div></details>
`);
document.getElementById('rainCity').insertAdjacentHTML('beforebegin',`<section id="lot" class="box">
<div class="rainRow"><div><small>VỊ TRÍ THEO DÕI</small><h3 id="lotTitle">Chọn tâm bãi xe</h3></div><select id="lotPlace" aria-label="Khu vực"></select></div>
<form id="lotCoords"><label>Vĩ độ<input type="number" required min="-85" max="85" step="any" id="lotLat" placeholder="Vĩ độ"></label><label>Kinh độ<input type="number" required min="-180" max="180" step="any" id="lotLon" placeholder="Kinh độ"></label><button class="primary">Theo dõi điểm này</button></form>
<div id="lotLive" role="status">Chưa có dữ liệu thời tiết</div>
<div class="lotGrid">
<section id="lotMapBox"></section>
<section id="lotPanel">
<div class="rainRow"><small>VÙNG QUÉT UAV</small><button type="button" id="lotUSB">ESP32 E01 · USB</button></div>
<div id="lotStatus" role="status"></div>
<div id="lotStage" hidden>
<div id="lotView"></div><div class="lotTop"><b id="lotBadge"></b></div>
<div id="lotTools" class="lotTools"><button id="lotAbove">Từ trên</button><button id="lotReset">Góc xiên</button><button id="lotPlus">+</button><button id="lotMinus">−</button></div></div>
<div id="lotList"></div>
<p id="lotDesc">Chỉ hiện xe từ bản tin quét có GPS trong bán kính 50 m. Chấm xanh lam là UAV. Vị trí xe trong ảnh được tính từ góc trên trái.</p>
</section></div>
<p id="lotSource"></p><div id="lotWarning"></div>
<details><summary>Kết nối trạm đo mưa tại bãi</summary>
<p>Nếu có trạm, nhập URL HTTPS công khai trả JSON với lat, lon, time (giây Unix) và rain_mm_h (mm/giờ). Kiểm tra mỗi 15 giây, chỉ nhận số đo cách điểm chọn tối đa 100 m và không quá 90 giây. Không nhập khóa hoặc mật khẩu.</p>
<form id="lotStation"><input id="lotUrl" type="url" placeholder="https://…" aria-label="Địa chỉ trạm mưa"><button>Dùng trạm</button><button type="button" id="lotModel">Dùng Open-Meteo</button></form>
</details></section>`);
window.createLot=function(){
 document.getElementById('lotMapBox').append(document.getElementById('rainMap').closest('.box'));
 const el=id=>document.getElementById('lot'+id),text=(id,v)=>el(id).textContent=v;
 const standalone=location.protocol==='file:'||document.body.hasAttribute('data-scan-preview');
 const time=t=>new Date(t*1000).toLocaleTimeString('vi-VN',{timeZone:'Asia/Ho_Chi_Minh'});
 let visible=false,spot=null,epoch=0,map,layer,scene,threeLoading=false,scan=null,rate=0,scanTimer,weatherTimer,weatherExpiry,pollTimer,station='',stationSeq=0,request=null,previous='',since=0,rfUntil=0,waiting=false;
 const alive=()=>visible&&!document.hidden&&!!spot;
 const distance=(x,y)=>111320*Math.hypot(x-spot.lat,(y-spot.lon)*Math.cos(spot.lat*Math.PI/180));
 const point=(x,y)=>Number.isFinite(x)&&Number.isFinite(y)&&Math.abs(x)<=90&&Math.abs(y)<=180&&!!(x||y);
 const putMap=m=>{map=m;layer=L.layerGroup().addTo(map);setTimeout(()=>map.invalidateSize(),60)};
 function render(){
   el('Stage').hidden=!scan;
   if(!scan){scene?.show([],[],0);return}
   if(!scene){
     if(!window.THREE&&!threeLoading){
       threeLoading=true;const tag=document.createElement('script');tag.src='/assets/three160.js';
       tag.onerror=()=>{tag.dataset.failed='1';if(scan)render()};tag.onload=()=>{if(scan)render()};document.head.append(tag);return
     }
     if(!window.THREE&&threeLoading&&!document.querySelector('script[data-failed]'))return;
     scene=makeLotScene(el('View'))
   }
   scene.show(scan.cars,scan.slots,rate)
 }
 function reset(msg){
   clearTimeout(scanTimer);scan=null;layer?.clearLayers();el('List').replaceChildren();text('Status',msg);render()
 }
 function weather(message,value=0){
   rate=value;text('Live',message);el('Live').classList.toggle('raining',rate>0);
   if(scan)render()
 }
 async function getWeather(){
   if(!alive())return;
   const id=++stationSeq;
   request?.abort();clearTimeout(weatherTimer);
   const control=request=new AbortController(),timeout=setTimeout(()=>control.abort(),8500);
   const url=station||'https://api.open-meteo.com/v1/forecast?'+new URLSearchParams({
     latitude:spot.lat.toFixed(3),longitude:spot.lon.toFixed(3),current:'rain,showers',timeformat:'unixtime',timezone:'Asia/Ho_Chi_Minh'
   });
   try{
     const res=await fetch(url,{credentials:'omit',referrerPolicy:'no-referrer',cache:'no-store',redirect:'error',signal:control.signal});
     if(!res.ok)throw Error();
     const data=await res.json();if(id!==stationSeq||!alive())return;
     let t,v,ttl;
     const amount=x=>Number.isFinite(x)&&x>=0;
     if(station){
       if(!point(data.lat,data.lon)||distance(data.lat,data.lon)>100||!amount(data.rain_mm_h))throw Error();
       t=data.time;v=data.rain_mm_h;ttl=90;
     }else{
       const c=data.current,u=data.current_units;
       if(c.interval!==900||u.time!=='unixtime'||u.rain!=='mm'||u.showers!=='mm'||!amount(c.rain)||!amount(c.showers))throw Error();
       v=c.rain+c.showers;t=c.time;ttl=1200
     }
     const age=Date.now()/1000-t;
     if(!Number.isFinite(t)||age<0||age>=ttl)throw Error();
     weather((station?'Trạm đo tại bãi':'Ước tính Open-Meteo')+' · '+(v>0?'Có mưa':'Không mưa')+' · '+v.toFixed(2)+(station?' mm/h':' mm / 15 phút')+' · '+time(t)+' (VN)',station?v:4*v);
     clearTimeout(weatherExpiry);weatherExpiry=setTimeout(()=>weather('Bản tin đã hết hạn · Chưa rõ có mưa'),(ttl-age)*1000)
   }catch{if(id===stationSeq)weather('Chưa xác định lượng mưa · '+(station?'Trạm lỗi, quá xa hoặc số đo cũ':'Thiếu dữ liệu Open-Meteo còn hạn'))}
   finally{clearTimeout(timeout);if(id===stationSeq&&alive())weatherTimer=setTimeout(getWeather,station?15000:60000)}
 }
 function changeWeather(url){
  if(!spot)return;station=url;clearTimeout(weatherExpiry);weather('Đang kiểm tra nguồn mưa…');getWeather()
 }
 el('Station').onsubmit=e=>{
   e.preventDefault();try{
     const u=new URL(el('Url').value);
     if(u.protocol!=='https:'||u.username||u.password||!spot)throw Error();
     changeWeather(u.href)
   }catch{el('Url').setCustomValidity('Chọn bãi và nhập URL HTTPS hợp lệ.');el('Url').reportValidity();el('Url').setCustomValidity('')}
 };
 el('Model').onclick=()=>changeWeather('');
 function accept(p,src,age=0){
   if(!alive())return;
   const fc=p?.fc_monitor,lat=fc?.lat_e7/1e7,lon=fc?.lon_e7/1e7;
   if(fc?.heartbeat!==true||!Number.isInteger(fc.lat_e7)||!Number.isInteger(fc.lon_e7)||!point(lat,lon))
     return reset('Thiếu GPS đồng bộ với ảnh · Không vẽ xe');
   if(distance(lat,lon)>50)return reset('UAV ngoài vùng theo dõi 50 m · Chọn lại tâm bãi');
   const w=p.width,h=p.height;
   if(p.detector_ok===false||p.scene_guard?.is_parking_lot===false||!Number.isFinite(w)||!Number.isFinite(h)||w<=0||h<=0||!Array.isArray(p.vehicles)||p.vehicles.length>128)
     return reset('Không có kết quả nhận diện hợp lệ');
   const cars=[],slots=[];
   for(const v of p.vehicles){
    if(!Array.isArray(v?.bbox)||v.bbox.length!==4||!v.bbox.every(Number.isFinite)||!Number.isFinite(v.confidence)||v.confidence<=0||v.confidence>1)continue;
    let [x1,y1,x2,y2]=v.bbox;
    if(x1<0||y1<0||x2>w||y2>h||x2<=x1||y2<=y1)continue;
    cars.push({x:(x1+x2)/2/w,y:(y1+y2)/2/h,w:(x2-x1)/w,h:(y2-y1)/h,score:v.confidence});
   }
   for(const obj of (Array.isArray(p.slots)?p.slots:[])){
     const a=obj?.polygon;
     if(Array.isArray(a)&&a.length===4&&a.every(q=>Array.isArray(q)&&q.length===2&&q.every(Number.isFinite)&&q[0]>=0&&q[0]<=w&&q[1]>=0&&q[1]<=h))
       slots.push(a.map(([x,y])=>[x/w,y/h]));
   }
   reset(!cars.length?(p.vehicles.length?'Thiếu hộp nhận diện hợp lệ':'Khung quét chưa nhận diện xe'):'');
   const center=[lat,lon];
   if(layer)L.circleMarker(center,{radius:7,weight:2,color:'white',fillColor:'#1455db',fillOpacity:1}).bindTooltip('UAV · GPS').addTo(layer);
   scanTimer=setTimeout(()=>reset('Mất bản tin mới quá 5 giây · Đã xóa xe'),Math.max(1,5000-age));
   if(!cars.length)return;
   const geo=p.scan_geo,ang=geo?.top_deg,span=geo?.span_m;
   const project=Number.isFinite(ang)&&ang>=0&&ang<360&&Number.isFinite(span)&&span>=2&&span<=500&&Math.abs(lat)<85;
   const a=ang*Math.PI/180;
   const toMap=(x,y)=>{
     const right=(x-.5)*span,fwd=(.5-y)*span*h/w;
     return [lat+(fwd*Math.cos(a)-right*Math.sin(a))/111320,lon+(fwd*Math.sin(a)+right*Math.cos(a))/(111320*Math.cos(lat*Math.PI/180))]
   };
   if(layer&&project)L.polygon([[0,0],[1,0],[1,1],[0,1]].map(x=>toMap(...x)),{color:'#047a72',weight:2,fillOpacity:.09}).addTo(layer);
   cars.forEach((v,i)=>{
     const row=document.createElement('div');
     let coord='X '+(v.x*100).toFixed(1)+'% · Y '+(v.y*100).toFixed(1)+'%';
     if(project){
       const xy=toMap(v.x,v.y);
       if(layer)L.circleMarker(xy,{radius:5,color:'#08374e',fillColor:'#12dab2',fillOpacity:1,weight:1.5}).bindTooltip('#'+(i+1)+' · ước tính').addTo(layer);
       coord+=' · ≈ '+xy.map(n=>n.toFixed(6)).join(', ');
     }
     row.textContent='#'+(i+1)+' · '+coord+' · AI '+Math.round(v.score*100)+'%';
     el('List').append(row)
   });
   text('Status',src+' · '+cars.length+' xe trong khung · '+time(Date.now()/1000-age/1000)+' VN');
   text('Badge','Vị trí trong ảnh · '+cars.length+' xe');
   text('Desc',project?'Khung xanh và vị trí xe trên bản đồ là ước tính từ camera đã cấu hình.':'Chấm xanh lam là GPS UAV. Chưa đủ hiệu chuẩn để ghim từng xe lên bản đồ. X, Y đo từ góc trên trái ảnh.');
   scan={cars,slots};render()
 }
 window.dsmartScanRx=obj=>{
   if(!alive()||obj?.type!=='scan'||obj.crc_ok!==true)return;
   rfUntil=Date.now()+5000;accept(obj,'E01')
 };
 async function poll(){
   if(!alive()||standalone)return;
   const id=epoch;
   const control=new AbortController(),timer=setTimeout(()=>control.abort(),3500);
   try{
    if(Date.now()<rfUntil)return;
    const started=Date.now();const resp=await _k230AuthedFetch('/api/k230/telemetry/latest',{cache:'no-store',signal:control.signal});
    if(!resp.ok)throw Error();
    const data=await resp.json();
    if(id!==epoch||!alive()||Date.now()<rfUntil)return;
    const p=data.telemetry_packet;
    if(!p||data.status!=='ok'||!Number.isFinite(data.age_sec)||data.age_sec<0||data.age_sec>=5)return;
    const key=String(p.board_id)+'/'+p.frame_id+'/'+p.timestamp_ms;
    if(key===previous||data.age_sec*1000>=Date.now()-since)return;
    const age=data.age_sec*1000+Date.now()-started;if(age>=5000)return;
    previous=key;accept(p,'K230 · IP',age)
   }catch{}finally{clearTimeout(timer);if(id===epoch&&alive())pollTimer=setTimeout(poll,1000)}
 }
 function stop(){
   epoch++;stationSeq++;request?.abort();
   clearTimeout(weatherTimer);clearTimeout(weatherExpiry);clearTimeout(pollTimer);
   reset('Chờ bản tin quét mới từ UAV');previous='';rfUntil=0;since=Date.now();weather('Chưa có dữ liệu mưa')
 }
 function begin(){
   if(!alive())return;
   since=Date.now();weather('Đang lấy lượng mưa…');getWeather();poll()
 }
 function track(pair,name){
   if(pair&&spot&&pair[0]===spot.lat&&pair[1]===spot.lon)return;
   stop();station='';el('Url').value='';spot=pair?{lat:pair[0],lon:pair[1]}:null;
   text('Title',spot?name:'Chọn tâm bãi xe');
   text('Status',spot?'Chờ UAV quét trong bán kính 50 m':'Chưa chọn bãi · Không có xe hiển thị');
   text('Desc','Chỉ dựng vị trí từ bản tin mới kèm GPS. Gói chỉ có số lượng không cho biết vị trí từng xe.');
   if(spot&&map){
     map.setView(pair,18,{animate:false});
     setTimeout(()=>map.invalidateSize(),50)
   }
   begin()
 }
 function active(on){visible=on;if(!on){stop();spot=null}}
 document.addEventListener('visibilitychange',()=>{if(document.hidden)stop();else begin()});
 let port,reader;
 el('USB').onclick=async()=>{
   if(!standalone){document.getElementById('parkingFcUsb').click();return}
   if(reader){await reader.cancel();return}
   if(!navigator.serial){text('Status','Cần Chrome hoặc Edge hỗ trợ Web Serial');return}
   if(waiting)return;
   waiting=true;
   try{
    port=await navigator.serial.requestPort();await port.open({baudRate:115200});reader=port.readable.getReader();
    text('USB','Ngắt USB');const decoder=new TextDecoder();let buf='';
    for(;;){
      const {done,value}=await reader.read();if(done)break;
      buf+=decoder.decode(value,{stream:true});const lines=buf.split('\n');buf=lines.pop();
      if(buf.length>32768)buf='';
      for(const l of lines){try{window.dsmartScanRx(JSON.parse(l))}catch{}}
    }
   }catch(e){text('Status','Không mở được ESP32 · Kiểm tra cổng USB và đóng Serial Monitor')}
   finally{
    if(reader){reader.releaseLock();reader=null;reset('Đã ngắt USB')}
    if(port)await port.close().catch(()=>{});port=null;waiting=false;text('USB','ESP32 E01 · USB')
   }
 };
 if(!standalone){
   const btn=document.getElementById('parkingFcUsb');
   if(btn)new MutationObserver(()=>{text('USB',btn.textContent)}).observe(btn,{childList:true,subtree:true,characterData:true})
 }
 text('Source','Open-Meteo dùng ước tính 15 phút, kiểm tra mỗi phút. Không suy ra độ sâu ngập từ lượng mưa. Chỉ số đo tại bãi mới xác nhận tình trạng thực tế.');
 return {active,track,putMap,clear(){text('Warning','')},set(r){
   const total=r.rain.reduce((a,b)=>a+b,0);
   text('Warning','Dự báo 3 giờ · '+total.toFixed(1)+' mm · '+(total>=r.limit?'Đạt ngưỡng, cần kiểm tra bãi':'Dưới ngưỡng mưa')+' · '+r.label);
   el('Warning').dataset.state=total>=r.limit?'wet':''
 }};
};
