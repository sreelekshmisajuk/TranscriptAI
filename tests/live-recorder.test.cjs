const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
test('live recorder emits 100 ms PCM frames and flushes the last partial frame',()=>{
  let Processor;const messages=[];
  const sandbox={Float32Array,ArrayBuffer,DataView,AudioWorkletProcessor:class{constructor(){this.port={postMessage:value=>messages.push(value)};}},registerProcessor:(_,value)=>{Processor=value;}};
  vm.runInNewContext(fs.readFileSync('static/live-recorder.js','utf8'),sandbox);
  const recorder=new Processor();
  for(let i=0;i<13;i++)recorder.process([[new Float32Array(128).fill(.5)]]);
  recorder.port.onmessage();
  assert.equal(messages[0].pcm.byteLength,3200);
  assert.equal(messages[1].pcm.byteLength,128);
  assert.equal(new DataView(messages[0].pcm).getInt16(0,true),16383);
  assert.equal(messages[2].flushed,true);
});

test('quiet microphone audio is amplified within bounds, without inventing silence or clipping',()=>{
  let Processor;const messages=[];
  const sandbox={Float32Array,ArrayBuffer,DataView,AudioWorkletProcessor:class{constructor(){this.port={postMessage:value=>messages.push(value)};}},registerProcessor:(_,value)=>{Processor=value;}};
  vm.runInNewContext(fs.readFileSync('static/live-recorder.js','utf8'),sandbox);
  const recorder=new Processor();
  for(let i=0;i<10;i++)recorder.process([[new Float32Array(1600).fill(.001)]]);
  const boosted=messages.at(-1);
  assert.ok(boosted.gain>10 && boosted.gain<=12);
  assert.ok(boosted.level>.01);
  assert.ok(boosted.rawLevel<.002);
  recorder.process([[new Float32Array(1600).fill(.8)]]);
  assert.equal(messages.at(-1).gain,1);
  assert.ok(new DataView(messages.at(-1).pcm).getInt16(0,true)<32767);
  recorder.process([[new Float32Array(1600)]]);
  const silence=messages.at(-1);
  assert.equal(silence.level,0);
  assert.ok([...new Uint8Array(silence.pcm)].every(byte=>byte===0));
});

test('sub-audible noise floor stays unboosted and acLevel detects DC bias',()=>{
  let Processor;const messages=[];
  const sandbox={Float32Array,ArrayBuffer,DataView,AudioWorkletProcessor:class{constructor(){this.port={postMessage:value=>messages.push(value)};}},registerProcessor:(_,value)=>{Processor=value;}};
  vm.runInNewContext(fs.readFileSync('static/live-recorder.js','utf8'),sandbox);
  const recorder=new Processor();
  for(let i=0;i<5;i++)recorder.process([[new Float32Array(1600).fill(.0002)]]);
  const floor=messages.at(-1);
  assert.equal(floor.gain,1);
  assert.ok(floor.level<.001);
  const dc=new Float32Array(1600).fill(.003);
  recorder.process([[dc]]);
  assert.ok(messages.at(-1).acLevel<.0001);
  const ac=new Float32Array(1600);
  for(let i=0;i<1600;i++)ac[i]=i%2===0?.01:-.01;
  recorder.process([[ac]]);
  assert.ok(messages.at(-1).acLevel>.009);
});
