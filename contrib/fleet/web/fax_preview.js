'use strict';

// Browser-only, non-destructive operations on a decoded chart. The archive
// stays untouched; no RF settings, scoring or matching are changed.
const FaxPreview = (() => {
    const clamp = (n,lo,hi) => Math.max(lo,Math.min(hi,n));
    const defaults = () => ({shift:0,slant:0,left:0,right:0,top:0,bottom:0,rotation:0,speckle:false});

    function previewSize(w,h) {
        if (!Number.isSafeInteger(w) || !Number.isSafeInteger(h) || w<1 || h<1 || w>4096 || h>10000)
            throw new Error('Unsupported chart dimensions');
        const scale = Math.min(1,2048/Math.max(w,h),Math.sqrt(3000000/(w*h)));
        return {width:Math.max(1,Math.floor(w*scale)),height:Math.max(1,Math.floor(h*scale))};
    }

    function wrapRows(data,w,h,shift,slant) {
        // Circular shifts preserve every pixel, even content crossing the
        // seam. Slant is the additional offset at the bottom versus top.
        if (!shift && !slant) return data;
        const out = new Uint8ClampedArray(data.length), stride=w*4;
        for (let y=0;y<h;y++) {
            const n=Math.round(w*(shift+slant*y/Math.max(1,h-1))/100);
            const split=((n%w+w)%w)*4, start=y*stride;
            out.set(data.subarray(start+stride-split,start+stride),start);
            out.set(data.subarray(start,start+stride-split),start+split);
        }
        return out;
    }

    function removeSpeckles(data,w,h) {
        // Only replace isolated impulses surrounded by four mutually similar
        // neighbors; don't blur entire scanlines or invent map detail.
        const out=new Uint8ClampedArray(data), stride=w*4;
        for (let y=1;y<h-1;y++) for (let x=1;x<w-1;x++) {
            const i=y*stride+x*4;
            let isolated=true;
            for (let k=0;k<3;k++) {
                const a=data[i-4+k], b=data[i+4+k], c=data[i-stride+k], d=data[i+stride+k];
                const lo=Math.min(a,b,c,d), hi=Math.max(a,b,c,d);
                if (hi-lo>24 || (data[i+k]>=lo-40 && data[i+k]<=hi+40)) { isolated=false; break; }
            }
            if (isolated) for (let k=0;k<3;k++) out[i+k]=Math.round((data[i-4+k]+data[i+4+k]+data[i-stride+k]+data[i+stride+k])/4);
        }
        return out;
    }

    function cropRect(w,h,opts) {
        const x=clamp(Math.round(w*opts.left/100),0,w-1), y=clamp(Math.round(h*opts.top/100),0,h-1);
        const endX=clamp(Math.round(w*(1-opts.right/100)),x+1,w);
        const endY=clamp(Math.round(h*(1-opts.bottom/100)),y+1,h);
        return {x,y,width:endX-x,height:endY-y};
    }

    function suggestCrop(gray,w,h) {
        // Look for a large low-detail right margin, not arbitrary white
        // pixels. Subtract each scanline's bright background estimate and
        // count coherent dark marks across both horizontal and vertical tiles.
        // Refuse dark/noisy pages and any far-edge structure (possible wrap).
        const fail=reason=>({right:0,reason});
        if(w<96 || h<64 || gray.length!==w*h) return fail('Chart too small for reliable cropping.');
        const bins=32, tiles=8, bg=new Uint8Array(h), header=new Uint8Array(h);
        for(let y=0;y<h;y++){
            const hist=new Uint16Array(256);
            for(let x=0;x<w;x++) hist[gray[y*w+x]]++;
            const target=Math.ceil(w*.75);
            let sum=0;
            for(let k=0;k<256;k++){sum+=hist[k];if(sum>=target){bg[y]=k;break;}}
            // Ignore only a detected broad black phasing bar near the top;
            // never discard a fixed percentage of the chart itself.
            if(y<h*.05 && bg[y]<80) header[y]=1;
        }
        const usable=new Uint8Array(h);
        let dark=0, nonHeader=0;
        for(let y=1;y<h-1;y++){
            if(header[y]) continue;
            nonHeader++;
            if(bg[y]<205) dark++;
            if(bg[y]>=205 && bg[y-1]>=205 && bg[y+1]>=205) usable[y]=1;
        }
        if(!nonHeader || dark/nonHeader>.15) return fail('Dark or noisy scanlines make the margin uncertain.');
        const avg=new Float64Array(bins), peak=new Float64Array(bins);
        for(let t=0;t<tiles;t++){
            const y0=Math.max(1,Math.floor(h*t/tiles)),y1=Math.min(h-1,Math.floor(h*(t+1)/tiles));
            let good=0, eligible=0;
            for(let y=y0;y<y1;y++){if(!header[y])eligible++; if(usable[y])good++;}
            // A locally corrupted strip may hide chart detail.
            if(eligible && good<eligible*.5) return fail('A band of interference makes the margin uncertain.');
            if(!good)continue;
            for(let b=0;b<bins;b++){
                const x0=Math.floor(w*b/bins), x1=Math.floor(w*(b+1)/bins);
                let count=0;
                for(let y=y0;y<y1;y++)if(usable[y]){
                    for(let x=x0;x<x1;x++){
                        const i=y*w+x;
                        if(gray[i]<bg[y]-35 && (gray[i-w]<bg[y-1]-30 || gray[i+w]<bg[y+1]-30))count++;
                    }
                }
                const fraction=count/(good*(x1-x0));
                avg[b]+=fraction/tiles;
                peak[b]=Math.max(peak[b],fraction);
            }
        }
        let last=-1, strong=0;
        for(let b=0;b<bins;b++){
            if(avg[b]>.025 || peak[b]>.05)last=b;
            if(avg[b]>.08)strong++;
        }
        if(strong<4 || last<5) return fail('Not enough distinct chart detail for reliable cropping.');
        // Keep one extra bin of padding beyond all detected content. Require
        // at least 25% unused space so this isn't a generic margin trimmer.
        const keep=(last+2)/bins;
        if(keep>.75)return fail('Right edge may contain chart detail or wraparound; kept the full width.');
        const right=Math.floor(100*(1-keep));
        return {right,reason:'Suggested crop of '+right+'% from the right. Check the original for faint or wrapped details.'};
    }

    function open(item) {
        // Only the existing authenticated image route; no arbitrary image URL.
        if(!/^[0-9a-f]{32}$/.test(item.id))return;
        const dialog=el('dialog','fax-dialog fax-enhance');dialog.setAttribute('aria-label','Enhance fax preview');
        const bar=el('div','fax-dialog-bar'), heading=el('div');
        heading.append(el('h2','','Enhance fax preview'),el('span','small',faxStation(item.station_hint)+' · '+faxFreq(item.frequency_hz)+' · '+faxUtc(item.received_at)));
        const close=el('button','','Close');close.onclick=()=>dialog.close();bar.append(heading,close);
        const note=el('p','small','Experimental display adjustments only. Compare with the original; no chart information is reconstructed. Archive images and quality scores are unchanged.');
        const layout=el('div','fax-enhance-layout'), controls=el('div','fax-enhance-controls'), screen=el('div','fax-enhance-screen');
        const toolbar=el('div','fax-enhance-toolbar'), original=el('button','','Original'), enhanced=el('button','','Enhanced'), save=el('button','main','Download enhanced PNG');
        const raw=link('Download original','/api/faxes/image/'+item.id,'button');raw.download='FAX-'+item.id+'.'+item.format;
        toolbar.append(original,enhanced,raw,save);
        const canvas=el('canvas');canvas.setAttribute('aria-label','Weather fax image preview');
        const dimensions=el('p','small');screen.append(toolbar,canvas,dimensions);
        const message=el('p','small','Loading archived chart…');message.setAttribute('role','status');
        const reset=el('button','','Reset adjustments'), auto=el('button','main','Auto crop right margin');
        controls.append(auto,message);
        const sliders={}, values={};
        let opts=defaults(), source=null, scratch=null, ctx=canvas.getContext('2d'), rawSize=null, frame=0, showingOriginal=false, closed=false, exporting=false;
        const block=el('fieldset','fax-enhance-fields');block.disabled=true;
        controls.append(block,reset);auto.disabled=reset.disabled=original.disabled=enhanced.disabled=save.disabled=true;
        function slider(name,label,min,max,step,unit,onchange) {
            const l=el('label','fax-enhance-range'), top=el('span'), output=el('output');
            top.append(el('span','',label),output);
            const input=el('input');input.type='range';input.min=min;input.max=max;input.step=step;input.value=opts[name];
            input.setAttribute('aria-label',label);sliders[name]=input;values[name]={output,unit};
            input.oninput=()=>{
                opts[name]=Number(input.value);
                if(onchange)onchange();
                if(['left','right','top','bottom'].includes(name)){
                    const opposite={left:'right',right:'left',top:'bottom',bottom:'top'}[name];
                    opts[name]=Math.min(opts[name],95-opts[opposite]);
                    message.textContent='Manual crop. Check the original for missing detail.';
                }
                showingOriginal=false;sync();schedule();
            };
            l.append(top,input);block.append(l);
        }
        function clearCrop() {
            opts.left=opts.right=0;
            message.textContent='Horizontal crop reset after alignment change. Reapply auto or manual crop when ready.';
        }
        block.append(el('h3','','Alignment'));
        slider('shift','Horizontal wrap',-50,50,.5,'%',clearCrop);
        slider('slant','Slant correction',-25,25,.5,'%',clearCrop);
        block.append(el('h3','','Crop edges (before rotation)'));
        slider('left','Left crop',0,90,1,'%');
        slider('right','Right crop',0,90,1,'%');
        slider('top','Top crop',0,90,1,'%');
        slider('bottom','Bottom crop',0,90,1,'%');
        block.append(el('h3','','Orientation and cleanup'));
        const rotation=el('div','fax-enhance-toolbar'), ccw=el('button','','Rotate left 90°'), cw=el('button','','Rotate right 90°');
        ccw.onclick=()=>{opts.rotation=(opts.rotation+270)%360;showingOriginal=false;sync();schedule();};
        cw.onclick=()=>{opts.rotation=(opts.rotation+90)%360;showingOriginal=false;sync();schedule();};
        rotation.append(ccw,cw);block.append(rotation);
        const cleanup=el('label','fax-enhance-check'), check=el('input');check.type='checkbox';
        check.onchange=()=>{opts.speckle=check.checked;showingOriginal=false;sync();schedule();};
        cleanup.append(check,el('span','','Mild speckle cleanup'));block.append(cleanup);
        layout.append(screen,controls);dialog.append(bar,note,layout);document.body.append(dialog);
        dialog.showModal();

        function sync() {
            for(const [name,input] of Object.entries(sliders)){
                input.value=opts[name];values[name].output.textContent=opts[name]+values[name].unit;
            }
            check.checked=opts.speckle;
            original.setAttribute('aria-pressed',String(showingOriginal));
            enhanced.setAttribute('aria-pressed',String(!showingOriginal));
            save.disabled=showingOriginal||!source||exporting;
        }
        function schedule() {
            if(frame)cancelAnimationFrame(frame);
            frame=requestAnimationFrame(()=>{frame=0;render();});
        }
        function aligned() {return wrapRows(source.data,source.width,source.height,opts.shift,opts.slant);}
        function render() {
            if(closed || !source)return;
            try {
                const p=showingOriginal?defaults():opts,w=source.width,h=source.height;
                const shifted=showingOriginal?source.data:aligned(), data=p.speckle?removeSpeckles(shifted,w,h):shifted;
                scratch.getContext('2d').putImageData(new ImageData(data,w,h),0,0);
                const crop=cropRect(w,h,p), sideways=p.rotation%180!==0;
                canvas.width=sideways?crop.height:crop.width;canvas.height=sideways?crop.width:crop.height;
                ctx=canvas.getContext('2d');ctx.imageSmoothingEnabled=false;
                ctx.translate(canvas.width/2,canvas.height/2);ctx.rotate(p.rotation*Math.PI/180);
                ctx.drawImage(scratch,crop.x,crop.y,crop.width,crop.height,-crop.width/2,-crop.height/2,crop.width,crop.height);
                dimensions.textContent=(showingOriginal?'Original preview':'Enhanced preview')+' · '+canvas.width+' × '+canvas.height+' px'+
                    (rawSize.width!==w||rawSize.height!==h?' (scaled from '+rawSize.width+' × '+rawSize.height+')':'')+
                    (!showingOriginal && p.rotation?' · '+p.rotation+'° rotation':'');
            } catch(error) {message.textContent='Preview could not render: '+error.message;save.disabled=true;}
        }
        original.onclick=()=>{showingOriginal=true;sync();schedule();};
        enhanced.onclick=()=>{showingOriginal=false;sync();schedule();};
        reset.onclick=()=>{opts=defaults();showingOriginal=false;message.textContent='Adjustments reset. Original image remains unchanged.';sync();schedule();};
        auto.onclick=()=>{
            if(!source)return;
            // Use aligned but unfiltered pixels, not the cropped/cleaned preview.
            // Downsample only for detection, so even large downloads stay bounded.
            try {
                const w=source.width,h=source.height, scale=Math.min(1,640/Math.max(w,h));
                scratch.getContext('2d').putImageData(new ImageData(aligned(),w,h),0,0);
                const thumb=el('canvas');thumb.width=Math.max(1,Math.round(w*scale));thumb.height=Math.max(1,Math.round(h*scale));
                const tc=thumb.getContext('2d');tc.drawImage(scratch,0,0,thumb.width,thumb.height);
                const pixels=tc.getImageData(0,0,thumb.width,thumb.height).data, gray=new Uint8Array(thumb.width*thumb.height);
                for(let i=0;i<gray.length;i++)gray[i]=Math.round(.299*pixels[4*i]+.587*pixels[4*i+1]+.114*pixels[4*i+2]);
                const proposal=suggestCrop(gray,thumb.width,thumb.height);
                opts.left=0;opts.right=proposal.right;showingOriginal=false;message.textContent=proposal.reason;
                sync();schedule();
            }catch(error){message.textContent='Automatic crop unavailable: '+error.message;}
        };
        save.onclick=()=>{
            if(!source||showingOriginal||exporting)return;
            if(frame){cancelAnimationFrame(frame);frame=0;render();}
            if(save.disabled)return;
            exporting=true;sync();
            canvas.toBlob(blob=>{
                exporting=false;
                if(closed)return;
                if(!blob){message.textContent='Could not create the enhanced PNG.';sync();return;}
                const url=URL.createObjectURL(blob), a=el('a');a.href=url;a.download='FAX-'+item.id+'-enhanced.png';a.click();
                setTimeout(()=>URL.revokeObjectURL(url),30000);
                sync();
            },'image/png');
        };
        const img=new Image();
        img.onload=()=>{
            if(closed)return;
            try{
                rawSize={width:img.naturalWidth,height:img.naturalHeight};
                const size=previewSize(rawSize.width,rawSize.height);
                scratch=el('canvas');scratch.width=size.width;scratch.height=size.height;
                const sc=scratch.getContext('2d');sc.fillStyle='white';sc.fillRect(0,0,size.width,size.height);
                sc.drawImage(img,0,0,size.width,size.height);source=sc.getImageData(0,0,size.width,size.height);
                auto.disabled=reset.disabled=original.disabled=enhanced.disabled=block.disabled=false;
                message.textContent='Ready. Auto crop only suggests a visibly unused right margin.';
                sync();render();
            }catch(error){message.textContent='Image preview unavailable: '+error.message;}
        };
        img.onerror=()=>{if(!closed)message.textContent='Chart unavailable or expired. Try downloading the original.';};
        dialog.addEventListener('close',()=>{
            closed=true;if(frame)cancelAnimationFrame(frame);
            img.onload=img.onerror=null;img.removeAttribute('src');source=null;
            canvas.width=canvas.height=0;
            if(scratch){scratch.width=scratch.height=0;scratch=null;}
            dialog.remove();
        },{once:true});
        sync();img.src='/api/faxes/image/'+item.id;
    }
    return {open,previewSize,wrapRows,removeSpeckles,cropRect,suggestCrop,defaults};
})();
if(typeof module!=='undefined' && module.exports)module.exports=FaxPreview;
