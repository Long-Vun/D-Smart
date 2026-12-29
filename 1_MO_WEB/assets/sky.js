// Public, fixed regional extent only. No user position, credentials, or GCS token.
window.setupSky=function(){
 const el=id=>document.getElementById('sky'+id);
 let live=false,job,timer,seq=0;
 function stop(){
  seq++;clearTimeout(timer);job?.abort();el('Pic').hidden=true;
 }
 async function update(){
  stop();
  if(!live||!el('').open||document.hidden)return;
  const n=seq,base=Math.floor(Date.now()/600000)*600000;
  el('State').textContent='Đang tìm ảnh hồng ngoại…';
  for(const lag of [20,30,50,80]){
   const t=new Date(base-lag*60000);
   const q=new URLSearchParams({SERVICE:'WMS',VERSION:'1.1.1',REQUEST:'GetMap',LAYERS:'Himawari_AHI_Band13_Clean_Infrared',STYLES:'',SRS:'EPSG:4326',BBOX:'100.85,18.03,110.85,24.03',WIDTH:'800',HEIGHT:'480',FORMAT:'image/png',TRANSPARENT:'TRUE',TIME:t.toISOString().replace('.000','')});
   job=new AbortController();const timeout=setTimeout(()=>job.abort(),5500);
   try{
    const res=await fetch('https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi?'+q,{signal:job.signal,credentials:'omit',referrerPolicy:'no-referrer'});
    if(!res.ok)throw Error();
    const blob=await res.blob();const img=await createImageBitmap(blob);
    const c=document.createElement('canvas');c.width=24;c.height=16;
    const g=c.getContext('2d');g.drawImage(img,0,0,24,16);img.close();
    const buf=g.getImageData(0,0,24,16).data;
    if(!buf.some((v,i)=>i%4===3&&v>10)||!buf.some((v,i)=>i%4!==3&&v>5))throw Error();
    if(seq!==n)return;
    const pic=el('Pic');URL.revokeObjectURL(pic.src);pic.src=URL.createObjectURL(blob);pic.hidden=false;
    el('State').textContent='Mốc ảnh yêu cầu · '+t.toLocaleString('vi-VN',{timeZone:'Asia/Ho_Chi_Minh'})+' (VN)';
    break;
   }catch{if(n!==seq)return;el('State').textContent=lag===80?'Chưa lấy được ảnh · Thử lại sau 10 phút':'Đang kiểm tra mốc ảnh trước…'}
   finally{clearTimeout(timeout)}
  }
  if(n===seq)timer=setTimeout(update,600000);
 }
 el('').ontoggle=el('Again').onclick=update;
 document.addEventListener('visibilitychange',update);
 return on=>{live=on;update()};
};
