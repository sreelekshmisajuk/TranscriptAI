class Recorder extends AudioWorkletProcessor {
  constructor() { super(); this.buffer = []; this.size = 0; this.quiet = 0;
    this.port.onmessage = () => { this.flush(); this.port.postMessage({flushed:true}); }; }
  flush() { if (!this.size) return; const data = new Float32Array(this.size); let offset=0;
    for (const block of this.buffer) { data.set(block, offset); offset+=block.length; }
    this.port.postMessage({samples:data}, [data.buffer]); this.buffer=[]; this.size=0; this.quiet=0; }
  process(inputs) { const data=inputs[0]?.[0]; if(data){this.buffer.push(data.slice()); this.size+=data.length;
    let energy=0; for(const value of data) energy+=value*value;
    this.quiet=Math.sqrt(energy/data.length)<0.012 ? this.quiet+data.length : 0;
    // Prefer phrase boundaries; retain every sample including quiet speech.
    // Server-side VAD filters silence. Cap uninterrupted speech at 8 seconds.
    if((this.size>=sampleRate*1.2 && this.quiet>=sampleRate*.45)||this.size>=sampleRate*8) this.flush();} return true; }
}
registerProcessor('recorder', Recorder);
