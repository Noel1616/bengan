"""
skills/study/ovningar.py - Nya tentaliknande övningar i TDDD86, med svar.

    ./venv/bin/python -m skills.study.ovningar                 (en av varje sort)
    ./venv/bin/python -m skills.study.ovningar hash bst 3      (tre av hash och bst)

Varje övning får en svarsfil i Underlag/TDDD86/Svar/ ("Svar Övning …"), som tentorna.

Uppgifterna följer de gamla tentorna (se Underlag/TDDD86/Tentaanalys.md) men med nya,
slumpade tal, så att de aldrig tar slut. Svaren räknas fram av vanlig kod (ingen AI)
och läggs i hopfällda rutor i Obsidian, så man ser dem först när man klickar.

Konventioner som i tentorna och OpenDSA:
  - Träd skrivs sekventiellt som i OpenDSA 8.3.1: preorder, "/" för tomt barn.
  - Borttagning ur sökträd: OpenDSA ersätter med största värdet i vänster delträd
    (föregångaren); tentorna godkänner också minsta i höger (efterföljaren).
  - Splay är nedifrån och upp (zig, zig-zig, zig-zag) som i OpenDSA 7.3.
  - AVL-höjd räknas i kanter: ett träd med en nod har höjd 0.
  - Hashning: först hemplatsen, sedan (hem + p(k, i)) mod M för i = 1, 2, ...
  - Grafer: grannar i bokstavsordning, lika avstånd i Dijkstra tas i bokstavsordning.
"""

import random
import re
import sys
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from skills.study.course_notes import vault_dir

LETTERS = "ABCDEFGHIJ"


def default_folder() -> Path:
    return vault_dir() / "Kurser" / "Underlag" / "TDDD86" / "Övningar"


@dataclass
class Uppgift:
    rubrik: str              # "Hashning – fyll tabellen"
    text: str                # uppgiften, visas som i tentan
    svar: str                # visas hopfällt
    opendsa: str = ""        # "10.6, 10.7"
    liknar: str = ""         # "2025-12 A.2"
    bilder: list = field(default_factory=list)   # ritningar (mermaid), visas under texten


# ---------------------------------------------------------------- Binära sökträd

@dataclass
class Node:
    key: object
    left: "Node | None" = None
    right: "Node | None" = None


def bst_insert(root: Node | None, key) -> Node:
    if root is None:
        return Node(key)
    if key < root.key:
        root.left = bst_insert(root.left, key)
    else:
        root.right = bst_insert(root.right, key)
    return root


def bst_from(keys) -> Node | None:
    root = None
    for k in keys:
        root = bst_insert(root, k)
    return root


def copy_tree(n: Node | None) -> Node | None:
    return None if n is None else Node(n.key, copy_tree(n.left), copy_tree(n.right))


def seqrep(n: Node | None) -> str:
    """Sekventiell representation som i OpenDSA 8.3.1: preorder, '/' för tomt barn."""
    if n is None:
        return "/"
    return f"{n.key} {seqrep(n.left)} {seqrep(n.right)}"


def preorder(n):
    return [] if n is None else [n.key] + preorder(n.left) + preorder(n.right)


def inorder(n):
    return [] if n is None else inorder(n.left) + [n.key] + inorder(n.right)


def postorder(n):
    return [] if n is None else postorder(n.left) + postorder(n.right) + [n.key]


def bst_remove(root: Node | None, key, predecessor: bool = True) -> Node | None:
    """Tar bort key. Två barn: ersätt med föregångaren (OpenDSA) eller efterföljaren."""
    if root is None:
        return None
    if key < root.key:
        root.left = bst_remove(root.left, key, predecessor)
    elif key > root.key:
        root.right = bst_remove(root.right, key, predecessor)
    elif root.left is None:
        return root.right
    elif root.right is None:
        return root.left
    elif predecessor:
        m = root.left
        while m.right:
            m = m.right
        root.key = m.key
        root.left = bst_remove(root.left, m.key, predecessor)
    else:
        m = root.right
        while m.left:
            m = m.left
        root.key = m.key
        root.right = bst_remove(root.right, m.key, predecessor)
    return root


def height(n: Node | None) -> int:
    """Höjd i kanter: tomt träd -1, en nod 0."""
    return -1 if n is None else 1 + max(height(n.left), height(n.right))


def _rot_right(p: Node) -> Node:
    x = p.left
    p.left, x.right = x.right, p
    return x


def _rot_left(p: Node) -> Node:
    x = p.right
    p.right, x.left = x.left, p
    return x


def splay(root: Node, key) -> Node:
    """Splay nedifrån och upp (OpenDSA 7.3): zig, zig-zig och zig-zag tills key är roten."""
    path = [root]
    while path[-1].key != key:
        nxt = path[-1].left if key < path[-1].key else path[-1].right
        if nxt is None:
            raise ValueError(f"{key} finns inte i trädet")
        path.append(nxt)
    while len(path) > 1:
        x, p = path[-1], path[-2]
        if len(path) == 2:                              # zig
            new = _rot_right(p) if p.left is x else _rot_left(p)
            path = [new]
            continue
        g = path[-3]
        if (p.left is x) == (g.left is p):              # zig-zig: först p över g, sedan x över p
            if g.left is p:
                new = _rot_right(_rot_right(g))
            else:
                new = _rot_left(_rot_left(g))
        else:                                           # zig-zag: x över p, sedan x över g
            if g.left is p:
                g.left = _rot_left(p)
                new = _rot_right(g)
            else:
                g.right = _rot_right(p)
                new = _rot_left(g)
        if len(path) > 3:                               # häng in x där g satt
            gg = path[-4]
            if gg.left is g:
                gg.left = new
            else:
                gg.right = new
        path = path[:-3] + [new]
    return path[0]


# ---------------------------------------------------------------- AVL

def min_nodes(h: int) -> int:
    """Minsta antal noder i ett AVL-träd med höjd h (en nod = höjd 0)."""
    if h < 0:
        return 0
    if h == 0:
        return 1
    return min_nodes(h - 1) + min_nodes(h - 2) + 1


def max_nodes(h: int) -> int:
    return 2 ** (h + 1) - 1


def _avl_possible(n: int, h: int) -> bool:
    return (n == 0 and h == -1) or (h >= 0 and min_nodes(h) <= n <= max_nodes(h))


def build_avl(keys: list, h: int) -> Node | None:
    """Ett AVL-träd med exakt höjd h av alla keys (sorterade), eller None om det inte går."""
    n = len(keys)
    if not _avl_possible(n, h):
        return None
    if n == 0:
        return None
    for r in range(n):                      # roten: pröva varje position tills delträden går
        left, right = keys[:r], keys[r + 1:]
        for hl, hr in ((h - 1, h - 1), (h - 1, h - 2), (h - 2, h - 1)):
            if _avl_possible(len(left), hl) and _avl_possible(len(right), hr):
                return Node(keys[r], build_avl(left, hl), build_avl(right, hr))
    return None


# ---------------------------------------------------------------- Hashning

def hash_insert(order, home: dict, size: int, probe=lambda i: i) -> list:
    """Sluten hashning: hemplatsen först, sedan (hem + probe(i)) % size för i = 1, 2, ..."""
    table = [None] * size
    for k in order:
        for i in range(size * size):
            slot = (home[k] + (probe(i) if i else 0)) % size
            if table[slot] is None:
                table[slot] = k
                break
        else:
            raise ValueError(f"{k} fick ingen plats")
    return table


def table_possible(table: list, home: dict) -> bool:
    """
    Kan tabellen fås med linjär sondering (p = i) i någon ordning? Varje nyckel kräver att
    platserna från hem fram till dess plats var upptagna när den sattes in – av nycklar som
    alltså måste ha satts in före. Det går om de kraven inte bildar en cykel.
    """
    size = len(table)
    pos = {k: i for i, k in enumerate(table) if k is not None}
    before = {k: set() for k in pos}
    for k, p in pos.items():
        s = home[k]
        while s != p:
            if table[s] is None:
                return False
            before[k].add(table[s])
            s = (s + 1) % size
    done, visiting = set(), set()

    def ok(k):                              # djupet först: hittar en cykel?
        if k in done:
            return True
        if k in visiting:
            return False
        visiting.add(k)
        if not all(ok(b) for b in before[k]):
            return False
        visiting.discard(k)
        done.add(k)
        return True

    return all(ok(k) for k in pos)


def _table_line(table) -> str:
    idx = "Index   " + " ".join(f"{i:>2}" for i in range(len(table)))
    cont = "Content " + " ".join(f"{(k if k is not None else '-'):>2}" for k in table)
    return idx + "\n" + cont


# ---------------------------------------------------------------- Heapar

def _better(a, b, minheap):
    return a < b if minheap else a > b


def siftdown(h: list, i: int, n: int, minheap: bool):
    while 2 * i + 1 < n:
        c = 2 * i + 1
        if c + 1 < n and _better(h[c + 1], h[c], minheap):
            c += 1
        if not _better(h[c], h[i], minheap):
            return
        h[i], h[c] = h[c], h[i]
        i = c


def buildheap(values: list, minheap: bool = True) -> list:
    """OpenDSA:s buildheap: siftdown från sista inre noden till roten. O(n)."""
    h = list(values)
    for i in range(len(h) // 2 - 1, -1, -1):
        siftdown(h, i, len(h), minheap)
    return h


def heap_insert(h: list, value, minheap: bool = True) -> list:
    h = h + [value]
    i = len(h) - 1
    while i > 0 and _better(h[i], h[(i - 1) // 2], minheap):
        h[i], h[(i - 1) // 2] = h[(i - 1) // 2], h[i]
        i = (i - 1) // 2
    return h


def heapsort_steps(h: list, minheap: bool = True) -> list[list]:
    """Heaparna efter varje uttag: roten byts med sista, högen krymper, siftdown."""
    h, steps = list(h), []
    for n in range(len(h) - 1, 0, -1):
        h[0], h[n] = h[n], h[0]
        siftdown(h, 0, n, minheap)
        steps.append(h[:n])
    return steps


# ---------------------------------------------------------------- Grafer

def topo_sort(nodes, edges) -> list | None:
    """Kahn med bokstavsordning; None om grafen har en cykel."""
    indeg = {n: 0 for n in nodes}
    for _, b in edges:
        indeg[b] += 1
    ready = sorted(n for n in nodes if indeg[n] == 0)
    out = []
    while ready:
        n = ready.pop(0)
        out.append(n)
        for a, b in sorted(edges):
            if a == n:
                indeg[b] -= 1
                if indeg[b] == 0:
                    ready = sorted(ready + [b])
    return out if len(out) == len(nodes) else None


def _neighbors(edges, n):
    return sorted({b for a, b in edges if a == n})


def dfs_order(nodes, edges, start) -> list:
    seen = []

    def visit(n):
        seen.append(n)
        for m in _neighbors(edges, n):
            if m not in seen:
                visit(m)

    visit(start)
    return seen


def bfs_order(nodes, edges, start) -> list:
    seen, q = [start], deque([start])
    while q:
        n = q.popleft()
        for m in _neighbors(edges, n):
            if m not in seen:
                seen.append(m)
                q.append(m)
    return seen


def dijkstra(nodes, wedges: dict, start) -> list[tuple]:
    """Noderna i den ordning de blir klara: (nod, avstånd, föregångare)."""
    dist, prev, done = {start: 0}, {start: None}, []
    while True:
        open_ = [n for n in dist if n not in [d[0] for d in done]]
        if not open_:
            return done
        n = min(open_, key=lambda x: (dist[x], x))
        done.append((n, dist[n], prev[n]))
        for (a, b), w in sorted(wedges.items()):
            if a == n and b not in [d[0] for d in done] and dist[n] + w < dist.get(b, float("inf")):
                dist[b], prev[b] = dist[n] + w, n


def strong_components(nodes, edges) -> list[list]:
    """Starkt sammanhängande komponenter med minst två noder (eller en självloop)."""
    reach = {n: set(dfs_order(nodes, edges, n)) for n in nodes}
    comps, used = [], set()
    for n in sorted(nodes):
        if n in used:
            continue
        comp = sorted(m for m in nodes if m in reach[n] and n in reach[m])
        used.update(comp)
        if len(comp) > 1 or (n, n) in edges:
            comps.append(comp)
    return comps


def _mermaid(nodes, edges, weights=None) -> str:
    """Ritar grafen som på tentan; Obsidian visar mermaid som en bild."""
    lines = ["graph LR"]
    for a, b in sorted(edges):
        lines.append(f"    {a} -->|{weights[(a, b)]}| {b}" if weights else f"    {a} --> {b}")
    with_edges = {n for e in edges for n in e}
    lines += [f"    {n}" for n in sorted(nodes) if n not in with_edges]   # ensamma noder syns också
    return "\n".join(lines)


def _edge_list(edges, weights=None) -> str:
    if weights:
        return ", ".join(f"{a}→{b} ({weights[(a, b)]})" for a, b in sorted(edges))
    return ", ".join(f"{a}→{b}" for a, b in sorted(edges))


# ---------------------------------------------------------------- O, Ω, Θ

GROWTH = [("1", "1"), ("log n", "log(n)"), ("n", "n"), ("n log n", "n log(n)"),
          ("n²", "n^2"), ("n² log n", "n^2 log(n)"), ("n³", "n^3"), ("2ⁿ", "2^n")]


def contradicts(case: str, bound: str, f: int, scope: str, cbound: str, g: int) -> bool:
    """
    Motsäger "bästa/värsta fallet är i bound(f)" påståendet om indata?
    scope "familj": det finns en familj indata (en per storlek) med t(n) i cbound(g).
    scope "alla": alla indata av storlek n tar t(n) steg med t(n) i cbound(g).
    f och g är index i GROWTH, så g > f betyder att g växer snabbare.
    Grundregel: för varje indata gäller bästa fallet ≤ t(n) ≤ värsta fallet.
    """
    claim_low = cbound in ("Ω", "Θ")     # påståendet ger en undre gräns g
    claim_up = cbound in ("O", "Θ")      # påståendet ger en övre gräns g
    if scope == "familj":
        every_up = case == "värsta" and bound in ("O", "Θ")    # alla indata ≤ f
        every_low = case == "bästa" and bound in ("Ω", "Θ")    # alla indata ≥ f
        return (every_up and claim_low and g > f) or (every_low and claim_up and g < f)
    # "alla": då är både bästa och värsta fallet i cbound(g)
    fact_up = bound in ("O", "Θ")
    fact_low = bound in ("Ω", "Θ")
    return (fact_up and claim_low and g > f) or (fact_low and claim_up and g < f)


def _why(case, bound, f, scope, cbound, g, yes) -> str:
    F, G = GROWTH[f][0], GROWTH[g][0]
    if yes:
        if g > f:
            return f"Ja: indata som tar minst {G} steg tar fler steg än {F}, men {case} fallet är högst {F}."
        return f"Ja: indata som tar högst {G} steg tar färre steg än {F}, men {case} fallet är minst {F}."
    if scope == "familj" and ((case == "värsta" and bound == "Ω") or (case == "bästa" and bound == "O")):
        return f"Nej: {bound}-gränsen för {case} fallet säger inget om andra indata."
    return f"Nej: {cbound}({G}) går ihop med {bound}({F}) för {case} fallet."


# ---------------------------------------------------------------- Komplexitet för kod

CLASSES = {"A": "Θ(1)", "B": "Θ(log n)", "C": "Θ(n)", "D": "Θ(n log n)", "E": "Θ(n²)",
           "F": "Θ(n³)", "G": "Θ(2ⁿ)", "H": "Θ(3ⁿ)", "I": "Θ(n!)"}

# (kod med NAME, värsta, bästa, varför). n = hi - lo + 1.
CODE_TEMPLATES = [
    ("""int NAME(int a[], int lo, int hi){
   for(int i = lo; i <= hi; i++){
      if(a[i] == 0){
         return i;
      }
   }
   return -1;
}""", "C", "A", "en loop över n; bästa fallet a[lo] == 0 ger direkt return"),
    ("""int NAME(int a[], int lo, int hi){
   int sum = 0;
   for(int i = lo; i <= hi; i++){
      sum = sum + a[i];
   }
   return sum;
}""", "C", "C", "alltid en hel loop över n"),
    ("""int NAME(int a[], int lo, int hi){
   int count = 0;
   for(int i = lo; i <= hi; i++){
      for(int j = i + 1; j <= hi; j++){
         if(a[i] < a[j]){
            count++;
         }
      }
   }
   return count;
}""", "E", "E", "alla par i < j: n(n-1)/2, ingen tidig return"),
    ("""int NAME(int a[], int lo, int hi){
   for(int i = lo; i <= hi; i++){
      for(int j = i + 1; j <= hi; j++){
         if(a[i] == a[j]){
            return j - i;
         }
      }
   }
   return -1;
}""", "E", "A", "alla par i värsta fall; bästa fallet a[lo] == a[lo+1] ger return direkt"),
    ("""int NAME(int a[], int lo, int hi){
   int count = 0;
   for(int k = hi - lo + 1; k > 1; k = k / 2){
      count++;
   }
   return count;
}""", "B", "B", "k halveras varje varv"),
    ("""int NAME(int a[], int lo, int hi){
   int count = 0;
   for(int i = lo; i <= hi; i++){
      for(int k = 1; k < hi - lo + 1; k = k * 2){
         count = count + a[i];
      }
   }
   return count;
}""", "D", "D", "n varv gånger log n varv"),
    ("""int NAME(int x, int a[], int lo, int hi){
   if(lo > hi){
      return -1;
   }
   int m = lo + (hi - lo)/2;
   if(a[m] == x){
      return m;
   }
   if(a[m] < x){
      return NAME(x, a, m + 1, hi);
   }
   return NAME(x, a, lo, m - 1);
}""", "B", "A", "binärsökning: halva intervallet per anrop; bästa fallet träff i mitten"),
    ("""int NAME(int a[], int lo, int hi){
   int count = 0;
   for(int j = lo; j <= hi; j++){
      count = count + a[j];
   }
   if(lo == hi){
      return count;
   }
   int m = lo + (hi - lo)/2;
   return count + NAME(a, lo, m) + NAME(a, m + 1, hi);
}""", "D", "D", "T(n) = 2T(n/2) + n, som mergesort"),
    ("""int NAME(int a[], int lo, int hi){
   int count = 0;
   for(int j = lo; j <= hi; j++){
      count = count + a[j];
   }
   if((lo == hi) || (count < 0)){
      return count;
   }
   int m = lo + (hi - lo)/2;
   return NAME(a, lo, m) + NAME(a, m + 1, hi);
}""", "D", "C", "T(n) = 2T(n/2) + n; bästa fallet count < 0 stoppar efter första loopen"),
    ("""int NAME(int a[], int lo, int hi){
   if(lo >= hi){
      return 1;
   }
   return NAME(a, lo + 1, hi) + NAME(a, lo + 1, hi);
}""", "G", "G", "T(n) = 2T(n-1) + 1"),
    ("""int NAME(int a[], int lo, int hi){
   if(lo >= hi || a[lo] == 0){
      return 1;
   }
   return NAME(a, lo + 1, hi) + NAME(a, lo + 1, hi);
}""", "G", "A", "T(n) = 2T(n-1) + 1; bästa fallet a[lo] == 0 stoppar direkt"),
    ("""int NAME(int a[], int lo, int hi){
   if(lo >= hi){
      return a[lo];
   }
   return NAME(a, lo + 1, hi) + NAME(a, lo + 1, hi) + NAME(a, lo + 1, hi);
}""", "H", "H", "T(n) = 3T(n-1) + 1"),
    ("""int NAME(int a[], int lo, int hi){
   for(int i = lo + 1; i <= hi && i < 1000; i++){
      if(a[i-1] == a[i]){
         return i;
      }
   }
   return 1;
}""", "A", "A", "loopen går högst 1000 varv oavsett n"),
    ("""int NAME(int a[], int lo, int hi){
   int count = 0;
   for(int i = lo; i <= hi; i++){
      for(int j = lo; j <= hi; j++){
         for(int k = lo; k <= hi; k++){
            count = count + a[i] * a[j] - a[k];
         }
      }
   }
   return count;
}""", "F", "F", "tre nästlade loopar över n"),
    ("""int NAME(int a[], int lo, int hi){
   int count = 0;
   for(int j = lo; j <= hi; j++){
      count = count + a[j];
   }
   if(lo >= hi){
      return count;
   }
   return count + NAME(a, lo + 1, hi);
}""", "E", "E", "T(n) = T(n-1) + n = n + (n-1) + ... + 1"),
    ("""int NAME(int a[], int lo, int hi){
   int count = 0;
   for(int j = lo; j <= hi; j++){
      count = count + a[j];
   }
   if(lo >= hi){
      return count;
   }
   int m = lo + (hi - lo)/2;
   return count + NAME(a, lo, m);
}""", "C", "C", "T(n) = T(n/2) + n = n + n/2 + n/4 + ... ≤ 2n"),
]


# ---------------------------------------------------------------- Uppgifterna

def ex_komplexitet(rng: random.Random) -> Uppgift:
    picks = rng.sample(CODE_TEMPLATES, 5)
    codes, answers = [], []
    for i, (code, worst, best, why) in enumerate(picks, 1):
        codes.append(code.replace("NAME", f"f{i}"))
        answers.append(f"f{i}: värsta {worst} {CLASSES[worst]}, bästa {best} {CLASSES[best]} – {why}")
    classes = "   ".join(f"({k}) {v}" for k, v in CLASSES.items())
    text = ("Analysera med avseende på n = hi - lo + 1.\n\n" + "\n\n".join(codes)
            + f"\n\nKomplexitetsklasser:\n{classes}\n\n"
            "1. Ge för varje metod den klass (A–I) som bäst beskriver värsta fallet.\n"
            "2. Ge för varje metod den klass (A–I) som bäst beskriver bästa fallet.")
    return Uppgift("Komplexitet för kod", text, "\n".join(answers), "3.4, 3.6–3.8", "A.1 i 2023–2026")


def ex_ordo(rng: random.Random, antal: int = 6) -> Uppgift:
    lines, answers = [], []
    for q in range(1, antal + 1):
        f = rng.randint(2, 6)
        case, bound = rng.choice(["bästa", "värsta"]), rng.choice(["O", "Ω", "Θ"])
        scope = rng.choice(["familj", "familj", "alla"])
        cbound = rng.choice(["O", "Ω", "Θ"])
        g = max(0, min(len(GROWTH) - 1, f + rng.choice([-2, -1, 0, 1, 1])))
        F, G = GROWTH[f][1], GROWTH[g][1]
        case_en = "best" if case == "bästa" else "worst"
        if cbound == "Θ" and rng.random() < 0.4:      # "tar exakt 5n+3 steg" = Θ
            exact = {"1": "100", "log(n)": "3 log(n) + 2", "n": "5n+3", "n log(n)": "2 n log(n)",
                     "n^2": "n^2/2", "n^2 log(n)": "n^2 log(n) + n", "n^3": "4n^3",
                     "2^n": "2^n - 1"}[G]
            claim = f"takes {exact} steps"
        else:
            claim = f"takes t(n) steps where t(n) belongs to {cbound}({G})"
        who = ("on a family of inputs, one input for each size n," if scope == "familj"
               else "for any size n, all inputs of size n")
        lines.append(f"{q}. Assume the {case_en}-case time complexity of an algorithm is in {bound}({F}). "
                     f"Does this contradict that the algorithm, {who} {claim}?")
        yes = contradicts(case, bound, f, scope, cbound, g)
        answers.append(f"{q}. {_why(case, bound, f, scope, cbound, g, yes)}")
    text = ("Svara ja eller nej (1 p rätt, 0 obesvarat, −1 fel).\n\n" + "\n\n".join(lines))
    return Uppgift("O, Ω, Θ – ja eller nej", text, "\n".join(answers), "3.4, 3.6, 3.7, 3.10",
                   "Part B i 2020-08, 2023-12, 2024-03, 2024-12, 2025-12, 2026-03")


def _distinct(rng, n, lo=1, hi=99):
    return rng.sample(range(lo, hi + 1), n)


def ex_bst(rng: random.Random) -> Uppgift:
    seq = _distinct(rng, rng.randint(9, 12))
    t1 = bst_from(seq)
    root_key = seq[0]
    pred = seqrep(bst_remove(copy_tree(t1), root_key, True))
    succ = seqrep(bst_remove(copy_tree(t1), root_key, False))
    new = next(k for k in _distinct(rng, 20) if k not in seq)
    t3 = bst_insert(bst_remove(copy_tree(t1), root_key, True), new)
    text = (f"S: {', '.join(map(str, seq))}\n\n"
            "1. Ge den sekventiella representationen (OpenDSA 8.3.1) av sökträdet T1 som fås\n"
            "   när talen i S sätts in i ordning i ett tomt träd.\n"
            "2. Lista talen i preorder, inorder och postorder i T1.\n"
            f"3. Ge den sekventiella representationen av T2 = T1 där roten ({root_key}) tagits bort.\n"
            f"4. Sätt in {new} i T2 och ge den sekventiella representationen av T3.\n"
            f"5. Ge en ordning av talen i S som ger ett så lågt träd som möjligt.")
    balanced = _balanced_order(sorted(seq))
    svar = (f"1. {seqrep(t1)}\n"
            f"2. Preorder: {' '.join(map(str, preorder(t1)))}\n"
            f"   Inorder: {' '.join(map(str, inorder(t1)))}\n"
            f"   Postorder: {' '.join(map(str, postorder(t1)))}\n"
            f"3. Med föregångaren (OpenDSA): {pred}\n"
            f"   Med efterföljaren (också rätt): {succ}\n"
            f"4. (från T2 med föregångaren) {seqrep(t3)}\n"
            f"5. Till exempel {' '.join(map(str, balanced))} (mitten först, sedan mitten av varje halva), "
            f"höjd {height(bst_from(balanced))}")
    return Uppgift("Binära sökträd", text, svar, "6.5, 6.10, 8.3", "A.3/A.4 i alla tentor")


def _balanced_order(keys):
    if not keys:
        return []
    m = len(keys) // 2
    return [keys[m]] + _balanced_order(keys[:m]) + _balanced_order(keys[m + 1:])


def ex_splay(rng: random.Random) -> Uppgift:
    seq = _distinct(rng, rng.randint(9, 11))
    t1 = bst_from(seq)
    deep = sorted(seq, key=lambda k: -_depth(t1, k))[: max(3, len(seq) // 3)]
    key = rng.choice(deep)
    text = (f"Sätt in {', '.join(map(str, seq))} i ett tomt sökträd (T1):\n{seqrep(t1)}\n\n"
            f"Ge den sekventiella representationen efter splay({key}) på T1.")
    return Uppgift("Splay", text, seqrep(splay(copy_tree(t1), key)), "7.3",
                   "2021, 2023-12, 2024-03, 2025-12")


def _depth(n, key, d=0):
    if n.key == key:
        return d
    return _depth(n.left if key < n.key else n.right, key, d + 1)


def ex_avl(rng: random.Random) -> Uppgift:
    h = rng.randint(2, 4)
    n = rng.choice([min_nodes(h) - 1, min_nodes(h), rng.randint(min_nodes(h), max_nodes(h)),
                    max_nodes(h), max_nodes(h) + 1])
    keys = sorted(_distinct(rng, n))
    tree = build_avl(keys, h)
    text = (f"(Höjd räknas i kanter: en nod har höjd 0.)\n\n"
            f"1. Kan man bygga ett AVL-träd med höjd {h} som innehåller exakt de {n} elementen\n"
            f"   {{{', '.join(map(str, keys))}}}? Ge i så fall den sekventiella representationen.\n"
            f"2. Vad är minNodes({h}), minsta antal noder i ett AVL-träd med höjd {h}?\n"
            f"3. Ge en rekurrens för minNodes(h).")
    if tree:
        a1 = f"Ja: {min_nodes(h)} ≤ {n} ≤ {max_nodes(h)}. Till exempel {seqrep(tree)}"
    else:
        a1 = (f"Nej: ett AVL-träd med höjd {h} har mellan minNodes({h}) = {min_nodes(h)} "
              f"och 2^{h + 1} − 1 = {max_nodes(h)} noder, och {n} ligger utanför.")
    svar = (f"1. {a1}\n2. minNodes({h}) = {min_nodes(h)}\n"
            "3. minNodes(h) = minNodes(h−1) + minNodes(h−2) + 1, minNodes(0) = 1, minNodes(1) = 2 "
            "(roten, ett så glest delträd som möjligt med höjd h−1 och ett med höjd h−2)")
    return Uppgift("AVL-träd", text, svar, "7.2", "Part B i 2020-12, 2025-12, 2026-03")


def ex_hash(rng: random.Random) -> Uppgift:
    size = rng.choice([7, 8, 9])
    keys = list(LETTERS[:size])
    home = {k: rng.randrange(size) for k in keys}
    order = rng.sample(keys, size)
    table = hash_insert(order, home, size)
    # Tre tabeller att bedöma: en som går (annan ordning) och två omblandade
    candidates = [hash_insert(rng.sample(keys, size), home, size)]
    while len(candidates) < 3:
        t = rng.sample(keys, size)
        if t not in candidates:
            candidates.append(t)
    rng.shuffle(candidates)
    homes = "Key   " + " ".join(f"{k:>2}" for k in keys) + "\nHome  " + " ".join(f"{home[k]:>2}" for k in keys)
    qs = "\n\n".join(f"{i}. Finns det en ordning som ger den här tabellen?\n{_table_line(t)}"
                     for i, t in enumerate(candidates, 2))
    text = (f"Linjär sondering, p(k, i) = i, tabell med index 0–{size - 1}. Hemplatser:\n{homes}\n\n"
            f"1. Ge tabellen efter att {', '.join(order)} satts in i den ordningen.\n\n{qs}")
    svar = [f"1. {' '.join(f'{i}:{k}' for i, k in enumerate(table))}"]
    for i, t in enumerate(candidates, 2):
        svar.append(f"{i}. {'Ja' if table_possible(t, home) else 'Nej'}")
    svar.append("Knep: en nyckel på plats p med hem h kräver att h, h+1, …, p−1 var fulla när den sattes in. "
                "Om två nycklar kräver varandra (en cykel) går tabellen inte.")
    return Uppgift("Hashning – fyll tabellen", text, "\n".join(svar), "10.6, 10.7",
                   "A.2 i 2023-12, 2024-12, 2025-12")


def ex_probing(rng: random.Random) -> Uppgift:
    size = 10
    while True:
        # Fyra tal, och sist ett med samma hem som något av dem, så att det krockar
        seq = rng.sample(range(10, 100), 4)
        seq.append(rng.choice(seq) % size + 10 * rng.randint(1, 9))
        if len(set(seq)) != len(seq):
            continue
        c = rng.choice([3, 7])
        cases = [("linjär sondering, p(k, i) = i", lambda i: i),
                 (f"linjär sondering, p(k, i) = {c}i", lambda i, c=c: c * i),
                 ("kvadratisk sondering, p(k, i) = i²", lambda i: i * i)]
        try:
            finals = [hash_insert(seq, {k: k % size for k in seq}, size, p).index(seq[-1]) for _, p in cases]
        except ValueError:
            continue
        break
    text = (f"seq = < {', '.join(map(str, seq))} >, h(k) = k % 10, tabell med index 0–9.\n"
            "Hemplatsen först, sedan (h(k) + p(k, i)) % 10 för i = 1, 2, …\n\n"
            + "\n".join(f"{i}. Var hamnar {seq[-1]} med {name}?" for i, (name, _) in enumerate(cases, 1))
            + "\n4. Vilka av fallen kan få primär respektive sekundär klustring?")
    svar = "\n".join(f"{i}. Plats {pos}" for i, pos in enumerate(finals, 1)) + (
        "\n4. Primär klustring (nycklar med olika hem som hamnat bredvid varandra växer ihop till "
        "långa block): de linjära fallen. Sekundär klustring (nycklar med samma hem följer exakt "
        "samma sonderingsföljd): alla tre, eftersom p bara beror på i och inte på nyckeln.")
    return Uppgift("Hashning – sonderingsfunktioner", text, svar, "10.6–10.8", "A.2 i 2021, 2026-03")


def ex_heap(rng: random.Random) -> Uppgift:
    minheap = rng.random() < 0.6
    kind = "min-heap" if minheap else "max-heap"
    values = _distinct(rng, 7, 10, 60)
    h = buildheap(values, minheap)
    new = next(v for v in _distinct(rng, 20, 10, 60) if v not in values)
    text = (f"arr = [{', '.join(map(str, values))}]\n\n"
            f"1. Ge arrayen efter buildheap (OpenDSA 6.13) som gör den till en {kind}.\n"
            f"2. Sätt in {new} i heapen från 1. Ge arrayen.\n"
            f"3. Heapsort tar ut roten gång på gång ur heapen från 1. Ge de sex heaparna efter varje uttag.\n"
            f"4. Kan buildheap göras i O(n) i värsta fall?")
    steps = heapsort_steps(h, minheap)
    svar = (f"1. {', '.join(map(str, h))}\n2. {', '.join(map(str, heap_insert(h, new, minheap)))}\n3. "
            + "\n   ".join(", ".join(map(str, s)) for s in steps)
            + "\n4. Ja: siftdown nerifrån, de flesta noder ligger långt ner och flyttas kort.")
    return Uppgift(f"Heapar ({kind})", text, svar, "6.12, 6.13, 11.12",
                   "2020-08, 2024-03 A.2, 2025-12 A.3, 2026-03 A.4")


def _random_graph(rng, n, m, dag=False):
    nodes = list(LETTERS[:n])
    edges = set()
    while len(edges) < m:
        a, b = rng.sample(nodes, 2)
        if dag and a > b:
            a, b = b, a
        edges.add((a, b))
    if dag:                                  # döp om så att bokstavsordningen inte avslöjar svaret
        perm = dict(zip(nodes, rng.sample(nodes, n)))
        edges = {(perm[a], perm[b]) for a, b in edges}
    return nodes, edges


def ex_graf(rng: random.Random) -> Uppgift:
    nodes, dag = _random_graph(rng, 7, 9, dag=True)
    nodes2, g = _random_graph(rng, 7, 11)
    # Starta där man når flest noder, så att DFS och BFS blir intressanta
    start = max(sorted(nodes2), key=lambda n: (len(dfs_order(nodes2, g, n)), rng.random()))
    nodes3, scc_g = _random_graph(rng, 6, 9)
    n4, w_edges = _random_graph(rng, 6, 10)
    while len(dfs_order(n4, w_edges, "A")) < len(n4):        # alla noder ska nås från A
        n4, w_edges = _random_graph(rng, 6, 10)
    weights = {e: rng.randint(1, 9) for e in sorted(w_edges)}
    text = (f"1. Riktad graf: {_edge_list(dag)}\n"
            "   Ge två olika topologiska sorteringar, eller säg att det inte går.\n\n"
            f"2. Riktad graf: {_edge_list(g)}\n"
            f"   Lista noderna i den ordning de besöks av djupet först (DFS) och bredden först (BFS)\n"
            f"   från {start}. Grannar tas i bokstavsordning.\n\n"
            f"3. Riktad graf: {_edge_list(scc_g)}\n"
            "   Ge de starkt sammanhängande komponenterna (en ensam nod utan självloop räknas inte).\n\n"
            f"4. Viktad riktad graf: {_edge_list(w_edges, weights)}\n"
            "   Kör Dijkstra från A. Lista noderna i den ordning de blir klara, med avstånd.")
    topo = topo_sort(nodes, dag)
    other = _other_topo(nodes, dag, topo)
    comps = strong_components(nodes3, scc_g)
    dj = dijkstra(n4, weights, "A")
    unreached = [n for n in n4 if n not in [d[0] for d in dj]]
    svar = (f"1. {' '.join(topo)}" + (f"  och till exempel  {' '.join(other)}" if other else "  (bara en ordning går)")
            + "\n   Kolla: varje kant ska gå från vänster till höger.\n"
            f"2. DFS: {' '.join(dfs_order(nodes2, g, start))}\n   BFS: {' '.join(bfs_order(nodes2, g, start))}\n"
            f"   (noder som inte nås från {start} kommer inte med)\n"
            f"3. {', '.join('{' + ', '.join(c) + '}' for c in comps) or 'Inga'}\n"
            "4. " + ", ".join(f"{n} {d}" + (f" (via {p}→{n})" if p else "") for n, d, p in dj)
            + (f"; når inte {', '.join(unreached)}" if unreached else ""))
    bilder = [_mermaid(nodes, dag), _mermaid(nodes2, g), _mermaid(nodes3, scc_g),
              _mermaid(n4, w_edges, weights)]
    return Uppgift("Grafer", text, svar, "13.3, 13.4, 13.5", "A.4/A.5 i alla tentor", bilder)


def _other_topo(nodes, edges, first):
    """En annan giltig ordning: byt två grannar i första ordningen om det går."""
    for i in range(len(first) - 1):
        a, b = first[i], first[i + 1]
        if (a, b) not in edges:
            return first[:i] + [b, a] + first[i + 2:]
    return None


GENERATORS = {
    "komplexitet": ex_komplexitet, "ordo": ex_ordo, "bst": ex_bst, "splay": ex_splay,
    "avl": ex_avl, "hash": ex_hash, "sondering": ex_probing, "heap": ex_heap, "graf": ex_graf,
}


def make(topics: list[str], per_topic: int = 1, seed: int | None = None) -> list[Uppgift]:
    rng = random.Random(seed)
    return [GENERATORS[t](rng) for t in topics for _ in range(per_topic)]


def to_markdown(uppgifter: list[Uppgift], title: str) -> str:
    lines = [f"# {title}", "",
             "*Nya uppgifter i tentornas stil, skapade av Bengan (`python -m skills.study.ovningar`). "
             f"Svara i [[Svar {title}]] som på tentan, och klicka sedan på Svar.*", ""]
    for i, u in enumerate(uppgifter, 1):
        meta = " · ".join(x for x in (f"OpenDSA {u.opendsa}" if u.opendsa else "",
                                      f"liknar {u.liknar}" if u.liknar else "") if x)
        lines += [f"## {i}. {u.rubrik}", "", f"*{meta}*" if meta else "", "",
                  "```text", u.text, "```", ""]
        for nr, bild in enumerate(u.bilder, 1):
            lines += [f"Graf {nr}:", "```mermaid", bild, "```", ""]
        lines.append("> [!success]- Svar")
        lines += ["> " + line if line else ">" for line in u.svar.splitlines()]
        lines.append("")
    return "\n".join(lines)


def answer_sheet(markdown: str, name: str) -> str:
    """Svarsfil till en övning, som Svar/Svar Tenta …: en rad per numrerad fråga.

    Läser övningsfilens Markdown (inte Uppgift-listan), så att den fungerar även för
    övningsfiler som redan finns. En uppgift utan numrerade frågor (t.ex. Splay) får en rad.
    """
    lines = [f"# Svar {name}", "",
             f"Uppgifterna: [[{name}]]. Skriv svaret efter varje nummer, som text "
             "(träd med den sekventiella representationen).",
             "Klicka inte på Svar-rutorna förrän du är klar.", ""]
    in_text = False
    numbers: list[str] = []

    def flush():
        if numbers:
            lines.extend(f"{n}. " for n in numbers)
        else:
            lines.append("Svar: ")
        lines.append("")

    started = False
    for line in markdown.splitlines():
        if line.startswith("## "):                 # ny uppgift
            if started:
                flush()
            lines.append(line)
            numbers, started = [], True
        elif line.startswith("```"):
            in_text = not in_text
        elif in_text and (m := re.match(r"(\d+)\. ", line)):
            numbers.append(m.group(1))
    if started:
        flush()
    lines += ["# Rättning", "… av … rätt", "", "Fel att skriva in i Ämnen/:", "- ", ""]
    return "\n".join(lines)


def write_answer_sheet(ovning: Path, svar_folder: Path) -> Path | None:
    """Skriver svarsfilen bredvid de andra i Svar/. Skriver aldrig över en som finns."""
    path = svar_folder / f"Svar {ovning.stem}.md"
    if path.exists():
        return None
    svar_folder.mkdir(parents=True, exist_ok=True)
    path.write_text(answer_sheet(ovning.read_text(encoding="utf-8"), ovning.stem), encoding="utf-8")
    return path


def save(uppgifter: list[Uppgift], folder: Path | None = None, now: datetime | None = None,
         name: str | None = None, svar_folder: Path | None = None) -> Path:
    """Sparar övningen. Svarsfilen skrivs i svar_folder, och som standard i Underlag/TDDD86/Svar/
    (men inte när en annan mapp ges, t.ex. i testerna)."""
    if folder is None:
        folder = default_folder()
        svar_folder = svar_folder or folder.parent / "Svar"
    folder.mkdir(parents=True, exist_ok=True)
    now = now or datetime.now()
    name = name or f"Övning {now:%Y-%m-%d %H.%M}"
    path = folder / f"{name}.md"
    path.write_text(to_markdown(uppgifter, name), encoding="utf-8")
    if svar_folder:
        write_answer_sheet(path, svar_folder)
    return path


if __name__ == "__main__":
    args = sys.argv[1:]
    count = int(next((a for a in args if a.isdigit()), 1))
    topics = [a for a in args if a in GENERATORS] or list(GENERATORS)
    unknown = [a for a in args if not a.isdigit() and a not in GENERATORS]
    if unknown:
        sys.exit(f"Okänt ämne: {', '.join(unknown)}. Välj bland: {', '.join(GENERATORS)}")
    print(save(make(topics, count)))
