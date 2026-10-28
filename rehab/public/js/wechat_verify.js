/* OAuth parameters remain in memory only and are removed before any API call. */
(()=>{
  const root=document.getElementById('wechat-verification'),status=document.getElementById('verification-status');
  const query=new URLSearchParams(location.search),state=query.get('state'),code=query.get('code');
  history.replaceState(null,'','/rehab-wechat-verify');
  const say=text=>{status.textContent=text;};
  async function call(method,args){
    const response=await fetch('/api/method/rehab.wechat_service_api.'+method,{method:'POST',credentials:'same-origin',cache:'no-store',referrerPolicy:'no-referrer',
      headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':document.querySelector('meta[name="csrf-token"]').content},body:JSON.stringify(args)});
    if(!response.ok)throw Error('验证未完成，请确认仍在发起时的本人登录会话中，再返回预警中心重新发起。');
    const value=await response.json();if(!value.message||value.exc)throw Error('验证未完成，请返回预警中心重新发起。');return value.message;
  }
  (async()=>{
    if(root.dataset.authenticated!=='true'){say('登录会话已失效。请回预警中心登录，再重新发起微信验证。');return;}
    if(!/^[a-f0-9]{64}$/.test(state||'')||!/^[A-Za-z0-9_-]{1,512}$/.test(code||'')){say('没有有效的微信验证请求，请从预警中心发起。');return;}
    try{
      const request=await call('submit_authorization',{state_value:state,code});say('已提交微信身份核对，等待后台处理。请保持当前页面，或稍后回预警中心查看。');
      const deadline=Date.now()+180000;
      while(Date.now()<deadline){
        await new Promise(resolve=>setTimeout(resolve,3000));const result=await call('get_verification',{name:request.name});
        if(result.verified){say('本人微信身份验证完成。仅验证之后的新预警可按配置发送，请返回预警中心。');return;}
        if(!result.channel_ready||['Failed','Unknown','Expired','Cancelled','Configuration Changed'].includes(result.status)){say('微信身份验证未通过、已失效或结果不明。请回预警中心核对登记账号并重新发起。');return;}
      }
      say('后台仍在核对，请稍后回预警中心查看结果。请勿重复提交原授权链接。');
    }catch(error){say(error.message);}
  })();
})();
