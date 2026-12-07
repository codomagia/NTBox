"""Print development, laboratory and portable locations without creating them."""
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.workspace import locations

if __name__=='__main__':
    print(json.dumps({k:str(v) for k,v in locations().items()},ensure_ascii=False,indent=2))
