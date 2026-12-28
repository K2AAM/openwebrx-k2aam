'use strict';
const assert=require('node:assert/strict');
const test=require('node:test');
const {previewSize,wrapRows,removeSpeckles,cropRect,suggestCrop,defaults}=require('../web/fax_preview.js');

function chart({wrapped=false,noise=false,band=false,full=false,blank=false}={}){
    const w=320,h=192,gray=new Uint8Array(w*h);
    let seed=925;
    for(let y=0;y<h;y++)for(let x=0;x<w;x++){
        seed=(Math.imul(seed,1664525)+1013904223)>>>0;
        let v=252-(seed%9);
        if(y<4 && !noise && !blank)v=10; // wide phasing header
        else if(noise || band&&y>=80&&y<112)v=seed%256;
        else if(!blank && (x<155 || full || wrapped&&x>298&&y>30&&y<120)){
            if(x%14<3 || (y+Math.round(7*Math.sin(x/10)))%22<3)v=15;
        }
        if(y%19===0 && y>=4&&!noise)v=Math.max(0,v-30);
        gray[y*w+x]=v;
    }
    return {gray,w,h};
}
test('conservative crop retains padding and refuses far-right fragments, noise and blank pages',()=>{
    const clear=chart();
    const result=suggestCrop(clear.gray,clear.w,clear.h);
    assert.ok(result.right>=35 && result.right<=47,JSON.stringify(result));
    assert.ok(cropRect(clear.w,clear.h,{...defaults(),right:result.right}).width>155);
    for(const variant of [{wrapped:true},{noise:true},{band:true},{full:true},{blank:true}]){
        const c=chart(variant);assert.equal(suggestCrop(c.gray,c.w,c.h).right,0,JSON.stringify(variant));
    }
    assert.equal(suggestCrop(new Uint8Array(5),5,1).right,0);
});
test('wrap and slant shift entire rows without losing pixels or mutating source',()=>{
    const w=4,h=3,data=new Uint8ClampedArray(w*h*4);
    for(let i=0;i<w*h;i++){data.set([i,i+1,i+2,255],i*4);}
    const before=Array.from(data);
    const values=d=>Array.from(d).filter((_,i)=>i%4===0);
    assert.deepEqual(values(wrapRows(data,w,h,25,0)),[3,0,1,2,7,4,5,6,11,8,9,10]);
    assert.deepEqual(values(wrapRows(data,w,h,0,50)),[0,1,2,3,7,4,5,6,10,11,8,9]);
    assert.deepEqual(Array.from(wrapRows(wrapRows(data,w,h,-25,0),w,h,25,0)),before);
    assert.deepEqual(Array.from(data),before);
});
test('speckle cleanup affects isolated impulses but leaves connected lines and source intact',()=>{
    const data=new Uint8ClampedArray(9*9*4).fill(255), set=(x,y,v)=>data.set([v,v,v,255],(y*9+x)*4);
    set(2,2,0); for(let y=1;y<8;y++)set(6,y,0);
    const cleaned=removeSpeckles(data,9,9);
    assert.equal(cleaned[(2*9+2)*4],255);
    assert.equal(data[(2*9+2)*4],0);
    for(let y=1;y<8;y++)assert.equal(cleaned[(y*9+6)*4],0);
});
test('bounded dimensions and crop rectangle',()=>{
    assert.deepEqual(previewSize(1812,900),{width:1812,height:900});
    const big=previewSize(4096,10000);
    assert.ok(big.width*big.height<=3000000 && big.height<=2048);
    assert.throws(()=>previewSize(9999,9999));
    assert.throws(()=>previewSize(0,0));
    assert.deepEqual(cropRect(300,200,{...defaults(),left:10,right:20,top:10,bottom:15}),{x:30,y:20,width:210,height:150});
    assert.deepEqual(cropRect(1,1,{...defaults(),left:90,right:90,top:90,bottom:90}),{x:0,y:0,width:1,height:1});
});
