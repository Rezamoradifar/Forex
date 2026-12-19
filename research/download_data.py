"""Reproduce the exact input snapshots. No trading account needed."""
import hashlib, json
from pathlib import Path
from urllib.request import urlopen
import argparse

def download(folder):
    folder.mkdir(parents=True,exist_ok=True)
    for entry in json.loads(Path(__file__).with_name('sources.json').read_text()):
        assert entry['fn'] in ('k.csv','f.csv','g.csv')
        name=folder/entry['fn']
        if name.exists():
            data=name.read_bytes()
        else:
            assert entry['url'].startswith('https://raw.githubusercontent.com/')
            with urlopen(entry['url'],timeout=60) as response:
                data=response.read(8000000)
        if hashlib.sha256(data).hexdigest()!=entry['sha256']:
            raise ValueError('Snapshot does not match: '+name.name)
        if not name.exists():
            with name.open('xb') as f: f.write(data)
        print(name.name,'verified')
if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('folder',type=Path)
    download(cli.parse_args().folder)
