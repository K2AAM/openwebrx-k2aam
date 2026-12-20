"""Validate OpenSCAD ASCII STL triangles, edge incidence and connected shells."""
from pathlib import Path
import collections,re,sys
root=Path(__file__).resolve().parents[1]/'enclosure'
failed=False
for p in sorted(root.glob('*.stl')):
    vs=[tuple(map(float,v)) for v in re.findall(rb'vertex\s+([^\s]+)\s+([^\s]+)\s+([^\s]+)',p.read_bytes())]
    if len(vs)==0 or len(vs)%3: raise ValueError(p)
    edges=collections.defaultdict(list)
    n=len(vs)//3
    parent=list(range(n))
    def find(x):
        while x!=parent[x]:
            parent[x]=parent[parent[x]]; x=parent[x]
        return x
    for i in range(n):
        a,b,c=vs[3*i:3*i+3]
        for x,y in [(a,b),(b,c),(c,a)]:edges[tuple(sorted((x,y)))].append(i)
    for adjacent in edges.values():
        for face in adjacent[1:]:parent[find(face)]=find(adjacent[0])
    bad=sum(len(e)!=2 for e in edges.values())
    shells=len(set(find(i) for i in range(n)))
    ext=tuple(round(max(v[i] for v in vs)-min(v[i] for v in vs),3) for i in range(3))
    print(f'{p.name}: {n} triangles, {bad} boundary/nonmanifold edges, {shells} connected shell(s), dimensions {ext} mm')
    failed |= bad!=0 or shells!=1
sys.exit(int(failed))
