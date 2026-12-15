"""Run bounded BI measurements locally without network or database access."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import pandas as pd

from analysis import load, overview
from analytics_engine import explore


def measure(file):
    start=perf_counter()
    f=load(file)
    cold=perf_counter()
    load(file)
    warm=perf_counter()
    report=overview(f,file,"uploads",{"dataset_id":0})
    profile=perf_counter()
    metric=next(c["name"] for c in report["dictionary"] if c["role"]=="measure")
    dim=next(c["name"] for c in report["dictionary"] if c["role"] in ("identifier","dimension"))
    query=explore(f,dict(measure=metric,dimensions=[dim],limit=10))
    finish=perf_counter()
    sizes=[len(json.dumps(item,allow_nan=False,default=str).encode()) for item in [report,query]]
    print(f.shape,query["groups"],"load/cache/profile/group ms",
          [round(1000*(b-a),2) for a,b in [(start,cold),(cold,warm),(warm,profile),(profile,finish)]],
          "frame bytes",f.memory_usage(deep=True).sum(),"report/query bytes",sizes,flush=True)


if __name__=="__main__":
    with TemporaryDirectory() as folder:
        for rows,width in [(100,3),(10000,80),(1000000,3)]:
            file=Path(folder)/f"sample{rows}.csv"
            data=np.arange(rows)
            pd.DataFrame({"customer_id":data//2,**{f"value_{i}":(data+i)%100 for i in range(width-1)}}).to_csv(file,index=False)
            measure(file)
    for arg in sys.argv[1:]:
        measure(Path(arg))
