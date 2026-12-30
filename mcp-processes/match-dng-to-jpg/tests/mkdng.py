import struct,sys,numpy as np
from PIL import Image
# sRGB photo -> synthetic CFA DNG: linear scene, darker exposure, warm illuminant
M=np.array([[0.4124,0.3576,0.1805],[0.2126,0.7152,0.0722],[0.0193,0.1192,0.9505]])  # srgb->xyz D65
CM=np.array([[0.7571,-0.2360,-0.0851],[-0.3800,1.1826,0.2221],[-0.0634,0.1557,0.5353]]) # xyz->cam
def make(src,out,ev=-1.0,neutral=(0.5,1.0,0.62),size=(1600,1200),orient=1,seed=0):
    im=np.asarray(Image.open(src).convert('RGB').resize(size,Image.LANCZOS))/255.
    lin=np.where(im<=.04045,im/12.92,((im+.055)/1.055)**2.4)
    lin=lin/(1.0-0.75*lin)            # undo a tone shoulder: highlights expand to 4x
    lin*=2.0**ev
    cam=lin@(M.T)@(CM.T)
    w=CM@(M@np.ones(3)); cam=cam/w*np.array(neutral)
    h,wd=cam.shape[:2]; raw=np.empty((h,wd))
    raw[0::2,0::2]=cam[0::2,0::2,0];raw[0::2,1::2]=cam[0::2,1::2,1];raw[1::2,0::2]=cam[1::2,0::2,1];raw[1::2,1::2]=cam[1::2,1::2,2]
    r=np.random.default_rng(seed); raw=raw+r.normal(0,1,raw.shape)*np.sqrt(np.clip(raw,0,None)*2e-5+1e-7)
    d=np.clip(raw*15000+1024,0,16383).astype('<u2').tobytes()
    ents=[];extra=b''
    def add(tag,typ,vals):
        fmt={1:'B',2:'s',3:'H',4:'I',5:'II',10:'ii'}[typ]
        if typ==2: b=vals.encode()+b'\0';n=len(b)
        elif typ in(5,10): b=b''.join(struct.pack('<'+fmt,int(round(v*10000)),10000) for v in vals);n=len(vals)
        else: b=struct.pack('<%d%s'%(len(vals),fmt),*vals);n=len(vals)
        ents.append((tag,typ,n,b))
    add(254,4,[0]);add(256,4,[wd]);add(257,4,[h]);add(258,3,[16]);add(259,3,[1]);add(262,3,[32803]);add(271,2,'Google');add(272,2,'Pixel 11 Pro')
    add(273,4,[0]);add(274,3,[orient]);add(277,3,[1]);add(278,4,[h]);add(279,4,[len(d)]);add(284,3,[1])
    add(33421,3,[2,2]);add(33422,1,[0,1,1,2]);add(50706,1,[1,4,0,0]);add(50707,1,[1,1,0,0]);add(50708,2,'Google Pixel 11 Pro')
    add(50714,3,[1024]);add(50717,4,[16383]);add(50721,10,list(CM.ravel()));add(50728,5,list(neutral));add(50778,3,[21])
    ents.sort();base=8+2+12*len(ents)+4
    for t in ents:
        if len(t[3])>4: extra+=t[3]+(b'\0' if len(t[3])%2 else b'')
    off=base+len(extra);o=b'II*\0'+struct.pack('<I',8)+struct.pack('<H',len(ents));p=base
    for tag,typ,n,b in ents:
        if tag==273:b=struct.pack('<I',off)
        if len(b)<=4:v=b.ljust(4,b'\0')
        else: v=struct.pack('<I',p);p+=len(b)+len(b)%2
        o+=struct.pack('<HHI',tag,typ,n)+v
    open(out,'wb').write(o+b'\0\0\0\0'+extra+d)
if __name__=='__main__': make(sys.argv[1],sys.argv[2])
