"""
tests/test_opendsa.py - OpenDSA-sidor till Markdown (utan nätet).
"""

import unittest

from skills.study.opendsa import Chapter, Module, chapter_markdown, module_markdown, parse_index

INDEX = """
<div class="section" id="hashing">
<h1>Chapter 10&nbsp;&nbsp;&nbsp;Hashing<a class="headerlink" href="#hashing">¶</a></h1>
<div class="toctree-wrapper compound"><ul>
<li class="toctree-l1"><a class="reference internal" href="HashIntro.html">10.1. Introduction</a></li>
<li class="toctree-l1"><a class="reference internal" href="HashFuncExamp.html">10.3. Sample Hash Functions</a></li>
</ul></div></div>
"""

PAGE = """
<div class="topnav">Logga in</div>
<script>ODSA.SETTINGS.MODULE_NAME = "HashFuncExamp";</script><div class="section" id="sample">
<h1>10.3. Sample Hash Functions<a class="headerlink" href="#sample">¶</a></h1>
<h2>10.3.1. Bounds and <span class="math notranslate nohighlight">\\(\\Theta\\)</span> Notation</h2>
<p>A table of size <span class="math notranslate nohighlight">\\(M\\)</span> and
<code class="docutils literal"><span class="pre">h(x)</span></code>.</p>
<div class="highlight-c++ notranslate"><div class="highlight"><pre><span></span><span class="kt">int</span> h(int x) {
  return x % 16;
}</pre></div></div>
<div id="ss1" class="ssAV" data-type="ss" data-long-name="Hash Function Slideshow 1">
 <div class="prof_indicators"><img src="_static/Images/green_check.png" alt="Proficient" /></div>
</div>
<div class="math notranslate nohighlight" id="eq"><span class="eqno">(1)</span>\\[T(n) = cn\\]</div>
<ul><li><p>first</p></li><li>second</li></ul>
<a class="reference internal image-reference" href="_images/HashNormal.png"><img src="_images/HashNormal.png" /></a>
<dl class="glossary">
<dt id="a">allocated<dt id="b">allocation</dt>
<dd>Reserving <a href="#x"><span>memory</span></a> for an object.</dd>
</dl>
</div>
<div class="footer">Contact us</div>
"""


class TestOpenDSA(unittest.TestCase):
    def test_index_lists_chapters_and_modules(self):
        chapters = parse_index(INDEX)
        self.assertEqual(len(chapters), 1)
        self.assertEqual((chapters[0].number, chapters[0].title), (10, "Hashing"))
        self.assertEqual([(m.number, m.file) for m in chapters[0].modules],
                         [("10.1", "HashIntro.html"), ("10.3", "HashFuncExamp.html")])

    def test_module_to_markdown(self):
        md, images = module_markdown(PAGE, "https://x/HashFuncExamp.html")
        self.assertTrue(md.startswith("## 10.3. Sample Hash Functions"))
        self.assertIn("### 10.3.1. Bounds and $\\Theta$ Notation", md)
        self.assertIn("A table of size $M$ and `h(x)`.", md)
        self.assertIn("```cpp\nint h(int x) {\n  return x % 16;\n}\n```", md)
        self.assertIn("> [!example] Bildspel: Hash Function Slideshow 1", md)
        self.assertIn("$$\nT(n) = cn\n$$", md)            # utan ekvationsnumret
        self.assertIn("- first\n- second", md)
        self.assertIn("![[HashNormal.png]]", md)
        self.assertEqual(images, ["_images/HashNormal.png"])
        # En <dt> utan </dt> ska inte svälja resten av ordlistan
        self.assertIn("**allocated**", md)
        self.assertIn("**allocation**\n: Reserving memory for an object.", md)
        # Inloggning, ikoner och sidfot följer inte med
        for junk in ("Logga in", "Contact us", "Proficient", "¶"):
            self.assertNotIn(junk, md)

    def test_chapter_has_links_and_modules(self):
        chapter = Chapter(10, "Hashing", [Module("10.1", "Introduction", "HashIntro.html")])
        md = chapter_markdown(chapter, [(chapter.modules[0], "## 10.1. Introduction\n\nText")])
        self.assertIn("# Kapitel 10 – Hashing", md)
        self.assertIn("(https://www.ida.liu.se/opendsa/Books/TDDD86F26/html/HashIntro.html)", md)
        self.assertIn("## 10.1. Introduction\n\nText", md)


if __name__ == "__main__":
    unittest.main()
