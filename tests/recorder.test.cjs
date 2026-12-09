const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
test('worklet sends complete chunks and flushes the final partial chunk without losing samples',()=>{
  let Processor;const messages=[];
  const sandbox={sampleRate:16000,Float32Array,AudioWorkletProcessor:class{constructor(){this.port={postMessage:message=>messages.push(message)};}},registerProcessor:(_,value)=>{Processor=value;}};
  vm.runInNewContext(fs.readFileSync('static/recorder.js','utf8'),sandbox);
  const processor=new Processor();
  for(let i=0;i<1010;i++)processor.process([[new Float32Array(128).fill(.25)]]);
  processor.port.onmessage();
  const chunks=messages.filter(message=>message.samples).map(message=>message.samples);
  assert.equal(chunks.length,2);
  assert.equal(chunks[0].length,128000);
  assert.equal(chunks.reduce((sum,chunk)=>sum+chunk.length,0),1010*128);
  assert.ok(chunks.every(chunk=>chunk.every(value=>value===.25)));
  assert.equal(messages.at(-1).flushed,true);
});
test('recorder emits a phrase after a pause without waiting for the hard limit',()=>{
  let Processor;const messages=[];
  const sandbox={sampleRate:16000,Float32Array,AudioWorkletProcessor:class{constructor(){this.port={postMessage:message=>messages.push(message)};}},registerProcessor:(_,value)=>{Processor=value;}};
  vm.runInNewContext(fs.readFileSync('static/recorder.js','utf8'),sandbox);
  const processor=new Processor();
  for(let i=0;i<125;i++)processor.process([[new Float32Array(128).fill(.1)]]);
  assert.equal(messages.length,0);
  for(let i=0;i<57;i++)processor.process([[new Float32Array(128)]]);
  assert.equal(messages.length,1);
  assert.equal(messages[0].samples.length,182*128);
});
