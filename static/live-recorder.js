class LiveRecorder extends AudioWorkletProcessor {
  constructor(){super();this.samples=new Float32Array(1600);this.used=0;this.gain=1;
    this.port.onmessage=()=>{this.flush();this.port.postMessage({flushed:true});};}
  flush(){if(!this.used)return;const bytes=new ArrayBuffer(this.used*2),view=new DataView(bytes);
    let sum=0,energy=0,peak=0;for(let i=0;i<this.used;i++){const v=this.samples[i];sum+=v;energy+=v*v;peak=Math.max(peak,Math.abs(v));}
    const mean=sum/this.used,rawLevel=Math.sqrt(energy/this.used),acLevel=Math.sqrt(Math.max(0,energy/this.used-mean*mean));
    // Bounded gain for quiet speech. Keep sub-audible noise/hum unboosted so muted inputs stay distinguishable from speech.
    const prevGain=this.gain,target=rawLevel>0.0004?Math.min(12,Math.max(1,0.04/rawLevel)):1;
    this.gain=target<this.gain?target:this.gain+(target-this.gain)*0.35;
    const gain=peak?Math.min(this.gain,Math.max(1,0.9/peak)):1;
    const startGain=peak?Math.min(prevGain,Math.max(1,0.9/peak)):1,step=(gain-startGain)/this.used;
    for(let i=0;i<this.used;i++){const g=startGain+step*i;view.setInt16(i*2,Math.max(-1,Math.min(1,this.samples[i]*g))*32767,true);}
    this.port.postMessage({pcm:bytes,level:rawLevel*gain,rawLevel,acLevel,gain},[bytes]);this.used=0;}
  process(inputs){const data=inputs[0]?.[0];if(data)for(const value of data){this.samples[this.used++]=value;if(this.used===1600)this.flush();}return true;}
}
registerProcessor('live-recorder',LiveRecorder);
