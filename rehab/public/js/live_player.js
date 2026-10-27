/* Same-origin HLS player. Authorization is rechecked even while buffered video plays. */
(() => {
  'use strict';
  const el=(tag,text='',cls='')=>{const n=document.createElement(tag);n.textContent=text;if(cls)n.className=cls;return n;};
  const endpoint='/api/method/rehab.live_public.';
  class LivePlayer {
    constructor(host,name,{onCourse=()=>{},onDenied=()=>{}}={}){
      this.host=host;this.name=name;this.onCourse=onCourse;this.onDenied=onDenied;
      this.destroyed=false;this.polling=false;this.data=null;this.playing=false;
      this.root=el('section','','rl-player');this.video=el('video');this.video.controls=true;
      this.video.playsInline=true;this.video.preload='none';this.video.setAttribute('aria-label','课程视频');
      this.status=el('p','正在核对课程和观看权限…','rl-status');this.status.setAttribute('role','status');
      this.button=el('button','播放课程','rl-primary');this.button.type='button';this.button.disabled=true;
      this.button.onclick=()=>this.start();this.root.append(this.video,this.status,this.button);host.append(this.root);
      this.visibility=()=>{if(document.hidden){this.stop();this.clearTimer();this.abort?.abort();this.onDenied(false);}else this.refresh();};
      this.hide=()=>this.destroy();document.addEventListener('visibilitychange',this.visibility);window.addEventListener('pagehide',this.hide);
      this.video.addEventListener('playing',()=>{this.playing=true;this.status.textContent=this.data?.status==='Live'?'正在直播':'正在播放回放';});
      this.video.addEventListener('waiting',()=>{if(this.playing)this.status.textContent='正在缓冲…';});
      this.video.addEventListener('ended',()=>{this.playing=false;this.status.textContent='本次播放已结束。';});
      this.refresh();
    }
    clearTimer(){clearTimeout(this.timer);this.timer=null;}
    stop(){
      this.hls?.destroy();this.hls=null;this.playing=false;
      this.video.pause();this.video.removeAttribute('src');this.video.load();
    }
    available(d){return d&&(d.replay_available||(d.status==='Live'&&d.signal_available));}
    message(d){return d.status==='Approved'?'课程已发布，尚未开始直播。':d.status==='Live'?'直播信号尚未接通或已中断。':d.status==='Ended'?'课程已结束，回放尚未审核开放。':'课程暂不可播放。';}
    refresh(){
      if(this.destroyed||document.hidden)return Promise.resolve(false);
      if(this.pending)return this.pending;
      this.pending=this.check().finally(()=>{this.pending=null;});return this.pending;
    }
    async check(){
      this.clearTimer();this.abort=new AbortController();const deadline=setTimeout(()=>this.abort.abort(),10000);
      try{
        const r=await fetch(endpoint+'course?'+new URLSearchParams({name:this.name}),{credentials:'same-origin',cache:'no-store',signal:this.abort.signal});
        if(!r.ok)throw Error('unavailable');const result=await r.json();const d=result.message;if(!d)throw Error('unavailable');
        if(this.destroyed||document.hidden)return false;
        this.data=d;this.onCourse(d);this.button.disabled=!this.available(d);
        this.button.textContent=d.replay_available?'播放回放':'播放直播';
        if(!this.available(d)){this.stop();this.status.textContent=this.message(d);}
        else if(!this.playing&&!this.hls)this.status.textContent=this.failure||'观看权限已核对，请点击播放。';
        return this.available(d);
      }catch(_){
        if(!this.destroyed){this.stop();this.data=null;this.button.disabled=true;this.status.textContent='课程暂不可用或当前账号无观看权限，请刷新重试。';this.onDenied(true);}
        return false;
      }finally{
        clearTimeout(deadline);
        if(!this.destroyed&&!document.hidden)this.timer=setTimeout(()=>this.refresh(),3000);
      }
    }
    async start(){
      if(this.destroyed||this.starting)return;this.starting=true;this.failure=null;delete this.root.dataset.playbackError;this.button.disabled=true;
      try{
        if(!await this.refresh())return;
        this.stop();const u=new URL(this.data.playlist_url,location.origin);
        if(u.origin!==location.origin||u.pathname!==endpoint+'playlist')throw Error('source');
        const mse=window.MediaSource||window.ManagedMediaSource;
        if(this.video.canPlayType('application/vnd.apple.mpegurl'))this.video.src=u.href;
        else if(window.Hls?.isSupported()&&mse?.isTypeSupported('video/mp4; codecs="avc1.42E01E"')){
          this.hls=new Hls({enableWorker:false,backBufferLength:15,maxBufferLength:30,
            xhrSetup:(xhr,url)=>{const target=new URL(url,location.href);if(target.origin!==location.origin||!target.pathname.startsWith(endpoint))throw Error('source');xhr.withCredentials=true;}});
          this.hls.on(Hls.Events.ERROR,(_,d)=>{
            const code=d.response?.code;
            if(d.fatal||[401,403,404].includes(code)){
              this.root.dataset.playbackError=String(d.details||d.type||'playback');
              this.stop();this.failure='播放已停止，请重新核对课程及观看权限。';this.status.textContent=this.failure;
              if([401,403,404].includes(code)){this.data=null;this.button.disabled=true;this.onDenied(true);}else this.button.disabled=false;
            }
          });
          this.hls.loadSource(u.href);this.hls.attachMedia(this.video);
        }else{this.failure='当前浏览器无法播放此课程，请使用 Chrome、Edge 或 Safari 后重试。';this.status.textContent=this.failure;return;}
        this.status.textContent='正在连接课程视频…';
        await this.video.play().catch(()=>{this.status.textContent='请点击视频上的播放按钮开始观看。';});
      }catch(_){this.stop();this.failure='视频暂时无法播放，请刷新课程后重试。';this.status.textContent=this.failure;}
      finally{this.starting=false;if(!this.destroyed)this.button.disabled=!this.available(this.data);}
    }
    destroy(){
      if(this.destroyed)return;this.destroyed=true;this.clearTimer();this.abort?.abort();this.stop();this.data=null;
      document.removeEventListener('visibilitychange',this.visibility);window.removeEventListener('pagehide',this.hide);this.root.remove();
    }
  }
  window.RehabLivePlayer=LivePlayer;
  window.RehabLiveElement=el;
})();
