(() => {
  const el = id => document.getElementById(id);
  let user = null, mode = 'login', changing = false;
  const workspace = () => window.transcriptWorkspace;
  async function request(path, body) {
    const response = await fetch('/api/auth/' + path, body === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Check your name, email and password (8–128 characters).');
    return data;
  }
  function renderAccount() {
    const initials = user ? user.name.split(/\s+/).filter(Boolean).slice(0,2).map(word=>word[0]).join('').toUpperCase() : '◎';
    el('accountName').textContent = user?.name || 'Guest workspace';
    el('accountEmail').textContent = user?.email || 'Private to this browser';
    el('accountAvatar').textContent = initials;
    el('guestActions').hidden = !!user;
    el('logout').hidden = !user;
    el('profileNav').hidden = !user;
    el('profileName').textContent = user?.name || '';
    el('profileEmail').textContent = user?.email || '';
    el('profileAvatar').textContent = user ? initials : '';
    renderRoute();
  }
  function renderRoute() {
    let view = location.hash.slice(1) || 'studio';
    if (!['studio','history','profile'].includes(view) || (view === 'profile' && !user)) view = 'studio';
    if (location.hash !== '#' + view) window.history.replaceState(null,'','/dashboard' + location.search + '#' + view);
    for (const name of ['studio','history','profile']) el(name).hidden = name !== view;
    document.querySelectorAll('[data-view]').forEach(link=>{const active=link.dataset.view===view;link.classList.toggle('active',active);if(active)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');});
    const title = {studio:'Transcription Studio',history:'Transcription History',profile:'User Profile'}[view];
    el('viewTitle').textContent=title;document.title=title+' — TranscriptAI';
    if(view==='history')void workspace()?.refreshHistory();
  }
  function openAuth(nextMode) {
    mode=nextMode;const registering=mode==='register';
    el('authHeading').textContent=registering?'Create an account':'Login';
    el('authDescription').textContent=registering?'An account is optional. Guest transcription is always available.':'Continue in your personal workspace.';
    el('authSubmit').textContent=registering?'Create Account':'Login';
    el('nameField').hidden=el('confirmField').hidden=!registering;
    el('authName').required=el('authConfirm').required=registering;
    el('authPassword').autocomplete=registering?'new-password':'current-password';
    el('authSwitchLabel').textContent=registering?'Already registered?':'New here?';
    el('authSwitch').textContent=registering?'Login':'Register';
    el('authMessage').textContent='';
    if(!el('authModal').open)el('authModal').showModal();
    (registering?el('authName'):el('authEmail')).focus();
  }
  el('openLogin').onclick=()=>openAuth('login');
  el('openRegister').onclick=()=>openAuth('register');
  el('authSwitch').onclick=()=>openAuth(mode==='login'?'register':'login');
  el('closeAuth').onclick=()=>{if(!changing)el('authModal').close();};
  el('authModal').addEventListener('cancel',event=>{if(changing)event.preventDefault();});
  el('authModal').addEventListener('close',()=>{el('authPassword').value=el('authConfirm').value='';});
  document.querySelectorAll('[data-password]').forEach(button=>button.onclick=()=>{const field=el(button.dataset.password);const visible=field.type==='password';field.type=visible?'text':'password';button.textContent=visible?'Hide':'Show';button.setAttribute('aria-pressed',String(visible));button.setAttribute('aria-label',(visible?'Hide':'Show')+(field.id==='authConfirm'?' confirm password':' password'));});
  function lock(value){changing=value;workspace()?.lockIdentity(value);el('authSubmit').disabled=el('authSwitch').disabled=el('closeAuth').disabled=el('logout').disabled=el('transferGuest').disabled=value;}
  function canChange(){if(workspace()?.busy()){throw new Error('Stop recording and finish pending saves before changing accounts. Your text will stay here.');}}
  el('authForm').onsubmit=async event=>{
    event.preventDefault();if(changing)return;el('authMessage').textContent='';
    try {
      canChange();
      if(mode==='register'&&el('authPassword').value!==el('authConfirm').value)throw new Error('Passwords do not match.');
      const values={name:el('authName').value.trim(),email:el('authEmail').value,password:el('authPassword').value};
      if(mode==='register'&&!values.name)throw new Error('Enter your full name.');
      lock(true);
      if(mode==='register'){
        await request('register',values);
        mode='login'; // If automatic login fails, retry login rather than registering twice.
        el('authSubmit').textContent='Login';
      }
      const signedIn=await request('login',values);
      let transferred=false, transferWarning='';
      if(el('transferOnLogin').checked){try{await request('transfer-guest',{});transferred=true;}catch(error){transferWarning='Logged in, but guest history was not transferred: '+error.message;}}
      user=signedIn.user;
      workspace()?.identityChanged({logout:false,transferred});
      renderAccount();el('authModal').close();el('authForm').reset();
      el('accountStatus').textContent=transferWarning||'Logged in. Your workspace is ready.';
    } catch(error){el('authMessage').textContent=error.message;}
    finally{lock(false);}
  };
  el('logout').onclick=async()=>{
    if(changing)return;
    try{canChange();lock(true);await request('logout',{});user=null;workspace()?.identityChanged({logout:true});renderAccount();el('accountStatus').textContent='Logged out. Guest workspace restored.';}
    catch(error){el('accountStatus').textContent=error.message;}
    finally{lock(false);}
  };
  el('transferGuest').onclick=async()=>{
    try{canChange();if(!confirm('Move this browser’s guest history into your account? It will then require your login.'))return;lock(true);const result=await request('transfer-guest',{});el('profileStatus').textContent=`Transferred ${result.transferred} transcription(s).`;void workspace()?.refreshHistory();}
    catch(error){el('profileStatus').textContent=error.message;}finally{lock(false);}
  };
  function renderTheme(){const dark=document.documentElement.dataset.theme==='dark';el('themeToggle').textContent=dark?'Light mode':'Dark mode';el('themeToggle').setAttribute('aria-pressed',String(dark));}
  el('themeToggle').onclick=()=>{const theme=document.documentElement.dataset.theme==='dark'?'light':'dark';document.documentElement.dataset.theme=theme;try{localStorage.setItem('transcriptai-theme',theme);}catch{}renderTheme();};
  window.addEventListener('hashchange',renderRoute);renderTheme();
  window.dashboardReady=request('session').then(data=>{
    user=data.user;renderAccount();
    const auth=new URLSearchParams(location.search).get('auth');
    if(auth==='login'||auth==='register'){window.history.replaceState(null,'','/dashboard'+location.hash);if(!user)openAuth(auth);}
  }).catch(error=>{el('accountStatus').textContent='Could not load your session: '+error.message;});
})();
