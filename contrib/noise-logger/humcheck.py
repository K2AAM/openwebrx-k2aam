#!/usr/bin/python3 -I
"""Is the 120 Hz real antenna noise or receiver gain modulation?
Compare 120 Hz modulation on the strongest carrier vs on quiet noise bins."""
import socket, os, sys, numpy as np
def port():
    for pid in os.listdir('/proc'):
        if not pid.isdigit(): continue
        try: a=open(f'/proc/{pid}/cmdline','rb').read().decode().split('\0')
        except OSError: continue
        if a and a[0].endswith('_connector') and '-p' in a: return int(a[a.index('-p')+1])
rate=int(sys.argv[1]); secs=4; N=4096
need=int(rate*secs)*8; skip=int(rate*0.25)*8; buf=bytearray()
s=socket.create_connection(('127.0.0.1',port()))
while len(buf)<need+skip: buf+=s.recv(1<<20)
iq=np.frombuffer(bytes(buf[skip:skip+need]),np.complex64)
print('IQ rms %.1f dBFS'%(10*np.log10(np.mean(np.abs(iq)**2))))
w=np.hanning(N); fr=iq[:len(iq)//N*N].reshape(-1,N)
S=np.fft.fftshift(np.abs(np.fft.fft(fr*w,axis=1))**2,axes=1)
m=10*np.log10(S.mean(0)); use=slice(N//7,N-N//7)
floor=np.percentile(m[use],20)
def modspec(cols):
    e=S[:,cols]; e=e/e.mean(0)-1
    es=(np.abs(np.fft.rfft(e,axis=0))**2).mean(1); f=np.fft.rfftfreq(e.shape[0],N/rate); return f,es
def report(name,cols):
    f,es=modspec(cols); ref=np.median(es[(f>40)&(f<230)])
    top=np.argsort(es*(f>20))[-5:][::-1]
    print(f'{name}: '+'  '.join(f'{f[i]:.2f}Hz {10*np.log10(es[i]/ref):+.1f}dB' for i in top))
    # modulation depth at 120 Hz: amplitude of normalised envelope component
    i=np.argmin(abs(f-120)); depth=2*np.sqrt(es[i-2:i+3].max())/e_len(cols)
    print(f'   120 Hz power-modulation depth ~{100*depth:.2f}%')
e_len=lambda c: S.shape[0]
quiet=np.flatnonzero(np.abs(m-floor)<1.5); quiet=quiet[(quiet>N//7)&(quiet<N-N//7)]
quiet=quiet[np.linspace(0,len(quiet)-1,min(64,len(quiet))).astype(int)]
report(f'noise bins ({len(quiet)})',quiet)
cand=np.arange(N//7,N-N//7); pk=cand[np.argmax(m[cand])]
print(f'strongest bin {pk-N//2:+d} ({(pk-N//2)*rate/N/1e3:+.1f} kHz from centre), {m[pk]-floor:.1f} dB above floor')
report('strongest carrier',[pk])
