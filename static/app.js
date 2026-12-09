const $ = id => document.getElementById(id);
let current=null, editing=null, recording=false, starting=false, context, stream, source, worklet, timer;
let queue=[], processing=false, failed=false, sequence=0, seconds=0, sampleRate=16000;
let liveSocket=null, liveMode=false, liveFinished=false, liveReady=false, liveFlush=null, liveCleanup=null, preConnectBuffer=[];
let quietFrames=0, livePreview="", identityLocked=false, draftDirty=false, rawRmsPeak=0, acRmsPeak=0;
let paused=false, pauseChanging=false, sentFrames=0, sessionWarning=false, lastFrameAt=0;
function debug(event, details={}){console.debug('[TranscriptAI]',event,details);}
function renderText(text){$('live').textContent=text;$('live').scrollTop=$('live').scrollHeight;$('wordCount').textContent=`${text.trim()?text.trim().split(/\s+/u).length:0} words`;$('copy').disabled=$('download').disabled=!text.trim();}
function startTimer(){clearInterval(timer);timer=setInterval(()=>{seconds++;$('timer').textContent=String(Math.floor(seconds/60)).padStart(2,'0')+':'+String(seconds%60).padStart(2,'0');if(liveMode&&!paused&&Date.now()-lastFrameAt>5000)$('micStatus').textContent='No microphone frames received. Check browser permission and input device.';},1000);}
function microphoneConstraints(){const id=$('microphone').value;return {audio:{channelCount:1,echoCancellation:true,noiseSuppression:false,autoGainControl:true,...(id?{deviceId:{exact:id}}:{})}};}
async function refreshMicrophones(){
  if(!navigator.mediaDevices?.enumerateDevices)return;
  const selected=$('microphone').value, devices=await navigator.mediaDevices.enumerateDevices();
  $('microphone').replaceChildren(new Option('System default microphone',''));
  for(const device of devices.filter(device=>device.kind==='audioinput'))$('microphone').add(new Option(device.label||'Microphone '+($('microphone').length),device.deviceId));
  if([...$('microphone').options].some(option=>option.value===selected))$('microphone').value=selected;
}
async function api(path, options={}) {
  const response=await fetch('/api'+path, options);
  if(!response.ok){let error;try{error=await response.json();}catch{}throw new Error(typeof error?.detail==='string'?error.detail:`Request failed (${response.status})`);}
  return response.status===204 ? null : response.json();
}
const json = (method, data) => ({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
function message(text=''){$('message').textContent=text;}
function showTranscript(record){current=record;renderText(record.text || (recording||starting?'Listening for your words…':'No finalized speech captured.'));$('wordCount').textContent=`${record.text.trim()?record.text.trim().split(/\s+/u).length:0} words`;$('copy').disabled=$('download').disabled=!record.text;}
function controls(){const busy=identityLocked||starting||recording||processing||queue.length>0;
  $('title').disabled=busy;
  $('microphone').disabled=busy;
  $('record').disabled=identityLocked || starting || pauseChanging || (!recording && (processing||queue.length>0));
  $('pause').hidden=!recording;
  $('pause').disabled=pauseChanging||starting;
  $('pause').textContent=paused?'Resume recording':'Pause recording';
  $('editCurrent').disabled=busy||!current;
  if($('clear'))$('clear').disabled=busy||!(current?.text||livePreview);
  if($('micButton')){$('micButton').disabled=starting||pauseChanging||(!recording&&busy);$('micButton').setAttribute('aria-label',recording?'Stop recording':'Start recording');}
  $('record').textContent=starting?'Preparing speech model…':recording?'Stop recording':processing?'Finishing transcription…':'Start recording';
  $('newText').disabled=busy;
  document.querySelectorAll('.edit-record').forEach(b=>b.disabled=busy);
  $('retry').hidden=!failed;
}
let historyRequest=0;
async function loadHistory(){if($('history').hidden){controls();return;}const request=++historyRequest;try{const records=await api('/transcripts?q='+encodeURIComponent($('search').value));if(request!==historyRequest)return;$('count').textContent=records.length;const container=$('records');container.replaceChildren();
  if(!records.length){const empty=document.createElement('div');empty.className='history-empty';empty.textContent=$('search').value?'No matching transcriptions. Try another search.':'Your first conversation starts here. Record a session or create a text entry.';container.append(empty);}
  for(const record of records){const row=document.createElement('div');row.className='record-row';
    const icon=document.createElement('span');icon.className='doc-icon';icon.textContent='▤';
    const info=document.createElement('div');info.className='record-info';const title=document.createElement('strong');title.textContent=record.title;const preview=document.createElement('p');preview.textContent=record.text||'No speech captured yet';info.append(title,preview);
    const meta=document.createElement('div');meta.className='record-meta';meta.textContent=new Date(record.created_at).toLocaleString()+' · '+Math.round(record.duration)+'s';
    const edit=document.createElement('button');edit.className='edit-record';edit.textContent='View / Edit';edit.onclick=()=>openEditor(record);row.append(icon,info,meta,edit);container.append(row);
  }controls();}catch(error){message('Could not load history: '+error.message);}}
function openEditor(record=null){editing=record;if(record){livePreview='';showTranscript(record);}$('editorTitle').textContent=record?'Edit transcription':'Create text entry';$('editTitle').value=record?.title||'';$('editText').value=record?.text||'';$('editError').textContent='';$('delete').hidden=!record?.id;$('editor').showModal();}
$('newText').onclick=()=>openEditor();$('closeEditor').onclick=()=>{retainEditorDraft();$('editor').close();};
$('editor').addEventListener('cancel',retainEditorDraft);
function retainEditorDraft(){
  if(identityLocked)return;
  const title=$('editTitle').value,text=$('editText').value;
  if(title!==(editing?.title||'')||text!==(editing?.text||'')){
    current={...(editing||{id:null,language:'auto'}),title,text};livePreview='';draftDirty=true;
    showTranscript(current);$('saveState').textContent='Unsaved draft · use Edit / Save';controls();
  }
}
$('editForm').onsubmit=async event=>{event.preventDefault();if(identityLocked)return;$('saveEdit').disabled=true;try{const data={title:$('editTitle').value,text:$('editText').value,language:editing?.language||'auto'};const saved=await api('/transcripts'+(editing?.id?'/'+editing.id:''),json(editing?.id?'PUT':'POST',data));draftDirty=false;livePreview='';showTranscript(saved);$('editor').close();await loadHistory();}catch(error){$('editError').textContent=error.message;}finally{$('saveEdit').disabled=false;}};
$('delete').onclick=async()=>{if(identityLocked||!editing?.id||!confirm('Permanently delete this transcription?'))return;try{await api('/transcripts/'+editing.id,{method:'DELETE'});if(current?.id===editing.id){current=null;$('live').textContent='Session deleted. Start a new recording.';$('wordCount').textContent='0 words';$('copy').disabled=$('download').disabled=true;}$('editor').close();await loadHistory();}catch(error){$('editError').textContent=error.message;}};
let searchTimer;$('search').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(loadHistory,200);};
async function wav(samples, rate){
  // OfflineAudioContext performs band-limited resampling before PCM encoding.
  const offline=new OfflineAudioContext(1,Math.ceil(samples.length*16000/rate),16000);
  const buffer=offline.createBuffer(1,samples.length,rate);buffer.copyToChannel(samples,0);
  const node=offline.createBufferSource();node.buffer=buffer;node.connect(offline.destination);node.start();
  const rendered=await offline.startRendering(), pcm=rendered.getChannelData(0), data=new ArrayBuffer(44+pcm.length*2), view=new DataView(data);
  const str=(offset,text)=>{for(let i=0;i<text.length;i++)view.setUint8(offset+i,text.charCodeAt(i));};
  str(0,'RIFF');view.setUint32(4,36+pcm.length*2,true);str(8,'WAVE');str(12,'fmt ');view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,1,true);view.setUint32(24,16000,true);view.setUint32(28,32000,true);view.setUint16(32,2,true);view.setUint16(34,16,true);str(36,'data');view.setUint32(40,pcm.length*2,true);
  for(let i=0;i<pcm.length;i++)view.setInt16(44+i*2,Math.max(-1,Math.min(1,pcm[i]))*32767,true);
  return data;
}
async function drain(){if(processing||failed)return;processing=true;controls();
  try{while(queue.length){const item=queue[0];$('saveState').textContent=`Processing · ${queue.length} pending`;
    item.audio ||= await wav(item.samples,item.rate);
    const record=await api(`/transcripts/${item.id}/audio/${item.sequence}`,{method:'POST',headers:{'Content-Type':'audio/wav'},body:item.audio});
    queue.shift();showTranscript(record);
    const timing=record.processing_seconds===undefined?'':` · ${record.processing_seconds}s processing`;
    $('saveState').textContent=(recording?'Saved · listening':'Saved to history')+timing;
  }}catch(error){failed=true;message(error.message+' Pending audio is kept in this tab. Use Retry to continue.');$('saveState').textContent='Audio pending · retry needed';if(recording)await stop();}
  finally{processing=false;controls();await loadHistory();}}
let flushResolve;
async function start(){if(identityLocked||starting||recording)return;starting=true;controls();message();
  try{if(!navigator.mediaDevices?.getUserMedia)throw new Error('Microphone access requires localhost or HTTPS and a supported browser.');
    $('recordState').textContent='Loading model before recording…';
    const status=await api('/model/prepare',{method:'POST'});
    if(status.provider==='gemini'){await startGemini();return;}
    stream=await navigator.mediaDevices.getUserMedia(microphoneConstraints());
    context=new AudioContext();await context.resume();sampleRate=context.sampleRate;
    await context.audioWorklet.addModule('/static/recorder.js');
    current=await api('/transcripts',json('POST',{title:$('title').value.trim()||'Conversation · '+new Date().toLocaleString(),language:'auto'}));
    queue=[];sequence=0;seconds=0;failed=false;showTranscript(current);
    source=context.createMediaStreamSource(stream);startVisualization();worklet=new AudioWorkletNode(context,'recorder');
    worklet.port.onmessage=event=>{if(event.data.flushed){flushResolve?.();return;}if(event.data.samples?.length){queue.push({samples:event.data.samples,rate:sampleRate,id:current.id,sequence:sequence++});void drain();if(queue.length>=15&&recording){message('Processing is behind. Recording stopped to preserve pending audio.');void stop();}}};
    source.connect(worklet);worklet.connect(context.destination);recording=true;document.body.classList.add('recording');
    $('recordState').textContent='Microphone is live';$('saveState').textContent='Listening · pause to send a phrase';$('timer').textContent='00:00';
    timer=setInterval(()=>{seconds++;$('timer').textContent=String(Math.floor(seconds/60)).padStart(2,'0')+':'+String(seconds%60).padStart(2,'0');},1000);
    await loadHistory();
  }catch(error){message(error.message);$('recordState').textContent='Could not start recording';stream?.getTracks().forEach(track=>track.stop());if(context&&context.state!=='closed')await context.close();}
  finally{starting=false;controls();}}
async function stop(){if(liveMode){await stopGemini();return;}if(!recording)return;recording=false;clearInterval(timer);source.disconnect();stream.getTracks().forEach(track=>track.stop());
  await new Promise(resolve=>{flushResolve=resolve;worklet.port.postMessage('flush');});flushResolve=null;
  worklet.disconnect();await context.close();document.body.classList.remove('recording');$('recordState').textContent='Recording stopped';controls();
  if(!queue.length&&!processing)$('saveState').textContent='Saved to history';void drain();}
$('record').onclick=()=>{void(recording?stop():start()).catch(error=>{message(error.message);if(liveMode)void finishGemini();});};
$('editCurrent').onclick=()=>{if(current)openEditor({...current,text:[current.text,livePreview].filter(Boolean).join(' ')});};
$('pause').onclick=()=>{void togglePause().catch(error=>{message(error.message);if(liveMode)void finishGemini();});};
$('retry').onclick=()=>{failed=false;message();void drain();};
$('copy').onclick=async()=>{try{await navigator.clipboard.writeText([current?.text,livePreview].filter(Boolean).join(' '));message('Transcript copied.');}catch{message('Clipboard access was denied. Select and copy the transcript manually.');}};
$('download').onclick=()=>{const link=document.createElement('a'),url=URL.createObjectURL(new Blob([[current?.text,livePreview].filter(Boolean).join(' ')],{type:'text/plain;charset=utf-8'}));link.href=url;link.download='transcription-'+(current?.id||'draft')+'.txt';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
window.addEventListener('beforeunload',event=>{if(recording||starting||queue.length||processing||draftDirty||livePreview||(current&&!current.id)||$('editor').open){event.preventDefault();event.returnValue='';}});
api('/health').catch(()=>{message('Speech server unavailable.');});
void loadHistory();
void refreshMicrophones().catch(()=>{});
navigator.mediaDevices?.addEventListener('devicechange',()=>{if(!recording)void refreshMicrophones().catch(()=>{});});

async function finishGemini(){
  if(liveCleanup)return liveCleanup;
  liveFinished=true;
  liveCleanup=(async()=>{
  recording=false;processing=true;clearInterval(timer);
  stream?.getTracks().forEach(track=>track.stop());
  try{source?.disconnect();worklet?.disconnect();}catch{}
  if(context&&context.state!=='closed')await context.close();
  if(liveSocket&&liveSocket.readyState<2)liveSocket.close();
  liveMode=false;liveReady=false;preConnectBuffer=[];paused=false;pauseChanging=false;processing=false;document.body.classList.remove('recording');$('inputLevel').value=0;
  $('recordState').textContent='Recording stopped';$('micStatus').textContent='Microphone stopped.';controls();await loadHistory();
  })();
  return liveCleanup;
}

async function startGemini(){
  liveMode=true;liveFinished=false;liveReady=false;liveCleanup=null;preConnectBuffer=[];seconds=0;queue=[];failed=false;quietFrames=0;paused=false;sentFrames=0;sessionWarning=false;livePreview="";lastFrameAt=Date.now();rawRmsPeak=0;acRmsPeak=0;
  try{
    stream=await navigator.mediaDevices.getUserMedia(microphoneConstraints());
    await refreshMicrophones();
    context=new AudioContext({sampleRate:16000});await context.resume();
    if(context.sampleRate!==16000)throw new Error('This browser cannot capture at 16 kHz. Try current Chrome or Edge.');
    debug('capture_config',{sampleRate:context.sampleRate,channels:1,encoding:'PCM16LE'});
    await context.audioWorklet.addModule('/static/live-recorder.js?v=3');
    source=context.createMediaStreamSource(stream);startVisualization();worklet=new AudioWorkletNode(context,'live-recorder');
    worklet.onprocessorerror=()=>{message('Microphone audio processing failed. Restart the recording.');void finishGemini();};
    worklet.port.onmessage=event=>{
      if(event.data.flushed){liveFlush?.();return;}
      if(event.data.pcm){
        lastFrameAt=Date.now();
        const level=event.data.level||0;
        const rawLevel=event.data.rawLevel??level;
        const acLevel=event.data.acLevel??rawLevel;
        rawRmsPeak=Math.max(rawRmsPeak,rawLevel);
        acRmsPeak=Math.max(acRmsPeak,acLevel);
        $('inputLevel').value=Math.min(1,level*5);
        quietFrames=acLevel<.002?quietFrames+1:0;
        if(quietFrames>30&&acRmsPeak<.0005)$('micStatus').textContent='No speech signal detected — check that the right microphone is selected and unmuted.';
        else $('micStatus').textContent=quietFrames>40?'No audible input. Check microphone selection, mute and input volume.':acLevel>.002?'Microphone is receiving sound':'Waiting for speech…';
        if(liveReady&&liveSocket?.readyState===WebSocket.OPEN){
          sentFrames++;
          if(liveSocket.bufferedAmount>32000*2){message('Connection is too slow. Recording stopped; unfinished speech may be lost.');void finishGemini();return;}
          liveSocket.send(event.data.pcm);
          if(sentFrames%20===0)debug('audio_sent',{frames:sentFrames,bytes:event.data.pcm.byteLength,level});
        }else if(!liveFinished){
          if(preConnectBuffer.length>=50)preConnectBuffer.shift();
          preConnectBuffer.push(event.data.pcm);
        }
      }
    };
    source.connect(worklet);worklet.connect(context.destination);await context.resume();
    $('recordState').textContent='Connecting — speak anytime…';
    current=await api('/transcripts',json('POST',{title:$('title').value.trim()||'Conversation · '+new Date().toLocaleString(),language:'auto'}));
    showTranscript(current);$('saveState').textContent='Connecting to Gemini…';
    liveSocket=new WebSocket(`${location.protocol==='https:'?'wss:':'ws:'}//${location.host}/api/transcripts/${current.id}/live`);
    await new Promise((resolve,reject)=>{
      const timeout=setTimeout(()=>{reject(new Error('Gemini connection timed out.'));liveSocket.close();},35000);
      liveSocket.onmessage=event=>{
        const data=JSON.parse(event.data);
        debug('server_event',{type:data.type,characters:data.text?.length});
        if(data.type==='ready'){
          clearTimeout(timeout);liveReady=true;
          for(const pcm of preConnectBuffer){if(liveSocket.readyState===WebSocket.OPEN){sentFrames++;liveSocket.send(pcm);}}
          preConnectBuffer=[];resolve();
        }
        if(data.type==='audio_status'){debug('audio_status',{seconds:data.seconds,peak:data.peak});}
        if(data.type==='interim'){if(data.text?.trim())livePreview=data.text;const combined=[current.text,livePreview].filter(Boolean).join(' ');if(combined)renderText(combined);else{renderText('');$('live').textContent=recording||starting?'Listening for your words…':'';}$('saveState').textContent='Live preview · not yet saved';}
        if(data.type==='final'){if(data.persisted===true){current=data.record;const combined=[current.text,livePreview].filter(Boolean).join(' ');if(combined)renderText(combined);else showTranscript(current);}else{livePreview='';showTranscript(data.record);}$('saveState').textContent=data.persisted===false?'Saving transcript…':paused?'Saved · paused':'Saved · listening';}
        if(data.type==='warning'){sessionWarning=true;message(data.message);}
        if(data.type==='done'){showTranscript(data.record);if(livePreview){renderText([current.text,livePreview].filter(Boolean).join(' '));message('The final phrase is an unsaved preview. Copy it from the displayed text before starting another recording.');}$('saveState').textContent=livePreview?'Final phrase not saved':sessionWarning?'Saved with warning':data.record.text?'Saved to history':'No speech captured';void finishGemini();}
        if(data.type==='error'){clearTimeout(timeout);message(data.message);$('saveState').textContent='Connection failed';reject(new Error(data.message));void finishGemini();}
      };
      liveSocket.onerror=()=>{clearTimeout(timeout);reject(new Error('Could not connect to the transcription server.'));};
      liveSocket.onclose=()=>{clearTimeout(timeout);reject(new Error('Transcription connection closed.'));if(!liveFinished){message('Connection closed. Finalized text is saved; unfinished speech may be lost.');void finishGemini();}};
    });
    recording=true;lastFrameAt=Date.now();
    $('recordState').textContent='Streaming to Gemini';$('saveState').textContent='Listening · live transcription';$('timer').textContent='00:00';document.body.classList.add('recording');
    startTimer();
  }catch(error){await finishGemini();throw error;}
}

async function stopGemini(){
  if(!recording)return;recording=false;processing=true;clearInterval(timer);controls();
  source.disconnect();stream.getTracks().forEach(track=>track.stop());
  await flushLiveAudio();
  worklet.disconnect();await context.close();document.body.classList.remove('recording');
  $('recordState').textContent='Finishing final phrase…';$('saveState').textContent='Waiting for Gemini final text…';
  if(liveSocket.readyState===WebSocket.OPEN)liveSocket.send(JSON.stringify({type:'stop',raw_rms_peak:rawRmsPeak,ac_rms_peak:acRmsPeak}));else await finishGemini();
}

async function flushLiveAudio(){
  await new Promise((resolve,reject)=>{
    const timeout=setTimeout(()=>{liveFlush=null;reject(new Error('The microphone did not flush its final audio. Finalized text remains saved.'));},3000);
    liveFlush=()=>{clearTimeout(timeout);liveFlush=null;resolve();};worklet.port.postMessage('flush');
  });
}

async function togglePause(){
  if(!recording||pauseChanging)return;pauseChanging=true;controls();
  try{
    if(!paused){
      source.disconnect();stream.getTracks().forEach(track=>track.enabled=false);
      clearInterval(timer);
      if(liveMode){await flushLiveAudio();liveSocket.send(JSON.stringify({type:'pause'}));}
      else await new Promise(resolve=>{flushResolve=resolve;worklet.port.postMessage('flush');});
      paused=true;document.body.classList.remove('recording');$('inputLevel').value=0;
      $('micStatus').textContent='Microphone paused; no new audio is being sent.';
      $('recordState').textContent='Paused · microphone not streaming';
    }else{
      if(liveMode){if(liveSocket.readyState!==WebSocket.OPEN)throw new Error('Session disconnected. Start a new recording.');liveSocket.send(JSON.stringify({type:'resume'}));}
      stream.getTracks().forEach(track=>track.enabled=true);source.connect(worklet);if(source._analyser)source.connect(source._analyser);await context.resume();
      paused=false;lastFrameAt=Date.now();startTimer();document.body.classList.add('recording');$('recordState').textContent=liveMode?'Streaming to Gemini':'Microphone is live';
    }
    debug('capture_state',{paused});
  }finally{pauseChanging=false;controls();}
}

// The canvas is driven only by captured microphone samples, for either provider.
let visualizationFrame;
function startVisualization(){
  cancelAnimationFrame(visualizationFrame);
  const analyser=context.createAnalyser();analyser.fftSize=1024;source.connect(analyser);
  const samples=new Float32Array(analyser.fftSize),canvas=$('waveform'),pen=canvas?.getContext('2d');
  function draw(){
    if(context.state==='closed'){if(pen)pen.clearRect(0,0,canvas.width,canvas.height);return;}
    analyser.getFloatTimeDomainData(samples);
    let energy=0;for(const sample of samples)energy+=sample*sample;
    const level=Math.sqrt(energy/samples.length);
    if(!liveMode){$('inputLevel').value=paused?0:Math.min(1,level*5);if(recording&&!paused)$('micStatus').textContent=level>.003?'Microphone is receiving sound':'Waiting for speech…';}
    if(pen){pen.clearRect(0,0,canvas.width,canvas.height);pen.beginPath();pen.strokeStyle='#6395ef';pen.lineWidth=2;
      for(let i=0;i<samples.length;i++){const x=i*canvas.width/(samples.length-1),y=canvas.height/2+(paused?0:samples[i])*canvas.height*1.8;i?pen.lineTo(x,y):pen.moveTo(x,y);}pen.stroke();}
    visualizationFrame=requestAnimationFrame(draw);
  }
  draw();
  // Reconnect the analyser after pause, since pause disconnects the source outputs.
  source._analyser=analyser;
}
if($('micButton'))$('micButton').onclick=()=>$('record').click();
if($('clear'))$('clear').onclick=async()=>{
  if((!current?.text&&!livePreview)||recording||starting||processing||queue.length)return;
  if(!current?.id){
    current=null;livePreview='';draftDirty=false;
    renderText('');$('live').textContent='Transcript cleared.';$('saveState').textContent='No active session';
    message('Transcript text cleared.');controls();return;
  }
  if(!confirm('Clear the text in this saved transcription? This also updates its history record.'))return;
  $('clear').disabled=true;
  try{
    livePreview='';draftDirty=false;
    showTranscript(await api('/transcripts/'+current.id,json('PUT',{title:current.title,text:'',language:'auto'})));
    $('saveState').textContent='Saved to history';
    await loadHistory();message('Transcript text cleared.');
  }catch(error){message(error.message);}finally{controls();}
};

// Account transitions never reload the page or discard a guest draft.
window.transcriptWorkspace={
  busy:()=>starting||recording||processing||queue.length>0||$('saveEdit').disabled,
  lockIdentity:value=>{identityLocked=value;controls();},
  refreshHistory:loadHistory,
  identityChanged:({logout=false,transferred=false}={})=>{
    historyRequest++;$('records').replaceChildren();$('count').textContent='0';$('search').value='';
    if(logout){
      current=null;editing=null;livePreview='';draftDirty=false;$('editor').close();$('editForm').reset();
      renderText('');$('title').value='';$('copy').disabled=$('download').disabled=true;
      $('saveState').textContent='Guest workspace';message();
    }else if(!transferred){
      if(current){draftDirty=true;current={...current,id:null,text:[current.text,livePreview].filter(Boolean).join(' ')};livePreview='';showTranscript(current);$('saveState').textContent='Draft retained · use Edit / Save';}
      if(editing){editing={...editing,id:null};$('delete').hidden=true;}
    }
    controls();void loadHistory();
  }
};
