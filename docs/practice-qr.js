/* LayerPass practice QR. One layout: QR Model 2, version 3, level M,
 * alphanumeric, mask 0. No URL handling, payment syntax or external service.
 * Matrix conventions cross-checked against Project Nayuki's QR Code generator.
 * Copyright (c) Project Nayuki. (MIT License)
 * https://www.nayuki.io/page/qr-code-generator-library
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy of
 * this software and associated documentation files (the "Software"), to deal in
 * the Software without restriction, including without limitation the rights to
 * use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
 * the Software, and to permit persons to whom the Software is furnished to do so,
 * subject to the following conditions:
 * The above copyright notice and this permission notice shall be included in
 * all copies or substantial portions of the Software.
 * The Software is provided "as is", without warranty of any kind, express or
 * implied, including but not limited to the warranties of merchantability,
 * fitness for a particular purpose and noninfringement. In no event shall the
 * authors or copyright holders be liable for any claim, damages or other
 * liability, whether in an action of contract, tort or otherwise, arising from,
 * out of or in connection with the Software or the use or other dealings in the
 * Software.
 */
'use strict';
(function practiceQR(global) {
  const charset='0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:';
  const payload=/^PRACTICE NON-PAYABLE P1 [AB] (?:10:[1-5]0|11:[0-2]0) LP-[0-9]{3,16} 1 CKB$/;
  // Version 3-M fits 61 alphanumeric characters. One block: 44 data, 26 parity.
  function words(text) {
    if (typeof text!=='string' || text.length>61 || !payload.test(text)) throw Error('Practice payload only');
    let bits='';
    const add=(number,size)=>{bits+=number.toString(2).padStart(size,'0');};
    add(2,4); add(text.length,9);
    for(let p=0;p<text.length;p+=2){
      const left=charset.indexOf(text[p]);
      if(p+1===text.length)add(left,6);
      else add(45*left+charset.indexOf(text[p+1]),11);
    }
    bits+='0'.repeat(Math.min(4,352-bits.length));
    bits=bits.padEnd(Math.ceil(bits.length/8)*8,'0');
    const bytes=bits.match(/.{8}/g).map(v=>parseInt(v,2));
    for(let pad=0;bytes.length<44;pad++)bytes.push(pad%2?17:236);
    return bytes;
  }
  // Polynomial division over GF(256), with generator roots 2^0 ... 2^25.
  function mul(a,b){
    let product=0;
    while(b){
      if(b&1)product^=a;
      b>>>=1; a=(a<<1)^((a&128)?0x11d:0);
    }
    return product;
  }
  function parity(data){
    let poly=[1],factor=1;
    for(let i=0;i<26;i++){
      const next=Array(poly.length+1).fill(0);
      poly.forEach((term,k)=>{next[k]^=term;next[k+1]^=mul(term,factor);});
      factor=mul(factor,2);poly=next;
    }
    const chain=data.concat(Array(26).fill(0));
    for(let i=0;i<data.length;i++){
      const first=chain[i];
      for(let j=0;j<poly.length;j++)chain[i+j]^=mul(first,poly[j]);
    }
    return chain.slice(-26);
  }
  function matrix(text){
    const bytes=words(text);
    const stream=bytes.concat(parity(bytes)).map(x=>x.toString(2).padStart(8,'0')).join('')+'0000000';
    const grid=Array.from({length:29},()=>Array(29).fill(null));
    for(let t=8;t<=20;t++)grid[6][t]=grid[t][6]=t%2===0;
    for(const [cx,cy] of [[3,3],[25,3],[3,25]]) {
      for(let y=Math.max(0,cy-4);y<=Math.min(28,cy+4);y++){
        for(let x=Math.max(0,cx-4);x<=Math.min(28,cx+4);x++){
          const d=Math.max(Math.abs(x-cx),Math.abs(y-cy));
          grid[y][x]=d===3||d<2;
        }
      }
    }
    for(let y=20;y<=24;y++)for(let x=20;x<=24;x++)
      grid[y][x]=Math.max(Math.abs(x-22),Math.abs(y-22))!==1;
    // Level M + mask 0, with BCH format encoding and the standard format XOR.
    const formatA=[[8,0],[8,1],[8,2],[8,3],[8,4],[8,5],[8,7],[8,8],[7,8],[5,8],[4,8],[3,8],[2,8],[1,8],[0,8]];
    formatA.forEach(([x,y],i)=>{
      const bit=Boolean(0x5412 & (1<<i));
      grid[y][x]=bit;
      if(i<8)grid[8][28-i]=bit;else grid[14+i][8]=bit;
    });
    grid[21][8]=true;
    let next=0,up=true;
    for(let column=28;column>0;column-=2){
      if(column===6)column=5;
      for(let step=0;step<29;step++){
        const y=up?28-step:step;
        for(const x of [column,column-1])if(grid[y][x]===null)
          grid[y][x]=(stream[next++]==='1')!==((x+y)%2===0);
      }
      up=!up;
    }
    if(next!==stream.length)throw Error('Invalid QR extent');
    return grid;
  }
  function paint(canvas,text){
    const ctx=canvas.getContext('2d');
    ctx.clearRect(0,0,canvas.width,canvas.height);
    if(!text)return;
    const grid=matrix(text);
    // Four modules of quiet space on all sides. Integer pixels only.
    const size=canvas.width/37;
    if(size%1!==0||canvas.height!==canvas.width)throw Error('Invalid canvas dimensions');
    ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.fillStyle='#102b25';
    grid.forEach((row,y)=>row.forEach((on,x)=>{if(on)ctx.fillRect((x+4)*size,(y+4)*size,size,size);}));
  }
  if(typeof module==='object'&&module.exports)module.exports={matrix};
  else global.practiceQR=Object.freeze({paint});
})(globalThis);
