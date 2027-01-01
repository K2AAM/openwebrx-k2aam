'use strict';

// Work on the displayed copy only. A noisy row is not an RF measurement.
function faxScan(pixels, width, height) {
    const noise = [], edge = Math.floor(width*.08), stride = Math.max(1,Math.floor(height/100));
    for (let y=0; y<height; y+=stride) {
        let diff=0, count=0;
        for (let j=y; j<Math.min(y+stride,height); j++) {
            for (let i=j*width*4+4; i<(j+1)*width*4; i+=12) {
                diff+=Math.abs(pixels[i]-pixels[i-4]); count++;
            }
        }
        noise.push(count ? diff/count : 0);
    }
    // Search across the line boundary for a continuous dark frame rule.
    // A robust fit tolerates occasional coastlines or text in the search area.
    const points=[];
    if (height>=400 && width>=600) {
        for (let start=0; start+40<=height; start+=40) {
            const col=[];
            for (let x=-edge; x<=edge; x++) {
                let total=0;
                for (let y=start; y<start+40; y++) total+=pixels[(y*width+(x+width)%width)*4];
                col.push(total/40);
            }
            let best=50, pos=null;
            for (let i=10; i<col.length-10; i++) {
                const contrast=Math.min(col[i-9],col[i+9])-(col[i-1]+col[i]+col[i+1])/3;
                if (contrast>best) {best=contrast; pos=i-edge;}
            }
            if (pos!==null) points.push([start+20,pos]);
        }
    }
    const median=arr=>arr.sort((a,b)=>a-b)[Math.floor(arr.length/2)];
    let drift=null;
    if (points.length>=8) {
        const slopes=[];
        for (const [y,x] of points) for (const [v,u] of points)
            if (v-y>height/4) slopes.push((u-x)/(v-y));
        if (slopes.length) {
            const m=median(slopes), b=median(points.map(([y,x])=>x-m*y));
            const good=points.filter(([y,x])=>Math.abs(x-m*y-b)<4);
            if (good.length>=Math.max(8,points.length*.7,height/100) &&
                good.at(-1)[0]-good[0][0]>height*.6 && Math.abs(m*height)<edge) {
                drift=Math.round(m*(height-1));
            }
        }
    }
    return {noise,drift};
}

function faxInspect(item, image) {
    const dialog=el('dialog','fax-dialog fax-inspect'), bar=el('div','fax-dialog-bar');
    const close=el('button','','Close'), panel=el('div','filters'), note=el('p','small');
    bar.append(el('h2','',faxStation(item.station_hint)+' · '+faxFreq(item.frequency_hz)),close);
    dialog.append(bar,el('p','small',item.site+' · '+faxUtc(item.received_at)),note);
    close.onclick=()=>dialog.close(); dialog.onclose=()=>dialog.remove();
    document.body.append(dialog); dialog.showModal();
    const w=image.naturalWidth,h=image.naturalHeight;
    if (!w || !h || w*h>12000000) {
        note.textContent='Preview unavailable. Open the original chart.'; return;
    }
    const canvas=el('canvas'), ctx=canvas.getContext('2d',{willReadFrequently:true});
    canvas.width=w; canvas.height=h;
    ctx.drawImage(image,0,0);
    const raw=ctx.getImageData(0,0,w,h), {noise,drift}=faxScan(raw.data,w,h);
    const graph=el('div','fax-bands');
    graph.setAttribute('aria-label','Pixel variation from first to last scan line');
    noise.forEach((value,i)=>{
        const tick=el('span'), y=Math.floor(h/100)||1;
        tick.style.height=Math.min(100,Math.max(2,value))+'%';
        tick.title='Lines '+(i*y+1)+'–'+Math.min(h,(i+1)*y)+' · '+value.toFixed(1)+' gray levels';
        graph.append(tick);
    });
    note.textContent=drift===null?'No reliable border found. Manual adjustment available.':
        'Estimated border drift '+drift+' px from top to bottom. Check the preview before saving.';
    const shift=el('input'), label=el('label','small','Bottom shift (px) '), auto=el('button','','Straighten');
    shift.type='number'; shift.min=-Math.floor(w*.1); shift.max=-shift.min; shift.value='0';
    label.append(shift); auto.disabled=drift===null || !drift;
    const clean=el('button','','Reduce speckle'), reset=el('button','','Original'), save=el('button','main','Save preview');
    let smooth=false;
    function draw() {
        const amount=Math.round(Math.max(+shift.min,Math.min(+shift.max,Number(shift.value)||0)));
        shift.value=amount;
        const result=ctx.createImageData(w,h), data=raw.data, dest=result.data;
        for (let y=0; y<h; y++) {
            const dx=Math.round(amount*y/Math.max(1,h-1));
            for(let x=0; x<w; x++) {
                const src=(x-dx+w)%w, a=4*(y*w+src), b=4*(y*w+x);
                for(let c=0; c<3; c++) {
                    const v=data[a+c];
                    dest[b+c]=smooth && src && src<w-1 ?
                        (2*v+data[a+c-4]+data[a+c+4])/4 : v;
                }
                dest[b+3]=data[a+3];
            }
        }
        ctx.putImageData(result,0,0);
        clean.setAttribute('aria-pressed',String(smooth));
    }
    shift.onchange=draw;
    auto.onclick=()=>{shift.value=-drift; draw();};
    clean.onclick=()=>{smooth=!smooth; draw();};
    reset.onclick=()=>{smooth=false; shift.value=0; draw();};
    save.onclick=()=>canvas.toBlob(blob=>{
        if (!blob) return;
        const link=el('a'); link.href=URL.createObjectURL(blob); link.download='FAX-'+item.id+'-preview.png';
        link.click(); setTimeout(()=>URL.revokeObjectURL(link.href),10000);
    });
    panel.append(label,auto,clean,reset,save);
    dialog.append(panel,graph,el('p','small','First → last line · Taller bars indicate more pixel variation. Detail and interference both contribute.'),
        canvas,el('p','small','Adjustments wrap rows at the edges. The archive stays unchanged. Missing lines cannot be recovered.'));
}
