#!/usr/bin/env python3
"""Generate 50 deterministic tests for ClueOJ ct_ts10_26_d."""
from pathlib import Path
import random

OUT = Path(__file__).resolve().parent
R = random.Random(20261231)

def randvals(n, lo=1, hi=1_000_000):
    return [R.randint(lo, hi) for _ in range(n)]

def make_cases():
    cases = []
    add = lambda a,b,note: cases.append((a,b,note))
    add([12,25,40,50,70],[10,30,50,80],"sample")
    add([1],[1],"m=n=1 exact match")
    add([1],[1_000_000],"domain endpoints")
    add(list(range(1,1001)),[500],"n=1")
    add([1_000_000],list(range(1,1001)),"m=1")
    add([500_000]*1000,[500_000]*1000,"all equal")
    add([1,1_000_000,2,999_999,500_000],[1,1_000_000],"endpoint stations")
    add([10,20,30,40,50,60],[15,25,35,45,55],"equal-distance ties")
    add(list(range(1,1001)),[100,200,300],"cars before stations")
    add([999_990,999_991,999_992,999_993],[1,2,3],"cars after stations")
    add([1,1_000_000,500_000],[500_000]*3,"duplicate stations")
    add([500_000,500_001,500_002,500_003],[500_000,500_002],"zero and unit distances")
    add(list(range(1_000_000,0,-1)),list(range(1,1001)),"descending input")
    add(list(range(1,1001)),list(range(1_000_000,0,-1)),"ascending and descending")
    add(randvals(1000),randvals(1000),"random maximum small")
    add(randvals(1000,499900,500100),randvals(1000,499900,500100),"narrow cluster")
    add([i*1000+1 for i in range(1000)],[i*1000+500 for i in range(1000)],"regular spacing")
    add([1 if i%2==0 else 1_000_000 for i in range(1000)],[2 if i%2==0 else 999_999 for i in range(1000)],"alternating endpoints")
    add([1]*1000,list(range(1,1001)),"many cars same position")
    add(list(range(1,1001)),[1_000_000]*1000,"many stations same position")
    for k in range(15):
        m = [3,10,50,99,200,333,500,777,999,1000,1000,1000,640,850,1000][k]
        n = [3,20,70,101,250,444,600,888,1000,999,1000,777,1000,850,1000][k]
        mode = k % 5
        if mode == 0:
            a,b=randvals(m),randvals(n)
        elif mode == 1:
            a,b=randvals(m,1,100),randvals(n,1,100)
        elif mode == 2:
            a,b=randvals(m,900000,1000000),randvals(n,1,100000)
        elif mode == 3:
            a=[1+(i*7919)%1_000_000 for i in range(m)]
            b=[1+(i*3571+123)%1_000_000 for i in range(n)]
        else:
            a,b=randvals(m),randvals(n)
        if k%2: a.reverse()
        if k%3==0: b.reverse()
        add(a,b,f"small structured/random {k+1}")
    # 15 large tests, each close to the 1e5 limit.
    for k in range(15):
        m=100_000
        n=99_991 if k==6 else (99_989 if k==9 else 100_000)
        def gen(size, mode, idx):
            if mode==0: v=randvals(size)
            elif mode==1: v=randvals(size,499000,501000)
            elif mode==2: v=randvals(size,1,1000)
            elif mode==3: v=randvals(size,999000,1000000)
            elif mode==4: v=[1+(i*7919+idx*104729)%1_000_000 for i in range(size)]
            elif mode==5: v=[1 if i%2==0 else 1_000_000 for i in range(size)]
            elif mode==6: v=[1 if R.randrange(2)==0 else 1_000_000 for _ in range(size)]
            else: v=[1+(i*idx*97+i*13)%1_000_000 for i in range(size)]
            if idx%3==0: v.reverse()
            return v
        modes=[(0,0),(1,1),(2,3),(4,4),(5,5),(6,0),(0,7),(7,0)]
        ma,mb=modes[k%len(modes)]
        if k==8: a,b=[500_000]*m,randvals(n)
        elif k==9: a,b=randvals(m),[1]*n
        elif k==10:
            a=[1+(i*10)%1_000_000 for i in range(m)]
            b=[2+(i*10)%1_000_000 for i in range(n)]
        else:
            a,b=gen(m,ma,k+1),gen(n,mb,k+2)
        cases.append((a,b,f"large stress {k+1}"))
    return cases

def solve(a,b):
    s=sorted(b)
    ans=[]
    for x in a:
        lo,hi=0,len(s)
        while lo<hi:
            mid=(lo+hi)//2
            if s[mid]<x: lo=mid+1
            else: hi=mid
        best=1_000_001
        if lo<len(s): best=min(best,abs(x-s[lo]))
        if lo: best=min(best,abs(x-s[lo-1]))
        ans.append(best)
    return " ".join(map(str,ans))+"\n"

def main():
    cases=make_cases()
    for i,(a,b,note) in enumerate(cases,1):
        stem=f"{i:02d}"
        (OUT/f"{stem}.in").write_text(f"{len(a)} {len(b)}\n"+" ".join(map(str,a))+"\n"+" ".join(map(str,b))+"\n",encoding="utf-8")
        (OUT/f"{stem}.out").write_text(solve(a,b),encoding="utf-8")
    print(f"Generated {len(cases)} tests: 35 S1 + 15 S2 in {OUT}")

if __name__=="__main__":
    main()
