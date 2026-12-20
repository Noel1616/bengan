"""
tests/test_ovningar.py - Övningsgeneratorn ska ge samma svar som de gamla tentornas lösningar.
"""

import random
import tempfile
import unittest
from pathlib import Path

from skills.study import ovningar as ov


class TestAgainstOldExams(unittest.TestCase):
    def test_bst_2024_12(self):
        # Tenta 2024-12-19 A3.7 och A3.10
        s = [375, 33, 73, 619, 213, 787, 378, 596, 469, 574, 550, 12, 589, 534, 635]
        t1 = ov.bst_from(s)
        self.assertEqual(ov.seqrep(t1), "375 33 12 / / 73 / 213 / / 619 378 / 596 469 / 574 550 534 "
                                        "/ / / 589 / / / 787 635 / / /")
        self.assertEqual(ov.seqrep(ov.bst_remove(ov.copy_tree(t1), 375, True)),
                         "213 33 12 / / 73 / / 619 378 / 596 469 / 574 550 534 / / / 589 / / / 787 635 / / /")
        self.assertEqual(ov.seqrep(ov.bst_remove(ov.copy_tree(t1), 375, False)),
                         "378 33 12 / / 73 / 213 / / 619 596 469 / 574 550 534 / / / 589 / / / 787 635 / / /")
        self.assertEqual(ov.postorder(t1)[:6], [12, 213, 73, 33, 534, 550])

    def test_hash_2024_12(self):
        # Tenta 2024-12-19 A2.3–A2.6
        home = dict(A=2, B=3, C=4, D=1, E=3, F=5, G=4)
        self.assertEqual(ov.hash_insert("CGFEDAB", home, 7), list("BDAECGF"))
        self.assertFalse(ov.table_possible(list("EFGABCD"), home))
        self.assertTrue(ov.table_possible(list("BDAECGF"), home))
        self.assertFalse(ov.table_possible(list("GCADBEF"), home))

    def test_probing_2026_03(self):
        # Tenta 2026-03-17 A.2: var hamnar 33?
        seq = [54, 13, 12, 23, 33]
        home = {k: k % 10 for k in seq}
        self.assertEqual(ov.hash_insert(seq, home, 10).index(33), 6)
        # 7i: 23 krockar på 3 och hamnar på 0, så 33 provar 3, 0 och sedan 3 + 14 = 17 -> 7
        self.assertEqual(ov.hash_insert(seq, home, 10, lambda i: 7 * i).index(33), 7)

    def test_heapsort_2025_12(self):
        # Tenta 2025-12-16 A.3.8
        steps = ov.heapsort_steps([10, 12, 15, 13, 14, 16, 17], minheap=True)
        self.assertEqual(steps, [[12, 13, 15, 17, 14, 16], [13, 14, 15, 17, 16], [14, 16, 15, 17],
                                 [15, 16, 17], [16, 17], [17]])

    def test_ordo_2024_12(self):
        # Tenta 2024-12-19 B1.15–B1.22 (index i GROWTH: 0 = 1, 2 = n, 4 = n², 5 = n² log n)
        c = ov.contradicts
        self.assertFalse(c("värsta", "O", 4, "familj", "Θ", 0))     # 15: 5 steg
        self.assertFalse(c("värsta", "O", 4, "alla", "Θ", 0))       # 16
        self.assertFalse(c("värsta", "Θ", 4, "familj", "Ω", 2))     # 17
        self.assertTrue(c("värsta", "Θ", 4, "familj", "Ω", 5))      # 18
        self.assertTrue(c("bästa", "Θ", 4, "familj", "Θ", 2))       # 19: 5n+3 steg
        self.assertTrue(c("bästa", "Ω", 4, "familj", "O", 2))       # 20
        self.assertTrue(c("bästa", "Ω", 4, "alla", "O", 2))         # 21
        self.assertFalse(c("bästa", "Ω", 4, "alla", "Ω", 2))        # 22

    def test_ordo_2025_12(self):
        c = ov.contradicts
        self.assertFalse(c("värsta", "Θ", 4, "familj", "Ω", 2))     # 18
        self.assertTrue(c("värsta", "O", 4, "familj", "Ω", 5))      # 19
        self.assertTrue(c("bästa", "Ω", 4, "alla", "Θ", 3))         # 20: alltid n log n steg


class TestTrees(unittest.TestCase):
    def test_splay_zig_zig_and_zig_zag(self):
        # Kedja 1-2-3 (höger): splay(3) är zig-zig -> 3 överst med 2 och 1 till vänster
        t = ov.bst_from([1, 2, 3])
        self.assertEqual(ov.seqrep(ov.splay(t, 3)), "3 2 1 / / / /")
        # 5, 2, 4: splay(4) är zig-zag -> 4 med 2 till vänster och 5 till höger
        t = ov.bst_from([5, 2, 4])
        self.assertEqual(ov.seqrep(ov.splay(t, 4)), "4 2 / / 5 / /")

    def test_splay_keeps_bst_order(self):
        rng = random.Random(1)
        for _ in range(50):
            keys = rng.sample(range(100), 12)
            t = ov.splay(ov.bst_from(keys), rng.choice(keys))
            self.assertEqual(ov.inorder(t), sorted(keys))

    def test_avl_limits_and_build(self):
        self.assertEqual([ov.min_nodes(h) for h in range(5)], [1, 2, 4, 7, 12])
        self.assertIsNone(ov.build_avl(list(range(6)), 3))          # minNodes(3) = 7
        for n in range(7, 16):
            t = ov.build_avl(list(range(n)), 3)
            self.assertEqual((ov.height(t), ov.inorder(t)), (3, list(range(n))))
            self.assertTrue(_is_avl(t))


def _is_avl(n):
    if n is None:
        return True
    return abs(ov.height(n.left) - ov.height(n.right)) <= 1 and _is_avl(n.left) and _is_avl(n.right)


class TestGraphs(unittest.TestCase):
    def test_traversals_and_dijkstra(self):
        nodes = list("ABCD")
        edges = {("A", "C"), ("A", "B"), ("B", "D"), ("C", "D")}
        self.assertEqual(ov.dfs_order(nodes, edges, "A"), ["A", "B", "D", "C"])
        self.assertEqual(ov.bfs_order(nodes, edges, "A"), ["A", "B", "C", "D"])
        self.assertEqual(ov.topo_sort(nodes, edges), ["A", "B", "C", "D"])
        self.assertIsNone(ov.topo_sort(nodes, edges | {("D", "A")}))
        w = {("A", "B"): 5, ("A", "C"): 1, ("C", "B"): 1, ("B", "D"): 1}
        self.assertEqual(ov.dijkstra(nodes, w, "A"),
                         [("A", 0, None), ("C", 1, "A"), ("B", 2, "C"), ("D", 3, "B")])
        self.assertEqual(ov.strong_components(nodes, edges | {("D", "B")}), [["B", "D"]])


class TestOutput(unittest.TestCase):
    def test_every_generator_and_hidden_answers(self):
        tasks = ov.make(list(ov.GENERATORS), per_topic=3, seed=7)
        self.assertEqual(len(tasks), 3 * len(ov.GENERATORS))
        with tempfile.TemporaryDirectory() as tmp:
            path = ov.save(tasks, Path(tmp))
            md = path.read_text(encoding="utf-8")
        self.assertIn("> [!success]- Svar", md)                     # hopfällt i Obsidian
        self.assertEqual(md.count("## "), len(tasks))

    def test_answer_sheet(self):
        tasks = ov.make(["bst", "splay"], seed=1)
        with tempfile.TemporaryDirectory() as tmp:
            path = ov.save(tasks, Path(tmp) / "Övningar", name="Övning Test",
                           svar_folder=Path(tmp) / "Svar")
            sheet = Path(tmp) / "Svar" / "Svar Övning Test.md"
            md = sheet.read_text(encoding="utf-8")
            sheet.write_text("mina svar", encoding="utf-8")
            self.assertIsNone(ov.write_answer_sheet(path, Path(tmp) / "Svar"))   # skrivs aldrig över
            self.assertEqual(sheet.read_text(encoding="utf-8"), "mina svar")
        self.assertIn("[[Övning Test]]", md)
        self.assertIn("## 1. Binära sökträd\n1. \n2. \n3. \n4. \n5. \n", md)
        self.assertIn("## 2. Splay\nSvar: \n", md)                     # inga numrerade frågor
        self.assertNotIn("> ", md)                                     # svaren följer inte med

    def test_graphs_are_drawn(self):
        u = ov.ex_graf(random.Random(1))
        self.assertEqual(len(u.bilder), 4)
        self.assertIn("-->|", u.bilder[3])                 # vikter i Dijkstra-grafen
        md = ov.to_markdown([u], "Övning Test")
        self.assertEqual(md.count("```mermaid"), 4)
        self.assertIn("Graf 1:\n```mermaid\ngraph LR\n", md)
        sheet = ov.answer_sheet(md, "Övning Test")           # ritningarna ger inga extra svarsrader
        self.assertIn("## 1. Grafer\n1. \n2. \n3. \n4. \n\n#", sheet)

    def test_lonely_node_is_drawn(self):
        self.assertIn("    C", ov._mermaid(["A", "B", "C"], {("A", "B")}).splitlines())

    def test_same_seed_same_tasks(self):
        a = ov.make(["hash", "graf"], seed=3)
        b = ov.make(["hash", "graf"], seed=3)
        self.assertEqual([x.text for x in a], [x.text for x in b])


if __name__ == "__main__":
    unittest.main()
