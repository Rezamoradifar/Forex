"""Reproduce the standalone GitHub release from an OFX source checkout."""
import zlib, hashlib,base64,json
from pathlib import Path
src=Path(__file__).resolve().parent
def bundle(oro):
    assert hashlib.sha256(oro).hexdigest()=='c580dd6d32d0c7df3c9f327d244ba3c71228be4418be6aa1ce79413b8255ac0f'
    files={k:(src/k).read_text() for k in ('server.py','ofx_bot.py','campaign.py','promo.py','landing.html','ofx-brief.service','website.nginx','button.html')}
    files['migrate.py']=oro.decode().split("<<'PY_OFX'\n",1)[1].split('\nPY_OFX\n',1)[0]
    return base64.b64encode(zlib.compress(json.dumps(files,ensure_ascii=False,sort_keys=True).encode(),9)).decode()
if __name__=='__main__':
    payload=bundle((src.parent/'oro.sh').read_bytes())
    s=(src/'install.py').read_text().replace('PAYLOAD=None','PAYLOAD='+repr(payload))
    (src/'ofx-brief.py').write_text(s)
    print(hashlib.sha256(s.encode()).hexdigest())
