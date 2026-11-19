/* Actual hospital clock coordinates; no clinical direction or interpolated observations. */
(() => {
  const key=r=>r.assessed_at&&['Inpatient','Outpatient'].includes(r.episode?.kind)?JSON.stringify([r.company||'',r.template_digest||'',r.episode]):null;
  const chronological=rows=>[...rows].sort((a,b)=>Number(!a.assessed_at)-Number(!b.assessed_at)||(a.assessed_at||'').localeCompare(b.assessed_at||'')||a.submitted_at.localeCompare(b.submitted_at)||a.name.localeCompare(b.name));
  const value=(r,metric)=>metric===0?r.total_score:r.scores[metric-1];
  function series(rows,metric=0){
    if(!Number.isInteger(metric)||metric<0||rows.some(r=>metric>r.scores.length))throw Error('对比项目超出冻结量表。');
    const counts=new Map();for(const r of rows){const k=key(r);if(k){const id=k+'\0'+r.assessed_at;counts.set(id,(counts.get(id)||0)+1);}}
    const prior=new Map(),differences={},segments=[];
    for(const r of chronological(rows)){
      const k=key(r);if(!k)continue;if(counts.get(k+'\0'+r.assessed_at)>1){prior.delete(k);continue;}
      const p=prior.get(k);if(p&&r.assessed_at>p.assessed_at&&value(r,metric)!=null&&value(p,metric)!=null){differences[r.name]={name:p.name,difference:value(r,metric)-value(p,metric)};segments.push([p,r]);}prior.set(k,r);
    }
    return {differences,segments,dated:chronological(rows).filter(r=>r.assessed_at&&value(r,metric)!=null),undated:rows.filter(r=>!r.assessed_at)};
  }
  function coordinate(text){const m=String(text).match(/^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?$/);if(!m)throw Error('实际评估时间格式异常。');return Date.UTC(+m[1],+m[2]-1,+m[3],+m[4],+m[5],+m[6])+Number('0.'+(m[7]||'0'))*1000;}
  function plot(host,rows,metric=0,label='总分'){
    const doc=host.ownerDocument,data=series(rows,metric),note=doc.createElement('p');host.replaceChildren();note.className='ah-chart-note';
    note.textContent=`${label}按实际评估时间展示；${data.undated.length}份未登记时间，未放入时间轴。仅连接同一明确就诊的记录；分差不表示改善或恶化。`;host.append(note);
    if(!data.dated.length){const p=doc.createElement('p');p.textContent='没有已登记实际时间的结果，原始记录仍在列表中。';host.append(p);return data;}
    const width=Math.max(280,Math.min(1000,host.clientWidth||600)),height=230,left=42,right=18,top=20,bottom=46;
    const times=data.dated.map(r=>coordinate(r.assessed_at)),scores=data.dated.map(r=>value(r,metric));let low=Math.min(...scores),high=Math.max(...scores);if(low===high){low--;high++;}
    const first=Math.min(...times),last=Math.max(...times),x=t=>first===last?(width+left-right)/2:left+(t-first)/(last-first)*(width-left-right),y=n=>top+(high-n)/(high-low)*(height-top-bottom);
    const svg=doc.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox',`0 0 ${width} ${height}`);svg.setAttribute('role','img');svg.setAttribute('aria-label',label+'实际时间趋势，原始数值见下方记录');svg.classList.add('ah-chart');host.append(svg);
    const add=(tag,attrs,text)=>{const n=doc.createElementNS(svg.namespaceURI,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=String(text);svg.append(n);return n;};
    for(let i=0;i<=4;i++){const score=low+(high-low)*i/4;add('line',{x1:left,y1:y(score),x2:width-right,y2:y(score),stroke:'#dde7e3'});add('text',{x:left-7,y:y(score)+4,'text-anchor':'end','font-size':11,fill:'#4b6259'},Number.isInteger(score)?score:score.toFixed(1));}
    for(const pair of data.segments)add('line',{x1:x(coordinate(pair[0].assessed_at)),y1:y(value(pair[0],metric)),x2:x(coordinate(pair[1].assessed_at)),y2:y(value(pair[1],metric)),stroke:'#24816d','stroke-width':2});
    for(const r of data.dated){const point=add('circle',{cx:x(coordinate(r.assessed_at)),cy:y(value(r,metric)),r:4.5,fill:key(r)?'#167a69':'#946a28',stroke:'#fff','stroke-width':1});const title=doc.createElementNS(svg.namespaceURI,'title');title.textContent=`${r.assessed_at} · ${value(r,metric)}分 · ${r.name}`;point.append(title);}
    add('text',{x:left,y:height-22,'text-anchor':'start','font-size':11,fill:'#4b6259'},data.dated[0].assessed_at.slice(0,10));if(first!==last)add('text',{x:width-right,y:height-22,'text-anchor':'end','font-size':11,fill:'#4b6259'},data.dated.at(-1).assessed_at.slice(0,10));
    return data;
  }
  const api={key,value,chronological,series,coordinate,plot};globalThis.RehabAssessmentCharts=api;if(typeof module!=='undefined')module.exports=api;
})();
