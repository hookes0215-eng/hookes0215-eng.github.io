// ── 2026-12-30: 애쉬 크라운 — 이슬꽃 성곽도시 (ChatGPT 새 맵 · Ash-Crown-City.zip) ──
// 원본 map.js(배치·충돌) / draw.js(그리기) / path.js(길찾기)를 게임 본편에 맞게 이식.
// 월드 4608×3072(구 마을 1536×1024의 9배) · 건물 32채 · 성문 4곳 · 수로 2개 · 다리 6곳 · 오브젝트 236개.
const CITY_W=4608,CITY_H=3072,CITY_CELL=16,CITY_GW=288,CITY_GH=192;
const CITY_CANALS=[1104,3504],CITY_CROSS=[560,1536,2456];
const CITY_SPAWN={x:2304,y:2912}; // 남문 앞 시작 지점(ChatGPT 테스트맵 시작점 p={2304,2912})
const CITY_BX0=94,CITY_BY0=102,CITY_BX1=CITY_W-94,CITY_BY1=CITY_H-74;
const CITY_ART={houses:null,props:null,garden:null,new:null};
const CITY_BUILDINGS=[
[12,471,475,243,'푸른 지붕집'],[13,899,399,224,'들꽃집'],[14,442,774,239,'벽돌집'],[0,824,791,282,'달빛 여관'],[13,473,1190,233,'정원집'],[12,844,1342,236,'작가의 집'],
[14,1372,493,245,'시청'],[15,1930,487,280,'기사단'],[1,1918,868,310,'모험가 길드'],[12,1380,1000,240,'우편소'],
[15,253,2036,245,'서부 경비대'],[3,797,2145,250,'대장간'],[16,475,2511,260,'광석 창고'],[3,863,2790,242,'제련소'],[12,1390,2084,245,'방어구점'],[14,1370,2410,224,'무기점'],
[0,1934,2394,272,'나루 여관'],[15,1925,2772,246,'초보자 안내소'],
[2,3036,739,320,'새벽 성당'],[4,2625,506,248,'치유소'],[14,3136,1132,240,'사제관'],[13,3740,499,232,'정원사 집'],[12,4110,782,256,'도서관'],[13,4155,1188,225,'작은 예배소'],
[16,3143,2023,260,'길드 창고'],[5,3789,2105,246,'잡화점'],[4,4138,2100,230,'약초 상점'],[17,3770,2420,208,'과일 노점'],[17,4138,2480,185,'꽃 노점'],[16,3816,2823,245,'동부 창고'],[5,2697,2420,246,'여행 상점'],[14,3070,2798,235,'상인 조합']
];
const CITY_GATES=[[8,2304,295,282,'북문'],[8,2304,2950,282,'남문'],[8,166,1578,231,'서문'],[8,4442,1578,231,'동문']];
const CITY_OBJECTS=[...CITY_BUILDINGS,...CITY_GATES,[6,2304,1600,245,'왕관 분수']];
for(let n=0;n<16;n++){
 const a=(n+.5)*Math.PI/8;
 CITY_OBJECTS.push([n%2?9:10,2304+560*Math.cos(a),1522+552*Math.sin(a),135]);
}
for(const x of CITY_CANALS)for(const y of CITY_CROSS)for(const i of [-1,1])for(const j of [-1,1])CITY_OBJECTS.push([9,x+i*122,y+j*(y===1536?125:75),99]);
for(const i of [-1,1])for(const y of [392,770,2290,2650,2850])CITY_OBJECTS.push([9,2304+i*165,y,109]);
for(const [i,x,y,s] of CITY_BUILDINGS)for(const d of [-1,1])CITY_OBJECTS.push([11,x+s*.393*d,y+12,62]);
let citySeed=2026;
function cityRand(){citySeed=citySeed*16807%2147483647;return citySeed/2147483647}
for(let n=0;n<4000&&CITY_OBJECTS.filter(o=>o[0]===7).length<107;n++){
 const x=175+cityRand()*4258,y=300+cityRand()*2590,s=115+cityRand()*92;
 if(Math.abs(x-2304)<204||Math.abs(y-1536)<202||Math.hypot(x-2304,y-1536)<728||CITY_CANALS.some(a=>Math.abs(x-a)<139&&CITY_CROSS.some(b=>Math.abs(y-b)<200)||Math.abs(x-a)<109))continue;
 if(CITY_OBJECTS.some(([i,u,v,w])=>Math.abs(u-x)<(s+w)*.46&&y>v-w*.87-35&&y<v+s*.83+50))continue;
 CITY_OBJECTS.push([7,x,y,s]);
}
CITY_OBJECTS.sort((a,b)=>a[1]-b[1]||a[2]-b[2]);
const CITY_SOLIDS=[];
for(const [i,x,y,s] of CITY_OBJECTS){
 if(i===8){for(const sign of [-1,1])CITY_SOLIDS.push([x+sign*s*.315,y-18,s*.124,22]);continue}
 const [w,h]=i===6?[104,56]:i===7?[s*.27,s*.07]:i===9?[9,10]:i===10?[40,12]:i===11?[20,9]:[s*.415,s*.14];
 CITY_SOLIDS.push([x,y-h,w,h]);
}
function cityAddSolid(x,y,w,h){CITY_SOLIDS.push([x,y,w,h])}
function cityFree(x,y){
 if(x<CITY_BX0||x>CITY_BX1||y<CITY_BY0||y>CITY_BY1)return false;
 for(const a of CITY_CANALS)if(Math.abs(a-x)<101&&!CITY_CROSS.some(b=>Math.abs(y-b)<(b===1536?116:65)))return false;
 for(const [a,b,w,h] of CITY_SOLIDS)if(Math.abs(x-a)<w+7&&Math.abs(y-b)<h+7)return false;
 return true;
}
function cityLine(x,y,X,Y){
 const dx=X-x,dy=Y-y,d=Math.hypot(dx,dy),n=Math.max(1,Math.ceil(d/6));
 for(let k=1;k<=n;k++){const t=k/n;if(!cityFree(x+dx*t,y+dy*t))return false}
 return true;
}
// ── 길찾기: 16px 격자(288×192) BFS + 경로 캐시 (원본 path.js) ──
let cityGrid=null;
const cityNav={};
const cityPrev=new Int32Array(CITY_GW*CITY_GH),cityQueueBuf=new Int32Array(CITY_GW*CITY_GH);
function cityGridBuild(){
 // 16px 격자 — 셀 중심(+8,+8)의 통행 가능으로 채운다(경계에 딱 걸친 셀에서 길이 막히지 않도록)
 cityGrid=new Uint8Array(CITY_GW*CITY_GH);
 for(let i=0;i<cityGrid.length;i++)cityGrid[i]=cityFree(i%CITY_GW*CITY_CELL+8,Math.floor(i/CITY_GW)*CITY_CELL+8)?1:0;
}
function cityCellOk(gx,gy){return gx>=0&&gy>=0&&gx<CITY_GW&&gy<CITY_GH&&cityGrid[gy*CITY_GW+gx]===1}
function cityNearestCell(gx,gy){
 if(cityCellOk(gx,gy))return [gx,gy];
 for(let r=1;r<=10;r++)for(let dy=-r;dy<=r;dy++)for(let dx=-r;dx<=r;dx++){
  if(Math.max(Math.abs(dx),Math.abs(dy))!==r)continue;
  if(cityCellOk(gx+dx,gy+dy))return [gx+dx,gy+dy];
 }
 return null;
}
function cityBfsPath(si,ei){
 const N=CITY_GW*CITY_GH,prev=cityPrev,q=cityQueueBuf;
 prev.fill(-1);
 let qh=0,qt=0;q[qt++]=si;prev[si]=si;
 while(qh<qt){
  const u=q[qh++];if(u===ei)break;
  const cx=u%CITY_GW;let v;
  if(cx<CITY_GW-1){v=u+1;if(cityGrid[v]&&prev[v]<0){prev[v]=u;q[qt++]=v}}
  if(cx>0){v=u-1;if(cityGrid[v]&&prev[v]<0){prev[v]=u;q[qt++]=v}}
  v=u+CITY_GW;if(v<N&&cityGrid[v]&&prev[v]<0){prev[v]=u;q[qt++]=v}
  v=u-CITY_GW;if(v>=0&&cityGrid[v]&&prev[v]<0){prev[v]=u;q[qt++]=v}
 }
 let end=ei;
 if(prev[ei]<0){
  let bd=Infinity;end=-1;const ex=ei%CITY_GW,ey=Math.floor(ei/CITY_GW);
  for(let i=0;i<qt;i++){const u=q[i],dx=(u%CITY_GW)-ex,dy=Math.floor(u/CITY_GW)-ey,dd=dx*dx+dy*dy;if(dd<bd){bd=dd;end=u}}
  if(end<0)return null;
 }
 const path=[];let u=end;while(u!==si){path.push(u);u=prev[u]}
 path.reverse();return path;
}
function cityRoute(x,y,u,v){
 if(cityLine(x,y,u,v))return [u,v];
 if(!cityGrid)cityGridBuild();
 const a=cityNearestCell(Math.floor(clamp(x,0,CITY_W-1)/CITY_CELL),Math.floor(clamp(y,0,CITY_H-1)/CITY_CELL));
 const b=cityNearestCell(Math.floor(clamp(u,0,CITY_W-1)/CITY_CELL),Math.floor(clamp(v,0,CITY_H-1)/CITY_CELL));
 if(!a||!b)return [u,v];
 const ai=a[1]*CITY_GW+a[0],bi=b[1]*CITY_GW+b[0];
 let path=cityNav[ai+'>'+bi];
 if(!path){
  path=cityBfsPath(ai,bi);
  if(path&&path.length){cityNav[ai+'>'+bi]=path;const ks=Object.keys(cityNav);if(ks.length>600)delete cityNav[ks[0]]}
 }
 if(!path||!path.length)return [u,v];
 let best=-1;const lim=Math.min(path.length,20);
 for(let k=0;k<lim;k++){
  const c=path[k],wx=(c%CITY_GW)*CITY_CELL+8,wy=Math.floor(c/CITY_GW)*CITY_CELL+8;
  if(cityLine(x,y,wx,wy))best=k; // 앞 칸이 막혀도 더 뒤 경로점 중 바로 걸어갈 수 있는 곳까지 (끊지 않고 탐색)
 }
 if(best<0)best=0;
 const c=path[best];
 return [(c%CITY_GW)*CITY_CELL+8,Math.floor(c/CITY_GW)*CITY_CELL+8];
}
// ── 그리기: 타일(768×768 24장) · 오브젝트 아틀라스(512×512 3×2) · 그림자·바닥 띠 ──
const cityTiles=new Map();
function cityTile(id){let a=cityTiles.get(id);if(!a){a=new Image();a.src='assets/city/tiles/'+id+'.webp';cityTiles.set(id,a)}return a}
function cityTilesDraw(g,vx0,vy0,vx1,vy1){
 for(let j=0;j<4;j++)for(let i=0;i<6;i++){
  const x=i*768,y=j*768;
  if(x+800<vx0||x>vx1+32||y+800<vy0||y>vy1+32)continue;
  const a=cityTile(i+'-'+j);
  if(a.complete&&a.naturalWidth)g.drawImage(a,x,y,768.5,768.5);
 }
}
function cityPreloadTiles(x,y){
 for(let j=0;j<4;j++)for(let i=0;i<6;i++){const tx=i*768,ty=j*768;if(tx+768>=x-820&&tx<=x+820&&ty+768>=y-620&&ty<=y+620)cityTile(i+'-'+j)}
}
function cityArtFor(i){return i<6?CITY_ART.houses:i<12?CITY_ART.props:CITY_ART.new}
function cityBaseOf(i){return i===8?.9:i===10?.81:i===11?.81:i>=12?.91:.96}
function citySeen(vx0,vy0,vx1,vy1){return CITY_OBJECTS.filter(([i,x,y,s])=>x+s*.6>vx0&&x-s*.6<vx1&&y+45>vy0&&y-s<vy1)}
function cityGroundDraw(g,vx0,vy0,vx1,vy1){
 const seen=citySeen(vx0,vy0,vx1,vy1),gd=CITY_ART.garden;
 for(const [i,x,y,s] of seen){
  g.fillStyle='#48352535';g.beginPath();g.ellipse(x,y-s*.035,s*(i===7?.27:i===9?.09:.4),s*.07,0,0,7);g.fill();
  if(!gd||!gd.naturalWidth)continue;
  if(i===7)g.drawImage(gd,0,0,1536,512,x-s*.4,y-s*.239,s*.8,s*.39);
  if(i<6||(i>=12&&i!==17)){
   const w=s*(i===1?.52:.43);
   g.drawImage(gd,0,512,1536,512,x+s*([.145,0,0,-.26,.02,-.008][i]||0)-w/2,y-w*.192,w,w*.41);
  }
 }
}
function citySprite(g,o,px,py){
 const [i,x,y,s]=o,im=cityArtFor(i);if(!im||!im.naturalWidth)return;
 const base=cityBaseOf(i);
 g.save();
 if(px!=null&&y>py&&y-py<base*s&&Math.abs(x-px)<.44*s)g.globalAlpha=.46;
 g.drawImage(im,(i%3)*512,Math.floor((i%6)/3)*512,512,512,x-s/2,y-s*base,s,s);
 g.restore();
}
function cityQueue(vx0,vy0,vx1,vy1,px,py){
 return citySeen(vx0,vy0,vx1,vy1).map(o=>[o[2],()=>citySprite(g,o,px,py)]);
}
